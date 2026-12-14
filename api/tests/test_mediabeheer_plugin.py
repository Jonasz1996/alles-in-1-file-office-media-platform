"""Films en series downloaden als ingebouwde plugin `mediabeheer` (docs/plugins.md): standaard
aan; uit = geen routes (volgen, verzoeken, Torrents, torrentsites) en geen import, en The Pirate
Bay (die erop bouwt) ook uit; zonder herstart weer aan."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"
ROUTES = (
    "/api/v1/arr/profiles",
    "/api/v1/arr/wanted",
    "/api/v1/arr/requests?scope=mine",
    "/api/v1/arr/torrents",
    "/api/v1/admin/arr/indexers",
)


def test_manifest():
    p = catalog.by_id()["mediabeheer"]
    assert p.builtin and p.default_on and len(p.routers) == 5
    assert catalog.by_id()["tpb"].requires == ("mediabeheer",)


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("mediabeheer")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def _weg(r) -> bool:
    return r.status_code == 404 or "text/html" in r.headers.get("content-type", "")


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    aan = {p: (await client.get(p, headers=headers)).status_code for p in ROUTES}
    assert 404 not in aan.values(), aan

    r = await client.post(f"{ADMIN}/mediabeheer/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert "mediabeheer" not in rt.routes
    for p in ROUTES:
        assert _weg(await client.get(p, headers=headers)), p
    on = (await client.get("/api/v1/plugins", headers=headers)).json()["on"]
    assert "mediabeheer" not in on and "tpb" not in on

    assert (await client.post(f"{ADMIN}/mediabeheer/enable", headers=headers)).status_code == 200
    for p in ROUTES:
        assert (await client.get(p, headers=headers)).status_code == aan[p], p
