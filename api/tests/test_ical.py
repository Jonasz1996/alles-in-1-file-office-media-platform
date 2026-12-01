"""Randgevallen van app/ical.py (BACKLOG punt 20): herhalingen, hele dagen, tijdzones, DURATION,
lange regels en escapes. Wat de server niet uitrekent (RRULE), moet hij wel heel laten."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app import ical


def cal(*body: str) -> str:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        + "".join(f"{b}\r\n" for b in body)
        + "END:VCALENDAR\r\n"
    )


def event(*props: str) -> str:
    return cal("BEGIN:VEVENT", "UID:x", *props, "END:VEVENT")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("PT1H30M", timedelta(hours=1, minutes=30)),
        ("P1D", timedelta(days=1)),
        ("P2W", timedelta(weeks=2)),
        ("P1DT12H", timedelta(days=1, hours=12)),
        ("PT45S", timedelta(seconds=45)),
        ("-PT15M", -timedelta(minutes=15)),
        ("+PT5M", timedelta(minutes=5)),
        ("P", None),
        ("PT", None),
        ("1H", None),
        ("", None),
    ],
)
def test_duration(value, expected):
    assert ical.duration(value) == expected


def test_duration_in_plaats_van_dtend():
    p = ical.parse_calendar(event("DTSTART:20261201T090000Z", "DURATION:PT1H30M"))
    assert p.ends_at - p.starts_at == timedelta(hours=1, minutes=30)
    # Een hele dag met DURATION: P3D
    p = ical.parse_calendar(event("DTSTART;VALUE=DATE:20261224", "DURATION:P3D"))
    assert (p.ends_at - p.starts_at).days == 3
    # DTEND wint als er beide staan (dat mag niet, maar sommige apps doen het)
    p = ical.parse_calendar(
        event("DTSTART:20261201T090000Z", "DTEND:20261201T100000Z", "DURATION:PT5H")
    )
    assert p.ends_at == datetime(2026, 12, 1, 10, tzinfo=UTC)


def test_tijdzones():
    brussel = ical.parse_calendar(event("DTSTART;TZID=Europe/Brussels:20260701T100000"))
    assert brussel.starts_at == datetime(2026, 7, 1, 8, tzinfo=UTC)  # zomertijd: +2
    winter = ical.parse_calendar(event('DTSTART;TZID="Europe/Brussels":20260115T100000'))
    assert winter.starts_at == datetime(2026, 1, 15, 9, tzinfo=UTC)
    # Een onbekende zone (Outlook-namen): UTC, geen fout
    vreemd = ical.parse_calendar(event("DTSTART;TZID=W. Europe Standard Time:20260115T100000"))
    assert vreemd.starts_at == datetime(2026, 1, 15, 10, tzinfo=UTC)
    # Zwevende tijd (geen zone): de zone van het platform
    zwevend = ical.parse_calendar(event("DTSTART:20260115T100000"), "Europe/Brussels")
    assert zwevend.starts_at == datetime(2026, 1, 15, 9, tzinfo=UTC)
    # Onzin: geen begin
    assert ical.parse_calendar(event("DTSTART:morgen")).starts_at is None
    assert ical.parse_calendar(event("DTSTART:20261345T250000Z")).starts_at is None


def test_hele_dagen():
    zonder_einde = ical.parse_calendar(event("DTSTART;VALUE=DATE:20261231"))
    assert zonder_einde.starts_at == datetime(2026, 12, 31, tzinfo=UTC)
    assert zonder_einde.ends_at == datetime(2027, 1, 1, tzinfo=UTC)
    # Zonder VALUE=DATE maar met alleen een datum
    kaal = ical.parse_calendar(event("DTSTART:20260229"))  # bestaat niet: geen schrikkeljaar
    assert kaal.starts_at is None
    schrikkel = ical.parse_calendar(event("DTSTART:20280229"))
    assert schrikkel.ends_at == datetime(2028, 3, 1, tzinfo=UTC)


def test_herhalingen_blijven_heel():
    """RRULE (met UNTIL of COUNT), EXDATE en een uitzondering met RECURRENCE-ID: de server neemt
    de eerste keer als begin en laat de regels staan, ook na wijzigen in de web-app."""
    text = cal(
        "BEGIN:VEVENT",
        "UID:wekelijks",
        "SUMMARY:Training",
        "DTSTART:20261202T180000Z",
        "DTEND:20261202T193000Z",
        "RRULE:FREQ=WEEKLY;UNTIL=20270630T000000Z;BYDAY=WE",
        "EXDATE:20261230T180000Z",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "UID:wekelijks",
        "RECURRENCE-ID:20261209T180000Z",
        "SUMMARY:Training (verzet)",
        "DTSTART:20261210T180000Z",
        "END:VEVENT",
    )
    p = ical.parse_calendar(text)
    assert p.summary == "Training" and p.starts_at == datetime(2026, 12, 2, 18, tzinfo=UTC)
    edited = ical.edit_event(
        text,
        "Training",
        datetime(2026, 12, 2, 19, tzinfo=UTC),
        datetime(2026, 12, 2, 20, tzinfo=UTC),
    )
    assert "RRULE:FREQ=WEEKLY;UNTIL=20270630T000000Z;BYDAY=WE" in edited
    assert "EXDATE:20261230T180000Z" in edited and "Training (verzet)" in edited
    # Alleen het eerste VEVENT verandert: de uitzondering houdt haar eigen DTSTART
    assert "DTSTART:20261210T180000Z" in edited and edited.count("DTSTART") == 2
    count = ical.parse_calendar(event("DTSTART:20261201T090000Z", "RRULE:FREQ=DAILY;COUNT=5"))
    assert count.ends_at == count.starts_at


def test_lange_regels_en_escapes():
    lang = "Ä" * 100 + " eind"
    text = ical.build_event(
        "u", lang, datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 1, 1, tzinfo=UTC)
    )
    lines = text.split("\r\n")
    assert all(len(line.encode()) <= 75 for line in lines)
    # Geen half UTF-8-teken op een vouw: elke regel is op zich geldige UTF-8
    for line in lines:
        line.encode().decode()
    assert ical.parse_calendar(text).summary == lang
    # Escapes in één keer: \\n is een backslash en een n, geen regeleinde
    assert ical.unescape("a\\\\nb") == "a\\nb"
    assert ical.unescape("a\\nb\\Nc\\,d\;e") == "a\nb\nc,d;e"
    for raw in ("a\\b", "x;y,z", "regel 1\nregel 2", "\\n letterlijk"):
        assert ical.unescape(ical.escape(raw)) == raw
    # Vervolgregels met een tab
    assert ical.unfold("SUMMARY:een\r\n\ttwee\r\n drie") == ["SUMMARY:eentweedrie"]
