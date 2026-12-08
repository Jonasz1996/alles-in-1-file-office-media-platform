"""Rooktest van /tools (docs/backlog-tools.md punt 10): elke tool opent zonder fout.

De lijst komt uit web/src/tools/registry.ts, zodat een nieuwe tool vanzelf meedoet. Per tool:
de pagina met zijn titel, geen foutmelding (role=alert) en geen spinner die blijft hangen. De
bewaking van de context (CSP, console, ontbrekende vertalingen) vangt de rest; die faalt de test
bij het afsluiten. Daarna de ster: een favoriet staat bovenaan het overzicht, ook na herladen.
"""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import expect

REGISTRY = Path(__file__).resolve().parents[1] / "web" / "src" / "tools" / "registry.ts"
TOOL_IDS = re.findall(r'\{\s*id:\s*"([a-z0-9_-]+)"', REGISTRY.read_text())


def test_de_lijst_van_tools():
    assert len(TOOL_IDS) >= 50 and len(set(TOOL_IDS)) == len(TOOL_IDS)


def test_elke_tool_opent(context_as, user_factory):
    user = user_factory(name="Tools Rook")
    page = context_as(user).new_page()
    page.goto("/tools")
    expect(page.get_by_role("heading", name="Tools", level=1)).to_be_visible()
    # Sneltoets / zoekt, en de / komt niet in het zoekveld
    page.keyboard.press("/")
    search = page.get_by_role("searchbox", name="Zoek een tool")
    expect(search).to_be_focused()
    expect(search).to_have_value("")
    # Een tikfout vindt de tool toch
    search.fill("hiec")
    expect(page.get_by_role("link", name=re.compile("Afbeeldingen omzetten"))).to_be_visible()
    for tool in TOOL_IDS:
        page.goto(f"/tools/{tool}")
        main = page.locator("#inhoud")
        # Terug naar het tabblad van de tool (Converteren, IT-tools of PDF-tools)
        back = re.compile("^(Converteren|IT-tools|PDF-tools)$")
        expect(main.get_by_role("link", name=back)).to_be_visible()
        expect(main.locator(".tools-tool")).to_be_visible()
        # Het stuk van de tool is geladen: geen spinner meer en geen foutmelding
        expect(main.locator(".tools-tool > .spinner-wrap")).to_have_count(0)
        expect(main.locator(".tools-tool > p[role=alert]"), tool).to_have_count(0)


UNLABELED = """root => [...root.querySelectorAll('input, select, textarea')]
  .filter((e) => {
    if (e.type === 'hidden') return false;
    if (e.getAttribute('aria-label')?.trim() || e.getAttribute('aria-labelledby')) return false;
    if (e.labels && e.labels.length > 0) return false;
    return !e.title;
  })
  .map((e) => e.outerHTML.slice(0, 120))"""


def test_elke_tool_heeft_een_kop_en_labels(context_as, user_factory):
    """Toegankelijkheid (backlog-tools punt 102): elke tool heeft één kop op niveau 1 en elk
    invoerveld een naam (label, aria-label of aria-labelledby), ook de verborgen bestandskiezers."""
    user = user_factory(name="Tools Labels")
    page = context_as(user).new_page()
    problems = {}
    for tool in TOOL_IDS:
        page.goto(f"/tools/{tool}")
        main = page.locator("#inhoud")
        expect(main.locator(".tools-tool")).to_be_visible()
        expect(main.locator(".tools-tool > .spinner-wrap")).to_have_count(0)
        expect(main.get_by_role("heading", level=1), tool).to_have_count(1)
        bad = main.evaluate(UNLABELED)
        if bad:
            problems[tool] = bad
    assert not problems, problems


def test_eigen_voorinstelling(context_as, user_factory):
    """Afbeeldingen omzetten: de huidige instellingen bewaren onder een naam; na herladen zet
    die knop ze terug, en het kruisje haalt hem weg (backlog-tools punt 96)."""
    user = user_factory(name="Tools Voorinstelling")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    sepia = page.get_by_label("Sepia (oude foto)")
    sepia.check()
    page.get_by_text("Huidige instellingen bewaren als voorinstelling").click()
    page.get_by_label("Naam", exact=True).fill("Oud")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    page.reload()
    expect(sepia).not_to_be_checked()
    page.get_by_role("button", name="Oud", exact=True).click()
    expect(sepia).to_be_checked()
    page.get_by_role("button", name="Oud weghalen uit de voorinstellingen").click()
    expect(page.get_by_role("button", name="Oud", exact=True)).to_have_count(0)
    page.reload()
    expect(page.get_by_role("button", name="Oud", exact=True)).to_have_count(0)


def test_favoriet_bovenaan(context_as, user_factory):
    user = user_factory(name="Tools Ster")
    page = context_as(user).new_page()
    page.goto("/tools/it-tools")
    favorites = page.get_by_role("region", name="Favorieten")
    expect(favorites).to_have_count(0)
    page.get_by_role("button", name="Hash bij favorieten").first.click()
    expect(favorites.get_by_role("link", name=re.compile("^Hash"))).to_be_visible()
    page.reload()
    expect(page.get_by_role("region", name="Favorieten")).to_be_visible()
    # In de tool zelf weer uit
    page.goto("/tools/hash")
    page.get_by_role("button", name="Hash uit favorieten").click()
    page.goto("/tools/it-tools")
    expect(page.get_by_role("region", name="Favorieten")).to_have_count(0)
    expect(page.get_by_role("region", name="Recent gebruikt").get_by_role("link")).to_have_count(1)


