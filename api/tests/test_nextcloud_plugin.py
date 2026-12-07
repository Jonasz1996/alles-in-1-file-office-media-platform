"""Nextcloud-apps en WebDAV als ingebouwde plugin `nextcloud` (docs/plugins.md): standaard aan;
uit = geen status.php, inlogflow of WebDAV; app-wachtwoorden en CalDAV blijven werken."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime
from tests.test_caldav import ME
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def test_manifest():
    p = catalog.by_id()["nextcloud"]
    assert p.builtin and p.default_on
    assert set(p.routers) == {"app.routers.nc_ocs:router", "app.routers.dav:router"}


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("nextcloud")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_uit_is_weg_en_caldav_blijft(client, admin, rt):
    headers, _ = admin
    dav = await app_password(client, headers)
    files = f"/remote.php/dav/files/{ME}/"
    r = await client.request("PROPFIND", files, headers={**dav, "Depth": "0"})
    assert r.status_code == 207

    assert (await client.post(f"{ADMIN}/nextcloud/disable", headers=headers)).status_code == 200
    assert "nextcloud" not in rt.routes
    r = await client.request("PROPFIND", files, headers={**dav, "Depth": "0"})
    assert r.status_code in (404, 405)
    r = await client.get("/status.php")
    assert r.status_code == 404 or "text/html" in r.headers.get("content-type", "")
    # App-wachtwoorden (kern) en de wortel voor agenda-apps (plugin agenda) blijven
    assert (await client.get("/api/v1/account/app-passwords", headers=headers)).status_code == 200
    root = await client.request("PROPFIND", "/remote.php/dav/", headers={**dav, "Depth": "0"})
    assert root.status_code == 207 and "current-user-principal" in root.text

    assert (await client.post(f"{ADMIN}/nextcloud/enable", headers=headers)).status_code == 200
    r = await client.request("PROPFIND", files, headers={**dav, "Depth": "0"})
    assert r.status_code == 207
