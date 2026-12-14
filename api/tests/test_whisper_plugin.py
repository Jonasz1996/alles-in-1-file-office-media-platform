"""Ondertitels met Whisper als ingebouwde plugin `whisper` (docs/plugins.md): standaard aan;
uit = geen routes (gebruiker, beheer en de ondertitelaar zelf) en geen import; de instellingen
blijven en komen terug bij aanzetten, zonder herstart."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest():
    p = catalog.by_id()["whisper"]
    assert p.builtin and p.default_on and "gpu" in p.permissions
    assert len(p.routers) == 3


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("whisper")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def _weg(r) -> bool:
    # 405: de catch-all van de web-app kent alleen GET
    return r.status_code in (404, 405) or "text/html" in r.headers.get("content-type", "")


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    conf = {"enabled": True, "start": 21, "end": 34, "vram_mb": 3072}
    r = await client.put("/api/v1/admin/arr/whisper", json=conf, headers=headers)
    assert r.status_code == 200, r.text

    assert (await client.post(f"{ADMIN}/whisper/disable", headers=headers)).status_code == 200
    assert "whisper" not in rt.routes
    assert _weg(await client.get("/api/v1/arr/whisper", headers=headers))
    assert _weg(await client.get("/api/v1/admin/arr/whisper", headers=headers))
    assert _weg(await client.post("/api/v1/whisper/claim"))

    assert (await client.post(f"{ADMIN}/whisper/enable", headers=headers)).status_code == 200
    back = (await client.get("/api/v1/admin/arr/whisper", headers=headers)).json()
    assert (back["start"], back["end"]) == (21, 34)