def test_tabbladen(context_as, user_factory):
    """Drie tabbladen bovenaan (Jonas 7-12); de PDF-tools (plugin tools) staan weer op /tools
    (vielen weg sinds de opsplitsing in plugins), de editors niet (die staan in Studio). Sinds
    Jonas 8-12 is het dezelfde rij als de tabbladen van de andere tools (QR-codes, Netwerk...)."""
    user = user_factory(name="Tools Tabs")
    page = context_as(user).new_page()
    page.goto("/tools")
    tabs = page.get_by_role("navigation", name="Tools", exact=True)
    expect(tabs.get_by_role("link", name="Converteren")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("link", name=re.compile("^Afbeeldingen omzetten"))).to_be_visible()
    tabs.get_by_role("link", name="PDF-tools").click()
    expect(page).to_have_url(re.compile("/tools/pdf-tools$"))
    expect(page.get_by_role("link", name=re.compile("^PDF.s samenvoegen"))).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("^Hash"))).to_have_count(0)
    tabs.get_by_role("link", name="IT-tools").click()
    expect(page.get_by_role("link", name=re.compile("^Hash"))).to_be_visible()
    # Zoeken gaat over alle tabbladen
    page.get_by_role("searchbox").fill("samenvoegen")
    expect(page.get_by_role("link", name=re.compile("^PDF.s samenvoegen"))).to_be_visible()
    # Terug uit een tool = naar zijn tabblad; /tools onthoudt het laatste tabblad
    page.goto("/tools/pdf-merge")
    page.get_by_role("link", name="PDF-tools").click()
    expect(page).to_have_url(re.compile("/tools/pdf-tools$"))
    page.goto("/tools")
    expect(tabs.get_by_role("link", name="PDF-tools")).to_have_attribute("aria-current", "page")


def test_zoeken_in_beide_talen(context_as, user_factory):
    """In het Nederlands vindt een Engels woord uit de omschrijving ("stacked") de collage."""
    user = user_factory(name="Tools Zoektaal")
    page = context_as(user).new_page()
    page.goto("/tools")
    page.get_by_role("searchbox").fill("stacked")
    expect(page.get_by_role("link", name=re.compile("^Collage"))).to_be_visible()


def test_handtekening_zetten(context_as, user_factory, tmp_path):
    """Tekenen met de muis en downloaden: de PDF heeft er een afbeelding bij."""
    import io

    import pypdfium2 as pdfium

    user = user_factory(name="Tools Teken")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-sign")
    doc = pdfium.PdfDocument.new()
    for _ in range(2):
        doc.new_page(595, 842)
    buf = io.BytesIO()
    doc.save(buf)
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "brief.pdf", "mimeType": "application/pdf", "buffer": buf.getvalue()}
    )
    # Standaard de laatste pagina
    expect(page.get_by_label("Welke pagina’s", exact=False)).to_have_value("2")
    download = page.get_by_role("button", name="Downloaden", exact=True)
    expect(download).to_be_disabled()
    pad = page.get_by_role("img", name="Tekenvak voor je handtekening")
    pad.scroll_into_view_if_needed()
    box = pad.bounding_box()
    assert box
    page.mouse.move(box["x"] + 40, box["y"] + 100)
    page.mouse.down()
    for i in range(1, 12):
        page.mouse.move(box["x"] + 40 + i * 30, box["y"] + 100 + (20 if i % 2 else -20))
    page.mouse.up()
    expect(download).to_be_enabled()
    with page.expect_download() as got:
        download.click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = pdfium.PdfDocument(got.value.path())
    kinds = [[obj.type for obj in out[i].get_objects()] for i in range(len(out))]
    assert kinds[0] == [] and pdfium.raw.FPDF_PAGEOBJ_IMAGE in kinds[1]


def test_afbeelding_bijsnijden(context_as, user_factory):
    """Vrij bijsnijden: een vak slepen over het voorbeeld; de download is zo groot als het vak."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Snijden")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "green").save(buf, "PNG")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "groen.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Bijsnijden", exact=True).select_option("free")
    view = page.get_by_role("img", name="Voorbeeld om bij te snijden")
    view.scroll_into_view_if_needed()
    expect(view).to_be_visible()
    box = view.bounding_box()
    assert box
    page.mouse.move(box["x"] + 1, box["y"] + 1)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=5)
    page.mouse.up()
    expect(page.get_by_label("Breedte (%)")).to_have_value("50")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    w, h = Image.open(got.value.path()).size
    assert abs(w - 200) <= 4 and abs(h - 100) <= 4


def test_exif_datum_verschuiven(context_as, user_factory):
    """Opnamedatum verschuiven: een dag en twee uur later staat ook zo in de download."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Datum")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    exif = Image.Exif()
    exif[0x0132] = "2025:06:01 12:00:00"
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "blue").save(buf, "JPEG", exif=exif.tobytes())
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "foto.jpg", "mimeType": "image/jpeg", "buffer": buf.getvalue()}
    )
    dates = page.get_by_role("group", name="Opnamedatum verschuiven")
    dates.get_by_label("Dagen").fill("1")
    dates.get_by_label("Uren").fill("2")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert Image.open(got.value.path()).getexif()[0x0132] == "2025:06:02 14:00:00"


def test_logo_erop(context_as, user_factory):
    """Een blauw logo in het midden, half zo breed als de foto."""
    import io

    from PIL import Image

    def png(size, color):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return buf.getvalue()

    user = user_factory(name="Tools Logo")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "foto.png", "mimeType": "image/png", "buffer": png((200, 200), "white")}
    )
    page.get_by_label("Logo erop zetten", exact=True).set_input_files(
        {"name": "logo.png", "mimeType": "image/png", "buffer": png((20, 20), "blue")}
    )
    page.get_by_label("Plaats van het logo").select_option("center")
    page.get_by_label("Breedte van het logo (%)").fill("50")
    page.get_by_label("Zichtbaarheid van het logo (%)").fill("100")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    img = Image.open(got.value.path()).convert("RGB")
    assert img.getpixel((100, 100)) == (0, 0, 255) and img.getpixel((5, 5)) == (255, 255, 255)


