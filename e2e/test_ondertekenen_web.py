"""Ondertekenen in de browser (plugin ondertekenen, docs/ondertekenen.md): een handtekening tekenen
en bewaren (2400 pixels breed, 600 dpi), ze vrij op een PDF zetten, en ondertekenen met de eID via
een nagemaakte Web eID-extensie (de kaart tekent in Python, zoals PKCS#11: ECDSA als r||s); daarna
Controleren. Zonder extensie: de melding met de downloadlinks. De API-tests staan in
api/tests/test_ondertekenen.py."""

from __future__ import annotations

import base64
import datetime
import io
import re
import struct
from typing import Any

import pypdfium2 as pdfium
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.x509.oid import NameOID
from playwright.sync_api import expect

# QCStatements met QcCompliance: zoals op het ondertekencertificaat van de eID
QC = bytes.fromhex("300a3008060604008e460101")

# De content script van een extensie: antwoordt in hetzelfde venster, eerst "-ack", dan wat de
# kaart (window.__nepKaart, in Python) teruggeeft
EXTENSIE = """
window.addEventListener("message", async (event) => {
  if (event.source !== window) return;
  const msg = event.data;
  if (!msg || typeof msg.action !== "string" || !msg.action.startsWith("web-eid:")) return;
  if (/-(ack|success|failure)$/.test(msg.action) || msg.action === "web-eid:warning") return;
  window.postMessage({ action: msg.action + "-ack" }, "*");
  try {
    const result = await window.__nepKaart(msg.action, msg);
    window.postMessage({ action: msg.action + "-success", ...result }, "*");
  } catch (e) {
    const code = String((e && e.message) || e);
    window.postMessage({ action: msg.action + "-failure", error: { code } }, "*");
  }
});
"""


def pdf_bytes() -> bytes:
    doc = pdfium.PdfDocument.new()
    doc.new_page(595, 842)
    doc.new_page(595, 842)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def card() -> tuple[ec.EllipticCurvePrivateKey, bytes]:
    """Een nagemaakte eID: ECC P-384 met een certificaat zoals het ondertekencertificaat."""
    key = ec.generate_private_key(ec.SECP384R1())
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BE"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Lies Janssens (Signature)"),
        ]
    )
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(
            x509.UnrecognizedExtension(x509.ObjectIdentifier("1.3.6.1.5.5.7.1.3"), QC),
            critical=False,
        )
        .sign(key, hashes.SHA384())
    )
    return key, cert.public_bytes(serialization.Encoding.DER)


