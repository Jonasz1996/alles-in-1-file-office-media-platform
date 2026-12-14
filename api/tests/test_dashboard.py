"""Dashboard (plugin dashboard, docs/dashboard.md): indeling per gebruiker, grenzen, uit = weg."""

from __future__ import annotations

import pytest

from app import plugins
from app.main import app
from app.plugins import catalog, runtime
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import people  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/dashboard"


def test_manifest():
    p = catalog.by_id()["dashboard"]
    assert p.builtin and p.default_on and not p.migrations and not p.tasks


@pytest.fixture
async def rt(people, client):  # noqa: F811
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_indeling_per_gebruiker(people, client, rt):  # noqa: F811
    p = people
    assert (await client.get(API, headers=p["jonas"])).json() == {"widgets": None}
    layout = {
        "widgets": [
            {"id": "a1", "type": "clock", "size": "s"},
            {"id": "b2", "type": "links", "options": {"links": "NAS | http://nas"}},
        ]
    }
    r = await client.put(API, json=layout, headers=p["jonas"])
    assert r.status_code == 200, r.text
    got = (await client.get(API, headers=p["jonas"])).json()["widgets"]
    assert [(w["id"], w["type"], w["size"]) for w in got] == [
        ("a1", "clock", "s"),
        ("b2", "links", "m"),
    ]
    assert got[1]["options"] == {"links": "NAS | http://nas"}
    # Bas heeft zijn eigen (lege) indeling
    assert (await client.get(API, headers=p["bas"])).json() == {"widgets": None}
    # Grenzen: dubbel id, rare soort, te lange optie, te veel widgets
    bad = [
        {"widgets": [{"id": "x", "type": "clock"}, {"id": "x", "type": "note"}]},
        {"widgets": [{"id": "x", "type": "<b>"}]},
        {"widgets": [{"id": "x", "type": "note", "options": {"text": "a" * 5000}}]},
        {"widgets": [{"id": f"w{i}", "type": "clock"} for i in range(41)]},
    ]
    for body in bad:
        assert (await client.put(API, json=body, headers=p["jonas"])).status_code == 422
    # Terug naar de standaard
    await client.put(API, json={"widgets": None}, headers=p["jonas"])
    assert (await client.get(API, headers=p["jonas"])).json() == {"widgets": None}

    async with maker(p["settings"])() as session:
        await plugins.store(session, "dashboard", enabled=False)
    await rt.refresh()
    assert (await client.get(API, headers=p["jonas"])).status_code == 404