def test_vervagen_en_herhaald_watermerk(context_as, user_factory):
    """Vervagen maakt de rand tussen zwart en wit grijs; een herhaald watermerk staat in elk
    kwart van de foto (backlog-tools punt 111)."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    img = Image.new("RGB", (200, 200), "black")
    img.paste((255, 255, 255), (100, 0, 200, 200))
    img.save(buf, "PNG")
    photo = {"name": "foto.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    user = user_factory(name="Tools Vervagen")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(photo)
    page.get_by_label("Vervagen (% van de korte kant, 0 = niet)").fill("5")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("L")
    assert 60 < out.getpixel((100, 100)) < 200 and out.getpixel((5, 100)) < 10

    page.get_by_label("Vervagen (% van de korte kant, 0 = niet)").fill("0")
    page.get_by_label("Tekst erop (watermerk, leeg = geen)").fill("VOORBEELD")
    page.get_by_label("Plaats", exact=True).select_option("tile")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("RGB")
    quarters = set()
    for x in range(0, 100, 2):  # de zwarte helft: wit is daar tekst
        for y in range(0, 200, 2):
            if out.getpixel((x, y))[0] > 120:
                quarters.add((x // 50, y // 100))
    assert len(quarters) == 4, quarters


def _busy_once(page, pattern: str) -> list[int]:
    """Het eerste verzoek naar pattern krijgt 429 (alsof een andere zware tool van jou nog
    bezig is); de volgende gaan gewoon door. Geeft de lijst van wat de browser kreeg."""
    seen: list[int] = []

    def handle(route):
        if not seen:
            seen.append(429)
            route.fulfill(
                status=429,
                content_type="application/json",
                body='{"detail": {"code": "rate_limited", "message": "Even te druk"}}',
            )
            return
        seen.append(200)
        route.continue_()

    page.route(pattern, handle)
    return seen


def test_te_druk_wacht_en_probeert_opnieuw(context_as, user_factory):
    """Bij 429 wacht een zware tool even en probeert opnieuw, zonder foutmelding (punt 121):
    bij een PDF-bewerking en bij omzetten."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Druk")
    page = context_as(user).new_page()
    seen = _busy_once(page, "**/api/v1/tools/pdf/add_blank")
    page.goto("/tools/pdf-add_blank")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "drie.pdf", "mimeType": "application/pdf", "buffer": _pdf(3, 300)}
    )
    with page.expect_download():
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert seen == [429, 200]
    assert page.get_by_role("alert").count() == 0

    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(buf, "PNG")
    seen = _busy_once(page, "**/api/v1/tools/convert/image")
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "foto.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    with page.expect_download():
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert seen == [429, 200]


def test_doorzichtige_kleur_en_automatisch_verbeteren(context_as, user_factory):
    """Wit wordt doorzichtig, rood blijft; een flets beeld wordt zwart en wit (punt 122)."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    img = Image.new("RGB", (100, 50), "white")
    img.paste((200, 30, 30), (50, 0, 100, 50))
    img.save(buf, "PNG")
    user = user_factory(name="Tools Doorzichtig")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "logo.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Een kleur doorzichtig maken").check()
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("RGBA")
    assert out.getpixel((10, 25))[3] == 0 and out.getpixel((80, 25)) == (200, 30, 30, 255)

    page.goto("/tools/image")
    buf = io.BytesIO()
    img = Image.new("RGB", (100, 10), (100, 100, 100))
    img.paste((150, 150, 150), (50, 0, 100, 10))
    img.save(buf, "PNG")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "flets.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Automatisch verbeteren").check()
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("L")
    assert out.getpixel((10, 5)) < 10 and out.getpixel((90, 5)) > 245


def test_collage_hoeken_onderschrift_en_maskable(context_as, user_factory):
    """Collage met ronde hoeken en een onderschrift; het favicon-pakket heeft een maskable
    icoon in het manifest (punt 130)."""
    import io
    import json
    import zipfile

    from PIL import Image

    user = user_factory(name="Tools Hoeken")
    page = context_as(user).new_page()
    page.goto("/tools/collage")
    files = []
    for name in ("a.png", "b.png"):
        buf = io.BytesIO()
        Image.new("RGB", (100, 100), (255, 0, 0)).save(buf, "PNG")
        files.append({"name": name, "mimeType": "image/png", "buffer": buf.getvalue()})
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    page.get_by_label("Tussenruimte (px)").fill("10")
    page.get_by_label("Hoogte (px)").fill("100")
    page.get_by_label("Ronde hoeken (% van de korte kant, 0 = recht)").fill("30")
    page.get_by_label("Onderschrift (leeg = geen)").fill("Zomer 2026")
    page.get_by_role("button", name="Collage maken").click()
    img = page.get_by_role("img", name="De collage")
    expect(img).to_be_visible()
    expect(img).to_have_js_property("complete", True)
    assert img.evaluate("i => i.naturalWidth") == 230
    assert img.evaluate("i => i.naturalHeight") > 120  # de strook met het onderschrift
    corner = img.evaluate(
        "i => { const c = document.createElement('canvas');"
        " c.width = i.naturalWidth; c.height = i.naturalHeight;"
        " const x = c.getContext('2d'); x.drawImage(i, 0, 0);"
        " return Array.from(x.getImageData(11, 11, 1, 1).data); }"
    )
    assert min(corner[:3]) > 200  # rond: de witte achtergrond in de hoek

    page.goto("/tools/favicon")
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (0, 128, 0)).save(buf, "PNG")
    page.get_by_label("Afbeelding kiezen", exact=True).set_input_files(
        {"name": "logo.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    with page.expect_download() as dl:
        page.get_by_role("button", name="Pakket maken").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    with zipfile.ZipFile(dl.value.path()) as z:
        assert "maskable-512x512.png" in z.namelist()
        icons = json.loads(z.read("site.webmanifest"))["icons"]
        assert any(i.get("purpose") == "maskable" for i in icons)


def test_rechtzetten_en_voorbeeld(context_as, user_factory):
    """Rechtzetten met een klein voorbeeld vooraf: het voorbeeld is kleiner dan het origineel
    en de download heeft geen lege hoeken (punt 132)."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (230, 230, 230)).save(buf, "PNG")
    user = user_factory(name="Tools Rechtzetten")
    page = context_as(user).new_page()
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "scheef.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Rechtzetten (graden, + is met de klok mee)").fill("10")
    page.get_by_role("button", name="Voorbeeld", exact=True).click()
    sample = page.get_by_role("img", name="Voorbeeld met de huidige instellingen")
    expect(sample).to_be_visible()
    expect(sample).to_have_js_property("complete", True)
    assert 0 < sample.evaluate("i => i.naturalWidth") < 300
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("RGB")
    assert out.width < 300 and min(out.getpixel((0, 0))) > 200


