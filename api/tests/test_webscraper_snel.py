"""Webscraper: snel scrapen (zoals Instant Data Scraper), de CSS-selectors zoals jQuery en de
Excel-export (app/scraper_css.py, app/scraper_instant.py, app/scraper_xlsx.py, routers/
webscraper.py). De websites zijn nagebootst met een httpx.MockTransport."""

from __future__ import annotations

import io
import zipfile

import httpx
import pytest

from app import scraper as sc
from app import scraper_css as css
from app import scraper_instant as si
from app import scraper_xlsx as xl
from app import websites_text as wt
from app.insights.datasets import _xlsx_rows
from app.main import app
from app.plugins import runtime
from tests.factories import code_of, create_user, maker
from tests.test_photos import login

pytestmark = pytest.mark.anyio
API = "/api/v1/webscraper"


def _texts(root: wt.El, selector: str) -> list[str]:
    return [" ".join(wt.element_text([e]).split()) for e in css.select(root, selector)]


DOC = wt.parse_html(
    """<html><body><nav><ul><li><a href="/">Home</a></li></ul></nav>
<ul class="lijst"><li class="p a" data-id="x-1"><h2>A</h2><span>1</span><span>2</span></li>
<li class="p" data-id="x-2"><h2>B</h2><span>3</span></li><li class="p" data-id="y-3"><h2>C</h2></li>
</ul><div class="pag"><a href="?p=1" aria-current="page">1</a><a href="?p=2">2</a>
<a class="next md:flex" href="?p=2" title="Volgende pagina">Volgende ›</a></div>
<p hidden>verborgen</p><p style="display: none">ook</p><p>zichtbaar</p></body></html>"""
)


def test_css_zoals_jquery():
    cases = {
        "li.p": ["A 12", "B 3", "C"],
        "li.p:eq(1)": ["B 3"],
        "li.p:eq(-1)": ["C"],
        "li:first": ["Home"],
        "ul li:last": ["C"],
        "ul.lijst li:not(:first)": ["B 3", "C"],
        "li.p:has(span)": ["A 12", "B 3"],
        "li.p:has(> h2 + span + span)": ["A 12"],
        "li.p:not(:has(span))": ["C"],
        "li:not(.a)": ["Home", "B 3", "C"],
        'a:contains("Volgende")': ["Volgende ›"],
        '[aria-current="page"] + a': ["2"],
        "[aria-current=page] ~ a": ["2", "Volgende ›"],
        "li.p > span:nth-of-type(2)": ["2"],
        "li:nth-child(odd)": ["Home", "A 12", "C"],
        "li:nth-child(2n)": ["B 3"],
        "li:nth-child(-n+2)": ["Home", "A 12", "B 3"],
        "li:nth-last-child(1)": ["Home", "C"],
        "li.p:first-child, li.p:last-child": ["A 12", "C"],
        "h2, span": ["A", "1", "2", "B", "3", "C"],
        '[data-id^="x-"]': ["A 12", "B 3"],
        '[data-id$="3"]': ["C"],
        '[data-id*="-"]': ["A 12", "B 3", "C"],
        "[data-id|=x]": ["A 12", "B 3"],
        'li[data-id!="x-1"]': ["Home", "B 3", "C"],
        '[title="volgende pagina" i]': ["Volgende ›"],
        "a.md\\:flex": ["Volgende ›"],
        "div.pag a:gt(0)": ["2", "Volgende ›"],
        "div.pag a:lt(-1)": ["1", "2"],
        "li:even": ["Home", "B 3"],
        "li:odd": ["A 12", "C"],
        "p:hidden": ["verborgen", "ook"],
        "p:visible": ["zichtbaar"],
        ":header": ["A", "B", "C"],
        "//li[2]": ["B 3"],
        "xpath://span": ["1", "2", "3"],
    }
    for selector, want in cases.items():
        assert _texts(DOC, selector) == want, selector
    li = css.select(DOC, "li.p")[0]
    # Binnen een element: alleen wat erin zit; > vooraan = de kinderen; _parent_ = het element
    assert _texts(li, "> span:eq(1)") == ["2"]
    assert _texts(li, "span") == ["1", "2"]
    assert _texts(li, "_parent_") == ["A 12"]
    assert _texts(li, "_parent_, span") == ["A 12", "1", "2"]
    assert _texts(li, ":scope > h2") == ["A"]
    assert _texts(li, "ul li") == []  # de keten moet helemaal binnen het element liggen
    for bad in ["div >", "a::before", "li:eq()", "li:nth-child(x)", "li:onbekend", "[a=", "##"]:
        with pytest.raises(css.SelectorError):
            css.compile_query(bad)
    assert css.compile_query("") is None


