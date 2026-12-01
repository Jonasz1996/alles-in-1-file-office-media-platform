"""Het weinige dat de server uit iCalendar (RFC 5545) en vCard (RFC 6350) leest (BACKLOG punt 11).

De server bewaart een afspraak of contact als de tekst die de client stuurde, en haalt er alleen
uit wat hij zelf nodig heeft: het UID (uniek per agenda), het soort onderdeel (VEVENT, VTODO), en
voor de web-app het begin, einde en de titel (of de naam van een contact). Herhalingen (RRULE)
rekent hij niet uit: begin en einde zijn die van de eerste keer.

Alleen de standaardbibliotheek (zoneinfo voor TZID).
"""

from __future__ import annotations

import re
import uuid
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


ESCAPED = re.compile(r"\\([\\,;nN])")


def unescape(value: str) -> str:
    """In één keer, zodat een geëscapete backslash voor een n geen regeleinde wordt."""
    return ESCAPED.sub(lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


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
    except (ValueError, OverflowError):  # 99991231T230000 in een zone voor UTC (punt 52)
        return None


DURATION = re.compile(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def duration(value: str) -> timedelta | None:
    """Een DURATION (RFC 5545 §3.3.6), zoals PT1H30M of P1D; None als het er geen is.
    Sommige apps (iOS) schrijven DURATION in plaats van DTEND."""
    m = DURATION.fullmatch(value.strip().upper())
    if not m or not any(m.group(i) for i in range(2, 7)):
        return None
    w, d, h, mi, sec = (int(m.group(i) or 0) for i in range(2, 7))
    try:
        length = timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=sec)
    except OverflowError:  # P999999999999W (BACKLOG punt 52)
        return None
    return -length if m.group(1) == "-" else length


def parse_calendar(text: str, default_tz: str = "UTC") -> Parsed:
    lines = unfold(text)
    component = None
    uid = summary = None
    start = end = None
    all_day = False
    length: timedelta | None = None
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
        elif name == "DURATION":
            length = duration(value)
    try:
        if start is not None and end is None and length is not None:
            end = start + length
        if start is not None and end is None:
            end = start + (timedelta(days=1) if all_day else timedelta(0))
    except OverflowError:  # voorbij het jaar 9999 (BACKLOG punt 52)
        end = start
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


# --- Schrijven (BACKLOG punt 17: afspraken maken en wijzigen in de web-app) ---------------------

PRODID = "-//Platform//Agenda//NL"
# Wat de web-app van een afspraak wijzigt; de rest (herinneringen, deelnemers, ...) blijft staan
EDITED = ("SUMMARY", "DTSTART", "DTEND", "DURATION", "LOCATION", "DESCRIPTION")


def escape(value: str) -> str:
    """Tekst voor een TEXT-waarde (RFC 5545 §3.3.11)."""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold(line: str) -> str:
    """Een regel van hoogstens 75 bytes per stuk, vervolgregels met een spatie (§3.1); nooit
    midden in een UTF-8-teken."""
    out: list[str] = []
    current, size = "", 0
    for ch in line:
        n = len(ch.encode())
        if size + n > (75 if not out else 74):
            out.append(current)
            current, size = "", 0
        current += ch
        size += n
    out.append(current)
    return "\r\n ".join(out)


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _times(start: datetime, end: datetime, all_day: bool) -> list[str]:
    if all_day:
        # Een hele dag: DTEND is de dag ná de laatste dag (exclusief)
        last = max(end.date(), start.date() + timedelta(days=1))
        return [
            f"DTSTART;VALUE=DATE:{start.date():%Y%m%d}",
            f"DTEND;VALUE=DATE:{last:%Y%m%d}",
        ]
    return [f"DTSTART:{_stamp(start)}", f"DTEND:{_stamp(max(end, start))}"]


def _fields(
    summary: str, start: datetime, end: datetime, all_day: bool, location: str, description: str
) -> list[str]:
    lines = [f"SUMMARY:{escape(summary)}", *_times(start, end, all_day)]
    if location:
        lines.append(f"LOCATION:{escape(location)}")
    if description:
        lines.append(f"DESCRIPTION:{escape(description)}")
    return lines


def build_event(
    uid: str,
    summary: str,
    start: datetime,
    end: datetime,
    *,
    all_day: bool = False,
    location: str = "",
    description: str = "",
    now: datetime | None = None,
) -> str:
    """Een nieuwe VCALENDAR met één VEVENT; tijden in UTC (geen VTIMEZONE nodig)."""
    stamp = _stamp(now or datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"CREATED:{stamp}",
        f"LAST-MODIFIED:{stamp}",
        *_fields(summary, start, end, all_day, location, description),
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def edit_event(
    text: str,
    summary: str,
    start: datetime,
    end: datetime,
    *,
    all_day: bool = False,
    location: str = "",
    description: str = "",
    now: datetime | None = None,
) -> str:
    """Wijzigt titel, tijden, plaats en beschrijving van het eerste VEVENT; al de rest blijft
    zoals de client het schreef. SEQUENCE één hoger, DTSTAMP en LAST-MODIFIED nu."""
    stamp = _stamp(now or datetime.now(UTC))
    out: list[str] = []
    depth = inside = 0
    seen = done = False
    sequence = 0
    for line in unfold(text):
        name, _params, value = split(line)
        if name == "BEGIN":
            depth += 1
            if not seen and value.strip().upper() == "VEVENT":
                seen, inside = True, depth
            out.append(line)
            continue
        if name == "END":
            if seen and not done and depth == inside and value.strip().upper() == "VEVENT":
                out += [
                    f"SEQUENCE:{sequence + 1}",
                    f"DTSTAMP:{stamp}",
                    f"LAST-MODIFIED:{stamp}",
                    *_fields(summary, start, end, all_day, location, description),
                ]
                done = True
            depth -= 1
            out.append(line)
            continue
        if seen and not done and depth == inside:
            if name == "SEQUENCE":
                sequence = int(value) if value.strip().isdigit() else 0
                continue
            if name in (*EDITED, "DTSTAMP", "LAST-MODIFIED"):
                continue
        out.append(line)
    if not done:
        raise ValueError("geen VEVENT")
    return "\r\n".join(fold(line) for line in out) + "\r\n"


def event_text(text: str) -> dict[str, str]:
    """LOCATION en DESCRIPTION van het eerste VEVENT (voor het formulier in de web-app)."""
    found: dict[str, str] = {"location": "", "description": ""}
    depth = inside = 0
    for line in unfold(text):
        name, _params, value = split(line)
        if name == "BEGIN":
            depth += 1
            if not inside and value.strip().upper() == "VEVENT":
                inside = depth
            continue
        if name == "END":
            if inside and depth == inside:
                break
            depth -= 1
            continue
        if inside and depth == inside and name in ("LOCATION", "DESCRIPTION"):
            found[name.lower()] = unescape(value)
    return found


# --- Contacten schrijven (BACKLOG punt 18) -------------------------------------------------------

# Wat de web-app van een contact wijzigt; foto, adres, verjaardag en de rest blijven staan
CARD_EDITED = ("FN", "N", "EMAIL", "TEL", "ORG", "REV")


def _name_parts(full: str) -> str:
    """N (achternaam;voornaam;;;) uit een volledige naam: het laatste woord is de achternaam."""
    first, _, last = full.strip().rpartition(" ")
    return f"{escape(last)};{escape(first)};;;"


def _card_fields(
    name: str, emails: list[str], phones: list[str], org: str, now: datetime
) -> list[str]:
    lines = [f"FN:{escape(name)}", f"N:{_name_parts(name)}"]
    lines += [f"EMAIL;TYPE=INTERNET:{escape(m)}" for m in emails if m.strip()]
    lines += [f"TEL;TYPE=CELL:{escape(p)}" for p in phones if p.strip()]
    if org.strip():
        lines.append(f"ORG:{escape(org.strip())}")
    lines.append(f"REV:{_stamp(now)}")
    return lines


def build_card(
    uid: str,
    name: str,
    emails: list[str],
    phones: list[str],
    org: str = "",
    now: datetime | None = None,
) -> str:
    """Een nieuwe vCard 3.0 (die kennen DAVx⁵, iOS en Thunderbird allemaal)."""
    lines = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"PRODID:{PRODID}",
        f"UID:{uid}",
        *_card_fields(name, emails, phones, org, now or datetime.now(UTC)),
        "END:VCARD",
    ]
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def edit_card(
    text: str,
    name: str,
    emails: list[str],
    phones: list[str],
    org: str = "",
    now: datetime | None = None,
) -> str:
    """Wijzigt naam, e-mail, telefoon en organisatie; al de rest zoals de app het schreef."""
    out: list[str] = []
    done = False
    for line in unfold(text):
        prop, _params, value = split(line)
        if prop == "END" and value.strip().upper() == "VCARD" and not done:
            out += _card_fields(name, emails, phones, org, now or datetime.now(UTC))
            done = True
        elif prop.rsplit(".", 1)[-1] in CARD_EDITED:
            continue
        out.append(line)
    if not done:
        raise ValueError("geen VCARD")
    return "\r\n".join(fold(line) for line in out) + "\r\n"


# --- Importeren en exporteren (BACKLOG punt 27) -------------------------------------------------
#
# Eén .ics met veel afspraken (een export van Google of Nextcloud) wordt per UID één object, zoals
# CalDAV ze bewaart: met de VTIMEZONE's die het gebruikt. Eén .vcf met veel contacten wordt per
# VCARD één object. Andersom plakt exporteren alles weer aan elkaar. De regels blijven zoals ze
# waren (ook gevouwen regels): alleen BEGIN en END worden gelezen.


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _blocks(lines: list[str], names: tuple[str, ...]) -> list[tuple[str, list[str]]]:
    """De blokken (naam, regels incl. BEGIN en END) met een van deze namen, op het eerste niveau
    waar ze voorkomen; wat erin genest is (VALARM), hoort bij het blok."""
    out: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    name = ""
    depth = 0
    for line in lines:
        upper = line.upper()
        if current is None:
            if upper.startswith("BEGIN:") and upper[6:].strip() in names:
                name, current, depth = upper[6:].strip(), [line], 1
            continue
        current.append(line)
        if upper.startswith("BEGIN:"):
            depth += 1
        elif upper.startswith("END:"):
            depth -= 1
            if depth == 0:
                out.append((name, current))
                current = None
    return out


def calendar_name(text: str) -> str | None:
    """De naam van een agenda (X-WR-CALNAME), uit de kop vóór het eerste onderdeel."""
    head: list[str] = []
    for line in _lines(text):
        if line.upper().startswith("BEGIN:") and line.upper() != "BEGIN:VCALENDAR":
            break
        head.append(line)
    name = _prop(head, "X-WR-CALNAME")
    return unescape(name)[:200] or None if name else None


def _prop(block: list[str], key: str) -> str | None:
    for line in block:
        if line[:1] in (" ", "\t"):
            continue
        k, _params, value = split(line)
        if k == key:
            return value.strip()
    return None


def split_calendar(text: str) -> list[tuple[str, str]]:
    """(uid, tekst) per UID: de onderdelen met dat UID (ook uitzonderingen met RECURRENCE-ID) en
    de VTIMEZONE's die ze noemen. Een onderdeel zonder UID krijgt er een uit zijn
    inhoud (_content_uid)."""
    lines = _lines(text)
    zones = {(_prop(b, "TZID") or ""): b for _n, b in _blocks(lines, ("VTIMEZONE",))}
    groups: dict[str, list[list[str]]] = {}
    for _name, block in _blocks(lines, COMPONENTS):
        uid = _prop(block, "UID")
        if not uid:
            uid = f"{_content_uid(block)}@platform"
            block = [block[0], f"UID:{uid}", *block[1:]]
        groups.setdefault(uid, []).append(block)
    out = []
    for uid, blocks in groups.items():
        body = [line for b in blocks for line in b]
        joined = "\n".join(body)
        used = [z for tzid, z in zones.items() if tzid and f"TZID={tzid}" in joined]
        parts = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}"]
        parts += [line for z in used for line in z] + body + ["END:VCALENDAR"]
        out.append((uid, "\r\n".join(parts) + "\r\n"))
    return out


