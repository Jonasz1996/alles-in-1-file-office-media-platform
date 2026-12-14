"""Client-apps (`apps`) en Gezichten + zoeken op beeld (`gezichten`) als ingebouwde plugins
(docs/plugins.md): standaard aan; uit = geen routes, zonder herstart weer aan."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest(monkeypatch):
    monkeypatch.undo()  # conftest haalt de taken van ingebouwde plugins weg voor de tests
    apps = catalog.by_id()["apps"]
    assert apps.builtin and apps.default_on
    assert apps.tasks == ("app.routers.client_apps:fetch_loop",)
    g = catalog.by_id()["gezichten"]
    assert g.builtin and g.default_on
    assert set(g.routers) == {"app.routers.people_faces:router", "app.routers.beeld:router"}


@pytest.fixture
async def rt(settings, client):
    for plugin_id in ("apps", "gezichten"):
        app.state.builtin_routes._unmount(plugin_id)
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.mark.parametrize(
    ("plugin_id", "path"),
    [("apps", "/api/v1/apps"), ("gezichten", "/api/v1/people/faces/status")],
)
async def test_uit_en_aan(client, admin, rt, plugin_id, path):
    headers, _ = admin
    before = (await client.get(path, headers=headers)).status_code
    assert before != 404
    assert (await client.post(f"{ADMIN}/{plugin_id}/disable", headers=headers)).status_code == 200
    assert plugin_id not in rt.routes
    assert (await client.get(path, headers=headers)).status_code == 404
    assert (await client.post(f"{ADMIN}/{plugin_id}/enable", headers=headers)).status_code == 200
    assert (await client.get(path, headers=headers)).status_code == before
