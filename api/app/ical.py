"""Het weinige dat de server uit iCalendar (RFC 5545) en vCard (RFC 6350) leest (BACKLOG punt 11).

De server bewaart een afspraak of contact als de tekst die de client stuurde, en haalt er alleen
uit wat hij zelf nodig heeft: het UID (uniek per agenda), het soort onderdeel (VEVENT, VTODO), en
voor de web-app het begin, einde en de titel (of de naam van een contact). Herhalingen (RRULE)
rekent hij niet uit: begin en einde zijn die van de eerste keer.

Alleen de standaardbibliotheek (zoneinfo voor TZID).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

COMPONENTS = ("VEVENT", "VTODO", "VJOURNAL")


@dataclass
class Parsed:
    uid: str | None
    component: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    summary: str | None


def unfold(text: str) -> list[str]:
    """De regels, met de vervolgregels (beginnen met een spatie of tab) eraan geplakt."""
    out: list[str] = []
    for line in re.split(r"\r\n|\n|\r", text):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line:
            out.append(line)
    return out


def split(line: str) -> tuple[str, dict[str, str], str]:
    """'DTSTART;TZID=Europe/Brussels:20261201T100000' → ('DTSTART', {'TZID': ...}, '2026...')."""
    head, _, value = line.partition(":")
    name, *params = head.split(";")
    p: dict[str, str] = {}
    for item in params:
        k, _, v = item.partition("=")
        p[k.upper()] = v.strip('"')
    return name.upper(), p, value


def unescape(value: str) -> str:
    return (
        value.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";")
    ).replace("\\\\", "\\")


def when(value: str, params: dict[str, str], default_tz: str = "UTC") -> datetime | None:
    """Een DATE of DATE-TIME als tijd met zone (UTC als de zone onbekend is)."""
    value = value.strip()
    try:
        if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
            d = date(int(value[:4]), int(value[4:6]), int(value[6:8]))
            return datetime.combine(d, time(0), tzinfo=UTC)
        m = re.fullmatch(r"(\d{8})T(\d{6})(Z?)", value)
        if not m:
            return None
        naive = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        if m.group(3):
            return naive.replace(tzinfo=UTC)
        try:
            zone = ZoneInfo(params.get("TZID") or default_tz)
        except (ZoneInfoNotFoundError, ValueError):
            zone = ZoneInfo("UTC")
        return naive.replace(tzinfo=zone).astimezone(UTC)
    except ValueError:
        return None


def parse_calendar(text: str, default_tz: str = "UTC") -> Parsed:
    lines = unfold(text)
    component = None
    uid = summary = None
    start = end = None
    all_day = False
    depth = inside = 0
    for line in lines:
        name, params, value = split(line)
        if name == "BEGIN":
            depth += 1
            if component is None and value.upper() in COMPONENTS:
                component = value.upper()
                inside = depth
            continue
        if name == "END":
            if component is not None and depth == inside and value.upper() == component:
                break
            depth -= 1
            continue
        if component is None or depth != inside:
            continue
        if name == "UID":
            uid = value.strip()[:255]
        elif name == "SUMMARY":
            summary = unescape(value)[:300]
        elif name == "DTSTART":
            start = when(value, params, default_tz)
            all_day = params.get("VALUE") == "DATE" or bool(re.fullmatch(r"\d{8}", value.strip()))
        elif name in ("DTEND", "DUE"):
            end = when(value, params, default_tz)
    if start is not None and end is None:
        end = start + (timedelta(days=1) if all_day else timedelta(0))
    return Parsed(uid, component, start, end, summary)


def parse_vcard(text: str) -> Parsed:
    uid = summary = None
    for line in unfold(text):
        name, _params, value = split(line)
        # Een groep ervoor (item1.EMAIL) telt niet voor UID en FN
        if name == "UID":
            uid = value.strip()[:255]
        elif name == "FN":
            summary = unescape(value)[:300]
    return Parsed(uid, "VCARD", None, None, summary)


def looks_like(text: str, kind: str) -> bool:
    """Is dit een iCalendar-object (calendar) of een vCard (addressbook)?"""
    first = next((ln for ln in unfold(text)), "").strip().upper()
    return first == ("BEGIN:VCALENDAR" if kind == "calendar" else "BEGIN:VCARD")