def join_calendar(texts: list[str], name: str = "") -> str:
    """Eén .ics met alle onderdelen; elke VTIMEZONE één keer."""
    zones: dict[str, list[str]] = {}
    body: list[str] = []
    for text in texts:
        lines = _lines(text)
        for _n, z in _blocks(lines, ("VTIMEZONE",)):
            zones.setdefault(_prop(z, "TZID") or "", z)
        for _n, b in _blocks(lines, COMPONENTS):
            body += b
    parts = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}"]
    if name:
        parts.append(fold(f"X-WR-CALNAME:{escape(name)}"))
    parts += [line for z in zones.values() for line in z] + body + ["END:VCALENDAR"]
    return "\r\n".join(parts) + "\r\n"


def split_cards(text: str) -> list[tuple[str, str]]:
    """(uid, tekst) per VCARD; een kaart zonder UID krijgt er een."""
    out = []
    for _n, block in _blocks(_lines(text), ("VCARD",)):
        uid = _prop(block, "UID")
        if not uid:
            uid = _content_uid(block)
            block = [*block[:-1], f"UID:{uid}", block[-1]]
        out.append((uid, "\r\n".join(block) + "\r\n"))
    return out


def join_cards(texts: list[str]) -> str:
    return "".join(t if t.endswith("\n") else t + "\r\n" for t in texts)


