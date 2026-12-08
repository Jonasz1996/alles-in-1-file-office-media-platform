"""Meldingen op je telefoon (plugin ntfy; app/ntfy.py, routers/ntfy.py, docs/ntfy.md)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app import notify, ntfy
from app.main import app
from app.models import Notification, User
from app.plugins import catalog, runtime
from app.routers import ntfy as ntfy_router
from tests.conftest import ADMIN
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/ntfy"
ADMIN_PLUGINS = "/api/v1/admin/plugins"


def test_manifest():
    p = catalog.by_id()["ntfy"]
    assert p.builtin and p.default_on and not p.tasks
    assert "app.routers.ntfy:stream_router" in p.routers


def test_tekst_zoals_de_web_app():
    assert ntfy.text("share", {"by": "Eva", "name": "Vakantie"}) == (
        "share",
        "Eva deelde “Vakantie” met je",
    )
    key, body = ntfy.text("task", {"task": "upscale", "state": "failed", "title": "X"}, "en")
    assert key == "task.failed" and body == "Upscaling failed: “X”"
    key, body = ntfy.text("request", {"state": "declined", "title": "Y", "reason": "dubbel"})
    assert body == "Je verzoek “Y” is afgewezen (dubbel)"
    assert ntfy.text("insight", {"name": "CPU", "node": "media2", "value": "95%"})[1] == (
        "Inzichten: CPU op media2 (95%)"
    )
    assert ntfy.text("iets-nieuws", None) == ("unknown", "Melding")
    assert ntfy.lang_of("en-GB") == "en" and ntfy.lang_of(None) == "nl"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _me(settings) -> User:
    async with maker(settings)() as session:
        return await session.scalar(select(User).where(User.email == ADMIN["email"]))


async def test_aanzetten_poll_en_nieuw_onderwerp(client, admin, settings, rt):
    headers, _ = admin
    assert (await client.get(API, headers=headers)).json() == {"topic": None, "server": None}
    topic = (await client.post(API, json={}, headers=headers)).json()["topic"]
    assert topic.startswith("p") and len(topic) == 33
    assert (await client.post(API, json={}, headers=headers)).json()["topic"] == topic

    me = await _me(settings)
    async with maker(settings)() as session:
        await notify.add(session, [me.id], "share", {"by": "Eva", "name": "Foto's"}, "/f/1")
    r = await client.get(f"/ntfy/{topic}/json?poll=1")
    assert r.status_code == 200
    [msg] = [json.loads(line) for line in r.text.splitlines()]
    assert msg["event"] == "message" and msg["topic"] == topic
    assert msg["message"] == "Eva deelde “Foto's” met je"
    assert msg["click"] == "http://test/f/1" and msg["tags"] == ["link"]

    # since=<id>: alleen wat erna kwam
    r = await client.get(f"/ntfy/{topic}/json?poll=1&since={msg['id']}")
    assert r.text == ""
    r = await client.get(f"/ntfy/{topic}/raw?poll=1")
    assert r.text == "Eva deelde “Foto's” met je\n"

    assert (
        await client.get("/ntfy/pverkeerd00000000000000000000000/json?poll=1")
    ).status_code == 404
    assert (await client.get(f"/ntfy/{topic}/ws")).status_code == 404

    nieuw = (await client.post(API, json={"renew": True}, headers=headers)).json()["topic"]
    assert nieuw != topic
    assert (await client.get(f"/ntfy/{topic}/json?poll=1")).status_code == 404
    assert (await client.get(f"/ntfy/{nieuw}/json?poll=1")).status_code == 200

    assert (await client.delete(API, headers=headers)).status_code == 204
    assert (await client.get(f"/ntfy/{nieuw}/json?poll=1")).status_code == 404


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    topic = (await client.post(API, json={}, headers=headers)).json()["topic"]
    r = await client.post(f"{ADMIN_PLUGINS}/ntfy/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(API, headers=headers)).status_code == 404
    assert (await client.get(f"/ntfy/{topic}/json?poll=1")).status_code != 200
    await client.post(f"{ADMIN_PLUGINS}/ntfy/enable", headers=headers)
    assert (await client.get(API, headers=headers)).json() == {"topic": topic, "server": None}


async def test_stroom_open_en_nieuwe_melding(client, admin, settings, monkeypatch):
    monkeypatch.setattr(ntfy_router, "POLL", 0.05)
    me = await _me(settings)
    gen = ntfy_router._stream(
        settings, me.id, "pabc", "nl", "https://x", "sse", datetime.now(UTC), False
    )
    first = await anext(gen)
    assert first.startswith("event: open\ndata: ")

    async def later():
        await asyncio.sleep(0.1)
        async with maker(settings)() as session:
            await notify.add(session, [me.id], "backup", {"state": "failed"})

    task = asyncio.create_task(later())
    line = await asyncio.wait_for(anext(gen), 5)
    await task
    await gen.aclose()
    data = json.loads(line.removeprefix("data: "))
    assert data["message"] == "Reservekopie mislukt" and data["priority"] == 4


async def test_ook_naar_eigen_ntfy_server(client, admin, settings, rt, monkeypatch):
    """Met een eigen ntfy-server (bv. die van het relaycluster) gaat elke melding er ook naartoe,
    op het onderwerp van wie het aanzette, met het token om te sturen."""
    import httpx

    from app import plugins

    headers, _ = admin
    sent: list[tuple[str, dict, dict]] = []

    async def post(self, url, json=None, headers=None, **kw):
        sent.append((url, json, headers))
        return httpx.Response(200, request=httpx.Request("POST", url))

    values = {
        "server": "http://192.168.10.200",
        "token": "tk_geheim",
        "public_url": "https://ntfy.voorbeeld.be",
        "platform_url": "https://media.voorbeeld.be",
    }
    r = await client.put(f"{ADMIN_PLUGINS}/ntfy/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text
    topic = (await client.post(API, json={}, headers=headers)).json()
    assert topic["server"] == "https://ntfy.voorbeeld.be"

    me = await _me(settings)
    # Pas nu: de testclient is zelf een httpx.AsyncClient
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    async with maker(settings)() as session:
        await plugins.read(session, fresh=True)
        await notify.add(session, [me.id], "share", {"by": "Eva", "name": "X"}, "/f/1")
    await asyncio.gather(*notify._after)
    [(url, body, hdrs)] = sent
    assert url == "http://192.168.10.200" and hdrs == {"Authorization": "Bearer tk_geheim"}
    assert body["topic"] == topic["topic"] and body["message"] == "Eva deelde “X” met je"
    assert body["click"] == "https://media.voorbeeld.be/f/1"


async def test_testmelding_en_het_adres_zonder_pad(client, admin, settings, rt):
    """Bugfixronde 8/12 punt 16: een testmelding, en het onderwerp ook aan de wortel
    (/<topic>/json), want een link ntfy://<host>/<topic> (de QR-code) kan geen pad hebben."""
    headers, _ = admin
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ntfy_off"
    topic = (await client.post(API, json={}, headers=headers)).json()["topic"]
    assert (await client.post(f"{API}/test", headers=headers)).status_code == 204

    for path in (f"/{topic}/json?poll=1", f"/ntfy/{topic}/json?poll=1"):
        r = await client.get(path)
        assert r.status_code == 200, path
        [msg] = [json.loads(line) for line in r.text.splitlines()]
        assert msg["message"] == "Testmelding: je meldingen komen aan"
        assert msg["tags"] == ["bell"] and msg["click"] == "http://test/account"
    # Alleen een onderwerp van het platform: andere paden aan de wortel blijven van de web-app
    r = await client.get("/p0000/json")
    assert "ndjson" not in r.headers.get("content-type", "")
    r = await client.get(f"/{topic}/ws")
    assert r.status_code == 404


