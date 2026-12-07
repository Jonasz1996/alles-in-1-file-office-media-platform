"""Webscraper (plugin webscraper; app/scraper.py, app/scraper_extract.py, routers/webscraper.py).
De websites zijn nagebootst met een httpx.MockTransport, zoals bij Websites volgen."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select

from app import scraper as sc
from app import scraper_extract as sx
from app import websites_text as wt
from app.db import Base, get_engine
from app.main import app
from app.models import Notification, ScrapeItem, ScrapeJob
from app.plugins import catalog, runtime
from tests.factories import code_of, create_user, maker, params_of
from tests.test_photos import login

pytestmark = pytest.mark.anyio
API = "/api/v1/webscraper"

LIST = """<!doctype html><html><head><title>Fietsen</title></head><body>
<nav><a href="/">Home</a><a href="/over">Over</a></nav>
<ul class="lijst">{items}</ul>
{next}
</body></html>"""
ITEM = """<li class="product"><h2>{name}</h2><a href="/p/{id}">Bekijk</a>
<img data-src="/img/{id}.jpg" src="data:image/gif;base64,R0lG">
<span class="prijs">€ {price}</span></li>"""
DETAIL = """<html><body><div id="tekst">Beschrijving van {name}</div>
<p class="voorraad">Nog {stock} op voorraad</p></body></html>"""


def test_manifest():
    p = catalog.by_id()["webscraper"]
    assert p.builtin and p.default_on and p.migrations == ("0052",)
    assert p.tasks == ("app.scraper:loop",)
    assert p.routers == ("app.routers.webscraper:router",)
    assert [o.key for o in p.options] == ["alleen_internet"]


async def test_migratie_gelijk_aan_modellen(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "scrape_" in repr(c)] == []


def _page(products: list[tuple[int, str, str]], next_: str = "") -> str:
    items = "".join(ITEM.format(id=i, name=n, price=p) for i, n, p in products)
    link = f'<a class="volgende" href="{next_}">Volgende</a>' if next_ else ""
    return LIST.format(items=items, next=link)


# --- uithalen (zonder databank) -----------------------------------------------------------------


def test_velden_uit_html():
    html = _page([(1, "Fiets", "199,00"), (2, "Step", "49,95")], "/lijst?pagina=2")
    spec = sx.make_spec(
        "html",
        "li.product",
        [
            {"name": "naam", "selector": "h2"},
            {"name": "link", "selector": "a", "attr": "href", "key": True},
            {"name": "foto", "selector": "img", "attr": "src"},
            {"name": "prijs", "selector": "//span[contains(@class,'prijs')]", "regex": r"[\d,]+"},
            {"name": "html", "selector": "h2", "attr": "html"},
            {"name": "alles", "selector": "a", "attr": "href", "all": True},
        ],
        "a.volgende",
    )
    ex = sx.extract(html, "https://shop.test/lijst?pagina=1", spec)
    assert ex.title == "Fietsen" and ex.found == 2
    assert ex.next_url == "https://shop.test/lijst?pagina=2"
    assert ex.items[0] == {
        "naam": "Fiets",
        "link": "https://shop.test/p/1",
        "foto": "https://shop.test/img/1.jpg",
        "prijs": "199,00",
        "html": "<h2>Fiets</h2>",
        "alles": ["https://shop.test/p/1"],
    }
    # De sleutel volgt alleen de sleutelvelden: een andere prijs is hetzelfde item
    other = {**ex.items[0], "prijs": "10"}
    assert sx.item_key(other, spec.fields) == sx.item_key(ex.items[0], spec.fields)
    # Zonder item-selector: de hele pagina is één item
    whole = sx.make_spec("html", "", [{"name": "titel", "selector": "h2"}])
    assert sx.extract(html, "https://shop.test/", whole).items == [{"titel": "Fiets"}]
    # Een regex met een groep geeft de groep; leeg als hij niets vindt
    spec = sx.make_spec("html", "li", [{"name": "p", "selector": ".prijs", "regex": r"€ (\d+)"}])
    assert [i["p"] for i in sx.extract(html, "https://x.test/", spec).items] == ["199", "49"]
    srcset = '<div><img srcset="/a.jpg 1x, /b.jpg 2x"></div>'
    assert (
        sx.html_value(wt.parse_html(srcset), "src", "https://x.test/p/") == "https://x.test/a.jpg"
    )


def test_velden_uit_json():
    body = json.dumps(
        {
            "data": {
                "results": [
                    {"id": 7, "naam": "Lamp", "tags": ["a", "b"], "prijs": {"bedrag": 12.5}},
                    {"id": 8, "naam": "Stoel", "tags": [], "prijs": {"bedrag": 40}},
                ]
            },
            "links": {"next": "/api?p=2"},
        }
    )
    spec = sx.make_spec(
        "json",
        "data.results",
        [
            {"name": "id", "selector": "id", "key": True},
            {"name": "naam", "selector": "naam"},
            {"name": "tags", "selector": "tags", "all": True},
            {"name": "prijs", "selector": "prijs.bedrag"},
            {"name": "eerste", "selector": "tags.0"},
        ],
        "links.next",
    )
    ex = sx.extract(body, "https://api.test/v1", spec)
    assert ex.items == [
        {"id": "7", "naam": "Lamp", "tags": ["a", "b"], "prijs": "12.5", "eerste": "a"},
        {"id": "8", "naam": "Stoel", "tags": [], "prijs": "40", "eerste": ""},
    ]
    assert ex.next_url == "https://api.test/api?p=2"
    assert sx.json_path({"a": [{"b": 1}, {"b": 2}]}, "a.*.b") == [1, 2]
    assert sx.json_path([1, 2, 3], "-1") == [3]
    with pytest.raises(sx.SpecError) as e:
        sx.extract("<html>", "https://x.test/", spec)
    assert e.value.code == "not_json"


def test_opdracht_nakijken():
    for fields, code, about in [
        ([{"name": "a", "selector": "div >"}], "selector", "a"),
        ([{"name": "a", "regex": "(a+)+"}], "regex_slow", "a"),
        ([{"name": "a", "regex": "["}], "regex", "a"),
        ([{"name": "a"}, {"name": "A"}], "field_name", "A"),
        ([{"name": "_intern"}], "field_name", "_intern"),
        ([{"name": "a", "attr": "on click"}], "field_attr", "a"),
        ([], "no_fields", ""),
    ]:
        with pytest.raises(sx.SpecError) as e:
            sx.make_spec("html", "li", fields)
        assert (e.value.code, e.value.about) == (code, about), fields
    with pytest.raises(sx.SpecError) as e:
        sx.make_spec("html", "//li[last()]", [{"name": "a"}])
    assert (e.value.code, e.value.about) == ("selector", "item")
    with pytest.raises(sx.SpecError) as e:
        sx.make_spec("json", "data..x", [{"name": "a"}])
    assert e.value.code == "path"


def test_voorstellen():
    html = _page([(1, "Fiets", "199,00"), (2, "Step", "49,95"), (3, "Helm", "29,00")])
    got = sx.suggest(html, "html")
    assert got["items"][0] == {
        "selector": "li.product",
        "count": 3,
        "sample": got["items"][0]["sample"],
    }
    names = {f["name"]: f for f in got["fields"]}
    assert names["titel"]["selector"] == "h2"
    assert names["link"]["attr"] == "href" and names["link"]["key"]
    assert names["afbeelding"]["attr"] == "src"
    assert names["prijs"]["selector"] == "span.prijs"
    # Met deze voorstellen vindt de opdracht de drie items
    spec = sx.make_spec("html", got["items"][0]["selector"], got["fields"])
    assert len(sx.extract(html, "https://x.test/", spec).items) == 3
    table = (
        "<table><tbody><tr><th>Naam</th><th>Prijs</th></tr><tr><td>A</td><td>1</td></tr>"
        "<tr><td>B</td><td>2</td></tr><tr><td>C</td><td>3</td></tr></tbody></table>"
    )
    got = sx.suggest(table, "html")
    assert got["items"][0]["selector"] == "tbody > tr"
    assert [f["name"] for f in got["fields"]] == ["Naam", "Prijs"]
    spec = sx.make_spec("html", "tbody > tr", got["fields"])
    assert sx.extract(table, "https://x.test/", spec).items == [
        {"Naam": "A", "Prijs": "1"},
        {"Naam": "B", "Prijs": "2"},
        {"Naam": "C", "Prijs": "3"},
    ]
    got = sx.suggest(json.dumps({"items": [{"id": 1, "titel": "x"}]}), "json")
    assert got["items"][0]["selector"] == "items"
    assert [f["selector"] for f in got["fields"]] == ["id", "titel"]


# --- met de databank en de API ------------------------------------------------------------------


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
    """Een nagebootste winkel: /lijst?pagina=1 en 2 (met een link naar de volgende), /p/<id>
    (detail), /api.json, /hook (de webhook bewaart wat hij krijgt), /nummer/<n> ({page})."""
    state: dict = {
        "products": [(1, "Fiets", "199,00"), (2, "Step", "49,95"), (3, "Helm", "29,00")],
        "page2": [(4, "Bel", "5,00"), (5, "Slot", "25,00")],
        "stock": {1: 3, 2: 0, 4: 9, 5: 1},
        "hooks": [],
        "requests": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        path, q = request.url.path, request.url.params
        if path == "/lijst":
            if q.get("pagina", "1") == "1":
                body = _page(state["products"], "/lijst?pagina=2")
            else:
                body = _page(state["page2"])
            return httpx.Response(200, text=body, headers={"content-type": "text/html"})
        if path.startswith("/p/"):
            pid = int(path.removeprefix("/p/"))
            if pid not in state["stock"]:
                return httpx.Response(404)
            name = next(n for i, n, _ in [*state["products"], *state["page2"]] if i == pid)
            body = DETAIL.format(name=name, stock=state["stock"][pid])
            return httpx.Response(200, text=body, headers={"content-type": "text/html"})
        if path.startswith("/nummer/"):
            n = int(path.removeprefix("/nummer/"))
            items = [(n * 10 + k, f"Item {n}.{k}", "1,00") for k in range(2)] if n <= 3 else []
            return httpx.Response(200, text=_page(items), headers={"content-type": "text/html"})
        if path == "/api.json":
            body = {"items": [{"id": 1, "naam": "Een"}, {"id": 2, "naam": "Twee"}]}
            return httpx.Response(200, json=body)
        if path == "/geheim":
            if request.headers.get("cookie") != "sessie=abc":
                return httpx.Response(403)
            return httpx.Response(200, text=_page([(9, "Geheim", "1,00")]))
        if path == "/hook" and request.method == "POST":
            state["hooks"].append(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(404)

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(sc.httpx, "AsyncClient", client)
    return state


JOB = {
    "name": "Fietsen",
    "urls": ["http://shop.test/lijst?pagina=1"],
    "item": "li.product",
    "fields": [
        {"name": "naam", "selector": "h2"},
        {"name": "link", "selector": "a", "attr": "href", "key": True},
        {"name": "prijs", "selector": ".prijs", "regex": r"[\d,]+"},
    ],
    "next": "a.volgende",
    "max_pages": 5,
    "delay_ms": 0,
}


async def _run(client, headers, job_id: str) -> dict:
    r = await client.post(f"{API}/jobs/{job_id}/run?wait=true", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_run_nieuw_gewijzigd_verdwenen(client, admin, settings, rt, web):
    headers, _ = admin
    r = await client.post(f"{API}/jobs", json=JOB, headers=headers)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["interval_min"] is None and job["next_run_at"] is None and job["items"] == 0

    run = await _run(client, headers, job["id"])
    assert run["status"] == "ok" and run["pages"] == 2 and run["found"] == 5 and run["new"] == 5
    got = (await client.get(f"{API}/jobs/{job['id']}/items", headers=headers)).json()
    assert got["total"] == 5 and got["columns"] == ["naam", "link", "prijs"]
    assert {i["data"]["naam"] for i in got["items"]} == {"Fiets", "Step", "Helm", "Bel", "Slot"}
    # De eerste run geeft geen melding: dan is alles nieuw
    async with maker(settings)() as session:
        assert (
            await session.scalars(select(Notification).where(Notification.kind == "scrape"))
        ).all() == []

    job = (await client.get(f"{API}/jobs/{job['id']}", headers=headers)).json()
    assert job["unseen"] == 5 and job["last_status"] == "ok"
    assert (await client.post(f"{API}/jobs/{job['id']}/seen", headers=headers)).status_code == 204
    seen_at = (await client.get(f"{API}/jobs/{job['id']}", headers=headers)).json()["seen_at"]

    # De step wordt goedkoper, de helm is weg, er is een nieuwe bel
    web["products"] = [(1, "Fiets", "199,00"), (2, "Step", "39,95"), (6, "Pomp", "15,00")]
    run = await _run(client, headers, job["id"])
    assert (run["new"], run["changed"], run["gone"], run["found"]) == (1, 1, 1, 5)
    q = {"since": seen_at}
    new = (
        await client.get(
            f"{API}/jobs/{job['id']}/items", params={**q, "state": "new"}, headers=headers
        )
    ).json()
    assert [i["data"]["naam"] for i in new["items"]] == ["Pomp"] and new["items"][0]["new"]
    changed = (
        await client.get(f"{API}/jobs/{job['id']}/items?state=changed", headers=headers)
    ).json()["items"]
    assert len(changed) == 1 and changed[0]["data"]["prijs"] == "39,95"
    assert changed[0]["prev"]["prijs"] == "49,95"
    gone = (await client.get(f"{API}/jobs/{job['id']}/items?state=gone", headers=headers)).json()
    assert [i["data"]["naam"] for i in gone["items"]] == ["Helm"] and gone["items"][0]["gone"]
    current = (
        await client.get(f"{API}/jobs/{job['id']}/items?state=current", headers=headers)
    ).json()
    assert current["total"] == 5
    found = (await client.get(f"{API}/jobs/{job['id']}/items?q=pómp", headers=headers)).json()
    assert found["total"] == 1

    async with maker(settings)() as session:
        n = (await session.scalars(select(Notification).where(Notification.kind == "scrape"))).all()
        assert len(n) == 1 and n[0].params == {"name": "Fietsen", "new": 1, "changed": 0}
        assert n[0].link == f"/webscraper/{job['id']}"

    runs = (await client.get(f"{API}/jobs/{job['id']}/runs", headers=headers)).json()["items"]
    assert [r["new"] for r in runs] == [1, 5] and all(r["manual"] for r in runs)

    # Export: CSV met puntkomma (Excel), JSON met de extra velden
    r = await client.get(f"{API}/jobs/{job['id']}/export.csv", headers=headers)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    lines = r.text.lstrip("﻿").splitlines()
    assert lines[0] == "naam;link;prijs;Gevonden;Laatst gezien;Verdwenen;Pagina"
    assert len(lines) == 7 and any(line.startswith("Helm;") and ";ja;" in line for line in lines)
    r = await client.get(f"{API}/jobs/{job['id']}/export.json", headers=headers)
    rows = r.json()
    assert len(rows) == 6 and {"naam", "link", "prijs", "_found", "_gone"} <= set(rows[0])

    # Resultaten wissen, opdracht weg
    assert (
        await client.delete(f"{API}/jobs/{job['id']}/items", headers=headers)
    ).status_code == 204
    assert (await client.get(f"{API}/jobs/{job['id']}", headers=headers)).json()["items"] == 0
    assert (await client.delete(f"{API}/jobs/{job['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/jobs", headers=headers)).json() == {"items": []}


async def test_detailpaginas_webhook_en_kopteksten(client, admin, settings, rt, web):
    headers, _ = admin
    body = {
        **JOB,
        "detail_field": "link",
        "detail_fields": [
            {"name": "beschrijving", "selector": "#tekst"},
            {"name": "voorraad", "selector": "p.voorraad", "regex": r"\d+"},
        ],
        "notify": "all",
        "webhook": "http://hook.test/hook",
    }
    job = (await client.post(f"{API}/jobs", json=body, headers=headers)).json()
    run = await _run(client, headers, job["id"])
    # Product 3 (Helm) heeft geen detailpagina (404): de run lukt, met de fout erbij
    assert run["status"] == "ok" and run["error"] == "detail"
    items = (await client.get(f"{API}/jobs/{job['id']}/items", headers=headers)).json()["items"]
    by_name = {i["data"]["naam"]: i for i in items}
    assert by_name["Fiets"]["detail"] == {"beschrijving": "Beschrijving van Fiets", "voorraad": "3"}
    assert by_name["Helm"]["detail"] == {}
    assert len(web["hooks"]) == 1 and len(web["hooks"][0]["new"]) == 5
    assert web["hooks"][0]["job"]["name"] == "Fietsen"
    assert {"naam", "link", "prijs", "beschrijving"} <= set(web["hooks"][0]["new"][0])

    # Een volgende run haalt een 404 niet opnieuw op; een gewijzigd item wel
    before = len([r for r in web["requests"] if r.url.path.startswith("/p/")])
    web["products"][0] = (1, "Fiets", "189,00")
    web["stock"][1] = 2
    run = await _run(client, headers, job["id"])
    assert run["changed"] == 1 and run["error"] is None
    after = [r.url.path for r in web["requests"] if r.url.path.startswith("/p/")][before:]
    assert after == ["/p/1"]
    items = (await client.get(f"{API}/jobs/{job['id']}/items", headers=headers)).json()["items"]
    assert next(i for i in items if i["data"]["naam"] == "Fiets")["detail"]["voorraad"] == "2"
    assert len(web["hooks"]) == 2 and len(web["hooks"][1]["changed"]) == 1
    async with maker(settings)() as session:
        n = (await session.scalars(select(Notification).where(Notification.kind == "scrape"))).all()
        assert [x.params for x in n] == [{"name": "Fietsen", "new": 0, "changed": 1}]

    # Kopteksten: versleuteld bewaard, terug in GET, mee met elke aanvraag
    secret = {
        **JOB,
        "name": "Geheim",
        "urls": ["http://shop.test/geheim"],
        "headers": [{"name": "Cookie", "value": "sessie=abc"}],
        "next": "",
    }
    job = (await client.post(f"{API}/jobs", json=secret, headers=headers)).json()
    assert job["headers"] == [{"name": "Cookie", "value": "sessie=abc"}]
    async with maker(settings)() as session:
        row = await session.get(ScrapeJob, uuid.UUID(job["id"]))
        assert "sessie=abc" not in json.dumps(row.headers)
    run = await _run(client, headers, job["id"])
    assert run["status"] == "ok" and run["new"] == 1
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"headers": ""}, headers=headers)
    assert r.json()["headers"] == []
    run = await _run(client, headers, job["id"])
    assert run["status"] == "failed" and run["error"] == "status_403"


async def test_paginanummers_en_json(client, admin, rt, web):
    headers, _ = admin
    body = {
        **JOB,
        "name": "Nummers",
        "urls": ["http://shop.test/nummer/{page}"],
        "next": "",
        "max_pages": 10,
    }
    job = (await client.post(f"{API}/jobs", json=body, headers=headers)).json()
    run = await _run(client, headers, job["id"])
    # Pagina 1 tot 3 hebben items, pagina 4 is leeg: daar stopt hij
    assert run["pages"] == 4 and run["found"] == 6
    body = {
        "name": "API",
        "urls": "http://shop.test/api.json",
        "source": "json",
        "item": "items",
        "fields": [
            {"name": "id", "selector": "id", "key": True},
            {"name": "naam", "selector": "naam"},
        ],
    }
    job = (await client.post(f"{API}/jobs", json=body, headers=headers)).json()
    run = await _run(client, headers, job["id"])
    assert run["status"] == "ok" and run["found"] == 2
    # Niets gevonden: status empty, niets verdwenen
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"item": "bestaatniet"}, headers=headers)
    assert r.status_code == 200
    run = await _run(client, headers, job["id"])
    assert run["status"] == "empty" and run["gone"] == 0
    gone = (await client.get(f"{API}/jobs/{job['id']}/items?state=gone", headers=headers)).json()
    assert gone["total"] == 0


async def test_voorbeeld_feed_en_opzet(client, admin, rt, web):
    headers, _ = admin
    r = await client.post(
        f"{API}/preview", json={"url": "http://shop.test/lijst?pagina=1"}, headers=headers
    )
    got = r.json()
    assert got["error"] is None and got["kind"] == "html" and got["items"] == []
    assert got["suggestions"]["items"][0]["selector"] == "li.product"
    fields = got["suggestions"]["fields"]
    r = await client.post(
        f"{API}/preview",
        json={
            "url": "http://shop.test/lijst?pagina=1",
            "item": "li.product",
            "fields": fields,
            "next": "a.volgende",
            "detail_field": "link",
            "detail_fields": [{"name": "voorraad", "selector": ".voorraad"}],
            "suggest": False,
        },
        headers=headers,
    )
    got = r.json()
    assert got["count"] == 3 and got["next_url"] == "http://shop.test/lijst?pagina=2"
    assert got["items"][0]["titel"] == "Fiets" and got["suggestions"] is None
    assert got["detail"] == {"voorraad": "Nog 3 op voorraad"}
    r = await client.post(f"{API}/preview", json={"url": "http://shop.test/weg"}, headers=headers)
    assert r.json()["error"] == "status_404"

    # Feed: zonder sleutel niets, met de sleutel RSS en JSON Feed
    job = (await client.post(f"{API}/jobs", json=JOB, headers=headers)).json()
    await _run(client, headers, job["id"])
    assert (await client.get(f"{API}/jobs/{job['id']}/feed", headers=headers)).json() == {
        "key": None
    }
    assert (await client.get(f"{API}/feed/{job['id']}.xml?key=x")).status_code == 404
    key = (await client.post(f"{API}/jobs/{job['id']}/feed", headers=headers)).json()["key"]
    r = await client.get(f"{API}/feed/{job['id']}.xml", params={"key": key})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/rss+xml")
    assert "<title>Fiets</title>" in r.text and "<link>http://shop.test/p/1</link>" in r.text
    r = await client.get(f"{API}/feed/{job['id']}.json", params={"key": key})
    feed = r.json()
    assert feed["version"].endswith("1.1") and len(feed["items"]) == 5
    assert feed["items"][0]["_fields"]["naam"] and feed["items"][0]["url"].startswith("http")
    assert (
        await client.get(f"{API}/feed/{job['id']}.xml", params={"key": key + "x"})
    ).status_code == 404
    assert (await client.delete(f"{API}/jobs/{job['id']}/feed", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/feed/{job['id']}.xml", params={"key": key})).status_code == 404

    # Opzet exporteren en weer overnemen (gepauzeerd); een kopie
    r = await client.get(f"{API}/definitions", headers=headers)
    defs = r.json()
    assert defs["webscraper"] == 1 and defs["jobs"][0]["item"] == "li.product"
    defs["jobs"].append(
        {"name": "Kapot", "urls": ["http://x.test"], "fields": [{"name": "a", "regex": "("}]}
    )
    r = await client.post(f"{API}/definitions", json=defs, headers=headers)
    assert r.json() == {"added": 1, "errors": [{"name": "Kapot", "code": "regex"}]}
    r = await client.post(f"{API}/jobs/{job['id']}/copy", headers=headers)
    assert r.status_code == 201 and r.json()["name"] == "Fietsen (kopie)" and r.json()["paused"]
    jobs = (await client.get(f"{API}/jobs", headers=headers)).json()["items"]
    assert [j["name"] for j in jobs] == ["Fietsen", "Fietsen", "Fietsen (kopie)"]
    assert sum(1 for j in jobs if j["paused"]) == 2


async def test_fouten_en_gasten(client, admin, settings, rt, web):
    headers, _ = admin
    for change, code, about in [
        ({"urls": ["ftp://x.test"]}, "webscraper_url", "ftp://x.test"),
        ({"urls": []}, "webscraper_urls", None),
        ({"item": "div >"}, "webscraper_selector", "items"),
        ({"fields": [{"name": "p", "regex": r"(\w+\s?)*"}]}, "webscraper_regex_slow", "p"),
        ({"headers": "Host: x"}, "webscraper_headers", "Host"),
        ({"detail_field": "bestaatniet"}, "webscraper_detail_field", "bestaatniet"),
        ({"webhook": "mailto:x"}, "webscraper_webhook", None),
    ]:
        r = await client.post(f"{API}/jobs", json={**JOB, **change}, headers=headers)
        assert r.status_code == 422 and code_of(r) == code, (change, r.text)
        if about is not None:
            assert params_of(r) == {"about": about}
    job = (await client.post(f"{API}/jobs", json=JOB, headers=headers)).json()
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"next": "//a[last()]"}, headers=headers)
    assert code_of(r) == "webscraper_selector" and params_of(r) == {"about": "volgende pagina"}
    # Een run die al loopt: 409
    async with maker(settings)() as session:
        row = await session.get(ScrapeJob, uuid.UUID(job["id"]))
        assert await sc.begin(session, row, manual=True) is not None
    r = await client.post(f"{API}/jobs/{job['id']}/run", headers=headers)
    assert r.status_code == 409 and code_of(r) == "webscraper_running"

    async with maker(settings)() as session:
        await create_user(session, "gast@example.nl", role="guest")
        await create_user(session, "ander@example.nl")
        await session.commit()
    gast = await login(client, "gast@example.nl")
    assert code_of(await client.get(f"{API}/jobs", headers=gast)) == "guest"
    ander = await login(client, "ander@example.nl")
    assert (await client.get(f"{API}/jobs", headers=ander)).json() == {"items": []}
    r = await client.get(f"{API}/jobs/{job['id']}", headers=ander)
    assert r.status_code == 404 and code_of(r) == "not_found"


async def test_ronde_met_interval(client, admin, settings, rt, web):
    headers, _ = admin
    job = (
        await client.post(f"{API}/jobs", json={**JOB, "interval_min": 60}, headers=headers)
    ).json()
    assert job["interval_min"] == 60 and job["next_run_at"]
    assert await sc.run_round(settings) == 1
    # Nu niet meer aan de beurt: een uur later pas
    assert await sc.run_round(settings) == 0
    job = (await client.get(f"{API}/jobs/{job['id']}", headers=headers)).json()
    assert job["items"] == 5 and job["last_status"] == "ok" and not job["running"]
    # Gepauzeerd of zonder interval: nooit vanzelf
    async with maker(settings)() as session:
        row = await session.get(ScrapeJob, uuid.UUID(job["id"]))
        row.next_run_at = sc.now()
        row.paused = True
        await session.commit()
    assert await sc.run_round(settings) == 0
    # Hoogstens 'keep' items: de oudste (langst niet gezien) gaan weg
    r = await client.patch(
        f"{API}/jobs/{job['id']}", json={"keep": 10, "paused": False}, headers=headers
    )
    assert r.json()["keep"] == 10
    web["products"] = [(10 + i, f"Nieuw {i}", "1,00") for i in range(8)]
    await _run(client, headers, job["id"])
    async with maker(settings)() as session:
        names = {
            i.data["naam"]
            for i in (
                await session.scalars(
                    select(ScrapeItem).where(ScrapeItem.job_id == uuid.UUID(job["id"]))
                )
            ).all()
        }
    assert len(names) == 10 and "Fiets" not in names and "Bel" in names
