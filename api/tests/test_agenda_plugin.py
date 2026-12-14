"""De agenda als ingebouwde plugin (docs/plugins.md, app/plugins/catalog.py): standaard aan; uit =
geen routes (web-API, beheer, CalDAV/CardDAV), geen taken en geen import; de gegevens blijven en
komen terug bij aanzetten, zonder herstart."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime
from tests.test_caldav import CAL, ME
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"
ADMIN = "/api/v1/admin/plugins"


def test_manifest(monkeypatch):
    monkeypatch.undo()  # conftest haalt de taken van ingebouwde plugins weg voor de tests
    p = catalog.by_id()["agenda"]
    assert p.builtin and p.default_on and p.category == "functie"
    assert "app.routers.caldav:router" in p.routers
    assert set(p.tasks) == {"app.subscriptions:loop", "app.reminders:loop"}


@pytest.fixture
async def rt(settings, client):
    # De routes die conftest voor de ingebouwde plugins koppelde, laat deze test aan de runtime
    app.state.builtin_routes._unmount("agenda")
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_uit_is_weg_en_aan_brengt_alles_terug(client, admin, rt):
    headers, _ = admin
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    body = {
        "calendar_id": cal["id"],
        "summary": "Training",
        "start": "2026-12-05T08:00:00+01:00",
        "end": "2026-12-05T10:00:00+01:00",
        "all_day": False,
    }
    assert (await client.post(f"{API}/events", json=body, headers=headers)).status_code == 201
    dav = await app_password(client, headers)
    root = await client.request("PROPFIND", "/remote.php/dav/", headers={**dav, "Depth": "0"})
    assert "current-user-principal" in root.text

    # Uit: web-API, beheer en CalDAV weg; bestanden via WebDAV blijven werken
    r = await client.post(f"{ADMIN}/agenda/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert "agenda" not in rt.routes and "agenda" not in rt.tasks
    assert (await client.get(API, headers=headers)).status_code == 404
    r = await client.get("/api/v1/admin/agenda/subscriptions", headers=headers)
    assert r.status_code == 404
    r = await client.request("PROPFIND", CAL, headers={**dav, "Depth": "1"})
    assert r.status_code in (404, 405)  # de catch-all van de web-app kent geen PROPFIND
    root = await client.request("PROPFIND", "/remote.php/dav/", headers={**dav, "Depth": "0"})
    assert root.status_code == 207 and "current-user-principal" not in root.text
    files = f"/remote.php/dav/files/{ME}/"
    r = await client.request("PROPFIND", files, headers={**dav, "Depth": "0"})
    assert r.status_code == 207
    assert "agenda" not in (await client.get("/api/v1/plugins", headers=headers)).json()["on"]

    # Weer aan: de afspraak is er nog, ook in CalDAV
    assert (await client.post(f"{ADMIN}/agenda/enable", headers=headers)).status_code == 200
    r = await client.get(
        f"{API}/events",
        params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"},
        headers=headers,
    )
    assert [e["summary"] for e in r.json()] == ["Training"]
    r = await client.request("PROPFIND", f"{CAL}persoonlijk/", headers={**dav, "Depth": "1"})
    assert r.status_code == 207 and ".ics" in r.text
