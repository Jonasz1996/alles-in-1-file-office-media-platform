"""Webscraper in de browser (plugin webscraper): een opdracht maken met de voorstellen (de
herhalende elementen en hun velden), opslaan en ophalen, de resultaten zien en de feed aanzetten.
De pagina's komen van een kleine webserver in de test zelf (127.0.0.1). De API-tests staan in
api/tests/test_webscraper.py."""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6

SHOP = """<!doctype html><html><head><title>Fietsen</title></head><body>
<nav><a href="/">Home</a></nav><ul class="lijst">
<li class="product"><h2>Fiets</h2><a href="/p/1">Bekijk</a><span class="prijs">€ 199,00</span></li>
<li class="product"><h2>Step</h2><a href="/p/2">Bekijk</a><span class="prijs">€ 49,95</span></li>
<li class="product"><h2>Helm</h2><a href="/p/3">Bekijk</a><span class="prijs">€ 29,00</span></li>
</ul></body></html>"""


class _Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - de naam die http.server verwacht
        body = SHOP.encode() if self.path.startswith("/lijst") else b"niet gevonden"
        self.send_response(200 if self.path.startswith("/lijst") else 404)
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


def test_opdracht_met_voorstellen_en_resultaten(browsers, server: Server, user_factory, shop) -> None:
    fien = user_factory(name="Fien Scraper")
    page = browsers.context_as(fien).new_page()
    page.goto("/")
    menu_link(page, "Webscraper").click()
    expect(page.get_by_role("heading", name="Webscraper", exact=True).first).to_be_visible()
    page.get_by_role("button", name="Nieuwe opdracht", exact=True).last.click()

    page.get_by_label("Naam", exact=True).fill("Fietsen")
    page.get_by_label("Adressen", exact=True).fill(f"{shop}/lijst")
    page.get_by_role("button", name="Voorbeeld", exact=True).click()
    page.get_by_role("button", name=re.compile(r"^li\.product \(3×\)$")).click()
    page.get_by_role("button", name="Voorgestelde velden gebruiken", exact=True).click()
    preview = page.get_by_role("region", name="Voorbeeld")
    expect(preview).to_contain_text("3 items op deze pagina")
    expect(preview.get_by_role("cell", name="Step", exact=True)).to_be_visible()

    page.get_by_role("button", name="Opslaan en ophalen", exact=True).click()
    expect(page.get_by_role("heading", name="Fietsen", exact=True)).to_be_visible()
    results = page.locator(".scraper-results")
    expect(results.get_by_role("cell", name="Helm", exact=True)).to_be_visible(timeout=15000)
    expect(results.get_by_role("cell", name="€ 49,95", exact=True)).to_be_visible()
    expect(page.get_by_text("3 items", exact=True)).to_be_visible()

    page.get_by_role("link", name="Geschiedenis", exact=True).click()
    expect(page.get_by_role("cell", name="Gelukt", exact=True)).to_be_visible()

    page.get_by_role("link", name="Delen", exact=True).click()
    page.get_by_role("button", name="Feed aanzetten", exact=True).click()
    expect(page.locator(".scraper-feed code").first).to_contain_text("/api/v1/webscraper/feed/")