SHOP = """<!doctype html><html><head><title>Fietsen</title>{rel}</head><body>
<header><nav class="navbar"><ul class="menu"><li><a href="/">Home</a></li><li><a href="/over">Over
</a></li><li><a href="/contact">Contact</a></li></ul></nav></header>
<main><div class="row">{cards}</div>
<table class="prijzen"><thead><tr><th>Nr</th><th>Naam</th><th>Prijs</th></tr></thead><tbody>
<tr><td>1</td><td><a href="/x/1">Fiets</a></td><td>€ 199</td></tr>
<tr><td>2</td><td><a href="/x/2">Step</a></td><td>€ 49</td></tr></tbody></table>
{pager}</main>
<footer><ul><li><a href="/p">Privacy</a></li><li><a href="/v">Voorwaarden</a></li>
<li><a href="/k">Cookies</a></li></ul></footer></body></html>"""
CARD = """<div class="col-4"><div class="kaart kaart-{id}"><img data-src="/img/{id}.jpg"
src="data:image/gif;base64,R0lG" class="img-fluid"><div class="info"><h3><a href="/p/{id}"
class="titel">{name}</a></h3><span class="prijs">€ {price}</span><span class="tag">nieuw</span>
<span class="tag">{tag}</span></div></div></div>"""


def shop_page(products, pager: str = "", rel: str = "") -> str:
    cards = "".join(CARD.format(id=i, name=n, price=p, tag=t) for i, n, p, t in products)
    return SHOP.format(cards=cards, pager=pager, rel=rel)


PRODUCTS = [(1, "Fiets", "199,00", "rood"), (2, "Step", "49,95", "blauw"), (3, "Helm", "29,00", "")]
PAGE2 = [(4, "Bel", "5,00", "geel"), (5, "Slot", "25,00", "zwart")]


def test_tabellen_herkennen():
    html = shop_page(PRODUCTS, '<a class="next" href="/lijst?pagina=2">Volgende</a>')
    page = si.Page(wt.parse_html(html))
    tables = si.find_tables(page, "https://shop.test/lijst")
    best = tables[0]
    assert best.kind == "list" and best.selector == "div.row > div" and len(best.rows) == 3
    cols = {c.name: c for c in best.columns}
    assert list(cols) == ["afbeelding", "titel", "titel link", "prijs", "tag", "tag 2"]
    # kaart-1, kaart-2 verschillen per rij en staan dus niet in de selectors
    assert cols["titel"].selector == "> div.kaart > div.info > h3 > a.titel"
    assert cols["tag 2"].selector == "> div.kaart > div.info > span.tag:eq(1)"
    rows = si.rows_of(best, "https://shop.test/lijst")
    assert rows[0] == {
        "afbeelding": "https://shop.test/img/1.jpg",
        "titel": "Fiets",
        "titel link": "https://shop.test/p/1",
        "prijs": "€ 199,00",
        "tag": "nieuw",
        "tag 2": "rood",
    }
    assert rows[2]["tag 2"] == ""
    # De echte tabel: namen uit de kopregel, de kopregel zelf is geen rij
    table = next(t for t in tables if t.kind == "table")
    assert table.selector == "table.prijzen > tbody > tr:has(> td)"
    assert si.rows_of(table, "https://shop.test/") == [
        {"Nr": "1", "Naam": "Fiets", "Naam link": "https://shop.test/x/1", "Prijs": "€ 199"},
        {"Nr": "2", "Naam": "Step", "Naam link": "https://shop.test/x/2", "Prijs": "€ 49"},
    ]
    # Menu en voettekst komen achteraan (of niet)
    assert all(t.score < best.score / 5 for t in tables if t.selector.endswith("> li"))
    # Met de velden van de tabel doet een opdracht hetzelfde
    from app import scraper_extract as sx

    spec = sx.make_spec("html", best.selector, si.fields_of(best.columns))
    assert sx.extract(html, "https://shop.test/lijst", spec).items == rows
    assert si.fields_of(best.columns)[2]["key"] is True  # de eerste link is de sleutel


def test_volgende_pagina_herkennen():
    base = "https://shop.test/lijst"

    def first(pager: str, rel: str = "") -> dict | None:
        page = si.Page(wt.parse_html(shop_page(PRODUCTS, pager, rel)))
        got = si.find_next(page, base, base)
        return got[0] if got else None

    assert first("", '<link rel="next" href="/lijst?p=2">') == {
        "selector": "link[rel~=next]",
        "url": "https://shop.test/lijst?p=2",
        "text": "",
    }
    assert first('<a href="/l?p=2" class="pagination-next">»</a>')["selector"] == (
        "a.pagination-next"
    )
    assert first('<a href="/l?p=2" aria-label="Next page">›</a>')["selector"] == (
        'a[aria-label="Next page"]'
    )
    assert first('<li class="next"><a href="/l?p=2">Later</a></li>')["selector"] == "li.next > a"
    assert first('<p><a href="/l?p=2">Volgende</a></p>')["selector"] == 'a:contains("Volgende")'
    pager = (
        '<ul class="pagination"><li class="active"><span>1</span></li>'
        '<li><a href="/l?p=2">2</a></li><li><a href="/l?p=3">3</a></li></ul>'
    )
    got = first(pager)
    assert got["url"] == "https://shop.test/l?p=2" and got["selector"] == "li.active + li > a"
    # Vorige telt niet, en een link naar dezelfde pagina ook niet
    assert first('<a class="prev" href="/l?p=0">Vorige</a>') is None
    assert first('<a class="next" href="/lijst">Volgende</a>') is None