def upload(server, user, name: str, content: bytes) -> str:
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    r = server.call(
        user, "PUT", f"/api/v1/files/{home}/upload", params={"name": name}, content=content
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def root_names(server, user) -> list[str]:
    return [
        n["name"]
        for n in server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    ]


def first_page(page):
    img = page.get_by_role("img", name="Pagina 1", exact=True)
    expect(img).to_be_visible()
    page.wait_for_function(
        "() => { const i = document.querySelector('.sign-doc .page img');"
        " return i && i.complete && i.naturalWidth > 0 }"
    )
    box = img.bounding_box()
    assert box
    return box


def draw(page) -> None:
    pad = page.get_by_role("img", name=re.compile("^Tekenvlak"))
    box = pad.bounding_box()
    assert box
    x, y, w, h = box["x"], box["y"], box["width"], box["height"]
    page.mouse.move(x + 0.15 * w, y + 0.65 * h)
    page.mouse.down()
    for fx, fy in ((0.25, 0.3), (0.35, 0.7), (0.45, 0.25), (0.55, 0.7), (0.7, 0.35), (0.85, 0.55)):
        page.mouse.move(x + fx * w, y + fy * h, steps=6)
    page.mouse.up()


def test_tekenen_bewaren_en_vrij_plaatsen(context_as, user_factory, server):
    user = user_factory(name="Teken Test")
    pdf_id = upload(server, user, "contract.pdf", pdf_bytes())
    page = context_as(user).new_page()
    page.set_viewport_size({"width": 1400, "height": 900})

    page.goto("/ondertekenen/handtekeningen")
    draw(page)
    expect(
        page.get_by_text(re.compile(r"^Wordt 2[.]?400 × \d+ pixels \(600 dpi\)"))
    ).to_be_visible()
    page.get_by_label("Naam", exact=True).fill("Mijn paraaf")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    toasts = page.get_by_role("region", name="Meldingen")
    expect(toasts.get_by_text("Handtekening bewaard")).to_be_visible()
    expect(page.locator(".sign-list li")).to_have_count(1)

    # Op de server: een PNG van 2400 pixels breed met 600 dpi, in de map Handtekeningen
    items = server.call(user, "GET", "/api/v1/ondertekenen/handtekeningen", expect=200).json()[
        "items"
    ]
    assert [i["name"] for i in items] == ["Mijn paraaf.png"]
    png = server.call(user, "GET", f"/api/v1/files/{items[0]['id']}/content", expect=200).content
    width, _height = struct.unpack(">II", png[16:24])
    assert width == 2400
    assert png[37:41] == b"pHYs"
    per_meter = struct.unpack(">I", png[41:45])[0]
    assert round(per_meter * 0.0254) == 600
    assert "Handtekeningen" in root_names(server, user)

    # Vrij op de eerste pagina zetten, opslaan als kopie
    page.goto(f"/ondertekenen?bestand={pdf_id}")
    page.get_by_text("Alleen je handtekening erop zetten").click()
    expect(page.get_by_role("radio", name=re.compile("Mijn paraaf"))).to_be_checked()
    box = first_page(page)
    page.mouse.click(box["x"] + box["width"] * 0.7, box["y"] + box["height"] * 0.3)
    expect(page.locator(".sign-box")).to_have_count(1)
    expect(page.get_by_text("Op 1 plaats", exact=True)).to_be_visible()
    page.get_by_role("button", name="Opslaan als ondertekende kopie").click()
    expect(page.get_by_text("Bewaard als contract (ondertekend).pdf.")).to_be_visible()
    assert "contract (ondertekend).pdf" in root_names(server, user)


def test_een_scan_inladen_wordt_doorzichtig_en_2400_breed(context_as, user_factory, server):
    from PIL import Image, ImageDraw

    # Een "foto" van een handtekening: blauwe inkt op wit (licht grijzig) papier, 640 × 300
    im = Image.new("RGB", (640, 300), (246, 246, 244))
    d = ImageDraw.Draw(im)
    d.line(
        [(60, 220), (160, 80), (260, 230), (360, 90), (460, 210), (580, 120)],
        fill=(20, 40, 140),
        width=9,
    )
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)

    user = user_factory(name="Scan Test")
    page = context_as(user).new_page()
    page.goto("/ondertekenen/handtekeningen")
    page.locator(
        'input[type="file"][aria-label="Afbeelding inladen (foto of scan)"]'
    ).set_input_files(
        files=[{"name": "scan.jpg", "mimeType": "image/jpeg", "buffer": buf.getvalue()}]
    )
    expect(page.get_by_text(re.compile(r"^Wordt 2[.]?400 × \d+ pixels"))).to_be_visible()
    page.get_by_label("Naam", exact=True).fill("Gescand")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.locator(".sign-list li")).to_have_count(1)

    items = server.call(user, "GET", "/api/v1/ondertekenen/handtekeningen", expect=200).json()[
        "items"
    ]
    png = server.call(user, "GET", f"/api/v1/files/{items[0]['id']}/content", expect=200).content
    made = Image.open(io.BytesIO(png))
    assert made.mode == "RGBA" and made.width == 2400
    # Het papier is weg (doorzichtig), de inkt blijft
    alpha = made.getchannel("A")
    assert alpha.getpixel((5, 5)) == 0
    assert alpha.getextrema()[1] == 255


def test_zonder_extensie_de_melding_met_de_downloadlinks(context_as, user_factory, server):
    user = user_factory(name="Geen Lezer")
    pdf_id = upload(server, user, "brief.pdf", pdf_bytes())
    page = context_as(user).new_page()
    page.goto(f"/ondertekenen?bestand={pdf_id}")
    page.get_by_text("Met je eID", exact=True).click()
    notice = page.get_by_role("alert").filter(
        has_text="Ondertekenen met je eID kan nog niet op deze computer"
    )
    expect(notice).to_be_visible(timeout=10_000)
    expect(notice).to_contain_text("De Web eID-extensie ontbreekt")
    expect(notice.get_by_role("link", name="eID-software downloaden")).to_have_attribute(
        "href", "https://eid.belgium.be/nl/hoe-installeer-ik-de-eid-software"
    )
    expect(notice.get_by_role("link", name="Web eID downloaden")).to_have_attribute(
        "href", "https://web-eid.eu/"
    )


