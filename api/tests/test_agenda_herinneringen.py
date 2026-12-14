"""Herinneringen bij afspraken (BACKLOG punt 37): app/reminders.py."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app import reminders
from app.models import DavObject
from tests.test_files import new_user
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
API = "/api/v1/agenda"
START = datetime(2026, 12, 10, 18, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    """Zoveel minuten na (of voor) START."""
    return START + timedelta(minutes=minutes)


async def reminders_of(client, headers) -> list[dict]:
    items = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    return [n for n in items if n["kind"] == "reminder"]


async def test_een_kwartier_voor_het_begin(client, admin, settings):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    eva_id = (await client.get("/api/v1/auth/me", headers=eva)).json()["id"]
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    body = {
        "calendar_id": cal["id"],
        "summary": "Tandarts",
        "start": START.isoformat(),
        "end": at(30).isoformat(),
    }
    r = await client.post(f"{API}/events", json=body, headers=headers)
    assert r.status_code == 201, r.text
    event = r.json()
    r = await client.post(
        f"{API}/collections/{cal['id']}/shares",
        json={"user_id": eva_id, "permission": "read"},
        headers=headers,
    )
    assert r.status_code == 201

    # Te vroeg: niets; een kwartier ervoor: één melding, voor de eigenaar en voor Eva
    assert await reminders.run_once(settings, now=at(-20)) == 0
    assert await reminders.run_once(settings, now=at(-14)) == 1
    [mine] = await reminders_of(client, headers)
    assert mine["params"]["title"] == "Tandarts" and mine["link"] == "/agenda"
    assert datetime.fromisoformat(mine["params"]["at"]) == START
    assert len(await reminders_of(client, eva)) == 1
    # Maar één keer
    assert await reminders.run_once(settings, now=at(-10)) == 0

    # Verschoven: opnieuw, voor het nieuwe begin
    moved = {**body, "start": at(60).isoformat(), "end": at(90).isoformat()}
    r = await client.put(
        f"{API}/events/{event['id']}", json=moved, headers={**headers, "If-Match": event["etag"]}
    )
    assert r.status_code == 200, r.text
    assert await reminders.run_once(settings, now=at(30)) == 0
    assert await reminders.run_once(settings, now=at(46)) == 1
    assert len(await reminders_of(client, headers)) == 2

    # Al lang begonnen (de server lag stil): geen herinnering meer achteraf
    late = {**body, "summary": "Gemist", "start": at(120).isoformat(), "end": at(150).isoformat()}
    assert (await client.post(f"{API}/events", json=late, headers=headers)).status_code == 201
    assert await reminders.run_once(settings, now=at(130)) == 0


async def test_valarm_hele_dag_en_herhaling(client, admin, settings):
    headers, _ = admin
    dav = await app_password(client, headers)
    home = f"/remote.php/dav/calendars/{ME}/persoonlijk/"

    def ics(uid: str, lines: str) -> str:
        return (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nSUMMARY:{uid}\r\n{lines}END:VEVENT\r\nEND:VCALENDAR\r\n"
        )

    alarm = (
        "DTSTART:20261210T180000Z\r\nDTEND:20261210T190000Z\r\n"
        "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT1H\r\nEND:VALARM\r\n"
    )
    whole_day = "DTSTART;VALUE=DATE:20261210\r\n"
    repeating = "DTSTART:20261210T180000Z\r\nDTEND:20261210T190000Z\r\nRRULE:FREQ=WEEKLY\r\n"
    for uid, lines in (("uur", alarm), ("dag", whole_day), ("week", repeating)):
        r = await client.put(f"{home}{uid}.ics", content=ics(uid, lines), headers=dav)
        assert r.status_code == 201, r.text

    # De VALARM: een uur ervoor; de hele dag geeft er geen; de herhaling (BACKLOG punt 47) een
    # kwartier voor elke keer
    assert await reminders.run_once(settings, now=at(-61)) == 0
    assert await reminders.run_once(settings, now=at(-59)) == 1
    assert await reminders.run_once(settings, now=at(-16)) == 0
    assert await reminders.run_once(settings, now=at(-14)) == 1
    assert await reminders.run_once(settings, now=at(-1)) == 0
    week = 7 * 24 * 60
    assert await reminders.run_once(settings, now=at(week - 16)) == 0
    assert await reminders.run_once(settings, now=at(week - 14)) == 1
    assert await reminders.run_once(settings, now=at(week - 13)) == 0
    titles = [n["params"]["title"] for n in await reminders_of(client, headers)]
    assert sorted(titles) == ["uur", "week", "week"]
    later = max((n for n in await reminders_of(client, headers)), key=lambda n: n["params"]["at"])
    assert later["params"]["at"].startswith("2026-12-17T18:00")


def test_lead_of():
    o = DavObject(component="VEVENT", starts_at=START, data="DTSTART:20261210T180000Z\r\n")
    assert reminders.remind_at(o, subscription=False) == at(-15)
    assert reminders.remind_at(o, subscription=True) is None
    two = (
        "BEGIN:VALARM\r\nTRIGGER:-PT10M\r\nEND:VALARM\r\n"
        "BEGIN:VALARM\r\nTRIGGER:-P2D\r\nEND:VALARM\r\n"
    )
    # De vroegste telt, maar hooguit een dag vooruit
    assert reminders.lead_of(two, START) == timedelta(days=1)
    fixed = "BEGIN:VALARM\r\nTRIGGER;VALUE=DATE-TIME:20261210T173000Z\r\nEND:VALARM\r\n"
    assert reminders.lead_of(fixed, START) == timedelta(minutes=30)
    after_end = "BEGIN:VALARM\r\nTRIGGER;RELATED=END:-PT5M\r\nEND:VALARM\r\n"
    assert reminders.lead_of(after_end, START) is None
    assert reminders.lead_of("BEGIN:VALARM\r\nTRIGGER:PT5M\r\nEND:VALARM\r\n", START) == timedelta(
        0
    )


async def test_ophaling_een_keer_en_zonder_uur(client, admin, settings):
    """Testronde 13/12: de afvalkalender gaf twee identieke pushmeldingen om 18:00 ("10/12
    00:00", UTC). Dezelfde ophaling in twee agenda's geeft er nu één, met alleen de dag."""
    from app import notify_text

    headers, _ = admin
    dav = await app_password(client, headers)
    home = f"/remote.php/dav/calendars/{ME}/persoonlijk/"
    for uid in ("afval-1", "afval-2"):
        ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nSUMMARY:PMD\r\nDTSTART;VALUE=DATE:20261211\r\n"
            "DTEND;VALUE=DATE:20261212\r\nBEGIN:VALARM\r\nACTION:DISPLAY\r\n"
            "TRIGGER;VALUE=DATE-TIME:20261210T170000Z\r\nEND:VALARM\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        r = await client.put(f"{home}{uid}.ics", content=ics, headers=dav)
        assert r.status_code == 201, r.text
    assert await reminders.run_once(settings, now=at(-61)) == 0
    assert await reminders.run_once(settings, now=at(-58)) == 2  # twee afspraken...
    [one] = await reminders_of(client, headers)  # ...maar één melding
    assert one["params"]["day"] == "2026-12-11"
    _, text = notify_text.text("reminder", one["params"])
    assert text.startswith("Herinnering: PMD, 11/12 (")


def test_herinnering_in_de_tijdzone_van_het_platform():
    from app import notify_text

    _, text = notify_text.text(
        "reminder", {"title": "Tandarts", "at": "2026-12-10T17:00:00+00:00", "calendar": "Werk"}
    )
    assert text == "Herinnering: Tandarts, 10/12 18:00 (Werk)"