def test_warmer_webp_collage_en_minder_kleuren(context_as, user_factory):
    """Kleurtemperatuur, collage als WebP en een GIF met minder kleuren (punt 142)."""
    import io
    import random

    from PIL import Image

    user = user_factory(name="Tools Warm")
    page = context_as(user).new_page()
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (128, 128, 128)).save(buf, "PNG")
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "grijs.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Kleurtemperatuur (- kouder, + warmer)").fill("100")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    r, _, b = Image.open(got.value.path()).convert("RGB").getpixel((10, 10))
    assert r > 140 and b < 116

    files = []
    rnd = random.Random(142)
    for name in ("a.png", "b.png"):
        img = Image.new("RGB", (60, 60))
        img.putdata(
            [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(3600)]
        )
        out = io.BytesIO()
        img.save(out, "PNG")
        files.append({"name": name, "mimeType": "image/png", "buffer": out.getvalue()})
    page.goto("/tools/collage")
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    page.get_by_label("Formaat", exact=True).select_option("webp")
    page.get_by_role("button", name="Collage maken").click()
    expect(page.get_by_role("img", name="De collage")).to_be_visible()
    with page.expect_download() as got:
        page.get_by_role("button", name="Downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert got.value.suggested_filename.endswith(".webp")
    assert Image.open(got.value.path()).format == "WEBP"

    page.goto("/tools/animation")
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    page.get_by_label("Grootte (px)").fill("60")
    page.get_by_label("Aantal kleuren (2 tot 256, minder = kleiner bestand)").fill("4")
    page.get_by_role("button", name="Animatie maken").click()
    expect(page.get_by_role("img", name="De animatie")).to_be_visible()
    with page.expect_download() as got:
        page.get_by_role("button", name="Downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    gif = Image.open(got.value.path())
    gif.seek(1)
    assert len(gif.convert("RGB").getcolors(256) or []) <= 4


def test_verzadiging_overvloeien_en_kleurprofiel(context_as, user_factory):
    """Verzadiging 0 maakt grijs, overvloeien geeft tussenbeelden, en Foto-informatie toont het
    kleurprofiel (punt 147)."""
    import io

    from PIL import Image, ImageCms

    user = user_factory(name="Tools Verzadiging")
    page = context_as(user).new_page()
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (200, 100, 50)).save(buf, "PNG")
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "oranje.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Verzadiging (%)").fill("0")
    page.get_by_label("Vignet: hoeken donkerder (0 tot 100)").fill("50")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    r, g, b = Image.open(got.value.path()).convert("RGB").getpixel((10, 10))
    assert r == g == b

    files = []
    for name, color in (("zwart.png", (0, 0, 0)), ("wit.png", (255, 255, 255))):
        out = io.BytesIO()
        Image.new("RGB", (40, 40), color).save(out, "PNG")
        files.append({"name": name, "mimeType": "image/png", "buffer": out.getvalue()})
    page.goto("/tools/animation")
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    page.get_by_label("Grootte (px)").fill("40")
    page.get_by_label("Overvloeien (tussenbeelden, 0 tot 5)").fill("2")
    page.get_by_role("button", name="Animatie maken").click()
    expect(page.get_by_role("img", name="De animatie")).to_be_visible()
    with page.expect_download() as got:
        page.get_by_role("button", name="Downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert Image.open(got.value.path()).n_frames == 6

    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    jpg = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(jpg, "JPEG", icc_profile=srgb)
    page.goto("/tools/image-info")
    page.get_by_label("Afbeelding kiezen", exact=True).set_input_files(
        {"name": "profiel.jpg", "mimeType": "image/jpeg", "buffer": jpg.getvalue()}
    )
    expect(page.locator(".tools-line", has_text="Kleurprofiel")).to_contain_text("sRGB built-in")


def test_een_kleur_behouden_en_schets(context_as, user_factory):
    """Eén kleur behouden maakt de rest grijs; het effect Potloodschets geeft een grijs beeld
    (punt 159)."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Kleur")
    page = context_as(user).new_page()
    flag = Image.new("RGB", (40, 40), (255, 0, 0))
    flag.paste((0, 0, 255), (20, 0, 40, 40))
    buf = io.BytesIO()
    flag.save(buf, "PNG")
    page.goto("/tools/image")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        {"name": "vlag.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    page.get_by_label("Eén kleur behouden (de rest zwart-wit)").check()
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = Image.open(got.value.path()).convert("RGB")
    assert out.getpixel((5, 5)) == (255, 0, 0)
    r, g, b = out.getpixel((35, 5))
    assert r == g == b

    page.get_by_label("Eén kleur behouden (de rest zwart-wit)").uncheck()
    page.get_by_label("Effect", exact=True).select_option(label="Potloodschets")
    with page.expect_download() as got:
        page.get_by_role("button", name="Omzetten", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    r, g, b = Image.open(got.value.path()).convert("RGB").getpixel((5, 5))
    assert r == g == b


def test_boekje_en_aanvullen_tot_viervoud(context_as, user_factory):
    """PDF als boekje (5 pagina's: 4 kanten op 2 vellen) en lege pagina's tot een viervoud
    (punt 166)."""
    import io

    import pypdfium2 as pdfium

    user = user_factory(name="Tools Boekje")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-nup")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "vijf.pdf", "mimeType": "application/pdf", "buffer": _pdf(5, 300)}
    )
    page.get_by_label("Als boekje (om te vouwen en te nieten)").check()
    expect(page.get_by_text("Vouw de stapel dubbel")).to_be_visible()
    with page.expect_download() as got:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    doc = pdfium.PdfDocument(io.BytesIO(open(got.value.path(), "rb").read()))
    assert len(doc) == 4
    doc.close()

    page.goto("/tools/pdf-add_blank")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "vijf.pdf", "mimeType": "application/pdf", "buffer": _pdf(5, 300)}
    )
    page.get_by_label("Lege pagina’s", exact=True).select_option(
        label="Achteraan aanvullen tot een viervoud (boekje)"
    )
    expect(page.get_by_label("Na welke pagina’s")).to_have_count(0)
    with page.expect_download() as got:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    doc = pdfium.PdfDocument(io.BytesIO(open(got.value.path(), "rb").read()))
    assert len(doc) == 8
    doc.close()


def test_kleuren_uit_afbeelding(context_as, user_factory):
    """Het palet wordt in de browser berekend: de twee kleuren van het beeld, de grootste eerst."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Palet")
    page = context_as(user).new_page()
    page.goto("/tools/image-colors")
    img = Image.new("RGB", (300, 100), (255, 0, 0))
    img.paste((0, 0, 255), (200, 0, 300, 100))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "vlag.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    css = page.get_by_label("Als CSS")
    expect(css).to_have_value(":root {\n  --kleur-1: #ff0000;\n  --kleur-2: #0000ff;\n}")


def test_favicon_pakket(context_as, user_factory):
    """Afbeelding kiezen, pakket maken: een zip met de ico en de HTML-regels in beeld."""
    import io
    import zipfile

    from PIL import Image

    user = user_factory(name="Tools Favicon")
    page = context_as(user).new_page()
    page.goto("/tools/favicon")
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (0, 128, 0)).save(buf, "PNG")
    page.get_by_label("Afbeelding kiezen", exact=True).set_input_files(
        {"name": "logo.png", "mimeType": "image/png", "buffer": buf.getvalue()}
    )
    with page.expect_download() as dl:
        page.get_by_role("button", name="Pakket maken").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    with zipfile.ZipFile(dl.value.path()) as z:
        assert "favicon.ico" in z.namelist()
    expect(page.get_by_label("Zet dit in de <head> van je site")).to_contain_text(
        "apple-touch-icon"
    )


