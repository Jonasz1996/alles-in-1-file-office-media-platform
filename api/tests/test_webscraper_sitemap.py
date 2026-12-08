"""Webscraper, regels-modus: sitemaps zoals WebScraper.io (app/scraper_sitemap.py). De winkel is
nagebootst: in de motor met een eigen fetch, in de API met een httpx.MockTransport."""

from __future__ import annotations

import asyncio
import copy
import json
import uuid
from datetime import timedelta

import httpx
import pytest

from app import scraper as sc
from app import scraper_sitemap as sm
from app.main import app
from app.models import ScrapeJob
from app.plugins import runtime
from tests.factories import code_of

pytestmark = pytest.mark.anyio
API = "/api/v1/webscraper"
SHOP = "https://winkel.test"

LIJST = """<html><head><title>Fietsen {n}</title></head><body>
<h1>Fietsen</h1>
<div class="producten">{items}</div>
<div class="paginering">{pages}</div>
</body></html>"""
PRODUCT = """<div class="product"><a class="titel" href="/p/{id}">{name}</a>
<span class="prijs">€ {price}</span><img src="/img/{id}.jpg">
<span class="tag">nieuw</span><span class="tag">{tag}</span></div>"""
DETAIL = """<html><body><h2>{name}</h2><div id="beschrijving">Over {name}</div></body></html>"""
PRODUCTS = {
    1: ("Fiets", "199", "fiets"),
    2: ("Step", "49", "step"),
    3: ("Helm", "29", "veilig"),
    4: ("Bel", "5", "tring"),
    5: ("Slot", "25", "veilig"),
}
PAGES = {1: [1, 2], 2: [3, 4], 3: [5]}
ROBOTS = "User-agent: *\nDisallow: /beheer\nSitemap: https://winkel.test/sitemap.xml\n"
XML_INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://winkel.test/sitemap-1.xml</loc></sitemap>
<sitemap><loc>https://winkel.test/sitemap-2.xml</loc></sitemap>
</sitemapindex>"""
XML_1 = """<urlset><url><loc>https://winkel.test/p/1</loc><priority>0.8</priority></url>
<url><loc>https://winkel.test/over</loc><priority>0.9</priority></url></urlset>"""
XML_2 = """<urlset><url><loc>https://winkel.test/p/2</loc><priority>0.2</priority></url>
<url><loc>https://winkel.test/p/3?a=1&amp;b=2</loc></url></urlset>"""


def lijst(n: int) -> str:
    items = "".join(
        PRODUCT.format(id=i, name=PRODUCTS[i][0], price=PRODUCTS[i][1], tag=PRODUCTS[i][2])
        for i in PAGES[n]
    )
    pages = "".join(f'<a href="/lijst?p={k}">{k}</a>' for k in PAGES)
    return LIJST.format(n=n, items=items, pages=pages)


def page_of(url: str) -> str | None:
    """De winkel: /lijst?p=1..3, /p/<id> (detail), robots.txt en sitemap.xml (een index)."""
    rest = url.removeprefix(SHOP)
    if rest.startswith("/lijst?p="):
        n = int(rest.removeprefix("/lijst?p="))
        return lijst(n) if n in PAGES else None
    if rest.startswith("/p/"):
        pid = int(rest.removeprefix("/p/").split("?")[0])
        return DETAIL.format(name=PRODUCTS[pid][0]) if pid in PRODUCTS else None
    return {
        "/": "<html><body><h1>Welkom</h1></body></html>",
        "/robots.txt": ROBOTS,
        "/sitemap.xml": XML_INDEX,
        "/sitemap-1.xml": XML_1,
        "/sitemap-2.xml": XML_2,
        "/tabel": "<table><thead><tr><th>Naam</th><th>Prijs</th></tr></thead>"
        "<tbody><tr><td>A</td><td>1</td></tr></tbody></table>",
    }.get(rest)


class Missing(Exception):
    code = "status_404"


def fetcher(log: list[str]):
    async def fetch(url: str) -> tuple[str, str]:
        log.append(url)
        text = page_of(url)
        if text is None:
            raise Missing(url)
        return text, url

    return fetch


