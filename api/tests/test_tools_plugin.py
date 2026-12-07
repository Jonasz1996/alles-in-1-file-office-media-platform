"""Tools op de server als ingebouwde plugin `tools` (docs/plugins.md): standaard aan; uit = geen
routes (PDF, omzetten, archieven, OCR, vertalen) en geen import; de snelkoppelingen blijven."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest():
    p = catalog.by_id()["tools"]
    assert p.builtin and p.default_on and len(p.routers) == 5
    assert catalog.by_id()["vertalen-lokaal"].requires == ("tools",)


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("tools")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    cfg = "/api/v1/tools/translate/config"
    assert (await client.get(cfg, headers=headers)).status_code == 200
    assert (await client.post(f"{ADMIN}/tools/disable", headers=headers)).status_code == 200
    assert "tools" not in rt.routes
    r = await client.get(cfg, headers=headers)
    assert r.status_code == 404 or "text/html" in r.headers.get("content-type", "")
    # De snelkoppelingen (kern) blijven
    assert (await client.get("/api/v1/tools/shortcuts", headers=headers)).status_code == 200
    assert (await client.post(f"{ADMIN}/tools/enable", headers=headers)).status_code == 200
    assert (await client.get(cfg, headers=headers)).status_code == 200
