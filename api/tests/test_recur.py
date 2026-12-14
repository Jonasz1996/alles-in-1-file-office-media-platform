"""Herhalende afspraken (BACKLOG punt 47): app/recur.py."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app import ical, recur


def cal(*lines: str, extra: str = "") -> str:
    body = "\r\n".join(lines)
    return (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x\r\nSUMMARY:Test\r\n"
        f"{body}\r\nEND:VEVENT\r\n{extra}END:VCALENDAR\r\n"
    )


def u(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)


def starts(data: str, a: datetime, b: datetime) -> list[datetime]:
    p = ical.parse_calendar(data)
    assert p.starts_at and p.ends_at
    return [o.start for o in recur.occurrences(data, p.starts_at, p.ends_at, a, b)]


def test_zonder_rrule_alleen_de_eerste_keer():
    data = cal("DTSTART:20261201T090000Z", "DTEND:20261201T100000Z")
    assert starts(data, u(2026, 12, 1), u(2027, 1, 1)) == [u(2026, 12, 1, 9)]
    assert starts(data, u(2027, 1, 1), u(2027, 2, 1)) == []


def test_dagelijks_met_interval_en_count():
    data = cal("DTSTART:20261201T090000Z", "DTEND:20261201T093000Z",
               "RRULE:FREQ=DAILY;INTERVAL=2;COUNT=4")  # fmt: skip
    assert starts(data, u(2026, 11, 1), u(2027, 1, 1)) == [
        u(2026, 12, 1, 9), u(2026, 12, 3, 9), u(2026, 12, 5, 9), u(2026, 12, 7, 9)
    ]  # fmt: skip


def test_wekelijks_byday_in_brusselse_tijd_over_zomertijd_heen():
    data = cal("DTSTART;TZID=Europe/Brussels:20260316T090000",
               "DTEND;TZID=Europe/Brussels:20260316T100000",
               "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20260401T000000Z")  # fmt: skip
    got = starts(data, u(2026, 3, 1), u(2026, 5, 1))
    # 9 uur Brussel: UTC 8 uur in de wintertijd, 7 uur vanaf 29 maart
    assert got == [
        u(2026, 3, 16, 8), u(2026, 3, 18, 8), u(2026, 3, 23, 8), u(2026, 3, 25, 8),
        u(2026, 3, 30, 7),
    ]  # fmt: skip


def test_maandelijks_tweede_dinsdag_en_laatste_vrijdag():
    data = cal("DTSTART:20260113T180000Z", "DTEND:20260113T190000Z",
               "RRULE:FREQ=MONTHLY;BYDAY=2TU")  # fmt: skip
    assert starts(data, u(2026, 2, 1), u(2026, 4, 1)) == [u(2026, 2, 10, 18), u(2026, 3, 10, 18)]
    data = cal("DTSTART;VALUE=DATE:20260130", "RRULE:FREQ=MONTHLY;BYDAY=-1FR")
    assert starts(data, u(2026, 2, 1), u(2026, 4, 1)) == [u(2026, 2, 27), u(2026, 3, 27)]


def test_maandelijks_op_de_31e_slaat_korte_maanden_over_en_laatste_dag():
    data = cal("DTSTART:20260131T100000Z", "RRULE:FREQ=MONTHLY")
    assert starts(data, u(2026, 2, 1), u(2026, 6, 1)) == [u(2026, 3, 31, 10), u(2026, 5, 31, 10)]
    data = cal("DTSTART:20260131T100000Z", "RRULE:FREQ=MONTHLY;BYMONTHDAY=-1")
    assert starts(data, u(2026, 2, 1), u(2026, 4, 1)) == [u(2026, 2, 28, 10), u(2026, 3, 31, 10)]


def test_werkdag_met_bysetpos():
    # De laatste werkdag van de maand
    data = cal("DTSTART:20260130T120000Z",
               "RRULE:FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1")  # fmt: skip
    assert starts(data, u(2026, 2, 1), u(2026, 6, 1)) == [
        u(2026, 2, 27, 12), u(2026, 3, 31, 12), u(2026, 4, 30, 12), u(2026, 5, 29, 12)
    ]  # fmt: skip


def test_jaarlijks_verjaardag_en_29_februari():
    data = cal("DTSTART;VALUE=DATE:19900707", "DTEND;VALUE=DATE:19900708", "RRULE:FREQ=YEARLY")
    assert starts(data, u(2026, 7, 1), u(2026, 8, 1)) == [u(2026, 7, 7)]
    data = cal("DTSTART;VALUE=DATE:20240229", "RRULE:FREQ=YEARLY")
    assert starts(data, u(2025, 1, 1), u(2029, 1, 1)) == [u(2028, 2, 29)]
    data = cal("DTSTART:20261126T090000Z", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=4TH")
    assert starts(data, u(2027, 11, 1), u(2027, 12, 1)) == [u(2027, 11, 25, 9)]


def test_exdate_rdate_en_gewijzigde_keer():
    extra = (
        "BEGIN:VEVENT\r\nUID:x\r\nRECURRENCE-ID:20261203T090000Z\r\n"
        "DTSTART:20261203T140000Z\r\nDTEND:20261203T150000Z\r\nSUMMARY:Later\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:x\r\nRECURRENCE-ID:20261204T090000Z\r\n"
        "DTSTART:20261204T090000Z\r\nSTATUS:CANCELLED\r\nEND:VEVENT\r\n"
    )
    data = cal("DTSTART:20261201T090000Z", "DTEND:20261201T100000Z",
               "RRULE:FREQ=DAILY;COUNT=5", "EXDATE:20261202T090000Z",
               "RDATE:20261210T090000Z", extra=extra)  # fmt: skip
    p = ical.parse_calendar(data)
    assert p.starts_at and p.ends_at
    got = recur.occurrences(data, p.starts_at, p.ends_at, u(2026, 12, 1), u(2027, 1, 1))
    assert got == [
        (u(2026, 12, 1, 9), u(2026, 12, 1, 10), None),
        (u(2026, 12, 3, 14), u(2026, 12, 3, 15), "Later"),
        (u(2026, 12, 5, 9), u(2026, 12, 5, 10), None),
        (u(2026, 12, 10, 9), u(2026, 12, 10, 10), None),
    ]


def test_lang_geleden_begonnen_en_raakt_het_venster_met_zijn_einde():
    # Elke dag sinds 2000, van 23 tot 1 uur: de keer van de avond ervoor raakt het venster
    data = cal("DTSTART:20000101T230000Z", "DTEND:20000102T010000Z", "RRULE:FREQ=DAILY")
    got = starts(data, u(2026, 12, 1), u(2026, 12, 3))
    assert got == [u(2026, 11, 30, 23), u(2026, 12, 1, 23), u(2026, 12, 2, 23)]
    # Met COUNT moet hij van het begin tellen, en vindt hij ze toch
    data = cal("DTSTART:20000101T230000Z", "RRULE:FREQ=DAILY;COUNT=20000")
    assert len(starts(data, u(2026, 12, 1), u(2026, 12, 8))) == 7


def test_onbekend_of_kapot_geeft_de_eerste_keer():
    for rule in ("FREQ=HOURLY", "FREQ=DAILY;BYHOUR=9", "FREQ=WEEKLY;BYDAY=XX",
                 "FREQ=MONTHLY;BYMONTHDAY=0", "FREQ=DAILY;INTERVAL=x", "GARBAGE"):  # fmt: skip
        data = cal("DTSTART:20261201T090000Z", f"RRULE:{rule}")
        assert starts(data, u(2026, 12, 1), u(2027, 1, 1)) == [u(2026, 12, 1, 9)], rule


def test_onmogelijke_regel_houdt_de_server_niet_op():
    import time

    data = cal("DTSTART:20260101T090000Z", "RRULE:FREQ=MONTHLY;BYMONTH=2;BYMONTHDAY=31")
    t0 = time.monotonic()
    assert starts(data, u(2026, 1, 1), u(2026, 3, 1)) == [u(2026, 1, 1, 9)]
    data = cal("DTSTART:20260101T090000Z", "RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30")
    assert starts(data, u(2099, 1, 1), u(2099, 3, 1)) == []
    data = cal("DTSTART:00010101T090000Z", "RRULE:FREQ=DAILY;INTERVAL=1")
    assert len(starts(data, u(9999, 12, 1), u(9999, 12, 31))) == 30
    assert time.monotonic() - t0 < 2


def test_venster_zonder_duur():
    data = cal("DTSTART:20261201T090000Z", "RRULE:FREQ=WEEKLY")
    assert starts(data, u(2026, 12, 8, 9), u(2026, 12, 8, 9) + timedelta(minutes=1)) == [
        u(2026, 12, 8, 9)
    ]