SITEMAP = {
    "_id": "fietsen",
    "startUrl": [f"{SHOP}/lijst?p=1"],
    "selectors": [
        {
            "id": "winkel",
            "type": "SelectorText",
            "parentSelectors": ["_root"],
            "selector": "h1",
            "multiple": False,
            "regex": "",
            "delay": 0,
        },
        {
            "id": "paginering",
            "type": "SelectorPagination",
            "parentSelectors": ["_root"],
            "selector": ".paginering a",
            "multiple": True,
            "paginationType": "auto",
        },
        {
            "id": "product",
            "type": "SelectorElement",
            "parentSelectors": ["paginering"],
            "selector": "div.product",
            "multiple": True,
            "delay": 0,
        },
        {
            "id": "titel",
            "type": "SelectorLink",
            "parentSelectors": ["product"],
            "selector": "a.titel",
            "multiple": False,
            "delay": 0,
        },
        {
            "id": "prijs",
            "type": "SelectorText",
            "parentSelectors": ["product"],
            "selector": ".prijs",
            "multiple": False,
            "regex": "\\d+",
            "delay": 0,
        },
        {
            "id": "foto",
            "type": "SelectorImage",
            "parentSelectors": ["product"],
            "selector": "img",
            "multiple": False,
            "delay": 0,
        },
        {
            "id": "beschrijving",
            "type": "SelectorText",
            "parentSelectors": ["titel"],
            "selector": "#beschrijving",
            "multiple": False,
            "regex": "",
            "delay": 0,
        },
    ],
}


def _sel(sid: str, kind: str, selector: str, parents=("_root",), **extra) -> dict:
    return {
        "id": sid,
        "type": kind,
        "parentSelectors": list(parents),
        "selector": selector,
        "multiple": False,
        **extra,
    }


# --- start-adressen en nakijken -----------------------------------------------------------------


def test_reeksen_in_startadressen():
    assert sm.expand("https://x.test/p/[1-3]") == [f"https://x.test/p/{n}" for n in (1, 2, 3)]
    assert sm.expand("https://x.test/?p=[001-003]&s=1") == [
        "https://x.test/?p=001&s=1",
        "https://x.test/?p=002&s=1",
        "https://x.test/?p=003&s=1",
    ]
    assert sm.expand("https://x.test/[0-20:10]") == [
        "https://x.test/0",
        "https://x.test/10",
        "https://x.test/20",
    ]
    # Begin en einde niet even lang: geen nullen vooraan (zoals WebScraper.io)
    assert sm.expand("https://x.test/[1-10]")[-1] == "https://x.test/10"
    assert sm.expand("https://x.test/[1-100000]", 5)[-1] == "https://x.test/5"
    assert sm.expand("https://x.test/zonder") == ["https://x.test/zonder"]
    # Dubbels vallen weg, hoogstens MAX_START
    assert sm.start_urls(["https://x.test/[1-2]", "https://x.test/1"]) == [
        "https://x.test/1",
        "https://x.test/2",
    ]
    assert len(sm.start_urls(["https://x.test/[1-9999]"])) == sm.MAX_START


@pytest.mark.parametrize(
    ("selectors", "code", "about"),
    [
        ([], "selectors", ""),
        ("geen lijst", "selectors", ""),
        ([_sel("_root", "SelectorText", "h1")], "selector_id", "_root"),
        ([_sel("_eigen", "SelectorText", "h1")], "selector_id", "_eigen"),
        ([_sel("a", "SelectorText", "h1"), _sel("a", "SelectorText", "h2")], "selector_id", "a"),
        ([_sel("a", "SelectorKlik", "h1")], "selector_type", "a"),
        ([_sel("a", "SelectorText", "h1", parents=["weg"])], "selector_parent", "a"),
        (
            [_sel("a", "SelectorText", "h1"), _sel("b", "SelectorText", "b", parents=["a"])],
            "selector_parent",
            "b",
        ),
        (
            [
                _sel("a", "SelectorElement", "div", parents=["_root", "b"]),
                _sel("b", "SelectorElement", "p", parents=["a"]),
            ],
            "selector_cycle",
            "a",
        ),
        ([_sel("a", "SelectorText", "")], "selector", "a"),
        ([_sel("a", "SelectorText", "div[")], "selector", "a"),
        ([_sel("a", "SelectorText", "h1", regex="(")], "regex", "a"),
        ([_sel("a", "SelectorElementAttribute", "h1")], "selector", "a"),
        ([_sel("a", "SelectorTable", "table", columns=["x"])], "table", "a"),
        # Dezelfde kolom twee keer: link a geeft a en a-href
        (
            [_sel("a", "SelectorLink", "a"), _sel("a-href", "SelectorText", "b")],
            "selector_id",
            "a-href",
        ),
    ],
)
def test_sitemap_nakijken(selectors, code, about):
    with pytest.raises(sm.SitemapError) as e:
        sm.clean(selectors)
    assert e.value.code == code and (e.value.about or "") == about


