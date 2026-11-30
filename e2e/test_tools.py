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
    for tool in TOOL_IDS:
        page.goto(f"/tools/{tool}")
        main = page.locator("#inhoud")
        expect(main.get_by_role("link", name="Alle tools")).to_be_visible()
        expect(main.locator(".tools-tool")).to_be_visible()
        # Het stuk van de tool is geladen: geen spinner meer en geen foutmelding
        expect(main.locator(".tools-tool > .spinner-wrap")).to_have_count(0)
        expect(main.locator(".tools-tool > p[role=alert]"), tool).to_have_count(0)


def test_favoriet_bovenaan(context_as, user_factory):
    user = user_factory(name="Tools Ster")
    page = context_as(user).new_page()
    page.goto("/tools")
    favorites = page.get_by_role("region", name="Favorieten")
    expect(favorites).to_have_count(0)
    page.get_by_role("button", name="Hash bij favorieten").first.click()
    expect(favorites.get_by_role("link", name=re.compile("^Hash"))).to_be_visible()
    page.reload()
    expect(page.get_by_role("region", name="Favorieten")).to_be_visible()
    # In de tool zelf weer uit
    page.goto("/tools/hash")
    page.get_by_role("button", name="Hash uit favorieten").click()
    page.goto("/tools")
    expect(page.get_by_role("region", name="Favorieten")).to_have_count(0)
    expect(page.get_by_role("region", name="Recent gebruikt").get_by_role("link")).to_have_count(1)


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
    out = pdfium.PdfDocument(got.value.path())
    kinds = [[obj.type for obj in out[i].get_objects()] for i in range(len(out))]
    assert kinds[0] == [] and pdfium.raw.FPDF_PAGEOBJ_IMAGE in kinds[1]
