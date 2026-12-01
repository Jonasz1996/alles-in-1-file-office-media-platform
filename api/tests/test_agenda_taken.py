"""Taken (VTODO) in de web-app (BACKLOG punt 28; routers/agenda.py en app/ical.py)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app import ical
from tests.factories import code_of

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"

TASKS_ORG = """BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:+//IDN tasks.org//android-130804//EN\r
BEGIN:VTODO\r
UID:t-1\r
SUMMARY:Band\\, fiets plakken\r
PRIORITY:1\r
DUE;TZID=Europe/Brussels:20261203T180000\r
SEQUENCE:4\r
BEGIN:VALARM\r
TRIGGER:-PT1H\r
ACTION:DISPLAY\r
END:VALARM\r
END:VTODO\r
END:VCALENDAR\r
"""


def test_taak_lezen_afvinken_en_terug():
    info = ical.todo_info(TASKS_ORG)
    assert info is not None
    assert (info.summary, info.done) == ("Band, fiets plakken", False)
    assert info.due == "2026-12-03T17:00:00+00:00"
    now = datetime(2026, 12, 1, 9, tzinfo=UTC)
    done = ical.set_todo_done(TASKS_ORG, True, now=now)
    assert "STATUS:COMPLETED" in done and "COMPLETED:20261201T090000Z" in done
    assert "SEQUENCE:5" in done and "PRIORITY:1" in done and "BEGIN:VALARM" in done
    assert ical.todo_info(done).done is True
    back = ical.set_todo_done(done, False, now=now)
    assert "COMPLETED:" not in back and "STATUS:NEEDS-ACTION" in back and "SEQUENCE:6" in back
    assert ical.todo_info(back).done is False

    made = ical.build_todo("u", "Melk", date(2026, 12, 2), now=now)
    assert ical.todo_info(made) == ical.Todo("Melk", "2026-12-02", False)
    assert ical.parse_calendar(made).component == "VTODO"
    assert ical.todo_info(made.replace("VTODO", "VEVENT")) is None


async def test_taken_via_de_api(client, admin):
    headers, _ = admin
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    for body in (
        {"calendar_id": cal["id"], "summary": "  Melk   kopen ", "due": "2026-12-02"},
        {"calendar_id": cal["id"], "summary": "Ooit: zolder"},
        {"calendar_id": cal["id"], "summary": "Eerst", "due": "2026-12-01"},
    ):
        r = await client.post(f"{API}/tasks", json=body, headers=headers)
        assert r.status_code == 201, r.text
    melk = next(
        t
        for t in (await client.get(f"{API}/tasks", headers=headers)).json()
        if t["due"] == "2026-12-02"
    )
    assert melk["summary"] == "Melk kopen" and melk["done"] is False

    url = f"{API}/tasks/{melk['id']}/done"
    r = await client.put(url, json={"done": True}, headers={**headers, "If-Match": melk["etag"]})
    assert r.status_code == 200, r.text
    assert r.json()["done"] is True
    # Met de oude etag: iemand anders (de telefoon) was sneller
    r = await client.put(url, json={"done": False}, headers={**headers, "If-Match": melk["etag"]})
    assert r.status_code == 409 and code_of(r) == "agenda_changed"
    # Open eerst, op datum, zonder datum achteraan; afgevinkt onderaan
    listed = (await client.get(f"{API}/tasks", headers=headers)).json()
    assert [t["summary"] for t in listed] == ["Eerst", "Ooit: zolder", "Melk kopen"]

    r = await client.delete(f"{API}/tasks/{melk['id']}", headers=headers)
    assert r.status_code == 204
    assert len((await client.get(f"{API}/tasks", headers=headers)).json()) == 2
    # Een lege titel kan niet
    r = await client.post(
        f"{API}/tasks", json={"calendar_id": cal["id"], "summary": " "}, headers=headers
    )
    assert r.status_code == 422
    assert (await client.get(f"{API}/tasks")).status_code == 401