def test_collage(context_as, user_factory):
    """Twee afbeeldingen naast elkaar: de collage verschijnt en is samen zo breed als beide."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Collage")
    page = context_as(user).new_page()
    page.goto("/tools/collage")
    files = []
    for name, color in (("a.png", (255, 0, 0)), ("b.png", (0, 0, 255))):
        buf = io.BytesIO()
        Image.new("RGB", (100, 100), color).save(buf, "PNG")
        files.append({"name": name, "mimeType": "image/png", "buffer": buf.getvalue()})
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    # Elke afbeelding in de lijst heeft een klein voorbeeld
    thumbs = page.locator(".tools-pdf-list .thumb img")
    expect(thumbs).to_have_count(2)
    expect(thumbs.first).to_have_js_property("complete", True)
    assert thumbs.first.evaluate("i => i.naturalWidth") == 100
    page.get_by_label("Tussenruimte (px)").fill("0")
    page.get_by_label("Hoogte (px)").fill("100")
    page.get_by_role("button", name="b.png naar voren").click()
    page.get_by_role("button", name="Collage maken").click()
    img = page.get_by_role("img", name="De collage")
    expect(img).to_be_visible()
    assert img.evaluate("i => i.naturalWidth") == 200
    # Blauw (b.png) staat nu links
    left = img.evaluate(
        "i => { const c = document.createElement('canvas');"
        " c.width = i.naturalWidth; c.height = i.naturalHeight;"
        " const x = c.getContext('2d'); x.drawImage(i, 0, 0);"
        " return Array.from(x.getImageData(20, 50, 1, 1).data) }"
    )
    assert left[2] > 200 and left[0] < 50


def test_animatie(context_as, user_factory):
    """Twee afbeeldingen als GIF: de animatie verschijnt met twee beelden van de gekozen grootte."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Animatie")
    page = context_as(user).new_page()
    page.goto("/tools/animation")
    files = []
    for name, color in (("a.png", (255, 0, 0)), ("b.png", (0, 0, 255))):
        buf = io.BytesIO()
        Image.new("RGB", (100, 100), color).save(buf, "PNG")
        files.append({"name": name, "mimeType": "image/png", "buffer": buf.getvalue()})
    page.get_by_label("Afbeeldingen toevoegen", exact=True).set_input_files(files)
    page.get_by_label("Grootte (px)").fill("60")
    page.get_by_label("Tijd per beeld (ms)").fill("200")
    page.get_by_role("button", name="Animatie maken").click()
    img = page.get_by_role("img", name="De animatie")
    expect(img).to_be_visible()
    assert img.evaluate("i => i.naturalWidth") == 60
    with page.expect_download() as info:
        page.get_by_role("button", name="Downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    gif = Image.open(info.value.path())
    assert gif.format == "GIF" and gif.n_frames == 2 and gif.info["duration"] == 200


def test_omzetten_uit_bestanden(context_as, user_factory, server):
    """Een foto uit Bestanden zonder locatie opslaan: eerst als kopie naast het origineel, dan
    als nieuwe versie van het origineel zelf."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Omzet")
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (50.0, 51.0, 0.0), 3: "E", 4: (4.0, 21.0, 0.0)}
    buf = io.BytesIO()
    Image.new("RGB", (120, 80), (10, 200, 10)).save(buf, "JPEG", exif=exif.tobytes())
    r = server.call(
        user,
        "PUT",
        f"/api/v1/files/{home}/upload",
        params={"name": "foto.jpg"},
        content=buf.getvalue(),
    )
    assert r.status_code == 201, r.text
    original = r.json()["id"]

    def gps_of(node_id: str) -> dict:
        data = server.call(user, "GET", f"/api/v1/files/{node_id}/content", expect=200).content
        return dict(Image.open(io.BytesIO(data)).getexif().get_ifd(0x8825))

    assert gps_of(original)

    page = context_as(user).new_page()
    page.goto(f"/tools/image?ids={original}")
    main = page.locator("#inhoud")
    expect(main.get_by_text("foto.jpg", exact=True)).to_be_visible()
    main.get_by_role("button", name="Foto’s zonder locatie").click()
    main.get_by_role("button", name="Omzetten", exact=True).click()
    expect(main.get_by_text("Klaar", exact=True)).to_be_visible()
    # Een klein voorbeeld (thumbnail of icoon) staat voor de naam
    expect(main.locator(".tools-pdf-list .thumb").first).to_be_visible()
    listing = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    [copy] = [n for n in listing if n["id"] != original]
    assert copy["name"].endswith(".jpg")
    assert gps_of(copy["id"]) == {} and gps_of(original)

    page.reload()
    expect(main.get_by_text("foto.jpg", exact=True)).to_be_visible()
    main.get_by_role("button", name="Foto’s zonder locatie").click()
    main.get_by_label("Het origineel vervangen (het oude blijft als versie)").check()
    main.get_by_role("button", name="Omzetten", exact=True).click()
    expect(main.get_by_text("Klaar", exact=True)).to_be_visible()
    assert gps_of(original) == {}
    versions = server.call(user, "GET", f"/api/v1/files/{original}/versions", expect=200).json()
    assert len(versions) >= 1


def test_weglakken_met_vak(context_as, user_factory):
    """Een vak tekenen op het paginavoorbeeld: in de download is dat stuk van pagina 1 zwart,
    de rest wit."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Weglak")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-redact")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "wit.pdf", "mimeType": "application/pdf", "buffer": _pdf(1, 400)}
    )
    area = page.get_by_role(
        "group", name="Paginavoorbeeld: sleep met de muis een vak over wat weg moet"
    )
    expect(area.get_by_role("img")).to_be_visible()
    area.scroll_into_view_if_needed()
    box = area.bounding_box()
    assert box
    page.mouse.move(box["x"] + box["width"] * 0.1, box["y"] + box["height"] * 0.1)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.2, steps=5)
    page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.3, steps=5)
    page.mouse.up()
    expect(page.get_by_text("1 vak(ken) getekend")).to_be_visible()
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    doc = pdfium.PdfDocument(dl.value.path())
    img = doc[0].render(scale=0.5).to_pil().convert("L")
    w, h = img.size
    assert img.getpixel((int(w * 0.3), int(h * 0.2))) < 30
    assert img.getpixel((int(w * 0.8), int(h * 0.8))) > 225