def test_bewaren_en_kolommen():
    got = sm.clean(SITEMAP["selectors"])
    # Bewaard zoals WebScraper.io (onbekende sleutels vallen weg, delay blijft)
    stored = sm.stored(got)
    assert stored[0] == SITEMAP["selectors"][0]
    assert stored[1]["paginationType"] == "auto"
    weird = [{**SITEMAP["selectors"][0], "onbekend": {"x": 1}, "key": "true"}]
    assert sm.stored(sm.clean(weird))[0] == {**SITEMAP["selectors"][0], "key": True}
    assert sm.columns(SITEMAP["selectors"]) == [
        "winkel",
        "titel",
        "titel-href",
        "prijs",
        "foto-src",
        "beschrijving",
    ]
    assert sm.columns([{"kapot": 1}]) == []
    # De sleutel: wat gemarkeerd is, anders de href van de eerste link (niet de paginering)
    assert sm.key_columns(got) == ["titel-href"]
    marked = copy.deepcopy(SITEMAP["selectors"])
    marked[4]["key"] = True
    assert sm.key_columns(sm.clean(marked)) == ["prijs"]
    assert sm.key_columns(sm.clean([_sel("a", "SelectorText", "h1")])) == []


# --- de motor -----------------------------------------------------------------------------------


async def test_paginering_en_detailpaginas():
    """De paginering vindt de andere pagina's en werkt ook op de eerste; de titel opent de
    detailpagina en wat erboven stond (winkel, prijs, foto) komt bij het record."""
    log: list[str] = []
    sitemap = sm.clean(SITEMAP["selectors"])
    got = await sm.crawl(sitemap, [f"{SHOP}/lijst?p=1"], fetcher(log), max_pages=50)
    assert got.errors == [] and not got.full and got.pages == 8
    assert log == [
        f"{SHOP}/lijst?p=1",
        f"{SHOP}/lijst?p=2",
        f"{SHOP}/lijst?p=3",
        *(f"{SHOP}/p/{i}" for i in range(1, 6)),
    ]
    first, url = got.records[0]
    assert url == f"{SHOP}/p/1"
    assert first == {
        "beschrijving": "Over Fiets",
        "winkel": "Fietsen",
        "titel": "Fiets",
        "titel-href": f"{SHOP}/p/1",
        "prijs": "199",
        "foto-src": f"{SHOP}/img/1.jpg",
    }
    # Ook de producten van pagina 2 en 3 hebben de gegevens erboven (de winkel)
    assert [r["titel"] for r, _ in got.records] == ["Fiets", "Step", "Helm", "Bel", "Slot"]
    assert {r["winkel"] for r, _ in got.records} == {"Fietsen"}
    # Hoogstens max_pages: de detailpagina's die niet meer passen, geven niets
    short = await sm.crawl(sitemap, [f"{SHOP}/lijst?p=1"], fetcher([]), max_pages=4)
    assert short.pages == 4 and [r["titel"] for r, _ in short.records] == ["Fiets"]


async def test_paginering_zonder_detailpagina_en_met_zichzelf_als_ouder():
    for parents in (["_root"], ["_root", "paginering"]):
        selectors = copy.deepcopy(SITEMAP["selectors"][:6])
        selectors[1]["parentSelectors"] = parents
        log: list[str] = []
        got = await sm.crawl(sm.clean(selectors), [f"{SHOP}/lijst?p=1"], fetcher(log))
        assert log == [f"{SHOP}/lijst?p={n}" for n in (1, 2, 3)], parents
        assert [r["titel-href"] for r, _ in got.records] == [f"{SHOP}/p/{i}" for i in range(1, 6)]
        assert got.records[2] == (
            {
                "titel": "Helm",
                "titel-href": f"{SHOP}/p/3",
                "prijs": "29",
                "foto-src": f"{SHOP}/img/3.jpg",
                "winkel": "Fietsen",
            },
            f"{SHOP}/lijst?p=2",
        )