def test_json_herkennen():
    data = {
        "data": {"results": [{"id": 1, "naam": "A"}, {"id": 2, "naam": "B"}]},
        "links": {"next": "/api?p=2"},
    }
    tables = si.json_tables(data)
    assert tables[0]["selector"] == "data.results" and tables[0]["count"] == 2
    assert [c.name for c in si.json_columns(data, "data.results")] == ["id", "naam"]
    assert si.json_next(data) == "links.next"
    assert si.json_next({"next_page": "https://x.test/2"}) == "next_page"
    assert si.json_next({"_links": {"next": {"href": "/2"}}}) == "_links.next.href"
    assert si.json_next([1, 2]) == ""


def test_csv_zonder_formules():
    from app.routers.webscraper import _csv_cell

    assert _csv_cell('=HYPERLINK("x")') == '\'=HYPERLINK("x")'
    assert _csv_cell("@SOM(A1)") == "'@SOM(A1)"
    assert _csv_cell("-12,50") == "-12,50" and _csv_cell("+32 470 12 34 56") == "+32 470 12 34 56"
    assert (
        _csv_cell(["=1", "b"]) == "'=1 | b"
        and _csv_cell(None) == ""
        and _csv_cell("Fiets") == "Fiets"
    )


def test_excel():
    data = xl.workbook(
        ["naam", "prijs", "lijst"],
        [["Fiets", "€ 199", ["a", "b"]], [" spatie ", "", None], ["<&>\x01", "1", "x"]],
        "Fietsen: [alles]",
    )
    rows, truncated = _xlsx_rows(data)
    assert not truncated
    assert rows == [
        ["naam", "prijs", "lijst"],
        ["Fiets", "€ 199", "a | b"],
        [" spatie "],
        ["<&>", "1", "x"],
    ]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        book = z.read("xl/workbook.xml").decode()
        assert 'name="Fietsen   alles "' in book or 'name="Fietsen   alles' in book
        assert 'state="frozen"' in z.read("xl/worksheets/sheet1.xml").decode()
    assert [xl.col_name(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


# --- met de API -----------------------------------------------------------------------------------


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
    """Een nagebootste winkel: /lijst?pagina=1 en 2, /leeg (geen lijst), /api.json."""
    state: dict = {"requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(str(request.url))
        path, q = request.url.path, request.url.params
        if path == "/lijst":
            if q.get("pagina", "1") == "1":
                body = shop_page(PRODUCTS, '<a class="next" href="/lijst?pagina=2">Volgende</a>')
            else:
                body = shop_page(PAGE2)
            return httpx.Response(200, text=body, headers={"content-type": "text/html"})
        if path == "/leeg":
            return httpx.Response(200, text="<html><body><p>Niets</p></body></html>")
        if path == "/api.json":
            body = {"items": [{"id": 1, "naam": "Een"}, {"id": 2, "naam": "Twee"}]}
            if q.get("p") != "2":
                body["next"] = "/api.json?p=2"
            return httpx.Response(200, json=body)
        return httpx.Response(404)

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(sc.httpx, "AsyncClient", client)
    return state


async def test_snel_scrapen_api(client, admin, rt, web):
    headers, _ = admin
    url = "http://shop.test/lijst?pagina=1"
    r = await client.post(f"{API}/instant", json={"url": url}, headers=headers)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["error"] is None and got["kind"] == "html" and got["title"] == "Fietsen"
    assert got["item"] == "div.row > div" and got["found"] == 3 and len(got["rows"]) == 3
    assert got["tables"][0] == {
        "selector": "div.row > div",
        "count": 3,
        "columns": 6,
        "kind": "list",
        "sample": got["tables"][0]["sample"],
    }
    assert got["rows"][1]["titel"] == "Step"
    assert got["next"] == {
        "selector": "a.next",
        "url": "http://shop.test/lijst?pagina=2",
        "text": "Volgende",
    }
    # Een andere tabel proberen
    r = await client.post(f"{API}/instant", json={"url": url, "pick": 1}, headers=headers)
    other = r.json()
    assert other["pick"] == 1 and other["item"] == "table.prijzen > tbody > tr:has(> td)"
    assert other["rows"][0]["Naam"] == "Fiets"
    # Een eigen selector voor de rijen: de kolommen worden erbij gezocht
    r = await client.post(
        f"{API}/instant", json={"url": url, "item": "table.prijzen tr:has(> td)"}, headers=headers
    )
    own = r.json()
    assert (
        own["pick"] == -1 and own["found"] == other["found"] and own["rows"][0]["Naam"] == "Fiets"
    )
    r = await client.post(
        f"{API}/instant", json={"url": url, "item": "section.bestaat-niet"}, headers=headers
    )
    assert r.json()["error"] == "empty" and len(r.json()["tables"]) >= 2

    # De volgende pagina met dezelfde opzet (zoals de browser hem ophaalt bij "Alle pagina's")
    r = await client.post(
        f"{API}/instant",
        json={
            "url": got["next"]["url"],
            "item": got["item"],
            "columns": got["columns"],
            "next": got["next"]["selector"],
        },  # fmt: skip
        headers=headers,
    )
    page2 = r.json()
    assert [row["titel"] for row in page2["rows"]] == ["Bel", "Slot"] and page2["next"] is None

    # De HTML van de bladwijzer: de server haalt niets op
    before = len(web["requests"])
    html = shop_page(PAGE2)
    r = await client.post(
        f"{API}/instant", json={"url": "https://elders.test/x", "html": html}, headers=headers
    )
    got_html = r.json()
    assert len(web["requests"]) == before
    assert got_html["rows"][0]["titel link"] == "https://elders.test/p/4"

    # JSON en wat niet lukt
    api_url = "http://shop.test/api.json"
    r = await client.post(f"{API}/instant", json={"url": api_url}, headers=headers)
    js = r.json()
    assert (
        js["kind"] == "json"
        and js["item"] == "items"
        and js["rows"][1]
        == {
            "id": "2",
            "naam": "Twee",
        }
    )
    assert js["next"]["url"] == "http://shop.test/api.json?p=2"
    r = await client.post(
        f"{API}/instant", json={"url": api_url, "item": "nergens"}, headers=headers
    )
    assert r.json()["error"] == "empty"
    r = await client.post(f"{API}/instant", json={"url": "http://shop.test/leeg"}, headers=headers)
    assert r.json()["error"] == "no_table"
    r = await client.post(f"{API}/instant", json={"url": "http://shop.test/weg"}, headers=headers)
    assert r.json()["error"] == "status_404"
    r = await client.post(f"{API}/instant", json={"url": "ftp://shop.test/x"}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "webscraper_url"
    bad = [{"name": "a", "selector": "div >", "attr": "text"}]
    r = await client.post(f"{API}/instant", json={"url": url, "columns": bad}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "webscraper_selector"

    # Bewaren als opdracht: dezelfde rijen, op twee pagina's
    job = {
        "name": "Snel",
        "urls": [url],
        "item": got["item"],
        "fields": si.fields_of(got["columns"]),
        "next": got["next"]["selector"],
        "max_pages": 5,
        "delay_ms": 0,
    }
    r = await client.post(f"{API}/jobs", json=job, headers=headers)
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]
    run = (await client.post(f"{API}/jobs/{job_id}/run?wait=true", headers=headers)).json()
    assert run["status"] == "ok" and run["pages"] == 2 and run["found"] == 5

    # Excel: de resultaten van de opdracht en de tabel van de browser
    r = await client.get(f"{API}/jobs/{job_id}/export.xlsx", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert 'filename="Snel.xlsx"' in r.headers["content-disposition"]
    rows, _ = _xlsx_rows(r.content)
    assert rows[0][:3] == ["afbeelding", "titel", "titel link"] and rows[0][-1] == "Pagina"
    assert sorted(row[1] for row in rows[1:]) == ["Bel", "Fiets", "Helm", "Slot", "Step"]
    r = await client.post(
        f"{API}/xlsx",
        json={"name": "Mijn tabel", "columns": ["a", "b"], "rows": [["1", "2"], ["3", None]]},
        headers=headers,
    )
    assert r.status_code == 200 and 'filename="Mijn-tabel.xlsx"' in r.headers["content-disposition"]
    assert _xlsx_rows(r.content)[0] == [["a", "b"], ["1", "2"], ["3"]]


async def test_snel_niet_voor_gasten(client, settings, rt, web):
    async with maker(settings)() as session:
        await create_user(session, "gast-snel@example.nl", role="guest")
        await session.commit()
    gast = await login(client, "gast-snel@example.nl")
    r = await client.post(f"{API}/instant", json={"url": "http://shop.test/lijst"}, headers=gast)
    assert code_of(r) == "guest"
    r = await client.post(f"{API}/xlsx", json={"columns": [], "rows": []}, headers=gast)
    assert code_of(r) == "guest"
