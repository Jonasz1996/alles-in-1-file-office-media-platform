"""ntfy-client (plugin ntfy-client; app/ntfy_client.py, routers/ntfy_client.py). De ntfy-server
is nagebootst met een httpx.MockTransport."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import select

from app import ntfy_client as nc
from app.main import app
from app.models import Setting
from app.plugins import catalog, runtime
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/ntfy-client"
SERVER = "http://192.168.105.172:8093"


def test_manifest():
    p = catalog.by_id()["ntfy-client"]
    assert p.builtin and p.default_on and p.migrations == ("0045",)
    assert p.tasks == ("app.ntfy_client:loop",)


def test_alleen_berichten():
    assert nc.parse('{"id":"a1","event":"message","time":1,"message":"x"}')["id"] == "a1"
    assert nc.parse('{"id":"a2","event":"keepalive","time":1}') is None
    assert nc.parse("geen json") is None


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def ntfy(monkeypatch):
    """Een nagebootste ntfy-server met één topic jonas-alerts (login beheer / geheim)."""
    seen: dict[str, list] = {"requests": [], "published": []}
    berichten = [
        {"id": "m1", "time": 1765000000, "event": "message", "topic": "jonas-alerts",
         "title": "Back-up", "message": "Back-up gelukt", "priority": 3, "tags": ["package"]},
        {"id": "m2", "time": 1765000100, "event": "message", "topic": "jonas-alerts",
         "message": "Schijf bijna vol", "priority": 5},
    ]  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        seen["requests"].append(request)
        if request.url.path == "/v1/health":
            return httpx.Response(200, json={"healthy": True})
        if request.headers.get("Authorization") != "Basic YmVoZWVyOmdlaGVpbQ==":
            return httpx.Response(401)
        if request.method == "POST":
            seen["published"].append(json.loads(request.content))
            return httpx.Response(200, json={"id": "x"})
        since = request.url.params.get("since")
        ids = [b["id"] for b in berichten]
        start = ids.index(since) + 1 if since in ids else 0
        body = "\n".join(json.dumps(b) for b in berichten[start:])
        return httpx.Response(200, text=body + "\n" if body else "")

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(nc.httpx, "AsyncClient", client)
    seen["berichten"] = berichten
    return seen


async def test_server_topic_lezen_wissen_sturen(client, admin, settings, rt, ntfy):
    headers, _ = admin
    body = {"name": "Thuis", "url": SERVER, "username": "beheer", "password": "geheim"}
    r = await client.post(f"{API}/servers", json=body, headers=headers)
    assert r.status_code == 201, r.text
    server = r.json()
    assert server["auth"] == "login" and "password" not in server
    async with maker(settings)() as session:
        row = await session.scalar(select(Setting).where(Setting.key == nc.KEY))
        assert "geheim" not in json.dumps(row.value)

    r = await client.post(
        f"{API}/subs", json={"server_id": server["id"], "topic": "jonas-alerts"}, headers=headers
    )
    assert r.status_code == 201, r.text
    sub = r.json()
    state = (await client.get(API, headers=headers)).json()
    assert state["unread"] == {sub["id"]: 2}
    items = (await client.get(f"{API}/messages", headers=headers)).json()["items"]
    assert [m["message"] for m in items] == ["Schijf bijna vol", "Back-up gelukt"]
    assert items[1]["title"] == "Back-up" and items[1]["tags"] == ["package"]

    # Nog eens ophalen: since = het laatste bericht, geen dubbels; een nieuw bericht komt erbij
    ntfy["berichten"].append(
        {"id": "m3", "time": 1765000200, "event": "message", "message": "Nieuw"}
    )
    r = await client.post(f"{API}/refresh", headers=headers)
    assert r.json() == {"new": 1, "errors": {}}
    assert ntfy["requests"][-1].url.params["since"] == "m2"

    # Gelezen, wissen
    r = await client.post(f"{API}/read", json={"ids": [items[0]["id"]]}, headers=headers)
    assert r.status_code == 204
    assert (await client.get(API, headers=headers)).json()["unread"] == {sub["id"]: 2}
    assert (
        await client.post(f"{API}/read", json={"all": True}, headers=headers)
    ).status_code == 204
    assert (await client.get(API, headers=headers)).json()["unread"] == {}
    r = await client.delete(f"{API}/messages/{items[1]['id']}", headers=headers)
    assert r.status_code == 204
    items = (await client.get(f"{API}/messages", headers=headers)).json()["items"]
    assert [m["message"] for m in items] == ["Nieuw", "Schijf bijna vol"]

    # Sturen
    r = await client.post(
        f"{API}/subs/{sub['id']}/send", json={"message": "Hallo", "title": "Test"}, headers=headers
    )
    assert r.status_code == 204
    assert ntfy["published"] == [
        {"topic": "jonas-alerts", "message": "Hallo", "priority": 3, "title": "Test"}
    ]

    # Een tweede server, dan de eerste weg: abonnement en berichten mee weg
    r = await client.post(f"{API}/servers", json={"url": "http://relay.lan"}, headers=headers)
    assert r.status_code == 201 and r.json()["auth"] == "none"
    assert (
        await client.delete(f"{API}/servers/{server['id']}", headers=headers)
    ).status_code == 204
    state = (await client.get(API, headers=headers)).json()
    assert len(state["servers"]) == 1 and state["subs"] == []
    assert (await client.get(f"{API}/messages", headers=headers)).json()["items"] == []


async def test_fout_wachtwoord_en_topic(client, admin, rt, ntfy):
    headers, _ = admin
    body = {"url": SERVER, "username": "beheer", "password": "fout"}
    server = (await client.post(f"{API}/servers", json=body, headers=headers)).json()
    r = await client.post(
        f"{API}/subs", json={"server_id": server["id"], "topic": "a/b"}, headers=headers
    )
    assert r.status_code == 422
    r = await client.post(
        f"{API}/subs", json={"server_id": server["id"], "topic": "jonas-alerts"}, headers=headers
    )
    sub = r.json()
    r = await client.post(f"{API}/refresh", headers=headers)
    assert r.json() == {"new": 0, "errors": {sub["id"]: "auth"}}


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    assert (await client.get(API, headers=headers)).status_code == 200
    r = await client.post("/api/v1/admin/plugins/ntfy-client/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(API, headers=headers)).status_code == 404
    assert "ntfy-client" not in rt.tasks


async def test_ingebouwde_server_en_minimumprioriteit(client, admin, settings, rt):
    """Bugfixronde 8/12: Meldingen op je telefoon aanzetten zet de ingebouwde server in
    Pushmeldingen (punt 16, alleen lezen, zonder HTTP); per topic een minimumprioriteit
    (punt 15): eronder komt een bericht binnen als gelezen."""
    from app import notify
    from app.models import User
    from tests.conftest import ADMIN

    headers, _ = admin
    topic = (
        await client.post(
            "/api/v1/ntfy", json={"origin": "https://media.voorbeeld.be"}, headers=headers
        )
    ).json()["topic"]
    state = (await client.get(API, headers=headers)).json()
    [server] = state["servers"]
    assert server["builtin"] and server["url"] == "https://media.voorbeeld.be"
    [sub] = state["subs"]
    assert sub["topic"] == topic and sub["server_id"] == server["id"]

    async with maker(settings)() as session:
        me = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        await notify.add(session, [me.id], "share", {"by": "Eva", "name": "X"}, "/f/1")
        await notify.add(session, [me.id], "backup", {"state": "done"})  # stil: niet hier
    r = await client.post(f"{API}/refresh", headers=headers)
    assert r.json() == {"new": 1, "errors": {}}
    [item] = (await client.get(f"{API}/messages", headers=headers)).json()["items"]
    assert item["message"] == "Eva deelde “X” met je"
    assert item["click"] == "https://media.voorbeeld.be/f/1" and not item["read"]

    # Minimumprioriteit 4: een gewone melding (3) komt binnen als gelezen, een nieuwe
    # aanmelding (4) niet
    r = await client.patch(f"{API}/subs/{sub['id']}", json={"min_priority": 4}, headers=headers)
    assert r.status_code == 200 and r.json()["min_priority"] == 4
    assert (
        await client.patch(f"{API}/subs/{sub['id']}", json={"min_priority": 6}, headers=headers)
    ).status_code == 422
    await client.post(f"{API}/read", json={"all": True}, headers=headers)
    async with maker(settings)() as session:
        await notify.add(session, [me.id], "share", {"by": "Eva", "name": "Y"}, "/f/2")
        await notify.add(session, [me.id], "new_device", {"device": "Firefox"})
    assert (await client.post(f"{API}/refresh", headers=headers)).json()["new"] == 2
    assert (await client.get(API, headers=headers)).json()["unread"] == {sub["id"]: 1}
    # Dempen blijft nu ook bewaard (de geladen waarde werd ter plekke gewijzigd)
    await client.patch(f"{API}/subs/{sub['id']}", json={"muted": True}, headers=headers)
    [stored] = (await client.get(API, headers=headers)).json()["subs"]
    assert stored["muted"] is True and stored["min_priority"] == 4

    # Alleen lezen: niet wijzigen, niet sturen, geen tweede topic erop
    r = await client.put(f"{API}/servers/{server['id']}", json={"url": SERVER}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ntfy_builtin"
    r = await client.post(f"{API}/subs/{sub['id']}/send", json={"message": "x"}, headers=headers)
    assert r.status_code == 409
    r = await client.post(
        f"{API}/subs", json={"server_id": server["id"], "topic": "iets"}, headers=headers
    )
    assert r.status_code == 409

    # Een nieuw geheim adres: hetzelfde abonnement, met het nieuwe onderwerp
    nieuw = (await client.post("/api/v1/ntfy", json={"renew": True}, headers=headers)).json()
    [sub2] = (await client.get(API, headers=headers)).json()["subs"]
    assert sub2["id"] == sub["id"] and sub2["topic"] == nieuw["topic"]
    assert (await client.post(f"{API}/refresh", headers=headers)).json()["errors"] == {}

    # Uitzetten: de ingebouwde server weg, met zijn berichten
    assert (await client.delete("/api/v1/ntfy", headers=headers)).status_code == 204
    state = (await client.get(API, headers=headers)).json()
    assert state["servers"] == [] and state["subs"] == []
    assert (await client.get(f"{API}/messages", headers=headers)).json()["items"] == []
