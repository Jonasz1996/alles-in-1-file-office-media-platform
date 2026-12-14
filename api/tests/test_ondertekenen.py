"""Ondertekenen (plugin ondertekenen, routers/ondertekenen.py, app/ondertekenen/work.py): een
getekende handtekening bewaren en vrij plaatsen (ook op een gedraaide pagina), ondertekenen met een
nagemaakte eID-kaart (ECC P-384 zoals de nieuwe eID, en RSA) met en zonder tijdstempel, nakijken,
en wat niet mag; plugin uit = 404."""

from __future__ import annotations

import base64
import datetime
import io
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pypdfium2 as pdfium
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from PIL import Image, ImageDraw

from app.main import app
from app.ondertekenen import work as W
from app.plugins import catalog, runtime
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/ondertekenen"
# QCStatements met QcCompliance: zoals op het ondertekencertificaat van de eID
QC = bytes.fromhex("300a3008060604008e460101")


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def card(kind: str = "ec", *, days: int = 365, cn: str = "Jan Peeters (Signature)"):
    """Een nagemaakte kaart: een sleutel en een certificaat zoals dat van de eID."""
    key = (
        ec.generate_private_key(ec.SECP384R1())
        if kind == "ec"
        else rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BE"),
            x509.NameAttribute(NameOID.COMMON_NAME, cn),
            x509.NameAttribute(NameOID.SURNAME, "Peeters"),
            x509.NameAttribute(NameOID.GIVEN_NAME, "Jan Jozef"),
        ]
    )
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=2))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=True,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.UnrecognizedExtension(x509.ObjectIdentifier("1.3.6.1.5.5.7.1.3"), QC),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert.public_bytes(serialization.Encoding.DER)


def card_sign(key, digest_b64: str, hash_function: str) -> str:
    """Wat Web eID teruggeeft: de kaart ondertekent de hash; ECDSA als r||s (zoals PKCS#11)."""
    digest = base64.b64decode(digest_b64)
    algo = {"SHA-256": hashes.SHA256(), "SHA-384": hashes.SHA384()}[hash_function]
    if isinstance(key, rsa.RSAPrivateKey):
        return base64.b64encode(
            key.sign(digest, padding.PKCS1v15(), utils.Prehashed(algo))
        ).decode()
    r, s = utils.decode_dss_signature(key.sign(digest, ec.ECDSA(utils.Prehashed(algo))))
    n = (key.curve.key_size + 7) // 8
    return base64.b64encode(r.to_bytes(n, "big") + s.to_bytes(n, "big")).decode()