async def test_oude_paginering_met_een_link():
    """Het oude recept: een link met zichzelf als ouder. Elke tag is een eigen record (twee
    lijsten naast elkaar worden niet per rij gekoppeld); vanaf pagina 2 komt de link erbij."""
    selectors = [
        _sel("volgende", "SelectorLink", ".paginering a", ["_root", "volgende"], multiple=True),
        _sel("product", "SelectorElement", "div.product", ["_root", "volgende"], multiple=True),
        _sel("naam", "SelectorText", "a.titel", ["product"]),
        _sel("tag", "SelectorText", ".tag", ["product"], multiple=True),
    ]
    log: list[str] = []
    got = await sm.crawl(sm.clean(selectors), [f"{SHOP}/lijst?p=1"], fetcher(log))
    assert log == [f"{SHOP}/lijst?p={n}" for n in (1, 2, 3)]
    assert len(got.records) == 10
    assert got.records[0] == ({"tag": "nieuw", "naam": "Fiets"}, f"{SHOP}/lijst?p=1")
    assert got.records[1][0] == {"tag": "fiets", "naam": "Fiets"}
    assert got.records[4][0] == {
        "tag": "nieuw",
        "naam": "Helm",
        "volgende": "2",
        "volgende-href": f"{SHOP}/lijst?p=2",
    }


def test_tabel_groep_html_attribuut_en_lege_waarden():
    html = """<html><body>
    <h1 class="kop" data-id="77">Uitslagen <small>2026</small></h1>
    <table id="uitslag"><tr><th>Plaats</th><th>Naam</th><th>Tijd</th></tr>
    <tr><td>1</td><td>An</td><td>1:02</td></tr><tr><td>2</td><td>Bo</td><td>1:05</td></tr></table>
    <ul class="links"><li><a href="/a" title="A">Een</a></li><li><a href="/b" title="B">Twee</a>
    </li></ul></body></html>"""
    columns = [
        {"header": "Plaats", "name": "plaats", "extract": True},
        {"header": "Naam", "name": "naam", "extract": True},
        {"header": "Tijd", "name": "tijd", "extract": False},
    ]
    selectors = [
        _sel("jaar", "SelectorText", "h1", regex="\\d{4}"),
        _sel("kop-html", "SelectorHTML", "h1"),
        _sel("kop-id", "SelectorElementAttribute", "h1", extractAttribute="data-id"),
        _sel("uitslag", "SelectorTable", "#uitslag", columns=columns),
        _sel("links", "SelectorGroup", "ul.links a", extractAttribute="title"),
        _sel("ontbreekt", "SelectorText", ".bestaat-niet"),
        _sel("woord", "SelectorText", "ul.links a", multiple=True),
    ]
    sitemap = sm.clean(selectors)
    assert sm.columns(selectors) == [
        "jaar",
        "kop-html",
        "kop-id",
        "plaats",
        "naam",
        "links",
        "ontbreekt",
        "woord",
    ]
    records, tasks, xml = sm.process(
        sitemap, sm.Task("https://x.test/", sm.ROOT), html, "https://x.test/"
    )
    assert tasks == [] and xml == []
    common = {
        "jaar": "2026",
        "kop-html": "Uitslagen <small>2026</small>",
        "kop-id": "77",
        "links": json.dumps(
            [{"links": "Een", "links-title": "A"}, {"links": "Twee", "links-title": "B"}],
            ensure_ascii=False,
        ),
        "ontbreekt": "",
    }
    # De tabel en de woorden zijn elk eigen records, met de gemeenschappelijke gegevens
    assert records == [
        {"plaats": "1", "naam": "An", **common},
        {"plaats": "2", "naam": "Bo", **common},
        {"woord": "Een", **common},
        {"woord": "Twee", **common},
    ]


