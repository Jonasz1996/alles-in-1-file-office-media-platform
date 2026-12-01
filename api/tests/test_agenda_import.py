"""Agenda en contacten importeren en exporteren (BACKLOG punt 27; routers/agenda.py en
app/ical.py)."""

from __future__ import annotations

import pytest

from app import ical
from tests.factories import code_of

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"

GOOGLE = """BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//Google Inc//Google Calendar 70.9054//EN\r
X-WR-CALNAME:Gezin\r
BEGIN:VTIMEZONE\r
TZID:Europe/Brussels\r
BEGIN:STANDARD\r
DTSTART:19701025T030000\r
TZOFFSETFROM:+0200\r
TZOFFSETTO:+0100\r
END:STANDARD\r
END:VTIMEZONE\r
BEGIN:VEVENT\r
UID:a1@google.com\r
DTSTART;TZID=Europe/Brussels:20261205T100000\r
DTEND;TZID=Europe/Brussels:20261205T110000\r
SUMMARY:Zwemles\r
RRULE:FREQ=WEEKLY;COUNT=10\r
BEGIN:VALARM\r
ACTION:DISPLAY\r
TRIGGER:-PT15M\r
END:VALARM\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:a1@google.com\r
RECURRENCE-ID;TZID=Europe/Brussels:20261212T100000\r
DTSTART;TZID=Europe/Brussels:20261212T120000\r
DTEND;TZID=Europe/Brussels:20261212T130000\r
SUMMARY:Zwemles (later)\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20261224\r
DTEND;VALUE=DATE:20261226\r
SUMMARY:Kerst\r
END:VEVENT\r
END:VCALENDAR\r
"""

CARDS = """BEGIN:VCARD
VERSION:3.0
FN:Ines Bogaert
UID:ines-1
TEL:+32 470 11 11 11
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:Jarno
END:VCARD
"""


def test_splitsen_en_samenvoegen():
    items = ical.split_calendar(GOOGLE)
    assert len(items) == 2
    (uid, zwemles), (kerst_uid, kerst) = items
    assert uid == "a1@google.com"
    # Beide keren van de herhaling samen, met de tijdzone en de herinnering
    assert zwemles.count("BEGIN:VEVENT") == 2 and "BEGIN:VTIMEZONE" in zwemles
    assert "BEGIN:VALARM" in zwemles
    # Zonder UID krijgt het er een; geen tijdzone nodig
    assert f"UID:{kerst_uid}" in kerst and "VTIMEZONE" not in kerst
    assert ical.split_calendar(GOOGLE)[1][0] == kerst_uid
    assert ical.parse_calendar(kerst).summary == "Kerst"
    joined = ical.join_calendar([zwemles, kerst], "Gezin")
    assert joined.count("BEGIN:VTIMEZONE") == 1 and joined.count("BEGIN:VEVENT") == 3
    assert joined.startswith("BEGIN:VCALENDAR\r\n") and "X-WR-CALNAME:Gezin" in joined

    cards = ical.split_cards(CARDS)
    assert [u for u, _ in cards][0] == "ines-1"
    assert "UID:" in cards[1][1] and cards[1][1].rstrip().endswith("END:VCARD")
    assert ical.join_cards([t for _, t in cards]).count("BEGIN:VCARD") == 2


async def test_importeren_en_exporteren(client, admin):
    headers, _ = admin
    overview = (await client.get(API, headers=headers)).json()
    [cal], [book] = overview["calendars"], overview["addressbooks"]

    url = f"{API}/collections/{cal['id']}/import"
    r = await client.post(url, json={"data": GOOGLE}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"added": 2, "updated": 0, "failed": []}
    # Opnieuw importeren dubbelt niets, ook Kerst niet (zijn UID komt uit de inhoud)
    r = await client.post(url, json={"data": GOOGLE}, headers=headers)
    assert (r.json()["added"], r.json()["updated"]) == (0, 2)
    events = (
        await client.get(
            f"{API}/events",
            params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"},
            headers=headers,
        )
    ).json()
    # Zwemles elke zaterdag (BACKLOG punt 47), de tweede keer verschoven naar 12 uur
    assert sorted(e["summary"] for e in events) == [
        "Kerst", "Zwemles", "Zwemles", "Zwemles", "Zwemles (later)"
    ]  # fmt: skip
    later = next(e for e in events if e["summary"] == "Zwemles (later)")
    assert later["starts_at"].startswith("2026-12-12T11:00")
    # Begon in december, de tiende en laatste keer is 6 februari
    feb = (
        await client.get(
            f"{API}/events",
            params={"start": "2027-02-01T00:00:00Z", "end": "2027-03-01T00:00:00Z"},
            headers=headers,
        )
    ).json()
    assert [(e["summary"], e["starts_at"][:10]) for e in feb] == [("Zwemles", "2027-02-06")]

    r = await client.get(f"{API}/collections/{cal['id']}/export", headers=headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.headers["content-disposition"].endswith('.ics"')
    assert r.text.count("BEGIN:VEVENT") == 3 and r.text.count("BEGIN:VTIMEZONE") == 1

    r = await client.post(
        f"{API}/collections/{book['id']}/import", json={"data": CARDS}, headers=headers
    )
    assert r.json() == {"added": 2, "updated": 0, "failed": []}
    names = [c["name"] for c in (await client.get(f"{API}/contacts", headers=headers)).json()]
    assert sorted(names) == ["Ines Bogaert", "Jarno"]
    r = await client.get(f"{API}/collections/{book['id']}/export", headers=headers)
    assert r.headers["content-type"].startswith("text/vcard") and r.text.count("BEGIN:VCARD") == 2

    # Fouten: leeg, en van een ander of niet bestaand
    r = await client.post(url, json={"data": "hallo"}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "agenda_import_empty"
    other = "/api/v1/agenda/collections/00000000-0000-0000-0000-000000000000/export"
    assert (await client.get(other, headers=headers)).status_code == 404
    assert (await client.get(f"{API}/collections/{cal['id']}/export")).status_code == 401
