"""Stresstests voor de iCal- en vCard-lezer (BACKLOG punt 52): wat een client of een abonnement
ook stuurt, app/ical.py, app/recur.py en de verjaardagen geven een antwoord of None, nooit een
uitzondering, en blijven snel. Vaste seeds, zodat een fout altijd terugkomt."""

from __future__ import annotations

import random
import time
from datetime import UTC, datetime, timedelta

import pytest

from app import ical, recur
from app.routers.agenda import birthday_of

CORPUS = [
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:a\r\n"
    "DTSTART;TZID=Europe/Brussels:20261201T090000\r\nDTEND;TZID=Europe/Brussels:20261201T100000\r\n"
    "SUMMARY:Overleg\\, kort\r\nRRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=10\r\n"
    "EXDATE;TZID=Europe/Brussels:20261203T090000\r\n"
    "BEGIN:VALARM\r\nTRIGGER:-PT15M\r\nEND:VALARM\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:a\r\nRECURRENCE-ID;TZID=Europe/Brussels:20261207T090000\r\n"
    "DTSTART;TZID=Europe/Brussels:20261207T110000\r\nDURATION:PT1H\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n",
    "BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:t\r\nSUMMARY:Taak\r\nDUE;VALUE=DATE:20261205\r\n"
    "STATUS:NEEDS-ACTION\r\nEND:VTODO\r\nEND:VCALENDAR\r\n",
    "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:m\r\nDTSTART;VALUE=DATE:20260131\r\n"
    "RRULE:FREQ=MONTHLY;BYMONTHDAY=-1;BYSETPOS=1;UNTIL=20271231\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
    "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:c\r\nFN:Eva Peeters\r\nitem1.EMAIL:eva@example.org\r\n"
    "BDAY:1990-07-07\r\nEND:VCARD\r\n",
]
LO, HI = datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 3, 1, tzinfo=UTC)
JUNK = [
    "\x00", "\r", "\n ", ":", ";", "=", ",", "\\", "\"", "Z", "T", "-", "+", "é", "😀", "999999",
    "BEGIN:VEVENT", "END:VEVENT", "BEGIN:VALARM", "RRULE:FREQ=DAILY", "TZID=Mars/Olympus",
    "VALUE=DATE", "COUNT=999999999", "INTERVAL=0", "BYDAY=-99MO", "BYSETPOS=-366", "00000000",
    "99991231T235959Z", "00010101", "P99999999W", "--0230",
]  # fmt: skip


def mutate(rng: random.Random, text: str) -> str:
    chars = list(text)
    for _ in range(rng.randint(1, 8)):
        op = rng.random()
        i = rng.randrange(len(chars) + 1)
        if op < 0.35:
            chars[i:i] = list(rng.choice(JUNK))
        elif op < 0.6 and chars:
            del chars[i : i + rng.randint(1, 20)]
        elif op < 0.8 and chars:
            j = rng.randrange(len(chars))
            chars[i:i] = chars[j : j + rng.randint(1, 40)]
        elif chars:
            chars[min(i, len(chars) - 1)] = chr(rng.randrange(32, 0x2FF))
    return "".join(chars)


def read_all(text: str) -> None:
    """Alles wat de server met een tekst van buiten doet."""
    p = ical.parse_calendar(text, "Europe/Brussels")
    ical.parse_vcard(text)
    ical.split_calendar(text)
    ical.split_cards(text)
    ical.calendar_name(text)
    ical.event_text(text)
    ical.todo_info(text, "Europe/Brussels")
    birthday_of(text)
    start = p.starts_at or LO
    end = p.ends_at or start
    recur.occurrences(text, start, max(end, start), LO, HI, "Europe/Brussels")


@pytest.mark.parametrize("seed", range(8))
def test_gemuteerd(seed):
    rng = random.Random(seed)
    t0 = time.monotonic()
    for _ in range(300):
        read_all(mutate(rng, rng.choice(CORPUS)))
    assert time.monotonic() - t0 < 20


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\x00" * 1000,
        "BEGIN:VCALENDAR\r\n" + "BEGIN:VEVENT\r\n" * 20000,
        "END:VEVENT\r\n" * 20000,
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:" + "x" * 2_000_000 + "\r\nEND:VEVENT\r\n",
        "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\n" + " a\r\n" * 50000 + "END:VEVENT\r\n",
        "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\nRRULE:FREQ=DAILY;BYDAY="
        + ",".join(["MO"] * 5000) + "\r\nEND:VEVENT\r\n",
        "BEGIN:VEVENT\r\nDTSTART:00010101T000000Z\r\nRRULE:FREQ=YEARLY;INTERVAL=1\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:99991231T235959Z\r\nDTEND:99991231T235959Z\r\n"
        "RRULE:FREQ=DAILY\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\nRRULE:FREQ=DAILY;INTERVAL=999999999999\r\n"
        "END:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\nRRULE:FREQ=WEEKLY;COUNT=999999999999999\r\n"
        "END:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\nEXDATE:"
        + ",".join(["20260102T000000Z"] * 20000) + "\r\nRRULE:FREQ=DAILY\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART;TZID=../../etc/passwd:20260101T090000\r\nRRULE:FREQ=DAILY\r\n"
        "END:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:20260101T090000Z\r\nDURATION:P999999999999W\r\nEND:VEVENT",
        "BEGIN:VCARD\r\nBDAY:--0229\r\nBDAY:0000-00-00\r\nEND:VCARD",
        "BEGIN:VEVENT\r\nDTSTART:99991231T120000Z\r\nDURATION:P2W\r\nRRULE:FREQ=DAILY\r\n"
        "END:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:99991231\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART;TZID=Pacific/Kiritimati:99991231T230000\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART;TZID=America/Adak:00010101T000000\r\nRRULE:FREQ=DAILY\r\n"
        "END:VEVENT",
        "BEGIN:VEVENT\r\nUID:x\r\nRECURRENCE-ID:20260102T000000Z\r\nDTSTART:99991231T000000Z\r\n"
        "DURATION:P1W\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\n"
        "RRULE:FREQ=DAILY\r\nEND:VEVENT",
        "BEGIN:VEVENT\r\nDTSTART:20260101T090000Z\r\nDTEND:20260101T080000Z\r\n"
        "RRULE:FREQ=DAILY;UNTIL=2026\r\nEND:VEVENT",
    ],
    ids=lambda t: f"{len(t)}b",
)  # fmt: skip
def test_vreemde_invoer(text):
    t0 = time.monotonic()
    read_all(text)
    assert time.monotonic() - t0 < 5


def test_veel_herhalingen_blijft_begrensd():
    data = "BEGIN:VEVENT\r\nDTSTART:20260101T000000Z\r\nRRULE:FREQ=DAILY\r\nEND:VEVENT"
    at = datetime(2026, 1, 1, tzinfo=UTC)
    got = recur.occurrences(data, at, at, at, at + timedelta(days=60))
    assert len(got) == 60
