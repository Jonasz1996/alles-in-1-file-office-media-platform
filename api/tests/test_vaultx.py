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
