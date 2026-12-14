"""Ontvangstkant van de VaultX-sync (plugin vaultx, docs/vaultx.md): het protocol van VaultX
(vaultx/docs/media-sync.md), de viewer in een sandbox en uit = weg."""

from __future__ import annotations

import hashlib
import json
import re

import pytest

from app import plugins, vaultx
from app.main import app
from app.plugins import catalog, runtime
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import people  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = vaultx.API
TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
VIEWER = (
    b'<!DOCTYPE html><html><head><meta name="vaultx-snapshot-url" '
    b'content="/api/vaultx-sync/v1/snapshots/latest"></head><body>viewer</body></html>'
)


def snap(created: str) -> bytes:
    head = {"format": "vxsnap1", "created_at": created, "instance": "vx1", "schema": "0042",
            "counts": {"items": 3}, "secret": "niet bewaren"}  # fmt: skip
    return vaultx.MAGIC + json.dumps(head).encode() + b"\n" + b"\x00versleuteld" * 20


def test_manifest():
    p = catalog.by_id()["vaultx"]
    assert p.builtin and not p.default_on and not p.migrations
    assert vaultx.SNAP_ID.match("20261207T101500Z") and not vaultx.SNAP_ID.match("../x")
    assert vaultx.head_of(b"iets anders") is None


@pytest.fixture
async def rt(people, client):  # noqa: F811
    async with maker(people["settings"])() as session:
        await plugins.store(session, "vaultx", enabled=True, options={"token": TOKEN})
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def put(client, snap_id: str, body: bytes, headers=AUTH):
    extra = {"X-VaultX-Sha256": hashlib.sha256(body).hexdigest(),
             "X-VaultX-Created-At": "2026-12-07T10:15:00Z", "X-VaultX-Instance": "vx1"}  # fmt: skip
    return await client.put(
        f"{API}/snapshots/{snap_id}", content=body, headers={**headers, **extra}
    )


async def test_protocol(people, client, rt):  # noqa: F811
    a, b = "20261207T090000Z", "20261207T101500Z"
    assert (
        await put(client, a, snap("1"), headers={"Authorization": "Bearer fout"})
    ).status_code == 401
    assert (await put(client, "abc", snap("1"))).status_code == 422
    assert (await put(client, a, b"geen snapshot")).status_code == 422
    r = await put(client, a, snap("1"))
    assert r.status_code == 201, r.text
    assert r.json()["sha256"] == hashlib.sha256(snap("1")).hexdigest()
    assert (await put(client, b, snap("2"))).status_code == 201
    listing = (await client.get(f"{API}/snapshots", headers=AUTH)).json()["snapshots"]
    assert [s["id"] for s in listing] == [b, a]
    assert listing[0]["head"]["counts"] == {"items": 3} and "secret" not in listing[0]["head"]
    assert (await client.get(f"{API}/snapshots/latest", headers=AUTH)).content == snap("2")
    assert (await client.get(f"{API}/snapshots/{a}", headers=AUTH)).content == snap("1")
    assert (await client.get(f"{API}/snapshots/latest")).status_code == 401
    # Opruimen: de nieuwste blijft, een oude mag weg, weg is 404
    assert (await client.delete(f"{API}/snapshots/{b}", headers=AUTH)).status_code == 409
    assert (await client.delete(f"{API}/snapshots/{a}", headers=AUTH)).status_code == 204
    assert (await client.delete(f"{API}/snapshots/{a}", headers=AUTH)).status_code == 404


async def test_viewer_in_sandbox(people, client, rt):  # noqa: F811
    p = people
    r = await client.put(
        f"{API}/viewer", content=VIEWER, headers={**AUTH, "Content-Type": "text/html"}
    )
    assert r.status_code == 200, r.text
    assert (await put(client, "20261207T101500Z", snap("2"))).status_code == 201
    status = (await client.get("/api/v1/vaultx", headers=p["jonas"])).json()
    assert status["viewer"] and len(status["snapshots"]) == 1
    assert (await client.get("/api/v1/vaultx", headers=p["gijs"])).status_code == 403
    page = await client.get(status["viewer_url"])
    assert page.status_code == 200
    assert page.headers["content-security-policy"].startswith("sandbox allow-scripts")
    url = re.search(rb'content="([^"]+)"', page.content).group(1).decode().replace("&amp;", "&")
    assert "sig=" in url and "/snapshots/latest" in url
    blob = await client.get(url)
    assert blob.content == snap("2") and blob.headers["access-control-allow-origin"] == "*"
    assert (await client.get(f"{API}/viewer?exp=1&sig=x")).status_code == 403


async def test_uit(people, client, rt):  # noqa: F811
    async with maker(people["settings"])() as session:
        await plugins.store(session, "vaultx", enabled=False)
    await rt.refresh()
    assert (await put(client, "20261207T101500Z", snap("1"))).status_code in (404, 405)
    assert (await client.get("/api/v1/vaultx", headers=people["jonas"])).status_code == 404


async def test_elke_poging_in_het_log_en_op_de_pagina(people, client, rt, caplog, monkeypatch):  # noqa: F811
    """Bugfixronde 8/12 punt 12: een geweigerde poging (ongeldig token, opslaan mislukt) staat
    herkenbaar in het log, zonder token, en de laatste poging staat op de pagina VaultX."""
    from app.routers import vaultx as router

    monkeypatch.setattr(router, "_last_noted", None)
    a = "20261208T051000Z"
    caplog.set_level("INFO", logger="platform.vaultx")
    r = await put(client, a, snap("1"), headers={"Authorization": "Bearer geheim-fout-token"})
    assert r.status_code == 401
    text = caplog.text
    assert "VaultX-snapshot geweigerd: ongeldig token" in text and "geheim-fout-token" not in text
    last = (await client.get("/api/v1/vaultx", headers=people["jonas"])).json()["last"]
    assert last["ok"] is False and last["error"] == "ongeldig token" and a in last["what"]
    # Dezelfde weigering meteen opnieuw: niet nog eens (VaultX probeert een paar keer)
    caplog.clear()
    await put(client, a, snap("1"), headers={"Authorization": "Bearer geheim-fout-token"})
    assert "geweigerd" not in caplog.text

    # Opslaan mislukt (geen rechten op de map): 500 en de reden in het log en op de pagina
    def kapot(settings):
        raise PermissionError(13, "Permission denied", "/data/vaultx")

    with monkeypatch.context() as m:
        m.setattr(vaultx, "folder", kapot)
        with pytest.raises(PermissionError):
            await put(client, a, snap("1"))
    assert "VaultX-snapshot" in caplog.text and "opslaan mislukt" in caplog.text
    last = (await client.get("/api/v1/vaultx", headers=people["jonas"])).json()["last"]
    assert last["ok"] is False and "PermissionError" in last["error"]

    # Gelukt: ook dat staat er
    assert (await put(client, a, snap("1"))).status_code == 201
    last = (await client.get("/api/v1/vaultx", headers=people["jonas"])).json()["last"]
    assert last["ok"] is True and a in last["what"] and last["error"] is None