def test_streepjescode_als_png(context_as, user_factory):
    """De streepjescode als PNG: vier keer de maat van de SVG, wit met zwarte strepen."""
    from PIL import Image

    user = user_factory(name="Tools Png")
    page = context_as(user).new_page()
    page.goto("/tools/barcode")
    expect(page.get_by_role("img", name="Streepjescode")).to_be_visible()
    with page.expect_download() as dl:
        page.get_by_role("button", name="PNG downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert dl.value.suggested_filename == "code128.png"
    img = Image.open(dl.value.path()).convert("L")
    assert img.width > 800 and img.getpixel((5, 5)) == 255
    assert min(img.getpixel((x, img.height // 3)) for x in range(img.width)) == 0


def test_kleurcontrast(context_as, user_factory):
    """#777 op wit: 4,48 en dus geen AA voor gewone tekst, wel voor grote tekst; omwisselen
    ruilt de kleuren."""
    import re

    user = user_factory(name="Tools Contrast")
    page = context_as(user).new_page()
    page.goto("/tools/contrast")
    page.get_by_role("textbox", name="Tekstkleur").fill("#777777")
    page.get_by_role("textbox", name="Achtergrond").fill("#ffffff")
    expect(page.get_by_text(re.compile(r"Contrast 4[.,]48 : 1"))).to_be_visible()
    rows = page.get_by_role("row")
    expect(rows.filter(has_text="AA, gewone tekst (4,5)")).to_contain_text("voldoet niet")
    expect(rows.filter(has_text="AA, grote tekst (3)")).to_contain_text("voldoet")
    expect(rows.filter(has_text="AA, grote tekst (3)")).not_to_contain_text("niet")
    page.get_by_role("button", name="Omwisselen").click()
    expect(page.get_by_role("textbox", name="Tekstkleur")).to_have_value("#ffffff")
    expect(page.get_by_role("textbox", name="Achtergrond")).to_have_value("#777777")
    page.get_by_role("textbox", name="Tekstkleur").fill("geen kleur")
    expect(page.get_by_text(re.compile(r"Contrast .* : 1"))).to_have_count(0)


def test_url_ontleden(context_as, user_factory):
    """Een adres met gebruiker, wachtwoord en een kapotte %-code: de stukken verschijnen, de tool
    valt niet."""
    user = user_factory(name="Tools Url")
    page = context_as(user).new_page()
    page.goto("/tools/url")
    page.get_by_role("textbox").first.fill("https://jan:geheim@example.org:8443/%E0?a=1#top")
    line = page.locator(".tools-line")
    expect(line.filter(has_text="Wachtwoord (staat leesbaar in de URL)")).to_contain_text("geheim")
    expect(line.filter(has_text="Pad")).to_contain_text("/%E0")
    expect(line.filter(has_text="Oorsprong (origin)")).to_contain_text("https://example.org:8443")
    expect(line.filter(has_text="Parameters: a")).to_contain_text("1")


def test_qr_als_png(context_as, user_factory):
    """De QR-code als PNG: vierkant, twee keer de maat van de SVG, met de zoekvakjes zwart."""
    from PIL import Image

    user = user_factory(name="Tools Qr")
    page = context_as(user).new_page()
    page.goto("/tools/qr")
    page.get_by_role("textbox", name="Tekst of link").fill("https://example.org")
    page.get_by_role("button", name="Maken", exact=True).click()
    qr = page.get_by_role("img", name="QR-code")
    expect(qr).to_be_visible()
    svg_width = qr.evaluate("i => i.naturalWidth")
    with page.expect_download() as dl:
        page.get_by_role("button", name="PNG downloaden").click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert dl.value.suggested_filename == "qr.png"
    img = Image.open(dl.value.path()).convert("L")
    assert img.width == img.height == svg_width * 2
    assert img.getpixel((1, 1)) == 255  # stille zone
    dark = [img.getpixel((x, x)) for x in range(img.width // 8)]
    assert min(dark) == 0 and max(dark) == 255


def test_weglakken_zonder_muis(context_as, user_factory):
    """Een vak met getallen: links 50, boven 50, 40 breed, 40 hoog wordt zwart."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Weglak Toets")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-redact")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "wit.pdf", "mimeType": "application/pdf", "buffer": _pdf(1, 400)}
    )
    typed = page.get_by_role("group", name="Vak met getallen (procent van de pagina, zonder muis)")
    for label, value in (("Links", "50"), ("Boven", "50"), ("Breedte", "40"), ("Hoogte", "40")):
        typed.get_by_label(label, exact=False).first.fill(value)
    typed.get_by_role("button", name="Vak toevoegen").click()
    expect(page.get_by_text("1 vak(ken) getekend")).to_be_visible()
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    img = pdfium.PdfDocument(dl.value.path())[0].render(scale=0.5).to_pil().convert("L")
    w, h = img.size
    assert img.getpixel((int(w * 0.7), int(h * 0.7))) < 30
    assert img.getpixel((int(w * 0.2), int(h * 0.2))) > 225


def test_paginavoorbeelden(context_as, user_factory):
    """Pagina's kiezen: de voorbeelden verschijnen, en klikken zet de nummers in het bereik."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Duim")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-pages")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "drie.pdf", "mimeType": "application/pdf", "buffer": _pdf(3, 300)}
    )
    page.get_by_role("button", name="Pagina 3 toevoegen aan het bereik").click()
    page.get_by_role("button", name="Pagina 1 toevoegen aan het bereik").click()
    expect(page.locator("textarea").first).to_have_value("3, 1")
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert len(pdfium.PdfDocument(dl.value.path())) == 2


def test_paginavoorbeelden_in_stukken(context_as, user_factory):
    """Een lange PDF (30 pagina's): eerst 12 voorbeelden, dan de rest in één tweede vraag
    (backlog-tools punt 97)."""
    user = user_factory(name="Tools Stukken")
    page = context_as(user).new_page()
    answers: list[tuple[int, int]] = []

    def seen(res):
        if "/tools/pdf/thumbs" in res.url and res.ok:
            body = res.json()
            answers.append((body["start"], len(body["thumbs"])))

    page.on("response", seen)
    page.goto("/tools/pdf-pages")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "dertig.pdf", "mimeType": "application/pdf", "buffer": _pdf(30, 300)}
    )
    expect(page.get_by_role("button", name="Pagina 30 toevoegen aan het bereik")).to_be_visible()
    expect(page.locator(".tools-thumbs img")).to_have_count(30)
    assert answers == [(0, 12), (12, 18)]


def test_splitsen_per_bladwijzer(context_as, user_factory, tmp_path):
    """PDF splitsen per bladwijzer: een zip met een deel per hoofdstuk, de titel in de naam
    (backlog-tools punten 94 en 110)."""
    import zipfile

    from tests.tools.test_pdf_work import bookmarked_pdf

    src = bookmarked_pdf(tmp_path / "boek.pdf", 4, [("Inleiding", 0, []), ("Slot", 2, [])])
    user = user_factory(name="Tools Bladwijzer")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-split")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "boek.pdf", "mimeType": "application/pdf", "buffer": src.read_bytes()}
    )
    page.get_by_label("Splitsen", exact=True).select_option("bookmarks")
    expect(page.get_by_label("Niveau van de bladwijzers (1 = bovenste)")).to_have_value("1")
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    names = sorted(zipfile.ZipFile(dl.value.path()).namelist())
    assert len(names) == 2
    assert "01 Inleiding" in names[0] and "02 Slot" in names[1], names


def test_streepjescode(context_as, user_factory):
    """Code 128 staat meteen in beeld; EAN-13 vult het controlecijfer aan en weigert een fout."""
    user = user_factory(name="Tools Streep")
    page = context_as(user).new_page()
    page.goto("/tools/barcode")
    img = page.get_by_role("img", name="Streepjescode")
    expect(img).to_be_visible()
    page.get_by_label("Soort").select_option("ean13")
    field = page.get_by_label("12 of 13 cijfers")
    expect(field).to_have_value("400638133393")
    src = img.get_attribute("src") or ""
    assert "4006381333931" in src.replace("%20", " ")
    field.fill("4006381333932")
    expect(page.get_by_role("alert")).to_have_text(
        "Het laatste cijfer klopt niet als controlecijfer."
    )
    expect(img).to_have_count(0)


def test_collage_animatie_en_favicon_opslaan_uit_bestanden(context_as, user_factory, server):
    """Uit Bestanden: collage, animatie en favicon-pakket komen met "Opslaan in Bestanden" naast
    het origineel (backlog-tools punt 100)."""
    import io

    from PIL import Image

    user = user_factory(name="Tools Opslaan")
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    ids = []
    for name, color in (("rood.png", (255, 0, 0)), ("blauw.png", (0, 0, 255))):
        buf = io.BytesIO()
        Image.new("RGB", (60, 60), color).save(buf, "PNG")
        r = server.call(
            user,
            "PUT",
            f"/api/v1/files/{home}/upload",
            params={"name": name},
            content=buf.getvalue(),
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])

    page = context_as(user).new_page()
    page.goto(f"/tools/collage?ids={','.join(ids)}")
    main = page.locator("#inhoud")
    expect(main.get_by_text("rood.png", exact=True)).to_be_visible()
    main.get_by_role("button", name="Opslaan in Bestanden").click()
    expect(main.get_by_role("link", name="collage.jpg")).to_be_visible()

    page.goto(f"/tools/animation?ids={','.join(ids)}")
    expect(main.get_by_text("blauw.png", exact=True)).to_be_visible()
    main.get_by_role("button", name="Opslaan in Bestanden").click()
    expect(main.get_by_role("link", name="animatie.gif")).to_be_visible()

    page.goto(f"/tools/favicon?ids={ids[0]}")
    main.get_by_role("button", name="Opslaan in Bestanden").click()
    expect(main.get_by_role("link", name="rood favicon.zip")).to_be_visible()

    names = {
        n["name"]
        for n in server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    }
    assert {"collage.jpg", "animatie.gif", "rood favicon.zip"} <= names
    children = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    gif = next(n for n in children if n["name"] == "animatie.gif")
    assert gif["mime"] == "image/gif" and gif["size"] > 0


def test_paginas_slepen(context_as, user_factory):
    """Pagina's herschikken: pagina 3 naar voren slepen, pagina 1 een plaats naar achteren; het
    bereik volgt en de download heeft die volgorde."""
    import io

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for width in (100, 200, 300):
        doc.new_page(width, 400)
    buf = io.BytesIO()
    doc.save(buf)

    user = user_factory(name="Tools Slepen")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-pages")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "drie.pdf", "mimeType": "application/pdf", "buffer": buf.getvalue()}
    )
    page.get_by_role("button", name="Herschikken door te slepen").click()
    expect(page.locator("textarea").first).to_have_value("1-3")
    order = page.get_by_role("list", name="Volgorde van de pagina's")
    expect(order.get_by_role("img", name="Pagina 3")).to_be_visible()
    order.get_by_role("listitem").nth(2).drag_to(order.get_by_role("listitem").nth(0))
    expect(page.locator("textarea").first).to_have_value("3, 1-2")
    page.get_by_role("button", name="Pagina 1 naar achteren").click()
    expect(page.locator("textarea").first).to_have_value("3-1")
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = pdfium.PdfDocument(dl.value.path())
    assert [round(out[i].get_width()) for i in range(len(out))] == [300, 200, 100]


