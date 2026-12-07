"""YouTube en Lidarr als ingebouwde plugins `youtube` en `lidarr` (docs/plugins.md): standaard aan;
uit = geen routes (YouTube: ook geen import en geen abonnementen-taak; Lidarr: geen beheerroutes en
geen ronde), zonder herstart weer aan."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest(monkeypatch):
    monkeypatch.undo()  # conftest haalt de taken van ingebouwde plugins weg voor de tests
    yt = catalog.by_id()["youtube"]
    assert yt.builtin and yt.default_on
    assert yt.routers == ("app.routers.youtube:router",)
    assert yt.tasks == ("app.youtube.subs:serve",)
    lid = catalog.by_id()["lidarr"]
    assert lid.builtin and lid.default_on and lid.routers == ()


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("youtube")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def _weg(r) -> bool:
    return r.status_code == 404 or "text/html" in r.headers.get("content-type", "")


async def test_youtube_uit_en_aan(client, admin, rt):
    headers, _ = admin
    assert (await client.get("/api/v1/youtube", headers=headers)).status_code == 200
    r = await client.post(f"{ADMIN}/youtube/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert "youtube" not in rt.routes and "youtube" not in rt.tasks
    assert _weg(await client.get("/api/v1/youtube", headers=headers))
    assert (await client.post(f"{ADMIN}/youtube/enable", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/youtube", headers=headers)).status_code == 200


async def test_lidarr_uit_en_aan(client, admin):
    headers, _ = admin
    assert (await client.delete("/api/v1/admin/arr/lidarr", headers=headers)).status_code == 204
    assert (await client.post(f"{ADMIN}/lidarr/disable", headers=headers)).status_code == 200
    r = await client.delete("/api/v1/admin/arr/lidarr", headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "plugin_off"
    assert (await client.post(f"{ADMIN}/lidarr/enable", headers=headers)).status_code == 200
    assert (await client.delete("/api/v1/admin/arr/lidarr", headers=headers)).status_code == 204
