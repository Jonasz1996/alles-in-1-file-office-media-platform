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
