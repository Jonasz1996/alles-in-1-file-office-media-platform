"""Sport als ingebouwde plugin `sport` (docs/plugins.md, app/plugins/catalog.py): standaard aan;
uit = geen routes en geen import; de activiteiten blijven en komen terug bij aanzetten, zonder
herstart."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime
from tests.sport.test_sport_api import _ele, _import
from tests.sport.test_sport_core import gpx, line

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"
API = "/api/v1/sport/activities"


def test_manifest():
    p = catalog.by_id()["sport"]
    assert p.builtin and p.default_on and p.category == "functie"
    assert p.routers == (
        "app.routers.sport:router",
        "app.routers.sport_gear:router",
        "app.routers.sport_fittrackee:router",
    )
    assert p.migrations == ("0021", "0060", "0061")


@pytest.fixture
async def rt(settings, client):
    app.state.builtin_routes._unmount("sport")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    [res] = await _import(client, headers, "rondje.gpx", gpx(line(300, ele=_ele), name="Rondje"))
    assert res["status"] == "new"

    r = await client.post(f"{ADMIN}/sport/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert "sport" not in rt.routes
    r = await client.get(API, headers=headers)
    assert r.status_code == 404 or "text/html" in r.headers.get("content-type", "")
    assert "sport" not in (await client.get("/api/v1/plugins", headers=headers)).json()["on"]

    assert (await client.post(f"{ADMIN}/sport/enable", headers=headers)).status_code == 200
    r = await client.get(API, headers=headers)
    assert r.status_code == 200
    assert [a["id"] for a in r.json()["items"]] == [res["id"]]