def test_ondertekenen_met_de_eid_en_controleren(context_as, user_factory, server, admin):
    # Geen tijdstempeldienst in de sandbox: zonder TSA (anders 15 s wachten en een waarschuwing)
    server.call(
        admin,
        "PUT",
        "/api/v1/admin/plugins/ondertekenen/options",
        json={"values": {"tsa_url": ""}},
        expect=200,
    )
    try:
        user = user_factory(name="Lies Janssens")
        pdf_id = upload(server, user, "akkoord.pdf", pdf_bytes())
        key, der = card()
        seen: list[str] = []

        def nep_kaart(action: str, msg: dict[str, Any]) -> dict[str, Any]:
            seen.append(action)
            if action == "web-eid:status":
                return {
                    "library": msg["libraryVersion"],
                    "extension": "2.6.0",
                    "nativeApp": "2.7.0",
                }
            if action == "web-eid:get-signing-certificate":
                return {
                    "certificate": base64.b64encode(der).decode(),
                    "supportedSignatureAlgorithms": [
                        {
                            "cryptoAlgorithm": "ECC",
                            "hashFunction": "SHA-384",
                            "paddingScheme": "NONE",
                        }
                    ],
                }
            assert action == "web-eid:sign"
            assert msg["certificate"] == base64.b64encode(der).decode()
            assert msg["hashFunction"] == "SHA-384"
            digest = base64.b64decode(msg["hash"])
            r, s = utils.decode_dss_signature(
                key.sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA384())))
            )
            return {
                "signature": base64.b64encode(
                    r.to_bytes(48, "big") + s.to_bytes(48, "big")
                ).decode(),
                "signatureAlgorithm": {
                    "cryptoAlgorithm": "ECC",
                    "hashFunction": "SHA-384",
                    "paddingScheme": "NONE",
                },
            }

        context = context_as(user)
        context.expose_function("__nepKaart", nep_kaart)
        context.add_init_script(EXTENSIE)
        page = context.new_page()
        page.set_viewport_size({"width": 1400, "height": 900})
        page.goto(f"/ondertekenen?bestand={pdf_id}")
        page.get_by_text("Met je eID", exact=True).click()
        expect(page.get_by_text("Klaar: Web eID 2.7.0 gevonden.", exact=False)).to_be_visible()

        # Zichtbaar: eerst de plaats kiezen
        page.get_by_role("button", name="Ondertekenen met eID").click()
        expect(
            page.get_by_text("Klik eerst op de pagina waar de handtekening moet komen")
        ).to_be_visible()
        box = first_page(page)
        page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.3)
        expect(page.locator(".sign-box")).to_have_count(1)
        page.get_by_label("Reden (niet verplicht)").fill("Akkoord")
        page.get_by_role("button", name="Ondertekenen met eID").click()
        expect(page.get_by_text("Ondertekend door Lies Janssens.")).to_be_visible(timeout=30_000)
        assert seen == ["web-eid:status", "web-eid:get-signing-certificate", "web-eid:sign"]
        assert "akkoord (ondertekend).pdf" in root_names(server, user)

        # Controleren: de handtekening klopt, gekwalificeerd, niets gewijzigd
        page.get_by_role("link", name="Handtekeningen controleren").click()
        expect(page).to_have_url(re.compile(r"/ondertekenen/controleren\?bestand="))
        item = page.locator(".sign-check-item")
        expect(item).to_have_count(1)
        expect(item).to_contain_text("Klopt: het document is niet gewijzigd sinds het ondertekenen")
        expect(item).to_contain_text("Lies Janssens")
        expect(item).to_contain_text("Gekwalificeerd certificaat")
        expect(item).to_contain_text("Daarna niets gewijzigd")
    finally:
        server.call(
            admin,
            "PUT",
            "/api/v1/admin/plugins/ondertekenen/options",
            json={"values": {"tsa_url": "http://timestamp.digicert.com"}},
            expect=200,
        )
