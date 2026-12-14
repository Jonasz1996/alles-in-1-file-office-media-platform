"""Websites volgen (plugin websites; app/websites.py, app/websites_text.py, routers/websites.py).
De websites zijn nagebootst met een httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app import websites as ws
from app import websites_text as wt
from app.main import app
from app.models import Notification, WebSnapshot, WebWatch
from app.plugins import catalog, runtime
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/websites"
COMPAT = "/websites/api/v1"

PAGE = """<!doctype html><html><head><title>Winkel</title><style>.x{}</style>
<script>var t = Date.now();</script></head><body>
<nav>Menu</nav><div id="prijs" class="prijs groot"><span>Prijs: </span><b>{prijs}</b></div>
<ul><li>Een<li>Twee</ul><p>Bijgewerkt om {uur}</p></body></html>"""


def test_manifest():
    p = catalog.by_id()["websites"]
    assert p.builtin and p.default_on and p.migrations == ("0046",)
    assert p.tasks == ("app.websites:loop",)
    assert "app.routers.websites:compat_router" in p.routers


def test_tekst_en_filters():
    html = PAGE.replace("{prijs}", "10 euro").replace("{uur}", "12:00")
    page = wt.to_text(html, "text/html; charset=utf-8")
    assert page.title == "Winkel"
    assert page.text.split("\n") == ["Menu", "Prijs: 10 euro", "Een", "Twee", "Bijgewerkt om 12:00"]
    assert "Date.now" not in page.text
    for flt in (
        "#prijs",
        "div.prijs",
        "div.prijs.groot > b",
        "//div[@id='prijs']",
        "//*[contains(@class,'groot')]/b",
        "/html/body/div[1]",
        "xpath://ul/li[2]",
    ):
        got = wt.to_text(html, "text/html", flt)
        assert got.matched, flt
    assert wt.to_text(html, "text/html", "#prijs b").text == "10 euro"
    assert wt.to_text(html, "text/html", "//ul/li[2]").text == "Twee"
    assert not wt.to_text(html, "text/html", "#bestaatniet").matched
    with pytest.raises(wt.FilterError):
        wt.compile_filter("//div[position()>2]")
    with pytest.raises(wt.FilterError):
        wt.compile_filter("div >")
    # JSON: sleutels gesorteerd, zodat de volgorde geen verschil geeft
    assert (
        wt.to_text('{"b":1,"a":2}', "application/json").text
        == wt.to_text('{"a":2,"b":1}', "application/json").text
    )
    assert wt.drop_ignored("a\nBijgewerkt om 12\nb", "bijgewerkt") == "a\nb"


def test_diff():
    old = "\n".join(f"regel {i}" for i in range(20))
    new = old.replace("regel 10", "regel tien") + "\nnieuw"
    d = wt.diff(old, new)
    assert d["added"] == 2 and d["removed"] == 1
    kinds = [x["t"] for x in d["lines"]]
    assert kinds[0] == "skip" and "del" in kinds and kinds[-1] == "add"
    assert wt.diff("a\nb", "a\nb")["lines"] == []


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
    """Nagebootste websites: /winkel (HTML met prijs en uur), /data.json, /groot, /pdf."""
    state = {"prijs": "10 euro", "uur": "12:00", "requests": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        # ws.httpx is de httpx-module zelf: de nep vangt dus ook de clients van andere plugins die
        # met de runtime meestarten (weer haalt zijn bronnen op). Die tellen niet mee, anders
        # hangt de teller af van wanneer hun lus net draait.
        if request.url.host != "shop.test":
            return httpx.Response(404)
        state["requests"] += 1
        if request.url.path == "/winkel":
            body = PAGE.replace("{prijs}", state["prijs"]).replace("{uur}", state["uur"])
            return httpx.Response(200, text=body, headers={"content-type": "text/html"})
        if request.url.path == "/oud":
            return httpx.Response(301, headers={"location": "http://shop.test/winkel"})
        if request.url.path == "/pdf":
            return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(ws.httpx, "AsyncClient", client)
    return state


async def test_volgen_wijziging_melding(client, admin, settings, rt, web):
    headers, _ = admin
    body = {"url": "http://shop.test/winkel", "tag": "Winkels", "ignore": "Bijgewerkt"}
    r = await client.post(API, json=body, headers=headers)
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["title"] == "Winkel" and w["last_error"] is None and w["interval_min"] == 60
    assert w["changes"] == 0 and not w["unseen"]

    # Alleen het uur verandert: genegeerd, geen nieuwe snapshot
    web["uur"] = "13:00"
    w = (await client.post(f"{API}/{w['id']}/check", headers=headers)).json()
    assert w["changes"] == 0

    # De prijs verandert: snapshot, ongezien, melding
    web["prijs"] = "8 euro"
    w = (await client.post(f"{API}/{w['id']}/check", headers=headers)).json()
    assert w["changes"] == 1 and w["unseen"] and w["last_changed_at"]
    d = (await client.get(f"{API}/{w['id']}/diff", headers=headers)).json()
    assert d["added"] == 1 and d["removed"] == 1
    assert {"t": "add", "text": "Prijs: 8 euro"} in d["lines"]
    assert {"t": "del", "text": "Prijs: 10 euro"} in d["lines"]
    async with maker(settings)() as session:
        n = (
            await session.scalars(select(Notification).where(Notification.kind == "website"))
        ).all()
        assert len(n) == 1 and n[0].params["title"] == "Winkel"
        assert n[0].link == f"/websites/edit/{w['id']}"

    snaps = (await client.get(f"{API}/{w['id']}/snapshots", headers=headers)).json()["items"]
    assert len(snaps) == 2
    one = (await client.get(f"{API}/{w['id']}/snapshots/{snaps[1]['id']}", headers=headers)).json()
    assert "Prijs: 10 euro" in one["text"] and "Bijgewerkt" not in one["text"]
    d = await client.get(
        f"{API}/{w['id']}/diff?from={snaps[1]['id']}&to={snaps[0]['id']}", headers=headers
    )
    assert d.json()["added"] == 1

    assert (await client.post(f"{API}/{w['id']}/seen", headers=headers)).status_code == 204
    state = (await client.get(API, headers=headers)).json()
    assert state["tags"] == ["Winkels"] and not state["items"][0]["unseen"]

    # Wijzigen, pauzeren, filter
    r = await client.patch(
        f"{API}/{w['id']}", json={"filter": "#prijs b", "paused": True}, headers=headers
    )
    assert r.status_code == 200 and r.json()["paused"] and r.json()["filter"] == "#prijs b"
    r = await client.patch(f"{API}/{w['id']}", json={"filter": "//a[last()]"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "websites_filter"

    # Weg, met de snapshots
    assert (await client.delete(f"{API}/{w['id']}", headers=headers)).status_code == 204
    async with maker(settings)() as session:
        assert (await session.scalars(select(WebSnapshot))).all() == []


async def test_fouten(client, admin, rt, web):
    headers, _ = admin
    r = await client.post(API, json={"url": "ftp://iets.test/x"}, headers=headers)
    assert r.status_code == 422
    w = (await client.post(API, json={"url": "http://shop.test/weg"}, headers=headers)).json()
    assert w["last_error"] == "status_404"
    w = (await client.post(API, json={"url": "http://shop.test/pdf"}, headers=headers)).json()
    assert w["last_error"] == "kind"
    w = (
        await client.post(
            API, json={"url": "http://shop.test/winkel", "filter": "#niets"}, headers=headers
        )
    ).json()
    assert w["last_error"] == "filter_empty"
    # Doorverwijzing wordt gevolgd
    w = (await client.post(API, json={"url": "http://shop.test/oud"}, headers=headers)).json()
    assert w["last_error"] is None and w["title"] == "Winkel"
    # Voorbeeld zonder bewaren
    r = await client.post(
        f"{API}/test", json={"url": "http://shop.test/winkel", "filter": "#prijs"}, headers=headers
    )
    assert r.json()["text"] == "Prijs: 10 euro" and r.json()["error"] is None


async def test_ronde_claimt_een_keer(client, admin, settings, rt, web):
    headers, _ = admin
    w = (await client.post(API, json={"url": "http://shop.test/winkel"}, headers=headers)).json()
    async with maker(settings)() as session:
        row = await session.get(WebWatch, __import__("uuid").UUID(w["id"]))
        row.next_check_at = ws.now()
        await session.commit()
    before = web["requests"]
    assert await ws.run_round(settings) == 1
    assert web["requests"] == before + 1
    assert await ws.run_round(settings) == 0  # pas over 60 minuten weer


async def test_chrome_extensie(client, admin, rt, web):
    """De extensie van changedetection.io: systeminfo, tags, watch toevoegen, met x-api-key."""
    headers, _ = admin
    key = (await client.get(f"{API}/key", headers=headers)).json()["key"]
    assert key == (await client.get(f"{API}/key", headers=headers)).json()["key"]

    r = await client.options(
        f"{COMPAT}/watch",
        headers={"Origin": "chrome-extension://kefcf", "Access-Control-Request-Method": "POST"},
    )
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "*"
    assert "x-api-key" in r.headers["access-control-allow-headers"]

    assert (await client.get(f"{COMPAT}/systeminfo")).status_code == 403
    assert (
        await client.get(f"{COMPAT}/systeminfo", headers={"x-api-key": "fout"})
    ).status_code == 403
    r = await client.get(f"{COMPAT}/systeminfo", headers={"x-api-key": key})
    assert r.status_code == 200 and r.json()["processors"][0]["name"] == "text_json_diff"
    assert r.headers["access-control-allow-origin"] == "*"

    body = {"url": "http://shop.test/winkel", "tag": "Winkels", "include_filters": ["//b"]}
    r = await client.post(
        f"{COMPAT}/watch?from_extension_v=0.3.2", json=body, headers={"x-api-key": key}
    )
    assert r.status_code == 201, r.text
    uid = r.json()["uuid"]
    tags = (await client.get(f"{COMPAT}/tags", headers={"x-api-key": key})).json()
    assert [t["title"] for t in tags.values()] == ["Winkels"]
    listed = (await client.get(f"{COMPAT}/watch", headers={"x-api-key": key})).json()
    assert listed[uid]["url"] == "http://shop.test/winkel"
    mine = (await client.get(API, headers=headers)).json()["items"]
    assert mine[0]["filter"] == "//b" and mine[0]["tag"] == "Winkels"

    r = await client.post(
        f"{COMPAT}/watch",
        json={"url": "http://x.test", "processor": "restock_diff"},
        headers={"x-api-key": key},
    )
    assert r.status_code == 400

    # Nieuwe sleutel: de oude werkt niet meer
    new = (await client.post(f"{API}/key", headers=headers)).json()["key"]
    assert new != key
    assert (await client.get(f"{COMPAT}/tags", headers={"x-api-key": key})).status_code == 403


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    assert (await client.get(API, headers=headers)).status_code == 200
    r = await client.post("/api/v1/admin/plugins/websites/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(API, headers=headers)).status_code == 404
    assert "websites" not in rt.tasks
