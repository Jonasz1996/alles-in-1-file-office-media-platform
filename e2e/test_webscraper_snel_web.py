"""Snel scrapen in de browser (plugin webscraper, zoals Instant Data Scraper): een pagina laten
herkennen, kolommen hernoemen en weghalen, de volgende pagina afgaan, exporteren, bewaren als
opdracht, en de bladwijzer op een pagina die haar inhoud pas met JavaScript krijgt. De pagina's
komen van een kleine webserver in de test zelf (127.0.0.1). De API-tests staan in
api/tests/test_webscraper_snel.py."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def _kaart(n: int, naam: str, prijs: str) -> str:
    return (
        f'<article class="kaart"><h2><a href="/p/{n}">{naam}</a></h2>'
        f'<span class="prijs">{prijs}</span><img src="/img/{n}.jpg" alt=""></article>'
    )


def _winkel(title: str, kaarten: list[str], volgende: str | None) -> str:
    nav = f'<a class="volgende" href="{volgende}">Volgende</a>' if volgende else ""
    return (
        f"<!doctype html><html><head><title>{title}</title></head><body>"
        '<nav><a href="/">Home</a> <a href="/contact">Contact</a></nav><h1>Fietsen</h1>'
        f'<div class="grid">{"".join(kaarten)}</div>'
        f'<nav class="paginering"><span class="current">1</span> {nav}</nav></body></html>'
    )


PAGES = {
    "/winkel?p=1": _winkel(
        "Fietswinkel",
        [
            _kaart(1, "Stadsfiets", "€ 499"),
            _kaart(2, "Racefiets", "€ 1299"),
            _kaart(3, "Bakfiets", "€ 2499"),
        ],
        "/winkel?p=2",
    ),
    # Bakfiets staat er nog eens: dubbele rijen overslaan
    "/winkel?p=2": _winkel(
        "Fietswinkel",
        [
            _kaart(4, "Kinderfiets", "€ 199"),
            _kaart(3, "Bakfiets", "€ 2499"),
            _kaart(5, "Ligfiets", "€ 3100"),
        ],
        None,
    ),
    # De inhoud komt er pas met JavaScript: de server ziet niets, de bladwijzer wel
    "/js": """<!doctype html><html><head><title>JS-winkel</title></head><body><div id="app"></div>