def _content_uid(block: list[str]) -> str:
    """Een UID uit de inhoud: hetzelfde bestand nog eens importeren geeft hetzelfde UID, dus
    geen dubbele afspraken of contacten."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "\n".join(block)))


# --- Taken (BACKLOG punt 28) --------------------------------------------------------------------
#
# Een taak is een VTODO. De web-app maakt er een (titel en eventueel een datum), vinkt hem af of
# weer aan; de rest (herinneringen, prioriteit, beschrijving van Tasks.org) blijft staan.


def build_todo(uid: str, summary: str, due: date | None = None, now: datetime | None = None) -> str:
    stamp = _stamp(now or datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "BEGIN:VTODO",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"CREATED:{stamp}",
        f"LAST-MODIFIED:{stamp}",
        f"SUMMARY:{escape(summary)}",
        *([f"DUE;VALUE=DATE:{due:%Y%m%d}"] if due else []),
        "STATUS:NEEDS-ACTION",
        "END:VTODO",
        "END:VCALENDAR",
    ]
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


TODO_STATE = ("STATUS", "COMPLETED", "PERCENT-COMPLETE", "SEQUENCE", "DTSTAMP", "LAST-MODIFIED")


def set_todo_done(text: str, done: bool, now: datetime | None = None) -> str:
    """De eerste VTODO afgevinkt (STATUS:COMPLETED, COMPLETED, 100 %) of weer open
    (STATUS:NEEDS-ACTION); SEQUENCE één hoger."""
    stamp = _stamp(now or datetime.now(UTC))
    out: list[str] = []
    depth = inside = 0
    seen = finished = False
    sequence = 0
    for line in unfold(text):
        name, _params, value = split(line)
        if name == "BEGIN":
            depth += 1
            if not seen and value.strip().upper() == "VTODO":
                seen, inside = True, depth
        elif name == "END":
            if seen and not finished and depth == inside and value.strip().upper() == "VTODO":
                out += [f"SEQUENCE:{sequence + 1}", f"DTSTAMP:{stamp}", f"LAST-MODIFIED:{stamp}"]
                if done:
                    out += ["STATUS:COMPLETED", f"COMPLETED:{stamp}", "PERCENT-COMPLETE:100"]
                else:
                    out.append("STATUS:NEEDS-ACTION")
                finished = True
            depth -= 1
        elif seen and not finished and depth == inside and name in TODO_STATE:
            if name == "SEQUENCE" and value.strip().isdigit():
                sequence = int(value)
            continue
        out.append(line)
    if not finished:
        raise ValueError("geen VTODO")
    return "\r\n".join(fold(line) for line in out) + "\r\n"


@dataclass
class Todo:
    summary: str
    # "2026-12-05" (een dag) of een tijd in ISO met tijdzone; None zonder datum
    due: str | None
    done: bool


def todo_info(text: str, default_tz: str = "UTC") -> Todo | None:
    """Titel, datum en of de eerste VTODO af is; None als er geen VTODO is."""
    summary, due, done = "", None, False
    depth = inside = 0
    seen = False
    for line in unfold(text):
        name, params, value = split(line)
        if name == "BEGIN":
            depth += 1
            if not seen and value.strip().upper() == "VTODO":
                seen, inside = True, depth
            continue
        if name == "END":
            if seen and depth == inside and value.strip().upper() == "VTODO":
                return Todo(summary, due, done)
            depth -= 1
            continue
        if not seen or depth != inside:
            continue
        if name == "SUMMARY":
            summary = unescape(value)
        elif name == "DUE":
            v = value.strip()
            if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
                due = f"{v[:4]}-{v[4:6]}-{v[6:8]}"
            else:
                at = when(value, params, default_tz)
                due = at.isoformat() if at else None
        elif name == "STATUS":
            done = done or value.strip().upper() == "COMPLETED"
        elif name == "COMPLETED":
            done = True
    return None