async def test_sitemap_xml():
    """Zonder adres: robots.txt wijst de sitemap-index aan; filter op regex en prioriteit."""
    selectors = [
        _sel(
            "xml",
            "SelectorSitemapXmlLink",
            "",
            sitemapXmlUrlRegex="/p/",
            sitemapXmlMinimumPriority=0.5,
        ),
        _sel("naam", "SelectorText", "h2", ["xml"]),
    ]
    log: list[str] = []
    got = await sm.crawl(sm.clean(selectors), [f"{SHOP}/"], fetcher(log))
    assert log == [
        f"{SHOP}/",
        f"{SHOP}/robots.txt",
        f"{SHOP}/sitemap.xml",
        f"{SHOP}/sitemap-1.xml",
        f"{SHOP}/sitemap-2.xml",
        f"{SHOP}/p/1",
        f"{SHOP}/p/3?a=1&b=2",
    ]
    assert got.pages == 3 and got.errors == []
    assert [r for r, _ in got.records] == [
        {"naam": "Fiets", "xml": f"{SHOP}/p/1", "xml-href": f"{SHOP}/p/1"},
        {"naam": "Helm", "xml": f"{SHOP}/p/3?a=1&b=2", "xml-href": f"{SHOP}/p/3?a=1&b=2"},
    ]
    # Met een eigen adres en zonder kinderen: de adressen zelf zijn de records
    only = [_sel("xml", "SelectorSitemapXmlLink", "", sitemapXmlUrls=[f"{SHOP}/sitemap-2.xml"])]
    got = await sm.crawl(sm.clean(only), [f"{SHOP}/"], fetcher([]))
    assert [r["xml"] for r, _ in got.records] == [f"{SHOP}/p/2", f"{SHOP}/p/3?a=1&b=2"]


async def test_fouten_bestanden_en_volle_run():
    selectors = [
        _sel("link", "SelectorLink", "a", multiple=True),
        _sel("kop", "SelectorText", "h2", ["link"]),
    ]
    html = '<a href="/p/1">1</a><a href="/p/9">9</a><a href="/doc.pdf">pdf</a><a href="#x">x</a>'

    async def fetch(url: str) -> tuple[str, str]:
        if url == f"{SHOP}/start":
            return html, url
        text = page_of(url)
        if text is None:
            raise Missing(url)
        return text, url

    got = await sm.crawl(sm.clean(selectors), [f"{SHOP}/start"], fetch)
    # /p/9 bestaat niet (een fout, de rest gaat door); de pdf is geen pagina: de link zelf is
    # het record; een link zonder adres (#x) ook
    assert got.errors == ["status_404"] and got.pages == 2
    assert [r for r, _ in got.records] == [
        {"link": "x", "link-href": ""},
        {"link": "pdf", "link-href": f"{SHOP}/doc.pdf"},
        {"kop": "Fiets", "link": "1", "link-href": f"{SHOP}/p/1"},
    ]
    full = await sm.crawl(sm.clean(selectors), [f"{SHOP}/start"], fetch, max_records=2)
    assert full.full and len(full.records) == 2 and full.pages == 1


def test_omzetten_naar_webscraper():
    got = sm.to_webscraper(
        "Mijn Fietsen!",
        ["https://x.test/lijst?p={page}"],
        "html",
        "li.product",
        [
            {"name": "naam", "selector": "h2", "attr": "text", "regex": ""},
            {"name": "link", "selector": "a", "attr": "href", "key": True},
            {"name": "foto", "selector": "img", "attr": "src"},
            {"name": "code", "selector": "", "attr": "data-code"},
            {"name": "_raar", "selector": "p", "attr": "html", "all": True},
        ],
        "a.volgende",
        5,
        "link",
        [{"name": "naam", "selector": "#beschrijving", "attr": "text"}],
    )
    assert got["_id"] == "mijn-fietsen" and got["startUrl"] == ["https://x.test/lijst?p=[1-5]"]
    kinds = [(s["id"], s["type"], s["parentSelectors"]) for s in got["selectors"]]
    assert kinds == [
        ("volgende-pagina", "SelectorPagination", ["_root", "volgende-pagina"]),
        ("item", "SelectorElement", ["volgende-pagina"]),
        ("naam", "SelectorText", ["item"]),
        ("link", "SelectorLink", ["item"]),
        ("foto", "SelectorImage", ["item"]),
        ("code", "SelectorElementAttribute", ["item"]),
        ("raar", "SelectorHTML", ["item"]),
        ("naam-2", "SelectorText", ["link"]),
    ]
    assert got["selectors"][3]["key"] is True
    assert got["selectors"][5]["selector"] == "_parent_"
    assert got["selectors"][6]["multiple"] is True
    sm.clean(got["selectors"])  # een geldige sitemap
    with pytest.raises(sm.SitemapError) as e:
        sm.to_webscraper("api", ["https://x.test/api"], "json", "items", [], "", 1)
    assert e.value.code == "not_html"
    # Een sitemap terug als sitemap; overnemen geeft een opdracht
    assert (
        sm.to_webscraper(
            "Fietsen", SITEMAP["startUrl"], "sitemap", "", SITEMAP["selectors"], "", 1
        )["selectors"]
        == SITEMAP["selectors"]
    )
    job = sm.from_webscraper(SITEMAP)
    assert job["name"] == "fietsen" and job["source"] == "sitemap" and job["max_pages"] == 100
    assert sm.is_webscraper(SITEMAP) and not sm.is_webscraper({"name": "x", "urls": []})
    for bad in ({"startUrl": [], "selectors": []}, {"selectors": []}, ["x"]):
        with pytest.raises(sm.SitemapError):
            sm.from_webscraper(bad)