<script>
const app = document.getElementById("app");
for (const [n, naam] of [[7, "Gravelfiets"], [8, "Vouwfiets"], [9, "Mountainbike"]]) {
  const a = document.createElement("article");
  a.className = "kaart";
  a.innerHTML = '<h2><a href="/p/' + n + '">' + naam + '</a></h2>' +
    '<span class="prijs">€ ' + n + '00</span>';
  app.append(a);
}
</script></body></html>""",
}


class _Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - de naam die http.server verwacht
        page = PAGES.get(self.path)
        body = (page or "niet gevonden").encode()
        self.send_response(200 if page else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def shop() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Shop)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_snel_scrapen(browsers, server: Server, user_factory, shop) -> None:
    jan = user_factory(name="Jan Snel")
    context = browsers.context_as(jan)
    page = context.new_page()
    page.goto("/")
    menu_link(page, "Webscraper").click()
    page.get_by_role("button", name="Snel scrapen", exact=True).first.click()
    expect(page.get_by_role("heading", name="Snel scrapen", exact=True)).to_be_visible()

    # Herkennen: de kaarten, met hun kolommen
    page.get_by_label("Adres van de pagina", exact=True).fill(f"{shop}/winkel?p=1")
    page.get_by_role("button", name="Herkennen", exact=True).click()
    result = page.get_by_role("region", name="Gevonden op de pagina")
    expect(result.get_by_role("cell", name="Racefiets", exact=True)).to_be_visible()
    expect(result.get_by_label("Lijst of tabel", exact=True)).to_contain_text("Lijst met 3 rijen")
    expect(result.get_by_label("Naam van kolom 1", exact=True)).to_have_value("titel")

    # Kolommen hernoemen en weghalen
    result.get_by_label("Naam van kolom 1", exact=True).fill("Product")
    result.get_by_role("button", name="Kolom afbeelding weghalen", exact=True).click()
    expect(result.get_by_label("Naam van kolom 4", exact=True)).to_have_count(0)

    # De volgende pagina afgaan (zonder wachten), dubbele rijen overslaan
    expect(result.get_by_text("Volgende pagina: ", exact=False)).to_contain_text("/winkel?p=2")
    result.get_by_label("Wachten: minstens (seconden)", exact=True).fill("0")
    result.get_by_label("en hoogstens (seconden)", exact=True).fill("0")
    result.get_by_role("button", name="Volgende pagina's afgaan", exact=True).click()
    expect(
        result.get_by_text("Klaar: 2 pagina's, er is geen volgende.", exact=True)
    ).to_be_visible()
    expect(result.get_by_text("5 rijen · 2 pagina's", exact=False)).to_be_visible()
    expect(result.get_by_role("cell", name="Ligfiets", exact=True)).to_be_visible()
    expect(result.get_by_role("cell", name="Bakfiets", exact=True)).to_have_count(1)

    # Exporteren: CSV (met de nieuwe naam, zonder de weggehaalde kolom) en Excel
    with page.expect_download() as csv_info:
        result.get_by_role("button", name="CSV", exact=True).click()
    text = Path(csv_info.value.path()).read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == "Product;titel link;prijs"
    assert len(text.splitlines()) == 6 and "Kinderfiets;" in text
    with page.expect_download() as xlsx_info:
        result.get_by_role("button", name="Excel", exact=True).click()
    assert xlsx_info.value.suggested_filename == "Fietswinkel.xlsx"
    assert Path(xlsx_info.value.path()).read_bytes()[:2] == b"PK"

    # Bewaren als opdracht: de server haalt beide pagina's zelf op
    result.get_by_role("button", name="Bewaren als opdracht", exact=True).click()
    expect(page.get_by_role("heading", name="Fietswinkel", exact=True)).to_be_visible()
    results = page.locator(".scraper-results")
    expect(results.get_by_role("cell", name="Ligfiets", exact=True)).to_be_visible(timeout=15000)
    expect(page.get_by_text("5 items", exact=True)).to_be_visible()

    # Een pagina die haar inhoud pas met JavaScript krijgt: de server vindt niets ...
    page.goto("/webscraper/snel")
    result = page.get_by_role("region", name="Gevonden op de pagina")
    expect(result.get_by_role("cell", name="Ligfiets", exact=True)).to_be_visible()  # nog bewaard
    expect(page.get_by_label("Adres van de pagina", exact=True)).to_have_value(f"{shop}/winkel?p=1")
    page.get_by_label("Adres van de pagina", exact=True).fill(f"{shop}/js")
    page.get_by_role("button", name="Herkennen", exact=True).click()
    expect(
        page.get_by_text("Geen lijst of tabel gevonden op deze pagina", exact=True)
    ).to_be_visible()

    # ... maar de bladwijzer stuurt de pagina zoals de browser hem toont
    href = page.locator("a.scraper-mark").get_attribute("href") or ""
    assert href.startswith("javascript:")
    code = unquote(href.removeprefix("javascript:")).rstrip(";")
    winkel = context.new_page()
    winkel.goto(f"{shop}/js")
    expect(winkel.locator("article")).to_have_count(3)
    with context.expect_page() as popup_info:
        winkel.evaluate(code)
    popup = popup_info.value
    found = popup.get_by_role("region", name="Gevonden op de pagina")
    expect(found.get_by_role("cell", name="Vouwfiets", exact=True)).to_be_visible(timeout=15000)
    expect(found).to_contain_text("zoals je browser hem toonde")
    expect(found.get_by_text("3 rijen · 1 pagina", exact=False)).to_be_visible()

    # Nog eens: hetzelfde venster laadt opnieuw, de rijen blijven (sessionStorage) en de pagina
    # kan erbij (de dubbele rijen vallen weg)
    popup.wait_for_function("() => sessionStorage.getItem('webscraper-snel') !== null")
    winkel.evaluate(code)
    popup.wait_for_url("**/webscraper/snel?van=bladwijzer")
    expect(popup.get_by_text("Er kwam een pagina binnen van 127.0.0.1", exact=False)).to_be_visible(
        timeout=15000
    )
    popup.get_by_role("button", name="Bij de rijen voegen", exact=True).click()
    found = popup.get_by_role("region", name="Gevonden op de pagina")
    expect(popup.locator(".toast-message", has_text="0 rijen toegevoegd")).to_be_visible()
    expect(found.get_by_text("3 rijen · 2 pagina's", exact=False)).to_be_visible()
    assert len(context.pages) == 3
