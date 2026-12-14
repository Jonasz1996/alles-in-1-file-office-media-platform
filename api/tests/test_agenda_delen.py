"""Agenda's delen (BACKLOG punt 14): DavShare, CalDAV (gedeeld-<id>) en /api/v1/agenda."""

from __future__ import annotations

import pytest

from tests.factories import code_of
from tests.test_files import new_user
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

EVA = "eva@example.nl"
EVENT = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\n"
    "BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART:20261210T090000Z\r\nDTEND:20261210T100000Z\r\n"
    "SUMMARY:{title}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
)
RANGE = {"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"}


async def calendars(client, headers) -> list[dict]:
    return (await client.get("/api/v1/agenda", headers=headers)).json()["calendars"]


async def new_event(client, headers, calendar_id, title="Etentje"):
    return await client.post(
        "/api/v1/agenda/events",
        json={
            "calendar_id": calendar_id,
            "summary": title,
            "start": "2026-12-10T18:00:00Z",
            "end": "2026-12-10T20:00:00Z",
        },
        headers=headers,
    )


async def test_delen_lezen_en_bewerken(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, EVA)
    eva_id = (await client.get("/api/v1/auth/me", headers=eva)).json()["id"]
    [mine] = await calendars(client, headers)
    assert mine["permission"] == "owner"
    assert (await new_event(client, headers, mine["id"])).status_code == 201

    # Delen om te lezen: Eva ziet de agenda en de afspraak, maar wijzigt niets
    r = await client.post(
        f"/api/v1/agenda/collections/{mine['id']}/shares",
        json={"user_id": eva_id, "permission": "read"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    [share] = r.json()
    assert share["name"] == "eva" and share["permission"] == "read"
    notes = (await client.get("/api/v1/notifications", headers=eva)).json()["items"]
    assert any(n["kind"] == "share" and n["params"]["kind"] == "calendar" for n in notes)

    cals = await calendars(client, eva)
    shared = next(c for c in cals if c["id"] == mine["id"])
    assert shared["permission"] == "read" and shared["owner_name"] == "Jonas"
    [ev] = (await client.get("/api/v1/agenda/events", params=RANGE, headers=eva)).json()
    assert ev["summary"] == "Etentje"
    detail = (await client.get(f"/api/v1/agenda/events/{ev['id']}", headers=eva)).json()
    assert detail["editable"] is False
    r = await new_event(client, eva, mine["id"], "Van Eva")
    assert r.status_code == 422 and code_of(r) == "agenda_read_only"
    r = await client.delete(
        f"/api/v1/agenda/events/{ev['id']}", headers={**eva, "If-Match": detail["etag"]}
    )
    assert r.status_code == 422 and code_of(r) == "agenda_read_only"

    # CalDAV: bij Eva als gedeeld-<id>, alleen lezen
    dav = await app_password(client, eva)
    home = f"/remote.php/dav/calendars/{EVA}/"
    r = await client.request("PROPFIND", home, headers={**dav, "Depth": "1"})
    href = f"{home}gedeeld-{mine['id'].replace('-', '')}/"
    assert href in r.text and "Persoonlijk (Jonas)" in r.text
    r = await client.request("PROPFIND", href, headers={**dav, "Depth": "1"})
    assert r.status_code == 207 and "Etentje" not in r.text  # alleen de namen
    r = await client.request(
        "REPORT",
        href,
        content=(
            '<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
            "<d:prop><c:calendar-data/></d:prop></c:calendar-query>"
        ),
        headers={**dav, "Depth": "1"},
    )
    assert r.status_code == 207 and "Etentje" in r.text
    put = EVENT.format(uid="eva-1", title="Van Eva")
    assert (await client.put(href + "eva-1.ics", content=put, headers=dav)).status_code == 403
    assert (await client.request("DELETE", href, headers=dav)).status_code == 403

    # Bewerken: nu mag Eva schrijven, ook via CalDAV
    r = await client.post(
        f"/api/v1/agenda/collections/{mine['id']}/shares",
        json={"user_id": eva_id, "permission": "write"},
        headers=headers,
    )
    assert [s["permission"] for s in r.json()] == ["write"]
    assert (await new_event(client, eva, mine["id"], "Van Eva")).status_code == 201
    via_app = EVENT.format(uid="eva-2", title="Via app")
    assert (await client.put(href + "eva-2.ics", content=via_app, headers=dav)).status_code == 201
    titles = sorted(
        e["summary"]
        for e in (await client.get("/api/v1/agenda/events", params=RANGE, headers=headers)).json()
    )
    assert titles == ["Etentje", "Van Eva", "Via app"]
    # Hernoemen of weghalen doet de eigenaar
    assert (await client.request("DELETE", href, headers=dav)).status_code == 403

    # Stoppen: Eva ziet hem niet meer
    r = await client.delete(f"/api/v1/agenda/shares/{share['id']}", headers=headers)
    assert r.status_code == 204
    assert all(c["id"] != mine["id"] for c in await calendars(client, eva))
    r = await client.request("PROPFIND", href, headers={**dav, "Depth": "0"})
    assert r.status_code == 404


async def test_via_een_groep_en_wat_niet_mag(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, EVA)
    bram = await new_user(client, headers, "bram@example.nl")
    eva_id = (await client.get("/api/v1/auth/me", headers=eva)).json()["id"]
    me_id = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    r = await client.post("/api/v1/groups", json={"name": "Gezin"}, headers=headers)
    assert r.status_code == 201, r.text
    group = r.json()["id"]
    r = await client.put(
        f"/api/v1/groups/{group}/members", json={"user_ids": [eva_id]}, headers=headers
    )
    assert r.status_code in (200, 201, 204), r.text
    [mine] = await calendars(client, headers)
    r = await client.post(
        f"/api/v1/agenda/collections/{mine['id']}/shares",
        json={"group_id": group, "permission": "write"},
        headers=headers,
    )
    assert r.status_code == 201
    assert any(
        c["id"] == mine["id"] and c["permission"] == "write" for c in await calendars(client, eva)
    )
    assert all(c["id"] != mine["id"] for c in await calendars(client, bram))

    # Niet met jezelf, niet zonder doel, en alleen de eigenaar deelt
    base = f"/api/v1/agenda/collections/{mine['id']}/shares"
    r = await client.post(base, json={"user_id": me_id}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "self"
    assert (await client.post(base, json={}, headers=headers)).status_code == 422
    assert (await client.get(base, headers=eva)).status_code == 404
    assert (await client.post(base, json={"user_id": eva_id}, headers=bram)).status_code == 404
    # Bram kan een deling van een ander niet stoppen
    [share] = (await client.get(base, headers=headers)).json()
    r = await client.delete(f"/api/v1/agenda/shares/{share['id']}", headers=bram)
    assert r.status_code == 404


async def test_adresboek_delen_en_verlaten(client, admin):
    """BACKLOG punt 35 (adresboeken delen) en 36 (een gedeelde agenda verlaten)."""
    headers, _ = admin
    eva = await new_user(client, headers, EVA)
    eva_id = (await client.get("/api/v1/auth/me", headers=eva)).json()["id"]
    overview = (await client.get("/api/v1/agenda", headers=headers)).json()
    [book] = overview["addressbooks"]
    [mine] = overview["calendars"]
    contact = {"addressbook_id": book["id"], "name": "Jarno Bogaert", "emails": [], "phones": []}
    r = await client.post("/api/v1/agenda/contacts", json=contact, headers=headers)
    assert r.status_code == 201, r.text

    r = await client.post(
        f"/api/v1/agenda/collections/{book['id']}/shares",
        json={"user_id": eva_id, "permission": "read"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    books = (await client.get("/api/v1/agenda", headers=eva)).json()["addressbooks"]
    shared = next(b for b in books if b["id"] == book["id"])
    assert shared["permission"] == "read" and shared["owner_name"] == "Jonas"
    names = [c["name"] for c in (await client.get("/api/v1/agenda/contacts", headers=eva)).json()]
    assert names == ["Jarno Bogaert"]
    van_eva = {**contact, "name": "Van Eva"}
    r = await client.post("/api/v1/agenda/contacts", json=van_eva, headers=eva)
    assert r.status_code == 422 and code_of(r) == "agenda_read_only"

    # CardDAV: bij Eva als gedeeld-<id>
    dav = await app_password(client, eva)
    home = f"/remote.php/dav/addressbooks/users/{EVA}/"
    r = await client.request("PROPFIND", home, headers={**dav, "Depth": "1"})
    href = f"{home}gedeeld-{book['id'].replace('-', '')}/"
    assert href in r.text

    # Bewerken: Eva mag een contact toevoegen
    await client.post(
        f"/api/v1/agenda/collections/{book['id']}/shares",
        json={"user_id": eva_id, "permission": "write"},
        headers=headers,
    )
    r = await client.post("/api/v1/agenda/contacts", json=van_eva, headers=eva)
    assert r.status_code == 201, r.text

    # Verlaten: Eva haalt het adresboek zelf weg; daarna 404
    leave = f"/api/v1/agenda/collections/{book['id']}/share"
    assert (await client.delete(leave, headers=eva)).status_code == 204
    books = (await client.get("/api/v1/agenda", headers=eva)).json()["addressbooks"]
    assert all(b["id"] != book["id"] for b in books)
    assert (await client.delete(leave, headers=eva)).status_code == 404
    r = await client.request("PROPFIND", href, headers={**dav, "Depth": "0"})
    assert r.status_code == 404

    # Via een groep gedeeld: verlaten kan niet, de eigenaar beslist
    r = await client.post("/api/v1/groups", json={"name": "Gezin"}, headers=headers)
    group = r.json()["id"]
    await client.put(
        f"/api/v1/groups/{group}/members", json={"user_ids": [eva_id]}, headers=headers
    )
    await client.post(
        f"/api/v1/agenda/collections/{mine['id']}/shares",
        json={"group_id": group, "permission": "read"},
        headers=headers,
    )
    r = await client.delete(f"/api/v1/agenda/collections/{mine['id']}/share", headers=eva)
    assert r.status_code == 422 and code_of(r) == "via_group"