def pdf_bytes(rotate_second: bool = True) -> bytes:
    doc = pdfium.PdfDocument.new()
    doc.new_page(595, 842)
    page = doc.new_page(595, 842)
    if rotate_second:
        page.set_rotation(90)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def signature_png(width: int = 1200) -> bytes:
    im = Image.new("RGBA", (width, width // 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w, h = im.size
    d.rectangle((0, 0, w - 1, h - 1), fill=(20, 30, 120, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


async def upload(client, headers, name: str, content: bytes) -> str:
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    r = await client.put(
        f"/api/v1/files/{root}/upload", params={"name": name}, content=content, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def content(client, headers, node_id: str) -> bytes:
    r = await client.get(f"/api/v1/files/{node_id}/content", headers=headers)
    assert r.status_code == 200, r.text
    return r.content


def dark(pdf: bytes, page: int, fx: float, fy: float) -> bool:
    """Is het punt (fx, fy) van de pagina zoals je ze ziet donker (de handtekening)?"""
    doc = pdfium.PdfDocument(pdf)
    doc.init_forms()
    img = doc[page].render(scale=1, may_draw_forms=True).to_pil().convert("RGB")
    r, g, b = img.getpixel((int(fx * img.width), int(fy * img.height)))
    return r + g + b < 300


async def tsa_off(client, headers, url: str = "") -> None:
    r = await client.put(
        "/api/v1/admin/plugins/ondertekenen/options",
        json={"values": {"tsa_url": url}},
        headers=headers,
    )
    assert r.status_code == 200, r.text


def test_manifest():
    p = catalog.by_id()["ondertekenen"]
    assert p.builtin and p.default_on and not p.migrations
    assert p.routers == ("app.routers.ondertekenen:router",)
    assert [o.key for o in p.options] == ["tsa_url"]


@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_plaats_op_een_gedraaide_pagina(rot):
    """Een vak linksboven zoals je de pagina ziet, komt op de juiste plek van de PDF-ruimte, en de
    cm zet een inhoud van shown_w × shown_h precies in die rechthoek."""
    geom = (0.0, 0.0, 600.0, 800.0, rot)
    rect, sw, sh = W.user_rect(geom, {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.25})
    shown = (800, 600) if rot in (90, 270) else (600, 800)
    assert (sw, sh) == (shown[0] * 0.5, shown[1] * 0.25)
    a, b, c, d, e, f = W.placement_matrix(rot, rect, sw, sh)
    corners = [(a * x + c * y + e, b * x + d * y + f) for x in (0, sw) for y in (0, sh)]
    xs, ys = sorted({round(p[0], 6) for p in corners}), sorted({round(p[1], 6) for p in corners})
    assert (xs[0], ys[0], xs[-1], ys[-1]) == pytest.approx(rect)
    # Linksboven zoals je ziet: op een niet-gedraaide pagina is dat bovenaan links
    expected = {
        0: (0, 600, 300, 800),
        90: (0, 0, 150, 400),
        180: (300, 0, 600, 200),
        270: (450, 400, 600, 800),
    }[rot]
    assert rect == pytest.approx(expected)


def test_keuze_van_de_hash():
    ec_key = ec.generate_private_key(ec.SECP384R1()).public_key()
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    assert W.choose_hash(ec_key, []) == "sha384"
    assert W.choose_hash(rsa_key, []) == "sha256"
    only_256 = [{"cryptoAlgorithm": "ECC", "hashFunction": "SHA-256", "paddingScheme": "NONE"}]
    assert W.choose_hash(ec_key, only_256) == "sha256"
    with pytest.raises(W.Fail):
        W.choose_hash(rsa_key, only_256)


async def test_handtekening_bewaren_en_vrij_plaatsen(client, admin, settings, rt):
    headers, _ = admin
    assert (await client.get(f"{API}/handtekeningen", headers=headers)).json() == {
        "folder_id": None,
        "items": [],
    }
    # Te klein (een systeem dat op resolutie kijkt, keurt dit af)
    r = await client.post(
        f"{API}/handtekeningen",
        files={"file": ("h.png", signature_png(300), "image/png")},
        data={"name": "Klein"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sign_image_small"
    r = await client.post(
        f"{API}/handtekeningen",
        files={"file": ("h.png", b"geen png", "image/png")},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sign_image_invalid"
    r = await client.post(
        f"{API}/handtekeningen",
        files={"file": ("h.png", signature_png(), "image/png")},
        data={"name": "Mijn handtekening"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    image_id = r.json()["id"]
    listed = (await client.get(f"{API}/handtekeningen", headers=headers)).json()
    assert [i["name"] for i in listed["items"]] == ["Mijn handtekening.png"]

    pdf_id = await upload(client, headers, "contract.pdf", pdf_bytes())
    places = [
        {"page": 1, "x": 0.6, "y": 0.8, "w": 0.3, "h": 0.1},
        {"page": 2, "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.1},  # gedraaide pagina
    ]
    r = await client.post(
        f"{API}/plaatsen",
        json={"file_id": pdf_id, "image_id": image_id, "places": places},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    node = r.json()["node"]
    assert node["name"] == "contract (ondertekend).pdf"
    out = await content(client, headers, node["id"])
    assert dark(out, 0, 0.75, 0.85) and not dark(out, 0, 0.2, 0.2)
    assert dark(out, 1, 0.25, 0.15) and not dark(out, 1, 0.75, 0.85)

    # Een pagina die er niet is
    r = await client.post(
        f"{API}/plaatsen",
        json={
            "file_id": pdf_id,
            "image_id": image_id,
            "places": [{"page": 9, "x": 0, "y": 0, "w": 0.1, "h": 0.1}],
        },
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sign_invalid_page"


async def test_ondertekenen_met_de_eid(client, admin, settings, rt):
    """ECC P-384 (de nieuwe eID): zichtbaar met de afbeelding, zonder tijdstempel (B-B)."""
    headers, _ = admin
    await tsa_off(client, headers)
    key, cert = card("ec")
    pdf_id = await upload(client, headers, "akkoord.pdf", pdf_bytes())
    r = await client.post(
        f"{API}/handtekeningen",
        files={"file": ("h.png", signature_png(), "image/png")},
        headers=headers,
    )
    image_id = r.json()["id"]
    r = await client.post(
        f"{API}/eid/voorbereiden",
        json={
            "file_id": pdf_id,
            "certificate": base64.b64encode(cert).decode(),
            "algorithms": [
                {"cryptoAlgorithm": "ECC", "hashFunction": "SHA-384", "paddingScheme": "NONE"}
            ],
            "image_id": image_id,
            "place": {"page": 1, "x": 0.55, "y": 0.75, "w": 0.35, "h": 0.12},
            "reason": "Akkoord",
            "location": "Gent",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    prep = r.json()
    assert prep["hash_function"] == "SHA-384" and prep["signer"] == "Jan Peeters"
    assert len(base64.b64decode(prep["hash"])) == 48

    # Een andere kaart: klopt niet, en de klaargezette PDF blijft (nog eens proberen mag)
    other_key, _ = card("ec")
    bad = card_sign(other_key, prep["hash"], prep["hash_function"])
    r = await client.post(
        f"{API}/eid/afronden", json={"token": prep["token"], "signature": bad}, headers=headers
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "eid_signature_invalid"

    good = card_sign(key, prep["hash"], prep["hash_function"])
    r = await client.post(
        f"{API}/eid/afronden", json={"token": prep["token"], "signature": good}, headers=headers
    )
    assert r.status_code == 201, r.text
    done = r.json()
    assert done["node"]["name"] == "akkoord (ondertekend).pdf" and done["timestamp"] is False
    # Eén keer: daarna is het token weg
    r = await client.post(
        f"{API}/eid/afronden", json={"token": prep["token"], "signature": good}, headers=headers
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "sign_expired"

    signed = await content(client, headers, done["node"]["id"])
    assert dark(signed, 0, 0.6, 0.78)  # de afbeelding staat in het handtekeningveld

    # Nakijken met pyHanko zelf, met de kaart als vertrouwde wortel
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import async_validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    reader = PdfFileReader(io.BytesIO(signed))
    [sig] = reader.embedded_signatures
    from asn1crypto import x509 as ax

    status = await async_validate_pdf_signature(
        sig, ValidationContext(trust_roots=[ax.Certificate.load(cert)])
    )
    assert status.intact and status.valid and status.trusted
    assert status.md_algorithm == "sha384"
    assert sig.sig_object["/Reason"] == "Akkoord" and sig.sig_object["/Location"] == "Gent"
    assert sig.sig_object["/SubFilter"] == "/ETSI.CAdES.detached"

    r = await client.post(
        f"{API}/controleren", json={"file_id": done["node"]["id"]}, headers=headers
    )
    assert r.status_code == 200, r.text
    [info] = r.json()["signatures"]
    assert info["state"] == "ok" and info["signer"] == "Jan Peeters"
    assert info["whole_file"] is True and info["changed_after"] == "none"
    assert info["qualified"] is True and info["timestamp"] is None
    # Het origineel heeft geen handtekeningen
    r = await client.post(f"{API}/controleren", json={"file_id": pdf_id}, headers=headers)
    assert r.json() == {"signatures": []}


class _Tsa(BaseHTTPRequestHandler):
    stamper = None

    def do_POST(self):  # noqa: N802 - zo heet het in http.server
        import asyncio

        from asn1crypto import tsp

        body = self.rfile.read(int(self.headers["Content-Length"]))
        req = tsp.TimeStampReq.load(body)
        resp = asyncio.run(self.stamper.async_request_tsa_response(req)).dump()
        self.send_response(200)
        self.send_header("Content-Type", "application/timestamp-reply")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, *args):
        pass


def _tsa_server():
    from asn1crypto import keys
    from asn1crypto import x509 as ax
    from pyhanko.sign.timestamps.dummy_client import DummyTimeStamper

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test TSA")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]), critical=True)
        .sign(key, hashes.SHA256())
    )
    _Tsa.stamper = DummyTimeStamper(
        tsa_cert=ax.Certificate.load(cert.public_bytes(serialization.Encoding.DER)),
        tsa_key=keys.PrivateKeyInfo.load(
            key.private_bytes(
                serialization.Encoding.DER,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        ),
    )
    server = HTTPServer(("127.0.0.1", 0), _Tsa)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


async def test_rsa_onzichtbaar_met_tijdstempel(client, admin, settings, rt):
    """Een oudere eID (RSA, PKCS#1 v1.5), onzichtbaar, met een tijdstempeldienst (B-T); valt de
    dienst weg, dan toch ondertekend, met een waarschuwing."""
    headers, _ = admin
    server = _tsa_server()
    try:
        await tsa_off(client, headers, f"http://127.0.0.1:{server.server_port}/tsa")
        key, cert = card("rsa")
        pdf_id = await upload(client, headers, "brief.pdf", pdf_bytes(False))
        for expect_ts in (True, False):
            r = await client.post(
                f"{API}/eid/voorbereiden",
                json={"file_id": pdf_id, "certificate": base64.b64encode(cert).decode()},
                headers=headers,
            )
            assert r.status_code == 200, r.text
            prep = r.json()
            assert prep["hash_function"] == "SHA-256"
            if not expect_ts:
                server.shutdown()
                server.server_close()
            sig = card_sign(key, prep["hash"], prep["hash_function"])
            r = await client.post(
                f"{API}/eid/afronden",
                json={"token": prep["token"], "signature": sig},
                headers=headers,
            )
            assert r.status_code == 201, r.text
            done = r.json()
            assert done["timestamp"] is expect_ts
            assert ("warning" in done) is (not expect_ts)
            r = await client.post(
                f"{API}/controleren", json={"file_id": done["node"]["id"]}, headers=headers
            )
            [info] = r.json()["signatures"]
            assert info["state"] == "ok" and (info["timestamp"] is not None) is expect_ts
    finally:
        server.server_close()


async def test_wat_niet_mag(client, admin, settings, rt):
    headers, _ = admin
    await tsa_off(client, headers)
    key, cert = card("ec")
    pdf_id = await upload(client, headers, "x.pdf", pdf_bytes())
    txt_id = await upload(client, headers, "x.txt", b"hallo")
    b64 = base64.b64encode(cert).decode()
    r = await client.post(
        f"{API}/eid/voorbereiden", json={"file_id": txt_id, "certificate": b64}, headers=headers
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sign_not_pdf"
    _k, old = card("ec", days=-1)
    r = await client.post(
        f"{API}/eid/voorbereiden",
        json={"file_id": pdf_id, "certificate": base64.b64encode(old).decode()},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "eid_expired"
    r = await client.post(
        f"{API}/eid/voorbereiden",
        json={"file_id": pdf_id, "certificate": base64.b64encode(b"x" * 200).decode()},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "eid_certificate"

    # Een PDF met een wachtwoord
    import pikepdf

    buf = io.BytesIO()
    with pikepdf.open(io.BytesIO(pdf_bytes())) as p:
        p.save(buf, encryption=pikepdf.Encryption(user="geheim", owner="geheim"))
    locked = await upload(client, headers, "slot.pdf", buf.getvalue())
    r = await client.post(
        f"{API}/eid/voorbereiden", json={"file_id": locked, "certificate": b64}, headers=headers
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sign_pdf_encrypted"

    # Het token van een ander afronden: bestaat voor jou niet
    r = await client.post(
        f"{API}/eid/voorbereiden", json={"file_id": pdf_id, "certificate": b64}, headers=headers
    )
    prep = r.json()
    async with maker(settings)() as session:
        await create_user(session, "ines@example.com", display_name="Ines")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "ines@example.com", "password": PASSWORD}
    )
    ines = {"Authorization": f"Bearer {r.json()['access_token']}"}
    sig = card_sign(key, prep["hash"], prep["hash_function"])
    r = await client.post(
        f"{API}/eid/afronden", json={"token": prep["token"], "signature": sig}, headers=ines
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "sign_expired"
    # En Ines ziet de PDF van een ander niet
    r = await client.post(
        f"{API}/eid/voorbereiden", json={"file_id": pdf_id, "certificate": b64}, headers=ines
    )
    assert r.status_code == 404


async def test_uit(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/ondertekenen/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/handtekeningen", headers=headers)).status_code == 404
    r = await client.post(f"{API}/controleren", json={"file_id": "x"}, headers=headers)
    assert r.status_code in (404, 405)


def test_de_viewer_toont_de_handtekening(tmp_path):
    """De viewer (app/render.py, mode page) tekent het handtekeningveld (een widget) mee."""
    import asyncio

    from app import render

    key, cert = card("ec")
    (tmp_path / "in.pdf").write_bytes(pdf_bytes(False))
    (tmp_path / "h.png").write_bytes(signature_png())
    req = {
        "source": str(tmp_path / "in.pdf"),
        "out": str(tmp_path / "klaar.pdf"),
        "cert": base64.b64encode(cert).decode(),
        "place": {"page": 1, "x": 0.5, "y": 0.5, "w": 0.4, "h": 0.2},
        "image": str(tmp_path / "h.png"),
        "lines": ["Digitaal ondertekend door Jan Peeters", "07-12-2026 15:04"],
    }
    prep = asyncio.run(W.prepare(req))
    asyncio.run(
        W.finish(
            {
                "prepared": str(tmp_path / "klaar.pdf"),
                "out": str(tmp_path / "uit.pdf"),
                "cert": req["cert"],
                "md": prep["md"],
                "signed_attrs": prep["signed_attrs"],
                "document_digest": prep["document_digest"],
                "region": prep["region"],
                "signature": card_sign(key, prep["hash"], prep["hash_function"]),
            }
        )
    )
    out = tmp_path / "pagina"
    out.mkdir()
    render.pages({"source": str(tmp_path / "uit.pdf"), "out": str(out), "pages": [1], "width": 640})
    img = Image.open(out / "1.webp").convert("RGB")
    r, g, b = img.getpixel((int(0.7 * img.width), int(0.58 * img.height)))
    assert r + g + b < 300
