"""Een taak als VTODO (RFC 5545 §3.6.2) lezen en wijzigen, voor de plugin taken.

Wat Taken uit een taak haalt (`Todo`): titel, notitie, af of niet, belangrijk (PRIORITY 1 tot 4,
zoals Tasks.org en Thunderbird "hoog"), vervaldag (DUE), herinneringen (VALARM), herhaling
(RRULE), categorieën, de taak waar ze een stap van is (RELATED-TO), de volgorde
(X-APPLE-SORT-ORDER, zoals Tasks.org), aan wie ze toegewezen is (X-PLATFORM-ASSIGNEE) en
bijlagen (ATTACH).

Wijzigen (`edit`) raakt alleen de eigenschappen die meegegeven worden; al de rest (wat Tasks.org,
Thunderbird of DAVx⁵ erin zette) blijft staan. Een nieuwe herinnering vervangt alle VALARM's door
één met een vaste tijd. Elke wijziging zet SEQUENCE één hoger en DTSTAMP en LAST-MODIFIED op nu.

Alleen de standaardbibliotheek en app.ical.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import ical

# Een herinnering bij een dag zonder tijd (bv. "op de vervaldag" uit Tasks.org): om 9 uur
DAY_ALARM = time(9, 0)
MAX_TITLE = 300
MAX_NOTE = 20000
MAX_CATEGORIES = 20
_NOT_SET: Any = object()


@dataclass
class Attach:
    url: str
    name: str
    node: str | None = None  # een bestand in Bestanden (X-PLATFORM-NODE)
    mime: str | None = None


@dataclass
class Alarm:
    at: datetime | None = None  # vaste tijd (UTC)
    offset: timedelta | None = None  # anders: zoveel voor of na het begin of het einde
    related: str = "START"


@dataclass
class Todo:
    uid: str
    title: str = ""
    note: str = ""
    status: str = "NEEDS-ACTION"
    completed_at: datetime | None = None
    priority: int = 0
    due: date | None = None
    due_at: datetime | None = None  # alleen als DUE een tijd heeft (UTC)
    start: date | None = None
    start_at: datetime | None = None
    repeat: str | None = None
    categories: list[str] = field(default_factory=list)
    parent: str | None = None
    order: int | None = None
    assignee: str | None = None
    assignee_name: str | None = None
    files: list[Attach] = field(default_factory=list)
    alarms: list[Alarm] = field(default_factory=list)
    created: datetime | None = None
    modified: datetime | None = None

    @property
    def done(self) -> bool:
        return self.status in ("COMPLETED", "CANCELLED") or self.completed_at is not None

    @property
    def important(self) -> bool:
        return 1 <= self.priority <= 4


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _is_date(value: str, params: dict[str, str]) -> bool:
    return params.get("VALUE", "").upper() == "DATE" or bool(re.fullmatch(r"\d{8}", value.strip()))


def _categories(value: str) -> list[str]:
    out = []
    for part in re.split(r"(?<!\\),", value):
        text = ical.unescape(part).strip()
        if text:
            out.append(text[:60])
    return out


def _block(lines: list[str]) -> tuple[int, int] | None:
    """(begin, einde) van de eerste VTODO: de indexen van BEGIN:VTODO en zijn END:VTODO."""
    depth = inside = 0
    start = -1
    for i, line in enumerate(lines):
        name, _params, value = ical.split(line)
        if name == "BEGIN":
            depth += 1
            if start < 0 and value.strip().upper() == "VTODO":
                start, inside = i, depth
        elif name == "END":
            if start >= 0 and depth == inside and value.strip().upper() == "VTODO":
                return start, i
            depth -= 1
    return None


def _parts(body: list[str]) -> list[str | list[str]]:
    """De regels binnen de VTODO: eigenschappen (str) en geneste blokken (VALARM) als lijst."""
    out: list[str | list[str]] = []
    current: list[str] | None = None
    depth = 0
    for line in body:
        name, _params, _value = ical.split(line)
        if current is not None:
            current.append(line)
            if name == "BEGIN":
                depth += 1
            elif name == "END":
                depth -= 1
                if depth == 0:
                    out.append(current)
                    current = None
            continue
        if name == "BEGIN":
            current, depth = [line], 1
            continue
        out.append(line)
    if current is not None:  # een blok zonder END: laten zoals het was
        out.extend(current)
    return out


def _alarm(block: list[str], default_tz: str) -> Alarm | None:
    first = ical.split(block[0])[2].strip().upper() if block else ""
    if first != "VALARM":
        return None
    for line in block[1:]:
        name, params, value = ical.split(line)
        if name != "TRIGGER":
            continue
        if params.get("VALUE", "").upper() == "DATE-TIME":
            at = ical.when(value, params, default_tz)
            return Alarm(at=at) if at is not None else None
        d = ical.duration(value)
        if d is None:
            return None
        return Alarm(offset=d, related=params.get("RELATED", "START").upper())
    return None


def parse(text: str, default_tz: str = "UTC") -> Todo | None:
    """De eerste VTODO, of None als er geen is."""
    lines = ical.unfold(text)
    found = _block(lines)
    if found is None:
        return None
    start, end = found
    zone = _zone(default_tz)
    todo = Todo(uid="")
    for part in _parts(lines[start + 1 : end]):
        if isinstance(part, list):
            alarm = _alarm(part, default_tz)
            if alarm is not None:
                todo.alarms.append(alarm)
            continue
        name, params, value = ical.split(part)
        if name == "UID":
            todo.uid = value.strip()[:255]
        elif name == "SUMMARY":
            todo.title = ical.unescape(value)[:MAX_TITLE]
        elif name == "DESCRIPTION":
            todo.note = ical.unescape(value)[:MAX_NOTE]
        elif name == "STATUS":
            todo.status = value.strip().upper()
        elif name == "COMPLETED":
            todo.completed_at = ical.when(value, params, default_tz)
        elif name == "PRIORITY":
            todo.priority = int(value) if value.strip().isdigit() else 0
        elif name in ("DUE", "DTSTART"):
            at = ical.when(value, params, default_tz)
            if at is None:
                continue
            day = at.date() if _is_date(value, params) else at.astimezone(zone).date()
            exact = None if _is_date(value, params) else at
            if name == "DUE":
                todo.due, todo.due_at = day, exact
            else:
                todo.start, todo.start_at = day, exact
        elif name == "RRULE":
            todo.repeat = value.strip() or None
        elif name == "CATEGORIES":
            todo.categories += _categories(value)
        elif name == "RELATED-TO":
            if params.get("RELTYPE", "PARENT").upper() == "PARENT" and value.strip():
                todo.parent = value.strip()[:255]
        elif name == "X-APPLE-SORT-ORDER":
            try:
                todo.order = int(value.strip())
            except ValueError:
                pass
        elif name == "X-PLATFORM-ASSIGNEE":
            todo.assignee = value.strip() or None
            todo.assignee_name = params.get("CN") or None
        elif name == "ATTACH":
            if params.get("VALUE", "").upper() == "BINARY" or params.get("ENCODING"):
                continue  # ingebed: te groot om te tonen
            url = value.strip()
            label = params.get("FILENAME") or params.get("X-FILENAME") or params.get("X-LABEL")
            todo.files.append(
                Attach(
                    url=url,
                    name=(label or url.rsplit("/", 1)[-1] or url)[:200],
                    node=params.get("X-PLATFORM-NODE") or None,
                    mime=params.get("FMTTYPE") or None,
                )
            )
        elif name == "CREATED":
            todo.created = ical.when(value, params, default_tz)
        elif name == "LAST-MODIFIED":
            todo.modified = ical.when(value, params, default_tz)
    todo.categories = list(dict.fromkeys(todo.categories))[:MAX_CATEGORIES]
    return todo


def alarm_times(todo: Todo, default_tz: str = "UTC") -> list[datetime]:
    """Wanneer de herinneringen gaan (UTC, oplopend). Een herinnering tegenover een dag zonder
    tijd telt vanaf `DAY_ALARM` op die dag."""
    zone = _zone(default_tz)

    def anchor(day: date | None, exact: datetime | None) -> datetime | None:
        if exact is not None:
            return exact
        if day is None:
            return None
        return datetime.combine(day, DAY_ALARM, tzinfo=zone).astimezone(UTC)

    due = anchor(todo.due, todo.due_at)
    start = anchor(todo.start, todo.start_at)
    out = []
    for a in todo.alarms:
        if a.at is not None:
            out.append(a.at)
            continue
        base = due if a.related == "END" else (start or due)
        if base is not None and a.offset is not None:
            try:
                out.append(base + a.offset)
            except OverflowError:
                continue
    return sorted(out)


def reminder(todo: Todo, default_tz: str = "UTC") -> datetime | None:
    """De herinnering die Taken toont: de vroegste."""
    times = alarm_times(todo, default_tz)
    return times[0] if times else None


# --- Schrijven -----------------------------------------------------------------------------------


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _param(value: str) -> str:
    """Een parameterwaarde (RFC 5545 §3.2) zonder de tekens die een parameter afsluiten: ook
    tussen aanhalingstekens leest niet elke app (en app.ical.split) ze goed."""
    value = re.sub(r'["\r\n\x00-\x1f;:,]', "", value)
    return " ".join(value.split())[:200]


def _drop(parts: list[str | list[str]], names: set[str], keep=None) -> list[str | list[str]]:
    out = []
    for part in parts:
        if isinstance(part, str):
            name, params, value = ical.split(part)
            if name in names and (keep is None or not keep(name, params, value)):
                continue
        out.append(part)
    return out


def edit(
    text: str,
    *,
    now: datetime | None = None,
    title: str | None = None,
    note: str | None = None,
    done: bool | None = None,
    completed_at: datetime | None = None,
    important: bool | None = None,
    due: date | None = _NOT_SET,
    reminder: datetime | None = _NOT_SET,
    repeat: str | None = _NOT_SET,
    categories: list[str] | None = None,
    parent: str | None = _NOT_SET,
    order: int | None = _NOT_SET,
    assignee: tuple[str, str] | None = _NOT_SET,
    files: list[Attach] | None = None,
) -> str:
    """De tekst met deze eigenschappen van de eerste VTODO gewijzigd; ValueError zonder VTODO."""
    at = now or datetime.now(UTC)
    lines = ical.unfold(text)
    found = _block(lines)
    if found is None:
        raise ValueError("geen VTODO")
    start, end = found
    parts = _parts(lines[start + 1 : end])
    old = parse(text) or Todo(uid="")
    add: list[str] = []
    seq = 0
    for part in parts:
        if isinstance(part, str):
            name, _params, value = ical.split(part)
            if name == "SEQUENCE" and value.strip().isdigit():
                seq = int(value)
    parts = _drop(parts, {"SEQUENCE", "DTSTAMP", "LAST-MODIFIED"})
    if title is not None:
        parts = _drop(parts, {"SUMMARY"})
        add.append(f"SUMMARY:{ical.escape(' '.join(title.split())[:MAX_TITLE])}")
    if note is not None:
        parts = _drop(parts, {"DESCRIPTION"})
        if note.strip():
            add.append(f"DESCRIPTION:{ical.escape(note[:MAX_NOTE])}")
    if done is not None:
        parts = _drop(parts, {"STATUS", "COMPLETED", "PERCENT-COMPLETE"})
        if done:
            finished = _stamp(completed_at or at)
            add += ["STATUS:COMPLETED", f"COMPLETED:{finished}", "PERCENT-COMPLETE:100"]
        else:
            add.append("STATUS:NEEDS-ACTION")
    if important is not None:
        parts = _drop(parts, {"PRIORITY"})
        if important:
            add.append("PRIORITY:1")
        elif old.priority >= 5:
            add.append(f"PRIORITY:{old.priority}")
    if due is not _NOT_SET:
        parts = _drop(parts, {"DUE", "DURATION"})
        if due is not None:
            add.append(f"DUE;VALUE=DATE:{due:%Y%m%d}")
            # DTSTART en DUE horen hetzelfde soort waarde te hebben, en het begin niet na de
            # vervaldag (RFC 5545 §3.8.2.3): anders gaat het begin weg
            if old.start_at is not None or (old.start is not None and old.start > due):
                parts = _drop(parts, {"DTSTART"})
    if repeat is not _NOT_SET:
        parts = _drop(parts, {"RRULE"})
        if repeat:
            add.append(f"RRULE:{repeat}")
    if categories is not None:
        parts = _drop(parts, {"CATEGORIES"})
        clean = list(dict.fromkeys(c.strip()[:60] for c in categories if c.strip()))
        if clean:
            add.append("CATEGORIES:" + ",".join(ical.escape(c) for c in clean[:MAX_CATEGORIES]))
    if parent is not _NOT_SET:
        parts = _drop(
            parts,
            {"RELATED-TO"},
            keep=lambda _n, p, _v: p.get("RELTYPE", "PARENT").upper() != "PARENT",
        )
        if parent:
            add.append(f"RELATED-TO;RELTYPE=PARENT:{parent}")
    if order is not _NOT_SET:
        parts = _drop(parts, {"X-APPLE-SORT-ORDER"})
        if order is not None:
            add.append(f"X-APPLE-SORT-ORDER:{int(order)}")
    if assignee is not _NOT_SET:
        parts = _drop(parts, {"X-PLATFORM-ASSIGNEE"})
        if assignee is not None:
            who, name = assignee
            add.append(f"X-PLATFORM-ASSIGNEE;CN={_param(name)}:{who}")
    if files is not None:
        # Alleen de eigen bijlagen (een bestand in Bestanden); links van een andere app blijven
        parts = _drop(parts, {"ATTACH"}, keep=lambda _n, p, _v: "X-PLATFORM-NODE" not in p)
        for f in files:
            mime = f";FMTTYPE={_param(f.mime)}" if f.mime else ""
            add.append(f"ATTACH;FILENAME={_param(f.name)}{mime};X-PLATFORM-NODE={f.node}:{f.url}")
    if reminder is not _NOT_SET:
        parts = [p for p in parts if not (isinstance(p, list) and _is_alarm(p))]
        if reminder is not None:
            label = title if title is not None else old.title
            parts.append(
                [
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{ical.escape(label or 'Herinnering')}",
                    f"TRIGGER;VALUE=DATE-TIME:{_stamp(reminder)}",
                    "END:VALARM",
                ]
            )
    add += [f"SEQUENCE:{seq + 1}", f"DTSTAMP:{_stamp(at)}", f"LAST-MODIFIED:{_stamp(at)}"]
    props = [p for p in parts if isinstance(p, str)] + add
    blocks = [line for p in parts if isinstance(p, list) for line in p]
    body = [*lines[: start + 1], *props, *blocks, *lines[end:]]
    return "\r\n".join(ical.fold(line) for line in body) + "\r\n"


def _is_alarm(block: list[str]) -> bool:
    return bool(block) and ical.split(block[0])[2].strip().upper() == "VALARM"


def build(
    uid: str,
    title: str,
    *,
    now: datetime | None = None,
    created: datetime | None = None,
    **changes: Any,
) -> str:
    """Een nieuwe VCALENDAR met één VTODO (created: de aanmaakdatum, bij overnemen)."""
    at = now or datetime.now(UTC)
    skeleton = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            f"PRODID:{ical.PRODID}",
            "BEGIN:VTODO",
            f"UID:{uid}",
            f"CREATED:{_stamp(created or at)}",
            "STATUS:NEEDS-ACTION",
            "END:VTODO",
            "END:VCALENDAR",
        ]
    )
    return edit(skeleton, now=at, title=title, **changes)


COPY_DROP = {"UID", "CREATED", "STATUS", "COMPLETED", "PERCENT-COMPLETE", "RECURRENCE-ID"}


def clone(text: str, uid: str, *, now: datetime | None = None, **changes: Any) -> str:
    """Een kopie als nieuwe, open taak (andere lijst, of de volgende keer van een herhalende):
    alles blijft, behalve UID, aanmaakdatum en of ze af is."""
    at = now or datetime.now(UTC)
    lines = ical.unfold(text)
    found = _block(lines)
    if found is None:
        raise ValueError("geen VTODO")
    start, end = found
    parts = _drop(_parts(lines[start + 1 : end]), COPY_DROP)
    head = [f"UID:{uid}", f"CREATED:{_stamp(at)}", "STATUS:NEEDS-ACTION"]
    props = [p for p in parts if isinstance(p, str)]
    blocks = [line for p in parts if isinstance(p, list) for line in p]
    body = [*lines[: start + 1], *head, *props, *blocks, *lines[end:]]
    copied = "\r\n".join(body) + "\r\n"
    return edit(copied, now=at, **changes)


# --- Herhalen ------------------------------------------------------------------------------------

RRULE = re.compile(r"^[A-Z0-9=;,+-]{1,300}$")


def count_of(repeat: str) -> int | None:
    m = re.search(r"(?:^|;)COUNT=(\d+)", repeat.upper())
    return int(m.group(1)) if m else None


def with_count(repeat: str, count: int | None) -> str:
    parts = [p for p in repeat.split(";") if p and not p.upper().startswith("COUNT=")]
    if count is not None:
        parts.append(f"COUNT={count}")
    return ";".join(parts)