def test_paginavoorbeelden_onthouden(context_as, user_factory, server):
    """Een PDF uit Bestanden: na wisselen naar weghalen en draaien worden de voorbeelden niet
    opnieuw gevraagd."""
    user = user_factory(name="Tools Duimcache")
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    r = server.call(
        user,
        "PUT",
        f"/api/v1/files/{home}/upload",
        params={"name": "drie.pdf"},
        content=_pdf(3, 300),
    )
    assert r.status_code == 201, r.text
    asked: list[str] = []
    page = context_as(user).new_page()
    page.on(
        "request", lambda req: asked.append(req.url) if "/tools/pdf/thumbs" in req.url else None
    )
    page.goto(f"/tools/pdf-pages?ids={r.json()['id']}")
    expect(page.get_by_role("button", name="Pagina 3 toevoegen aan het bereik")).to_be_visible()
    nav = page.get_by_role("navigation", name="PDF")
    nav.get_by_role("link", name="Pagina's weghalen").click()
    expect(page.get_by_role("button", name="Pagina 3 toevoegen aan het bereik")).to_be_visible()
    nav.get_by_role("link", name="PDF draaien").click()
    expect(page.get_by_role("button", name="Pagina 3 draaien (nu 0°)")).to_be_visible()
    assert len(asked) == 1