# --- met de API ---------------------------------------------------------------------------------


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def web(monkeypatch):
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        text = page_of(url)
        if text is None:
            return httpx.Response(404)
        kind = "text/plain" if url.endswith(".txt") else "text/html"
        return httpx.Response(200, text=text, headers={"content-type": kind})

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(sc.httpx, "AsyncClient", client)
    return requests


async def test_sitemap_overnemen_draaien_en_exporteren(client, admin, rt, web):
    headers, _ = admin
    r = await client.post(f"{API}/definitions", json={"jobs": [SITEMAP]}, headers=headers)
    assert r.json() == {"added": 1, "errors": []}
    job = (await client.get(f"{API}/jobs", headers=headers)).json()["items"][0]
    assert job["name"] == "fietsen" and job["source"] == "sitemap" and job["paused"]
    assert job["max_pages"] == 100 and job["delay_ms"] == 2000 and job["item"] == ""
    assert job["fields"] == SITEMAP["selectors"]
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"delay_ms": 0}, headers=headers)
    assert r.status_code == 200, r.text

    r = await client.post(f"{API}/jobs/{job['id']}/run?wait=true", headers=headers)
    run = r.json()
    assert run["status"] == "ok" and run["pages"] == 8 and run["found"] == 5, run
    got = (await client.get(f"{API}/jobs/{job['id']}/items", headers=headers)).json()
    assert got["total"] == 5
    assert got["columns"] == ["winkel", "titel", "titel-href", "prijs", "foto-src", "beschrijving"]
    assert got["attrs"]["titel-href"] == "href" and got["attrs"]["foto-src"] == "src"
    assert got["attrs"]["winkel"] == "text"
    by_title = {it["data"]["titel"]: it for it in got["items"]}
    assert by_title["Helm"]["data"]["beschrijving"] == "Over Helm"
    assert by_title["Helm"]["url"] == f"{SHOP}/p/3"
    r = await client.get(f"{API}/jobs/{job['id']}/export.csv", headers=headers)
    lines = r.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("winkel;titel;titel-href;prijs;foto-src;beschrijving;Gevonden")
    assert any(line.startswith("Fietsen;Fiets;https://winkel.test/p/1;199;") for line in lines)

    # Terug naar WebScraper.io, en weer overnemen
    r = await client.get(f"{API}/jobs/{job['id']}/sitemap.json", headers=headers)
    assert r.status_code == 200 and "fietsen-sitemap.json" in r.headers["content-disposition"]
    assert r.json() == SITEMAP
    r = await client.post(f"{API}/definitions", json={"jobs": [r.json()]}, headers=headers)
    assert r.json()["added"] == 1
    # De eigen opzet (GET /definitions) neemt een sitemap ook mee
    defs = (await client.get(f"{API}/definitions", headers=headers)).json()
    assert {j["source"] for j in defs["jobs"]} == {"sitemap"}
    r = await client.post(f"{API}/definitions", json=defs, headers=headers)
    assert r.json() == {"added": 2, "errors": []}

    # Een sitemap mag tot 500 start-adressen hebben (een gewone opdracht 20)
    many = [f"{SHOP}/p/{n}" for n in range(1, 401)]
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"urls": many}, headers=headers)
    assert r.status_code == 200 and len(r.json()["urls"]) == 400
    r = await client.patch(
        f"{API}/jobs/{job['id']}",
        json={"urls": [*many, *many[:1], *(m + "?x" for m in many)]},
        headers=headers,
    )
    assert r.status_code == 422 and code_of(r) == "webscraper_urls"
    r = await client.patch(
        f"{API}/jobs/{job['id']}", json={"source": "html", "urls": many}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "webscraper_urls"
    # Een kapotte sitemap: de fout met de selector erbij
    bad = copy.deepcopy(SITEMAP)
    bad["selectors"][3]["parentSelectors"] = ["bestaat-niet"]
    r = await client.post(f"{API}/definitions", json={"jobs": [bad]}, headers=headers)
    assert r.json() == {"added": 0, "errors": [{"name": "fietsen", "code": "selector_parent"}]}
    r = await client.patch(
        f"{API}/jobs/{job['id']}", json={"fields": bad["selectors"]}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "webscraper_selector_parent"


async def test_gewone_opdracht_als_sitemap(client, admin, rt, web):
    """Een gewone opdracht (items, velden, volgende pagina, detailpagina) omgezet naar een
    sitemap geeft dezelfde items; een JSON-opdracht kan niet."""
    headers, _ = admin
    job = {
        "name": "Fietsen",
        "urls": [f"{SHOP}/lijst?p=1"],
        "item": "div.product",
        "fields": [
            {"name": "naam", "selector": "a.titel"},
            {"name": "link", "selector": "a.titel", "attr": "href", "key": True},
            {"name": "prijs", "selector": ".prijs", "regex": "\\d+"},
        ],
        "next": ".paginering a",
        "max_pages": 5,
        "detail_field": "link",
        "detail_fields": [{"name": "over", "selector": "#beschrijving"}],
        "delay_ms": 0,
    }
    made = (await client.post(f"{API}/jobs", json=job, headers=headers)).json()
    r = await client.get(f"{API}/jobs/{made['id']}/sitemap.json", headers=headers)
    sitemap = r.json()
    assert [s["id"] for s in sitemap["selectors"]] == [
        "volgende-pagina",
        "item",
        "naam",
        "link",
        "prijs",
        "over",
    ]
    converted = (
        await client.post(
            f"{API}/sitemap/convert",
            json={k: v for k, v in job.items() if k != "delay_ms"},
            headers=headers,
        )
    ).json()
    assert converted == sitemap
    r = await client.post(
        f"{API}/jobs",
        json={
            "name": "Als sitemap",
            "urls": sitemap["startUrl"],
            "source": "sitemap",
            "fields": sitemap["selectors"],
            "delay_ms": 0,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    as_sitemap = r.json()
    assert as_sitemap["max_pages"] == 100 and as_sitemap["next"] == ""
    run = (
        await client.post(f"{API}/jobs/{as_sitemap['id']}/run?wait=true", headers=headers)
    ).json()
    assert run["status"] == "ok" and run["found"] == 5 and run["pages"] == 8, run
    items = (await client.get(f"{API}/jobs/{as_sitemap['id']}/items", headers=headers)).json()
    first = next(it["data"] for it in items["items"] if it["data"]["naam"] == "Fiets")
    assert first == {
        "over": "Over Fiets",
        "naam": "Fiets",
        "link": "Fiets",
        "link-href": f"{SHOP}/p/1",
        "prijs": "199",
    }

    api = {
        "name": "Api",
        "urls": [f"{SHOP}/api"],
        "source": "json",
        "item": "items",
        "fields": [{"name": "id", "selector": "id"}],
    }
    made = (await client.post(f"{API}/jobs", json=api, headers=headers)).json()
    r = await client.get(f"{API}/jobs/{made['id']}/sitemap.json", headers=headers)
    assert r.status_code == 409 and code_of(r) == "webscraper_not_html"
    # Meer dan 50 pagina's mag alleen bij een sitemap
    r = await client.patch(f"{API}/jobs/{made['id']}", json={"max_pages": 500}, headers=headers)
    assert r.json()["max_pages"] == sc.MAX_PAGES
    r = await client.patch(
        f"{API}/jobs/{as_sitemap['id']}", json={"max_pages": 1000}, headers=headers
    )
    assert r.json()["max_pages"] == 1000


async def test_voorbeeld_van_een_sitemap(client, admin, rt, web):
    headers, _ = admin
    body = {"url": f"{SHOP}/lijst?p=[1-3]", "selectors": SITEMAP["selectors"]}
    got = (await client.post(f"{API}/sitemap/preview", json=body, headers=headers)).json()
    assert got["error"] is None and got["url"] == f"{SHOP}/lijst?p=1"
    assert got["title"] == "Fietsen 1" and got["records"] == [] and got["count"] == 0
    assert got["counts"] == {
        "winkel": 1,
        "paginering": 3,
        "product": 2,
        "titel": 2,
        "prijs": 2,
        "foto": 2,
    }
    assert got["links"] == [
        {"url": f"{SHOP}/lijst?p=2", "selector": "paginering"},
        {"url": f"{SHOP}/lijst?p=3", "selector": "paginering"},
        {"url": f"{SHOP}/p/1", "selector": "titel"},
        {"url": f"{SHOP}/p/2", "selector": "titel"},
    ]
    assert got["columns"][:3] == ["winkel", "titel", "titel-href"] and got["tables"] == {}
    # Een detailpagina: de pagina die de titel opende
    body = {"url": f"{SHOP}/p/1", "selectors": SITEMAP["selectors"], "parent": "titel"}
    got = (await client.post(f"{API}/sitemap/preview", json=body, headers=headers)).json()
    assert got["records"] == [{"beschrijving": "Over Fiets"}] and got["count"] == 1
    assert got["counts"] == {"beschrijving": 1}
    body["url"] = f"{SHOP}/p/9"
    got = (await client.post(f"{API}/sitemap/preview", json=body, headers=headers)).json()
    assert got["error"] == "status_404" and got["records"] == []
    # De koppen van een tabel (de editor stelt er de kolommen mee voor)
    table = [_sel("t", "SelectorTable", "table", multiple=True)]
    got = (
        await client.post(
            f"{API}/sitemap/preview",
            json={"url": f"{SHOP}/tabel", "selectors": table},
            headers=headers,
        )
    ).json()
    assert got["tables"] == {"t": ["Naam", "Prijs"]} and got["count"] == 0
    # Fouten in de sitemap
    for change, code in [
        ({"parent": "weg"}, "webscraper_selector_parent"),
        ({"selectors": [_sel("a", "Onbekend", "h1")]}, "webscraper_selector_type"),
        ({"url": "ftp://winkel.test/x"}, "webscraper_url"),
    ]:
        r = await client.post(f"{API}/sitemap/preview", json={**body, **change}, headers=headers)
        assert r.status_code == 422 and code_of(r) == code, r.text


async def test_slot_blijft_vers_tijdens_een_lange_run(
    client, admin, settings, rt, web, monkeypatch
):
    """Een sitemap van 1000 pagina's met een wachttijd duurt langer dan STALE: zolang de run loopt,
    houdt hij zijn slot vers (geen tweede run op een andere node)."""
    headers, _ = admin
    await client.post(f"{API}/definitions", json={"jobs": [SITEMAP]}, headers=headers)
    job_id = uuid.UUID((await client.get(f"{API}/jobs", headers=headers)).json()["items"][0]["id"])
    await client.patch(f"{API}/jobs/{job_id}", json={"delay_ms": 0}, headers=headers)
    mk = sc.maker_of(settings)
    async with mk() as session:
        job = await session.get(ScrapeJob, job_id)
        job.running_at = sc.now() - timedelta(minutes=40)
        await session.commit()
    monkeypatch.setattr(sc, "HEARTBEAT", 0.01)
    beat = asyncio.create_task(sc._heartbeat(mk, job_id))
    await asyncio.sleep(0.2)
    beat.cancel()
    async with mk() as session:
        job = await session.get(ScrapeJob, job_id)
        assert sc.aware(job.running_at) > sc.now() - timedelta(minutes=1)
    # Een run neemt het slot, houdt het en geeft het terug
    r = await client.post(f"{API}/jobs/{job_id}/run?wait=true", headers=headers)
    assert r.status_code == 409 and code_of(r) == "webscraper_running"
    async with mk() as session:
        job = await session.get(ScrapeJob, job_id)
        job.running_at = None
        await session.commit()
    r = await client.post(f"{API}/jobs/{job_id}/run?wait=true", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    async with mk() as session:
        assert (await session.get(ScrapeJob, job_id)).running_at is None
