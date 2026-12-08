"""Webscraper, regels-modus in de browser (plugin webscraper): een sitemap van WebScraper.io
plakken, het voorbeeld bekijken en verder bladeren naar een detailpagina, een selector toevoegen,
opslaan en ophalen (paginering en detailpagina's), en de sitemap weer downloaden. De pagina's
komen van een kleine webserver in de test zelf (127.0.0.1). De API-tests staan in
api/tests/test_webscraper_sitemap.py."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6

PRODUCTS = {1: "Fiets", 2: "Step", 3: "Helm"}
PAGES = {1: [1, 2], 2: [3]}


def _lijst(n: int) -> str:
    items = "".join(
        f'<li class="product"><h2>{PRODUCTS[i]}</h2><a href="/p/{i}">Bekijk</a>'
        f'<img src="/img/{i}.jpg"></li>'
        for i in PAGES[n]
    )
    pages = "".join(f'<a href="/lijst?p={k}">{k}</a>' for k in PAGES)
    return (
        f"<!doctype html><html><head><title>Fietsen {n}</title></head><body>"
        f'<ul class="lijst">{items}</ul><nav class="paginering">{pages}</nav></body></html>'
    )


class _Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - de naam die http.server verwacht
        body, status = b"niet gevonden", 404
        m = re.fullmatch(r"/lijst\?p=(\d+)", self.path)
        if m and int(m.group(1)) in PAGES:
            body, status = _lijst(int(m.group(1))).encode(), 200
        m = re.fullmatch(r"/p/(\d+)", self.path)
        if m and int(m.group(1)) in PRODUCTS:
            name = PRODUCTS[int(m.group(1))]
            body, status = f'<html><body><p id="over">Over {name}</p></body></html>'.encode(), 200
        self.send_response(status)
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


def _sitemap(shop: str) -> dict:
    return {
        "_id": "fietsen",
        "startUrl": [f"{shop}/lijst?p=1"],
        "selectors": [
            {
                "id": "pagina",
                "type": "SelectorPagination",
                "parentSelectors": ["_root", "pagina"],
                "selector": ".paginering a",
                "paginationType": "auto",
            },
            {
                "id": "product",
                "type": "SelectorElement",
                "parentSelectors": ["pagina"],
                "selector": "li.product",
                "multiple": True,
            },
            {
                "id": "naam",
                "type": "SelectorText",
                "parentSelectors": ["product"],
                "selector": "h2",
                "multiple": False,
                "regex": "",
            },
            {
                "id": "link",
                "type": "SelectorLink",
                "parentSelectors": ["product"],
                "selector": "a",
                "multiple": False,
            },
            {
                "id": "over",
                "type": "SelectorText",
                "parentSelectors": ["link"],
                "selector": "#over",
                "multiple": False,
                "regex": "",
            },
        ],
    }


def test_sitemap_plakken_bladeren_en_ophalen(
    browsers, server: Server, user_factory, shop, tmp_path: Path
) -> None:
    wim = user_factory(name="Wim Regels")
    page = browsers.context_as(wim).new_page()
    page.goto("/")
    menu_link(page, "Webscraper").click()
    page.get_by_role("button", name="Nieuwe opdracht", exact=True).last.click()
    page.get_by_label("Sitemap (eigen regels, zoals WebScraper.io)").check()

    # Een sitemap uit WebScraper.io plakken: de start-adressen en de naam komen mee
    page.get_by_role("button", name="Sitemap plakken", exact=True).click()
    page.get_by_label("Sitemap van WebScraper.io", exact=True).fill(json.dumps(_sitemap(shop)))
    page.get_by_role("button", name="Overnemen", exact=True).click()
    expect(page.get_by_label("Naam", exact=True)).to_have_value("fietsen")
    expect(page.get_by_label("Adressen", exact=True)).to_have_value(f"{shop}/lijst?p=1")
    tree = page.get_by_role("list", name="Selectors")
    expect(tree.get_by_role("listitem")).to_have_count(6)  # _root en de vijf selectors

    # Het voorbeeld van de eerste pagina: de producten openen een detailpagina, dus nog geen
    # records, wel de pagina's die daarna komen
    preview = page.get_by_role("region", name="Voorbeeld")
    preview.get_by_role("button", name="Voorbeeld", exact=True).click()
    expect(preview).to_contain_text("0 records op deze pagina")
    expect(preview).to_contain_text("3 pagina's om daarna te openen")
    expect(tree.get_by_role("listitem").filter(has_text="product")).to_contain_text("2 gevonden")
    # Verder bladeren: de detailpagina van de fiets, geopend door de link
    preview.get_by_role("button", name=f"{shop}/p/1 bekijken").click()
    expect(preview.get_by_role("cell", name="Over Fiets", exact=True)).to_be_visible()
    expect(preview.get_by_label("Geopend door")).to_have_value("link")

    # Een selector toevoegen onder het product: de foto
    page.get_by_role("button", name="Selector toevoegen onder product", exact=True).click()
    form = page.get_by_role("group", name="Nieuwe selector")
    form.get_by_label("Naam (id)").fill("foto")
    form.get_by_label("Soort", exact=True).select_option(label="Afbeelding")
    form.get_by_label("Selector", exact=True).fill("img")
    form.get_by_role("button", name="Toevoegen", exact=True).click()
    expect(tree.get_by_role("listitem").filter(has_text="foto")).to_contain_text("Afbeelding")

    page.get_by_role("button", name="Opslaan en ophalen", exact=True).click()
    expect(page.get_by_role("heading", name="fietsen", exact=True)).to_be_visible()
    results = page.locator(".scraper-results")
    # Pagina 2 (de paginering) en de detailpagina's (de link)
    expect(results.get_by_role("cell", name="Over Helm", exact=True)).to_be_visible(timeout=20000)
    expect(page.get_by_text("3 items", exact=True)).to_be_visible()
    expect(results.get_by_role("columnheader", name="foto-src", exact=True)).to_be_visible()
    expect(results.get_by_role("link", name=re.compile(r"img.3\.jpg$"))).to_be_visible()

    # Terug naar WebScraper.io: de sitemap met de nieuwe selector
    page.get_by_role("link", name="Delen", exact=True).click()
    with page.expect_download() as info:
        page.get_by_role("button", name="Sitemap downloaden", exact=True).click()
    target = tmp_path / "sitemap.json"
    info.value.save_as(target)
    data = json.loads(target.read_text())
    assert data["_id"] == "fietsen" and data["startUrl"] == [f"{shop}/lijst?p=1"]
    assert [s["id"] for s in data["selectors"]] == ["pagina", "product", "naam", "link", "over", "foto"]
