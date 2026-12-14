"""Live tv als ingebouwde plugin `iptv` (docs/plugins.md, app/plugins/catalog.py): standaard aan;
uit = geen routes (web, beheer, apps) en geen import; de instellingen blijven en komen terug bij
aanzetten, zonder herstart."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest():
    p = catalog.by_id()["iptv"]
    assert p.builtin and p.default_on and p.category == "functie"
    assert set(p.routers) == {"app.routers.iptv:router", "app.routers.admin_iptv:router"}
    assert p.migrations == ("0022",)


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("iptv")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    m3u = '#EXTM3U\n#EXTINF:-1 tvg-id="een.be",Eén\nhttp://tv.test/een.ts\n'
    body = {"playlist_content": m3u, "guide_url": "http://gids.test/guide.xml", "max_streams": 3}
    r = await client.put("/api/v1/admin/iptv", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert "iptv" in (await client.get("/api/v1/plugins", headers=headers)).json()["on"]

    r = await client.post(f"{ADMIN}/iptv/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert "iptv" not in rt.routes
    for path in ("/api/v1/admin/iptv", "/api/v1/iptv/channels", "/api/v1/iptv/guide"):
        r = await client.get(path, headers=headers)
        assert r.status_code == 404 or "text/html" in r.headers.get("content-type", ""), path
    assert "iptv" not in (await client.get("/api/v1/plugins", headers=headers)).json()["on"]

    assert (await client.post(f"{ADMIN}/iptv/enable", headers=headers)).status_code == 200
    r = await client.get("/api/v1/admin/iptv", headers=headers)
    assert r.status_code == 200
    assert r.json()["max_streams"] == 3