async def test_geslaagde_reservekopie_stil(client, admin, settings, rt, monkeypatch):
    """Bugfixronde 8/12 punt 9: "Reservekopie gelukt" kwam als push (soms 3× op enkele
    minuten). Een geslaagde reservekopie blijft in het belletje, maar gaat niet naar de telefoon
    (ingebouwd of eigen ntfy-server) en niet per mail; een mislukte wel."""
    import httpx

    headers, _ = admin
    sent: list[dict] = []

    async def post(self, url, json=None, headers=None, **kw):
        sent.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url))

    values = {"server": "http://192.168.10.200"}
    r = await client.put(f"{ADMIN_PLUGINS}/ntfy/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text
    topic = (await client.post(API, json={}, headers=headers)).json()["topic"]
    me = await _me(settings)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    async with maker(settings)() as session:
        await notify.add(session, [me.id], "backup", {"state": "done", "where": "x.dump"})
        await notify.add(session, [me.id], "backup", {"state": "failed", "where": ""})
    await asyncio.gather(*notify._after)
    assert [m["message"] for m in sent] == ["Reservekopie mislukt"]
    monkeypatch.undo()

    r = await client.get(f"/ntfy/{topic}/json?poll=1")
    assert [json.loads(line)["message"] for line in r.text.splitlines()] == ["Reservekopie mislukt"]
    # In het belletje staan ze allebei
    async with maker(settings)() as session:
        kinds = (await session.execute(select(Notification.params))).scalars().all()
    assert {k.get("state") for k in kinds} >= {"done", "failed"}
    assert notify.quiet("backup", {"state": "done"}) and not notify.quiet(
        "backup", {"state": "failed"}
    )
    assert not notify.quiet("share", {})