def test_draaien_per_pagina(context_as, user_factory):
    """PDF draaien: twee keer op pagina 2 klikken draait alleen die pagina 180°."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Draai")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-rotate")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "drie.pdf", "mimeType": "application/pdf", "buffer": _pdf(3, 300)}
    )
    page.get_by_role("button", name="Pagina 2 draaien (nu 0°)").click()
    page.get_by_role("button", name="Pagina 2 draaien (nu 90°)").click()
    expect(
        page.get_by_text("Eén pagina draait zoals op de voorbeelden", exact=False)
    ).to_be_visible()
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    doc = pdfium.PdfDocument(dl.value.path())
    assert [doc[i].get_rotation() for i in range(3)] == [0, 180, 0]


def test_dubbelzijdig_samenvoegen(context_as, user_factory):
    """Voorkanten en achterkanten (van achter naar voor gescand) om en om samenvoegen."""
    import io

    import pypdfium2 as pdfium

    def widths(ws):
        doc = pdfium.PdfDocument.new()
        for w in ws:
            doc.new_page(w, 300)
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    user = user_factory(name="Tools Dubbelzijdig")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-merge")
    page.get_by_label("Bestanden toevoegen", exact=True).set_input_files(
        [
            {"name": "voor.pdf", "mimeType": "application/pdf", "buffer": widths([101, 102])},
            {"name": "achter.pdf", "mimeType": "application/pdf", "buffer": widths([202, 201])},
        ]
    )
    page.get_by_label("Om en om (dubbelzijdig gescand)").check()
    expect(page.get_by_label("Achterkanten van achter naar voor gescand")).to_be_checked()
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    out = pdfium.PdfDocument(dl.value.path())
    assert [round(out[i].get_width()) for i in range(len(out))] == [101, 201, 102, 202]


def test_lege_paginas_invoegen(context_as, user_factory):
    """Na pagina 2 twee lege pagina's: vijf pagina's in de download."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Leeg")
    page = context_as(user).new_page()
    page.goto("/tools/pdf-add_blank")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "drie.pdf", "mimeType": "application/pdf", "buffer": _pdf(3, 300)}
    )
    page.get_by_role("textbox", name="Na welke pagina’s").fill("2")
    page.get_by_label("Hoeveel lege pagina’s").fill("2")
    with page.expect_download() as dl:
        page.get_by_role("button", name="Downloaden", exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    assert len(pdfium.PdfDocument(dl.value.path())) == 5


def _pdf(pages: int, width: int) -> bytes:
    import io

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(width, 400)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_pdf_samenvoegen_uit_bestanden(context_as, user_factory, server):
    """Twee PDF's uit Bestanden samenvoegen en opslaan: het resultaat staat naast het eerste."""
    import pypdfium2 as pdfium

    user = user_factory(name="Tools Pdf")
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    ids = []
    for name, pages, width in (("a.pdf", 2, 300), ("b.pdf", 1, 500)):
        r = server.call(
            user,
            "PUT",
            f"/api/v1/files/{home}/upload",
            params={"name": name},
            content=_pdf(pages, width),
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    page = context_as(user).new_page()
    page.goto(f"/tools/pdf-merge?ids={','.join(ids)}")
    main = page.locator("#inhoud")
    expect(main.get_by_text("a.pdf", exact=True)).to_be_visible()
    expect(main.get_by_text("b.pdf", exact=True)).to_be_visible()
    main.get_by_role("button", name="Opslaan in Bestanden", exact=True).click()
    toasts = page.get_by_role("region", name="Meldingen")
    expect(toasts.get_by_text("Opgeslagen naast het origineel")).to_be_visible()
    listing = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    [made] = [n for n in listing if n["name"] not in ("a.pdf", "b.pdf")]
    assert made["name"].endswith(".pdf")
    data = server.call(user, "GET", f"/api/v1/files/{made['id']}/content", expect=200).content
    doc = pdfium.PdfDocument(data)
    assert [round(doc[i].get_size()[0]) for i in range(len(doc))] == [300, 300, 500]


def test_opslaan_in_en_openen_uit_bestanden(context_as, user_factory, server):
    """Wat een tool maakt, kan naar Bestanden (nog eens = een nieuwe versie, geen kopie), en een
    tool kan een bestand uit Bestanden openen."""
    user = user_factory(name="Tools Bestanden")
    page = context_as(user).new_page()
    page.goto("/tools/qr")
    page.get_by_role("textbox", name="Tekst of link").fill("https://example.org")
    page.get_by_role("button", name="Maken", exact=True).click()
    for _ in range(2):
        page.get_by_role("button", name="PNG downloaden").click()
        dialog = page.get_by_role("dialog", name="qr.png opslaan")
        dialog.get_by_role("button", name="Opslaan in Bestanden").click()
        expect(dialog).to_be_hidden()
    root = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    assert [n["name"] for n in root if n["name"].startswith("qr")] == ["qr.png"]

    page.goto("/tools/image-info")
    page.get_by_role("button", name="In Bestanden").click()
    page.get_by_role("dialog").get_by_role("button", name="qr.png").click()
    expect(page.locator(".tools-line").first).to_be_visible()
