"""Taken (plugin taken; app/taken, routers/taken.py): lijsten en taken als CalDAV-agenda's en
VTODO's, Mijn dag, stappen, herhalen, herinneringen, bijlagen, delen en overnemen."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app import recur
from app.main import app
from app.models import DavCollection, DavObject, Notification, User
from app.plugins import catalog, runtime
from app.taken import herinneringen, overnemen, store, vtodo
from tests.factories import code_of, create_user, maker
from tests.test_photos import login

pytestmark = pytest.mark.anyio
API = "/api/v1/taken"

FOREIGN = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//tasks.org//NL\r\nBEGIN:VTODO\r\n"
    "UID:abc-1\r\nSUMMARY:Gras maaien\r\nPRIORITY:5\r\nX-TASKS-ORG-COLOR:3\r\n"
    "CATEGORIES:tuin,buiten\r\nDUE;VALUE=DATE:20261210\r\nRELATED-TO:ouder-1\r\n"
    "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER;RELATED=END:-PT1H\r\nEND:VALARM\r\n"
    "SEQUENCE:3\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"
)


def test_manifest():
    p = catalog.by_id()["taken"]
    assert p.builtin and p.default_on and p.requires == ("agenda",)
    assert p.migrations == () and p.tasks == ("app.taken.herinneringen:loop",)
    assert p.routers == ("app.routers.taken:router",)
    assert [o.key for o in p.options] == ["ms_client_id"]


# --- VTODO (zonder databank) ---------------------------------------------------------------------


def test_vtodo_lezen_en_wijzigen_laat_de_rest_staan():
    t = vtodo.parse(FOREIGN, "Europe/Brussels")
    assert t is not None and t.uid == "abc-1" and t.title == "Gras maaien"
    assert not t.important and t.priority == 5 and t.due == date(2026, 12, 10)
    assert t.categories == ["tuin", "buiten"] and t.parent == "ouder-1" and not t.done
    # Een uur voor de vervaldag; een dag zonder tijd telt vanaf 9 uur (Brussel: 8 uur UTC)
    assert vtodo.alarm_times(t, "Europe/Brussels") == [datetime(2026, 12, 10, 7, 0, tzinfo=UTC)]

    at = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    text = vtodo.edit(
        FOREIGN,
        now=at,
        title="Gras  maaien\nen harken",
        important=True,
        reminder=datetime(2026, 12, 9, 17, 0, tzinfo=UTC),
        categories=["tuin"],
        note="Achter; ook, de rand",
    )
    assert "X-TASKS-ORG-COLOR:3" in text and "SEQUENCE:4" in text and "PRIORITY:1" in text
    assert "TRIGGER;VALUE=DATE-TIME:20261209T170000Z" in text and "RELATED=END" not in text
    t = vtodo.parse(text)
    assert t.title == "Gras maaien en harken" and t.important and t.note == "Achter; ook, de rand"
    assert t.categories == ["tuin"] and t.parent == "ouder-1"

    # Belangrijk uit: PRIORITY weg (1 was van ons); af met een tijd; herhalen; vervaldag weg
    text = vtodo.edit(text, important=False, done=True, repeat="FREQ=WEEKLY", due=None)
    t = vtodo.parse(text)
    assert not t.important and t.done and t.repeat == "FREQ=WEEKLY" and t.due is None
    assert t.completed_at is not None and "PERCENT-COMPLETE:100" in text
    t = vtodo.parse(vtodo.edit(text, done=False, parent=None))
    assert not t.done and t.completed_at is None and t.parent is None

    # Een kopie: nieuw UID, open, de rest mee
    copy = vtodo.parse(vtodo.clone(text, "nieuw-1", due=date(2026, 12, 17)))
    assert copy.uid == "nieuw-1" and not copy.done and copy.repeat == "FREQ=WEEKLY"
    assert copy.due == date(2026, 12, 17) and copy.title == "Gras maaien en harken"


def test_vtodo_nieuw_met_lange_tekst_en_bijlagen():
    long = "Één " * 60
    text = vtodo.build(
        "u-1",
        long,
        order=2000,
        assignee=("11111111-2222-3333-4444-555555555555", 'Jo "Jonas"; B'),
        files=[vtodo.Attach(url="urn:uuid:x", name="foto 1.jpg", node="n-1", mime="image/jpeg")],
    )
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    t = vtodo.parse(text)
    assert t.title == " ".join(long.split()) and t.order == 2000
    assert t.assignee == "11111111-2222-3333-4444-555555555555"
    assert t.assignee_name == "Jo Jonas B"
    assert [(f.name, f.node, f.mime) for f in t.files] == [("foto 1.jpg", "n-1", "image/jpeg")]
    # Andere bijlagen (een link uit een andere app) blijven bij het wijzigen van de eigen
    text = text.replace("END:VTODO", "ATTACH:https://example.org/a.pdf\r\nEND:VTODO")
    t = vtodo.parse(vtodo.edit(text, files=[]))
    assert [f.url for f in t.files] == ["https://example.org/a.pdf"]


def test_volgende_keer():
    assert recur.next_date(
        "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", date(2026, 12, 11), date(2026, 12, 11)
    ) == date(2026, 12, 14)
    assert recur.next_date(
        "FREQ=MONTHLY;BYMONTHDAY=31", date(2026, 1, 31), date(2026, 1, 31)
    ) == date(2026, 3, 31)
    assert (
        recur.next_date("FREQ=DAILY;UNTIL=20261208", date(2026, 12, 7), date(2026, 12, 8)) is None
    )
    assert recur.next_date("FREQ=HOURLY", date(2026, 12, 7), date(2026, 12, 7)) is None
    assert vtodo.with_count("FREQ=DAILY;COUNT=3", 2) == "FREQ=DAILY;COUNT=2"
    assert vtodo.count_of("FREQ=DAILY;COUNT=3") == 3 and vtodo.count_of("FREQ=DAILY") is None


def test_microsoft_herhaling_en_tijden():
    weekly = {
        "pattern": {"type": "weekly", "interval": 2, "daysOfWeek": ["monday", "friday"]},
        "range": {"type": "noEnd"},
    }
    assert overnemen.rrule_of(weekly) == "FREQ=WEEKLY;BYDAY=MO,FR;INTERVAL=2"
    monthly = {
        "pattern": {
            "type": "relativeMonthly",
            "interval": 1,
            "daysOfWeek": ["friday"],
            "index": "last",
        },
        "range": {"type": "numbered", "numberOfOccurrences": 5},
    }
    assert overnemen.rrule_of(monthly) == "FREQ=MONTHLY;BYDAY=-1FR;COUNT=5"
    yearly = {
        "pattern": {"type": "absoluteYearly", "month": 3, "dayOfMonth": 15},
        "range": {"type": "endDate", "endDate": "2030-03-15"},
    }
    assert overnemen.rrule_of(yearly) == "FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=15;UNTIL=20300315"
    at = overnemen._when({"dateTime": "2026-12-07T23:00:00.0000000", "timeZone": "UTC"})
    assert at == datetime(2026, 12, 7, 23, 0, tzinfo=UTC)
    at = overnemen._when({"dateTime": "2026-12-08T00:00:00", "timeZone": "Romance Standard Time"})
    assert at == datetime(2026, 12, 7, 23, 0, tzinfo=UTC)


# --- API -----------------------------------------------------------------------------------------


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _new(client, headers, title: str, **extra) -> dict:
    r = await client.post(f"{API}/tasks", json={"title": title, **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def test_lijsten_taken_en_mijn_dag(client, admin, settings, rt):
    headers, _ = admin
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert [li["name"] for li in ov["lists"]] == ["Taken"] and ov["lists"][0]["is_default"]
    # De agenda kreeg eerst haar eigen agenda voor afspraken (Taken als eerste opent)
    agenda = (await client.get("/api/v1/agenda", headers=headers)).json()
    names = [(c["name"], c["components"]) for c in agenda["calendars"]]
    assert names[0] == ("Persoonlijk", "VEVENT,VTODO") and ("Taken", "VTODO") in names

    r = await client.post(
        f"{API}/lists", json={"name": "🛒 Winkel", "group": "Thuis"}, headers=headers
    )
    assert r.status_code == 201, r.text
    shop = r.json()
    assert shop["group"] == "Thuis" and shop["permission"] == "owner" and not shop["calendar"]

    melk = await _new(client, headers, "Melk", list_id=shop["id"], myday=True)
    brood = await _new(client, headers, "Brood", list_id=shop["id"], important=True)
    gewoon = await _new(client, headers, "Belastingen")
    assert gewoon["list_id"] == ov["default_list"] and melk["myday"] and brood["important"]

    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["counts"]["myday"] == 1 and ov["counts"]["important"] == 1
    assert ov["counts"]["all"] == 3 and ov["groups"] == ["Thuis"]
    my = (await client.get(f"{API}/tasks?view=myday", headers=headers)).json()
    assert [t["title"] for t in my] == ["Melk"]
    imp = (await client.get(f"{API}/tasks?view=important", headers=headers)).json()
    assert [t["title"] for t in imp] == ["Brood"]

    # Wijzigen: vervaldag, herinnering, categorieën, notitie, Mijn dag
    r = await client.patch(
        f"{API}/tasks/{gewoon['id']}",
        json={
            "due": "2026-12-20",
            "reminder": "2026-12-19T18:00:00+01:00",
            "categories": ["Papier"],
            "note": "Voor 31/12",
            "myday": True,
            "etag": gewoon["etag"],
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["due"] == "2026-12-20" and t["reminder"] == "2026-12-19T17:00:00Z"
    assert t["categories"] == ["Papier"] and t["note"] == "Voor 31/12" and t["myday"]
    # Met het oude etag: iemand anders wijzigde intussen
    r = await client.patch(
        f"{API}/tasks/{gewoon['id']}", json={"title": "X", "etag": gewoon["etag"]}, headers=headers
    )
    assert r.status_code == 409 and code_of(r) == "taken_changed"
    planned = (await client.get(f"{API}/tasks?view=planned", headers=headers)).json()
    assert [t["title"] for t in planned] == ["Belastingen"]
    # Zoeken over alle lijsten (ook in notities)
    found = (await client.get(f"{API}/tasks", params={"q": "31/12"}, headers=headers)).json()
    assert [t["title"] for t in found] == ["Belastingen"]

    # De agenda ziet dezelfde taken (zelfde VTODO's), CalDAV dus ook
    agenda_tasks = (await client.get("/api/v1/agenda/tasks", headers=headers)).json()
    assert {t["summary"] for t in agenda_tasks} == {"Melk", "Brood", "Belastingen"}

    # Verplaatsen naar een andere lijst houdt Mijn dag; kopiëren maakt een nieuwe
    r = await client.post(
        f"{API}/tasks/{melk['id']}/move", json={"list_id": ov["default_list"]}, headers=headers
    )
    assert r.status_code == 200, r.text
    moved = r.json()
    assert moved["list_id"] == ov["default_list"] and moved["myday"] and moved["id"] != melk["id"]
    r = await client.post(
        f"{API}/tasks/{moved['id']}/copy", json={"list_id": shop["id"]}, headers=headers
    )
    assert r.status_code == 201 and r.json()["title"] == "Melk" and not r.json()["myday"]

    # Afvinken: in Voltooid, niet meer in Alle
    r = await client.post(f"{API}/tasks/{brood['id']}/done", json={"done": True}, headers=headers)
    assert r.status_code == 200 and r.json()["task"]["done"] and r.json()["next"] is None
    done = (await client.get(f"{API}/tasks?view=completed", headers=headers)).json()
    assert [t["title"] for t in done] == ["Brood"]

    # De lijst weg (met haar taken); Taken zelf en een agenda met afspraken kunnen niet weg
    assert (await client.delete(f"{API}/lists/{shop['id']}", headers=headers)).status_code == 204
    r = await client.delete(f"{API}/lists/{ov['default_list']}", headers=headers)
    assert r.status_code == 409 and code_of(r) == "taken_list_default"
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert [li["name"] for li in ov["lists"]] == ["Taken"] and ov["counts"]["all"] == 2


async def test_stappen_herhalen_en_volgorde(client, admin, settings, rt):
    headers, _ = admin
    t = await _new(
        client,
        headers,
        "Planten water geven",
        repeat="FREQ=WEEKLY",
        due="2026-12-07",
        reminder="2026-12-07T09:00:00+01:00",
    )
    assert t["repeat"] == "FREQ=WEEKLY" and t["due"] == "2026-12-07"
    for step in ("Binnen", "Terras", "Serre"):
        r = await client.post(f"{API}/tasks/{t['id']}/steps", json={"title": step}, headers=headers)
        assert r.status_code == 200, r.text
    t = r.json()
    assert [s["title"] for s in t["steps"]] == ["Binnen", "Terras", "Serre"]
    s1, s2, s3 = (s["id"] for s in t["steps"])
    r = await client.patch(
        f"{API}/tasks/{t['id']}/steps/{s1}", json={"done": True}, headers=headers
    )
    assert r.json()["steps"][0]["done"]
    r = await client.put(
        f"{API}/tasks/{t['id']}/steps/order", json={"ids": [s3, s1, s2]}, headers=headers
    )
    assert [s["title"] for s in r.json()["steps"]] == ["Serre", "Binnen", "Terras"]
    # Een stap is geen taak in de lijsten
    every = (await client.get(f"{API}/tasks?view=all", headers=headers)).json()
    assert [x["title"] for x in every] == ["Planten water geven"]

    # Afvinken: deze wordt af (zonder herhaling), de volgende komt een week later met de
    # stappen weer open en de herinnering mee verschoven
    r = await client.post(f"{API}/tasks/{t['id']}/done", json={"done": True}, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["task"]["done"] and out["task"]["repeat"] is None
    nxt = out["next"]
    assert nxt["due"] == "2026-12-14" and nxt["repeat"] == "FREQ=WEEKLY" and not nxt["done"]
    assert nxt["reminder"] == "2026-12-14T08:00:00Z"
    assert [(s["title"], s["done"]) for s in nxt["steps"]] == [
        ("Serre", False),
        ("Binnen", False),
        ("Terras", False),
    ]

    # Een stap promoveren tot taak
    r = await client.post(
        f"{API}/tasks/{nxt['id']}/steps/{nxt['steps'][0]['id']}/promote", headers=headers
    )
    assert r.status_code == 200 and r.json()["title"] == "Serre" and r.json()["steps"] == []
    every = (await client.get(f"{API}/tasks?view=all", headers=headers)).json()
    assert {x["title"] for x in every} == {"Planten water geven", "Serre"}

    # Eigen volgorde van de lijst (slepen)
    a = await _new(client, headers, "A")
    b = await _new(client, headers, "B")
    lst = a["list_id"]
    ids = [b["id"], a["id"], nxt["id"]]
    r = await client.put(f"{API}/lists/{lst}/order", json={"ids": ids}, headers=headers)
    assert r.status_code == 204
    got = (await client.get(f"{API}/tasks?list={lst}", headers=headers)).json()
    order = {x["id"]: x["order"] for x in got}
    assert order[b["id"]] < order[a["id"]] < order[nxt["id"]]
    # Nieuw komt bovenaan (standaard), ook met een eigen volgorde
    c = await _new(client, headers, "C")
    assert c["order"] < order[b["id"]]

    # Herhalen met COUNT: de laatste keer maakt geen nieuwe
    last = await _new(client, headers, "Twee keer", repeat="FREQ=DAILY;COUNT=2", due="2026-12-07")
    r = await client.post(f"{API}/tasks/{last['id']}/done", json={"done": True}, headers=headers)
    second = r.json()["next"]
    assert second["repeat"] == "FREQ=DAILY;COUNT=1" and second["due"] == "2026-12-08"
    r = await client.post(f"{API}/tasks/{second['id']}/done", json={"done": True}, headers=headers)
    assert r.json()["next"] is None
    r = await client.post(
        f"{API}/tasks", json={"title": "x", "repeat": "FREQ=HOURLY"}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "taken_repeat"


async def test_herinneringen_eenmaal(client, admin, settings, rt):
    headers, _ = admin
    now = datetime.now(UTC).replace(microsecond=0)
    t = await _new(client, headers, "Bellen", reminder=(now - timedelta(minutes=2)).isoformat())
    await _new(client, headers, "Later", reminder=(now + timedelta(hours=2)).isoformat())
    assert await herinneringen.run_once(settings, now) == 1
    assert await herinneringen.run_once(settings, now + timedelta(minutes=1)) == 0
    async with maker(settings)() as session:
        rows = (
            await session.scalars(select(Notification).where(Notification.kind == "reminder"))
        ).all()
    assert len(rows) == 1 and rows[0].params["title"] == "Bellen"
    assert rows[0].link == f"/taken/{t['list_id']}/{t['id']}"
    # Een nieuwe herinnering op dezelfde taak gaat opnieuw
    later = now + timedelta(minutes=30)
    r = await client.patch(
        f"{API}/tasks/{t['id']}", json={"reminder": later.isoformat()}, headers=headers
    )
    assert r.status_code == 200
    assert await herinneringen.run_once(settings, later + timedelta(seconds=5)) == 1


async def test_delen_toewijzen_en_alleen_lezen(client, admin, settings, rt):
    headers, _ = admin
    async with maker(settings)() as session:
        await create_user(session, "ines@example.nl", display_name="Ines")
        await create_user(session, "gast@example.nl", display_name="Gast", role="guest")
        await session.commit()
    ines = await login(client, "ines@example.nl")
    shop = (await client.post(f"{API}/lists", json={"name": "Samen"}, headers=headers)).json()
    async with maker(settings)() as session:
        ines_id = (await session.scalar(select(User).where(User.email == "ines@example.nl"))).id
    r = await client.post(
        f"/api/v1/agenda/collections/{shop['id']}/shares",
        json={"user_id": str(ines_id), "permission": "write"},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    members = (await client.get(f"{API}/lists/{shop['id']}/members", headers=headers)).json()
    assert {m["name"] for m in members} == {"Jonas", "Ines"}

    t = await _new(client, headers, "Afwassen", list_id=shop["id"])
    r = await client.patch(
        f"{API}/tasks/{t['id']}", json={"assignee": str(ines_id)}, headers=headers
    )
    assert r.status_code == 200 and r.json()["assignee"]["name"] == "Ines"
    mine = (await client.get(f"{API}/tasks?view=assigned", headers=ines)).json()
    assert [x["title"] for x in mine] == ["Afwassen"]
    async with maker(settings)() as session:
        note = await session.scalar(select(Notification).where(Notification.kind == "todo"))
    assert note.user_id == ines_id and note.params["title"] == "Afwassen"

    # Ines ziet de lijst (gedeeld, schrijven) en vinkt af
    ov = (await client.get(f"{API}/overview", headers=ines)).json()
    shared = next(li for li in ov["lists"] if li["id"] == shop["id"])
    assert shared["permission"] == "write" and shared["owner_name"] == "Jonas"
    r = await client.post(f"{API}/tasks/{t['id']}/done", json={"done": True}, headers=ines)
    assert r.status_code == 200
    # Alleen lezen: niets wijzigen
    r = await client.post(
        f"/api/v1/agenda/collections/{shop['id']}/shares",
        json={"user_id": str(ines_id), "permission": "read"},
        headers=headers,
    )
    r = await client.patch(f"{API}/tasks/{t['id']}", json={"title": "Niet"}, headers=ines)
    assert r.status_code == 403 and code_of(r) == "taken_read_only"
    # Iemand die de lijst niet kan zien, kan geen taak krijgen
    r = await client.patch(
        f"{API}/tasks/{t['id']}", json={"assignee": str(t["id"])}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "taken_assignee"

    guest = await login(client, "gast@example.nl")
    r = await client.get(f"{API}/overview", headers=guest)
    assert r.status_code == 403 and code_of(r) == "guest"


async def test_suggesties_voorkeuren_en_export(client, admin, settings, rt):
    headers, _ = admin
    day = store.today(settings)
    await _new(client, headers, "Te laat", due=(day - timedelta(days=2)).isoformat())
    await _new(client, headers, "Vandaag", due=day.isoformat())
    await _new(client, headers, "Volgende week", due=(day + timedelta(days=5)).isoformat())
    s = (await client.get(f"{API}/suggestions", headers=headers)).json()
    assert [t["title"] for t in s["overdue"]] == ["Te laat"]
    assert [t["title"] for t in s["today"]] == ["Vandaag"]
    assert [t["title"] for t in s["upcoming"]] == ["Volgende week"]
    assert s["recent"] == []  # alles staat al in een andere groep

    r = await client.patch(
        f"{API}/prefs",
        json={"myday_due_today": True, "view": "myday", "sort": "due", "smart": {"all": True}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["myday_due_today"] and p["sort"] == {"myday": "due"} and p["smart"]["all"]
    my = (await client.get(f"{API}/tasks?view=myday", headers=headers)).json()
    assert {t["title"] for t in my} == {"Te laat", "Vandaag"}

    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    lst = ov["default_list"]
    r = await client.get(f"{API}/lists/{lst}/export.csv", headers=headers)
    assert r.status_code == 200 and r.text.startswith("﻿Lijst;Titel;Notitie")
    assert "Volgende week" in r.text
    r = await client.get(f"{API}/export.json", headers=headers)
    data = json.loads(r.text)
    assert data["taken"] == 1 and {t["title"] for t in data["lists"][0]["tasks"]} == {
        "Te laat",
        "Vandaag",
        "Volgende week",
    }


async def test_overnemen_json_csv_en_ics(client, admin, settings, rt):
    headers, _ = admin
    # Zoals Graph Explorer het geeft: {"value": [taken]} van één lijst
    graph = {
        "value": [
            {
                "@odata.etag": 'W/"x"',
                "id": "AAMk-1",
                "title": "Verzekering",
                "status": "completed",
                "importance": "high",
                "body": {"content": "<p>Polis <b>nakijken</b></p>", "contentType": "html"},
                "completedDateTime": {"dateTime": "2026-11-01T10:00:00.0000000", "timeZone": "UTC"},
                "dueDateTime": {"dateTime": "2026-10-31T23:00:00.0000000", "timeZone": "UTC"},
                "isReminderOn": True,
                "reminderDateTime": {"dateTime": "2026-10-31T08:00:00.0000000", "timeZone": "UTC"},
                "recurrence": {
                    "pattern": {"type": "absoluteMonthly", "interval": 1, "dayOfMonth": 1},
                    "range": {"type": "noEnd"},
                },
                "categories": ["Geld"],
                "checklistItems": [{"id": "c1", "displayName": "Bellen", "isChecked": True}],
                "linkedResources": [
                    {"webUrl": "https://example.org/polis", "displayName": "Polis"}
                ],
                "createdDateTime": "2026-10-01T09:00:00Z",
            }
        ]
    }
    r = await client.post(f"{API}/import", json={"data": json.dumps(graph)}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"lists": 0, "tasks": 1, "steps": 1, "updated": 0, "skipped": 0, "files": 0}
    done = (await client.get(f"{API}/tasks?view=completed", headers=headers)).json()
    t = done[0]
    assert t["title"] == "Verzekering" and t["important"] and t["note"] == "Polis nakijken"
    assert t["due"] == "2026-11-01" and t["repeat"] == "FREQ=MONTHLY;BYMONTHDAY=1"
    assert t["steps"][0]["title"] == "Bellen" and t["steps"][0]["done"]
    assert t["files"] == [
        {"name": "Polis", "node_id": None, "url": "https://example.org/polis", "mime": None}
    ]
    assert t["created_at"].startswith("2026-10-01")
    # Nog eens: niets dubbel
    r = await client.post(f"{API}/import", json={"data": json.dumps(graph)}, headers=headers)
    assert r.json()["tasks"] == 0 and r.json()["updated"] == 1

    csv_text = (
        "﻿Lijst;Titel;Vervaldatum;Belangrijk;Voltooid;Stappen;Herhalen\n"
        "Klussen;Lamp vervangen;12/12/2026;ja;;[x] Lamp kopen | Ladder;\n"
        "Klussen;Dakgoot;2026-12-24;;;;jaarlijks\n"
        "Werk;Rapport;;;ja;;\n"
    )
    r = await client.post(
        f"{API}/import", json={"data": csv_text, "name": "klussen.csv"}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["lists"] == 2 and r.json()["tasks"] == 3 and r.json()["steps"] == 2
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    klus = next(li for li in ov["lists"] if li["name"] == "Klussen")
    got = (await client.get(f"{API}/tasks?list={klus['id']}", headers=headers)).json()
    lamp = next(x for x in got if x["title"] == "Lamp vervangen")
    assert lamp["due"] == "2026-12-12" and lamp["important"]
    assert [(s["title"], s["done"]) for s in lamp["steps"]] == [
        ("Lamp kopen", True),
        ("Ladder", False),
    ]
    assert next(x for x in got if x["title"] == "Dakgoot")["repeat"] == "FREQ=YEARLY"

    r = await client.post(
        f"{API}/import", json={"data": "a;b\n1;2\n", "name": "x.csv"}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "taken_import_columns"

    # iCalendar in een gekozen lijst: de taak van Tasks.org met haar eigen eigenschappen
    r = await client.post(
        f"{API}/import", json={"data": FOREIGN, "list_id": klus["id"]}, headers=headers
    )
    assert r.status_code == 200 and r.json()["steps"] == 1  # heeft RELATED-TO
    async with maker(settings)() as session:
        o = await session.scalar(select(DavObject).where(DavObject.uid == "abc-1"))
    assert "X-TASKS-ORG-COLOR:3" in o.data


async def test_bijlagen(client, admin, settings, rt):
    headers, _ = admin
    t = await _new(client, headers, "Factuur")
    r = await client.post(
        f"{API}/tasks/{t['id']}/files",
        params={"name": "factuur.pdf"},
        content=b"%PDF-1.4 test",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    files = r.json()["files"]
    assert len(files) == 1 and files[0]["name"] == "factuur.pdf" and files[0]["node_id"]
    r = await client.get(f"{API}/tasks/{t['id']}/files/{files[0]['node_id']}", headers=headers)
    assert r.status_code == 200 and r.content == b"%PDF-1.4 test"
    r = await client.delete(f"{API}/tasks/{t['id']}/files/{files[0]['node_id']}", headers=headers)
    assert r.status_code == 200 and r.json()["files"] == []
    r = await client.get(f"{API}/tasks/{t['id']}/files/{files[0]['node_id']}", headers=headers)
    assert r.status_code == 404 and code_of(r) == "taken_file_not_found"


@pytest.fixture
def microsoft(monkeypatch):
    """Microsoft nagebootst: aanmelden met een code (eerst nog niet, dan wel) en Graph."""
    state: dict = {"polls": 0, "requests": []}
    pdf = base64.b64encode(b"bijlage!").decode()

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        url = str(request.url)
        if url.endswith("/devicecode"):
            return httpx.Response(
                200,
                json={
                    "device_code": "dev-1",
                    "user_code": "ABCD-1234",
                    "verification_uri": "https://microsoft.com/devicelogin",
                    "expires_in": 900,
                    "interval": 5,
                },
            )
        if url.endswith("/token"):
            state["polls"] += 1
            if state["polls"] == 1:
                return httpx.Response(400, json={"error": "authorization_pending"})
            return httpx.Response(200, json={"access_token": "tok", "token_type": "Bearer"})
        assert request.headers["authorization"] == "Bearer tok"
        path = request.url.path
        if path == "/v1.0/me/todo/lists":
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"id": "L1", "displayName": "Tasks", "wellknownListName": "defaultList"},
                        {"id": "L2", "displayName": "Boodschappen", "wellknownListName": "none"},
                    ]
                },
            )
        if path == "/v1.0/me/todo/lists/L1/tasks":
            if "skiptoken" not in url:
                return httpx.Response(
                    200,
                    json={
                        "value": [
                            {
                                "id": "T1",
                                "title": "Eerste",
                                "status": "notStarted",
                                "hasAttachments": True,
                            }
                        ],
                        "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/todo/lists/L1/tasks?$skiptoken=2",
                    },
                )
            return httpx.Response(
                200, json={"value": [{"id": "T2", "title": "Tweede", "status": "notStarted"}]}
            )
        if path == "/v1.0/me/todo/lists/L2/tasks":
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "T3",
                            "title": "Kaas",
                            "status": "notStarted",
                            "importance": "high",
                            "checklistItems": [
                                {"id": "s", "displayName": "Gouda", "isChecked": False}
                            ],
                        }
                    ]
                },
            )
        if path == "/v1.0/me/todo/lists/L1/tasks/T1/attachments":
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"id": "A1", "name": "plan.txt", "contentType": "text/plain", "size": 8}
                    ]
                },
            )
        if path == "/v1.0/me/todo/lists/L1/tasks/T1/attachments/A1":
            return httpx.Response(200, json={"id": "A1", "contentBytes": pdf})
        return httpx.Response(404)

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(overnemen.httpx, "AsyncClient", client)
    return state


async def test_overnemen_uit_microsoft_to_do(client, admin, settings, rt, microsoft):
    headers, _ = admin
    r = await client.post(f"{API}/import/microsoft", headers=headers)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["state"] == "waiting" and s["user_code"] == "ABCD-1234" and s["interval"] == 5
    s = (await client.get(f"{API}/import/microsoft", headers=headers)).json()
    assert s["state"] == "waiting"  # nog niet aangemeld
    s = (await client.get(f"{API}/import/microsoft", headers=headers)).json()
    assert s["state"] == "running"
    for _ in range(100):
        await asyncio.sleep(0.05)
        s = (await client.get(f"{API}/import/microsoft", headers=headers)).json()
        if s["state"] != "running":
            break
    assert s["state"] == "done", s
    assert s["result"] == {
        "lists": 1,
        "tasks": 3,
        "steps": 1,
        "updated": 0,
        "skipped": 0,
        "files": 1,
    }
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert [(li["name"], li["open"]) for li in ov["lists"]] == [("Taken", 2), ("Boodschappen", 1)]
    first = next(
        t
        for t in (await client.get(f"{API}/tasks?view=all", headers=headers)).json()
        if t["title"] == "Eerste"
    )
    assert first["files"][0]["name"] == "plan.txt"
    r = await client.get(
        f"{API}/tasks/{first['id']}/files/{first['files'][0]['node_id']}", headers=headers
    )
    assert r.content == b"bijlage!"
    # Het token gaat nergens heen behalve naar Graph, en wordt niet bewaard
    async with maker(settings)() as session:
        rows = (await session.scalars(select(DavCollection))).all()
        assert all("tok" not in (c.name or "") for c in rows)
    assert (await client.delete(f"{API}/import/microsoft", headers=headers)).status_code == 204
    s = (await client.get(f"{API}/import/microsoft", headers=headers)).json()
    assert s["state"] == "idle" and s["user_code"] is None
