"""Overnemen in Taken (plugin taken): Microsoft To Do, JSON, CSV en iCalendar.

Microsoft To Do: aanmelden met een code (OAuth device code, scope Tasks.Read) bij Microsoft;
daarna haalt het platform via Microsoft Graph alle lijsten met hun taken, stappen
(checklistItems), links (linkedResources) en bijlagen op. Bijlagen komen in
Bestanden/Taken/<lijst>. De client-id is standaard die van Microsoft Graph Command Line Tools
(publiek, voor werk- en persoonlijke accounts); de beheerder kan een eigen app-registratie
instellen (optie ms_client_id). Het token wordt nergens bewaard: alleen tijdens het ophalen.

Bestanden: JSON (wat Microsoft Graph of Graph Explorer geeft, een lijst met "value", of een
export van Taken zelf), CSV (kolommen herkend in het Nederlands en Engels, bv. uit Excel) en
iCalendar (.ics met VTODO's).

Opnieuw overnemen dubbelt niets: elke taak krijgt een UID uit haar bron-id (of uit haar inhoud),
en een taak die er al staat, wordt bijgewerkt. Een lijst met dezelfde naam wordt hergebruikt; de
standaardlijst van To Do ("Tasks") gaat naar de lijst "Taken".
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import html
import io
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, ical, plugins
from app.config import Settings
from app.db import get_engine
from app.media.providers.secrets import seal, unseal
from app.models import DavCollection, Setting, User
from app.routers import caldav
from app.taken import store, vtodo

log = logging.getLogger("platform.taken")

PLUGIN = "taken"
GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com/common/oauth2/v2.0"
# Microsoft Graph Command Line Tools: een publieke app van Microsoft die aanmelden met een code
# toelaat, ook voor persoonlijke accounts (hotmail, outlook.com)
DEFAULT_CLIENT = "14d82eec-204b-4c2f-b7e8-296a70dab67e"
SCOPE = "Tasks.Read"
STATE_KEY = "taken-ms:"
MAX_TASKS = 20000
MAX_ATTACHMENT = 25 * 1024 * 1024
TIMEOUT = 30.0
GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class Problem(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Result:
    lists: int = 0
    tasks: int = 0
    steps: int = 0
    updated: int = 0
    skipped: int = 0
    files: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass
class FileRef:
    list_id: str
    task_id: str
    id: str
    name: str
    mime: str | None
    size: int


@dataclass
class In:
    """Een taak zoals de bronnen haar geven, voor ze een VTODO wordt."""

    key: str
    title: str
    note: str = ""
    done: bool = False
    completed_at: datetime | None = None
    important: bool = False
    due: date | None = None
    reminder: datetime | None = None
    repeat: str | None = None
    categories: list[str] = field(default_factory=list)
    steps: list[tuple[str, str, bool]] = field(default_factory=list)  # (sleutel, titel, af)
    created: datetime | None = None
    links: list[tuple[str, str]] = field(default_factory=list)  # (adres, naam)
    files: list[FileRef] = field(default_factory=list)


@dataclass
class InList:
    name: str
    tasks: list[In] = field(default_factory=list)
    color: str | None = None
    default: bool = False


def client_id(settings: Settings | None = None, state: dict | None = None) -> str:
    opts = plugins.options_of(state if state is not None else plugins.current(), PLUGIN)
    return str(opts.get("ms_client_id") or "").strip() or DEFAULT_CLIENT


# --- Schrijven -----------------------------------------------------------------------------------


def _uid(*parts: str) -> str:
    return "import-" + hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:40]


Fetch = Callable[[FileRef], Awaitable[bytes | None]]


async def write_lists(
    session: AsyncSession,
    settings: Settings,
    user: User,
    lists: list[InList],
    target: DavCollection | None = None,
    *,
    fetch: Fetch | None = None,
    progress: Callable[[Result], Awaitable[None]] | None = None,
) -> Result:
    result = Result()
    cols, default = await store.lists(session, user)
    own = {c.name.casefold(): c for c in cols if caldav.access_of(c) == "owner"}
    total = 0
    for lst in lists:
        if target is not None:
            c = target
        elif lst.default:
            c = default
        else:
            c = own.get(lst.name.casefold()) if lst.name else default
            if c is None:
                c = await store.new_list(session, user, lst.name, lst.color)
                own[lst.name.casefold()] = c
                result.lists += 1
        for t in lst.tasks:
            total += 1
            if total > MAX_TASKS:
                result.skipped += 1
                continue
            await _write_task(session, settings, user, c, t, result, fetch)
            if progress is not None and total % 25 == 0:
                await progress(result)
    return result


async def _store(
    session: AsyncSession, settings: Settings, c: DavCollection, uid: str, text: str
) -> bool | None:
    """Bewaart (nieuw of over het bestaande heen); None als het niet kon."""
    name = caldav.object_name(uid, "ics")
    try:
        created, _etag = await caldav.store_object(session, settings, c, name, text)
    except caldav.DavError:
        return None
    return created


async def _write_task(
    session: AsyncSession,
    settings: Settings,
    user: User,
    c: DavCollection,
    t: In,
    result: Result,
    fetch: Fetch | None,
) -> None:
    title = " ".join(t.title.split())[: vtodo.MAX_TITLE]
    if not title:
        result.skipped += 1
        return
    uid = _uid(t.key)
    attach = [vtodo.Attach(url=url, name=name or url) for url, name in t.links[:20]]
    text = vtodo.build(
        uid,
        title,
        created=t.created,
        note=t.note[: vtodo.MAX_NOTE] or None,
        done=True if t.done else None,
        completed_at=t.completed_at,
        important=True if t.important else None,
        due=t.due,
        reminder=t.reminder,
        repeat=_repeat(t.repeat),
        categories=t.categories[: vtodo.MAX_CATEGORIES] or None,
    )
    for a in attach:  # links van To Do: gewone ATTACH-regels (geen bestand in Bestanden)
        text = _with_link(text, a)
    if t.files and fetch is not None:
        saved = await _save_files(session, settings, user, c, t, fetch)
        if saved:
            text = vtodo.edit(text, files=saved)
            result.files += len(saved)
    created = await _store(session, settings, c, uid, text)
    if created is None:
        result.skipped += 1
        return
    if created:
        result.tasks += 1
    else:
        result.updated += 1
    for n, (key, step, done) in enumerate(t.steps[:100]):
        step = " ".join(step.split())[: vtodo.MAX_TITLE]
        if not step:
            continue
        sid = _uid(t.key, key or str(n))
        stext = vtodo.build(
            sid, step, parent=uid, order=(n + 1) * 1000, done=True if done else None
        )
        if await _store(session, settings, c, sid, stext) is not None:
            result.steps += 1


def _with_link(text: str, a: vtodo.Attach) -> str:
    """Een ATTACH-regel met een link, vóór END:VTODO (vtodo.edit kent alleen eigen bijlagen)."""
    if not a.url.lower().startswith(("http://", "https://")):
        return text
    name = re.sub(r'["\r\n\x00-\x1f]', "", a.name)[:200]
    line = ical.fold(f'ATTACH;FILENAME="{name}":{a.url}')
    return text.replace("END:VTODO", f"{line}\r\nEND:VTODO", 1)


async def _save_files(
    session: AsyncSession, settings: Settings, user: User, c: DavCollection, t: In, fetch: Fetch
) -> list[vtodo.Attach]:
    from app.thuis.store import save_file

    out: list[vtodo.Attach] = []
    folder = None
    for ref in t.files[:20]:
        if ref.size > MAX_ATTACHMENT:
            continue
        try:
            content = await fetch(ref)
        except Problem:
            continue
        if content is None:
            continue
        if folder is None:
            folder = await store.files_folder(session, user, c)
        try:
            node = await save_file(session, settings, user, folder, ref.name or "bijlage", content)
        except Exception:  # noqa: BLE001 - quotum vol of zo: de taak komt er wel
            log.warning("bijlage %s niet bewaard", ref.name, exc_info=True)
            continue
        out.append(
            vtodo.Attach(
                url=f"urn:uuid:{node.id}",
                name=node.name,
                node=str(node.id),
                mime=node.mime or ref.mime,
            )  # fmt: skip
        )
    return out


def _repeat(value: str | None) -> str | None:
    from app import recur

    if not value:
        return None
    value = value.strip().upper().removeprefix("RRULE:")
    if not vtodo.RRULE.match(value) or recur.parse_rule(value) is None:
        return None
    return value


# --- Microsoft Graph -----------------------------------------------------------------------------

WINDOWS_ZONES = {
    "UTC": "UTC",
    "Coordinated Universal Time": "UTC",
    "Romance Standard Time": "Europe/Brussels",
    "W. Europe Standard Time": "Europe/Amsterdam",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "GMT Standard Time": "Europe/London",
    "E. Europe Standard Time": "Europe/Chisinau",
    "Eastern Standard Time": "America/New_York",
    "Pacific Standard Time": "America/Los_Angeles",
}
DAYS = {"monday": "MO", "tuesday": "TU", "wednesday": "WE", "thursday": "TH", "friday": "FR",
        "saturday": "SA", "sunday": "SU"}  # fmt: skip
INDEX = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}


def _when(value: Any) -> datetime | None:
    """dateTimeTimeZone ({"dateTime", "timeZone"}) of een ISO-tekst als tijd in UTC."""
    if isinstance(value, dict):
        text, zone_name = str(value.get("dateTime") or ""), str(value.get("timeZone") or "UTC")
    elif isinstance(value, str):
        text, zone_name = value, "UTC"
    else:
        return None
    text = text.strip()
    if not text:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})?$", text)
    try:
        if m is None:
            return datetime.combine(date.fromisoformat(text[:10]), time(0), tzinfo=UTC)
        at = datetime.fromisoformat(m.group(1) + (m.group(3) or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        try:
            zone = ZoneInfo(WINDOWS_ZONES.get(zone_name, zone_name))
        except (ZoneInfoNotFoundError, ValueError):
            zone = ZoneInfo("UTC")
        at = at.replace(tzinfo=zone)
    return at.astimezone(UTC)


def _text(body: Any) -> str:
    if not isinstance(body, dict):
        return str(body or "")
    content = str(body.get("content") or "")
    if str(body.get("contentType") or "").lower() == "html":
        content = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", content)
        content = html.unescape(re.sub(r"<[^>]+>", "", content))
    return re.sub(r"\n{3,}", "\n\n", content.replace("\r\n", "\n")).strip()


def rrule_of(recurrence: Any) -> str | None:
    """patternedRecurrence van Microsoft Graph als RRULE."""
    if not isinstance(recurrence, dict):
        return None
    p = recurrence.get("pattern") or {}
    r = recurrence.get("range") or {}
    kind = str(p.get("type") or "")
    interval = max(1, int(p.get("interval") or 1))
    days = [DAYS[d] for d in p.get("daysOfWeek") or [] if d in DAYS]
    index = INDEX.get(str(p.get("index") or "first"), 1)
    parts: list[str]
    if kind == "daily":
        parts = ["FREQ=DAILY"]
    elif kind == "weekly":
        parts = ["FREQ=WEEKLY"] + ([f"BYDAY={','.join(days)}"] if days else [])
    elif kind == "absoluteMonthly":
        parts = ["FREQ=MONTHLY", f"BYMONTHDAY={int(p.get('dayOfMonth') or 1)}"]
    elif kind == "relativeMonthly" and days:
        parts = ["FREQ=MONTHLY", f"BYDAY={index}{days[0]}"] if len(days) == 1 else [
            "FREQ=MONTHLY", f"BYDAY={','.join(days)}", f"BYSETPOS={index}"]  # fmt: skip
    elif kind == "absoluteYearly":
        parts = ["FREQ=YEARLY", f"BYMONTH={int(p.get('month') or 1)}",
                 f"BYMONTHDAY={int(p.get('dayOfMonth') or 1)}"]  # fmt: skip
    elif kind == "relativeYearly" and days:
        parts = ["FREQ=YEARLY", f"BYMONTH={int(p.get('month') or 1)}", f"BYDAY={index}{days[0]}"]
    else:
        return None
    if interval > 1:
        parts.append(f"INTERVAL={interval}")
    if r.get("type") == "endDate" and r.get("endDate"):
        try:
            parts.append(f"UNTIL={date.fromisoformat(str(r['endDate'])[:10]):%Y%m%d}")
        except ValueError:
            pass
    elif r.get("type") == "numbered" and int(r.get("numberOfOccurrences") or 0) > 0:
        parts.append(f"COUNT={int(r['numberOfOccurrences'])}")
    return ";".join(parts)


def _local_day(at: datetime | None, settings: Settings) -> date | None:
    if at is None:
        return None
    return at.astimezone(store.zone(settings)).date()


def from_graph(d: dict[str, Any], settings: Settings, list_id: str = "") -> In:
    """Een todoTask van Microsoft Graph."""
    key = f"ms:{d.get('id')}" if d.get("id") else _content_key(d)
    reminder = _when(d.get("reminderDateTime")) if d.get("isReminderOn") else None
    steps = [
        (str(s.get("id") or n), str(s.get("displayName") or ""), bool(s.get("isChecked")))
        for n, s in enumerate(d.get("checklistItems") or [])
        if isinstance(s, dict)
    ]
    links = [
        (str(lr.get("webUrl") or ""), str(lr.get("displayName") or lr.get("applicationName") or ""))
        for lr in d.get("linkedResources") or []
        if isinstance(lr, dict) and lr.get("webUrl")
    ]
    return In(
        key=key,
        title=str(d.get("title") or ""),
        note=_text(d.get("body")),
        done=str(d.get("status") or "") == "completed",
        completed_at=_when(d.get("completedDateTime")),
        important=str(d.get("importance") or "") == "high",
        due=_local_day(_when(d.get("dueDateTime")), settings),
        reminder=reminder,
        repeat=rrule_of(d.get("recurrence")),
        categories=[str(c) for c in d.get("categories") or [] if str(c).strip()],
        steps=steps,
        created=_when(d.get("createdDateTime")),
        links=links,
        files=[],
    )


def _content_key(d: dict[str, Any]) -> str:
    return "inhoud:" + json.dumps(d, sort_keys=True, default=str, ensure_ascii=False)


def from_own(d: dict[str, Any], list_name: str) -> In:
    """Een taak uit een export van Taken zelf."""

    def day(v: Any) -> date | None:
        try:
            return date.fromisoformat(str(v)[:10]) if v else None
        except ValueError:
            return None

    key = f"taken:{d['uid']}" if d.get("uid") else _content_key({"l": list_name, **d})
    steps = [
        (str(n), str(s.get("title") or ""), bool(s.get("done")))
        for n, s in enumerate(d.get("steps") or [])
        if isinstance(s, dict)
    ]
    return In(
        key=key,
        title=str(d.get("title") or ""),
        note=str(d.get("note") or ""),
        done=bool(d.get("done")),
        completed_at=_when(d.get("completed_at")),
        important=bool(d.get("important")),
        due=day(d.get("due")),
        reminder=_when(d.get("reminder")),
        repeat=str(d.get("repeat") or "") or None,
        categories=[str(c) for c in d.get("categories") or []],
        steps=steps,
        created=_when(d.get("created_at")),
    )


def _is_graph_task(d: Any) -> bool:
    return (
        isinstance(d, dict)
        and "title" in d
        and any(
            k in d for k in ("status", "importance", "dueDateTime", "checklistItems", "@odata.etag")
        )
    )


def lists_from_json(value: Any, settings: Settings, fallback: str) -> list[InList]:
    """Wat JSON kan zijn: {"value": [taken]} (Graph Explorer, één lijst), {"value": [lijsten met
    tasks]}, {"lists": [...]} (export van Taken of zo), of een lijst daarvan."""
    if isinstance(value, dict) and isinstance(value.get("lists"), list):
        items = value["lists"]
    elif isinstance(value, dict) and isinstance(value.get("value"), list):
        items = value["value"]
    elif isinstance(value, list):
        items = value
    elif isinstance(value, dict):
        items = [value]
    else:
        raise Problem("taken_import_format", "Dit bestand ken ik niet")
    tasks = [d for d in items if _is_graph_task(d)]
    if tasks:
        return [InList(name=fallback, tasks=[from_graph(d, settings) for d in tasks])]
    out = []
    for lst in items:
        if not isinstance(lst, dict):
            continue
        name = str(lst.get("displayName") or lst.get("name") or "").strip()
        raw = lst.get("tasks") or (lst.get("value") if isinstance(lst.get("value"), list) else [])
        if not isinstance(raw, list):
            continue
        own = "taken" in value if isinstance(value, dict) else False
        converted = [
            from_own(d, name) if own or not _is_graph_task(d) else from_graph(d, settings)
            for d in raw
            if isinstance(d, dict)
        ]
        out.append(
            InList(
                name=name or fallback,
                tasks=converted,
                color=lst.get("color") if isinstance(lst.get("color"), str) else None,
                default=str(lst.get("wellknownListName") or "") == "defaultList",
            )
        )
    if not out:
        raise Problem("taken_import_empty", "Er staan geen taken in dit bestand")
    return out


# --- CSV -----------------------------------------------------------------------------------------

COLUMNS = {
    "list": ("lijst", "list", "lijstnaam", "list name", "folder", "map", "project"),
    "title": ("titel", "title", "taak", "task", "onderwerp", "subject", "naam", "name", "content"),
    "note": ("notitie", "notities", "note", "notes", "beschrijving", "description", "body",
             "inhoud", "opmerking"),
    "due": ("vervaldatum", "due", "due date", "duedate", "deadline", "einddatum", "datum",
            "date", "vervaldag"),
    "reminder": ("herinnering", "reminder", "reminder date", "remind", "herinneren"),
    "important": ("belangrijk", "important", "importance", "prioriteit", "priority", "ster",
                  "starred", "flagged"),
    "done": ("voltooid", "done", "completed", "status", "klaar", "af", "gedaan", "is completed"),
    "completed_at": ("voltooid op", "completed at", "completed date", "datum voltooid",
                     "completed on", "date completed", "completed time"),
    "repeat": ("herhalen", "repeat", "recurrence", "herhaling", "rrule"),
    "categories": ("categorieën", "categorieen", "categories", "category", "categorie", "tags",
                   "labels", "label"),
    "steps": ("stappen", "steps", "checklist", "subtaken", "subtasks", "checklist items"),
    "created": ("gemaakt", "created", "created at", "aangemaakt", "creation date", "date created",
                "created time"),
}  # fmt: skip
YES = {"ja", "yes", "true", "1", "x", "waar", "high", "hoog", "completed", "voltooid", "done",
       "af", "klaar", "gedaan", "important", "belangrijk", "!", "✓", "✔"}  # fmt: skip
WORDS = {
    "dagelijks": "FREQ=DAILY", "daily": "FREQ=DAILY", "elke dag": "FREQ=DAILY",
    "werkdagen": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    "wekelijks": "FREQ=WEEKLY", "weekly": "FREQ=WEEKLY", "elke week": "FREQ=WEEKLY",
    "maandelijks": "FREQ=MONTHLY", "monthly": "FREQ=MONTHLY", "elke maand": "FREQ=MONTHLY",
    "jaarlijks": "FREQ=YEARLY", "yearly": "FREQ=YEARLY", "annually": "FREQ=YEARLY",
    "elk jaar": "FREQ=YEARLY",
}  # fmt: skip


def _norm(header: str) -> str:
    return " ".join(header.strip().strip("﻿").casefold().replace("_", " ").split())


def _date(value: str) -> tuple[date | None, time | None]:
    value = value.strip()
    if not value:
        return None, None
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ](\d{1,2}):(\d{2}))?", value)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})(?:[T ,]+(\d{1,2}):(\d{2}))?", value)
        if not m:
            return None, None
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
    try:
        day = date(y, mo, d)
        clock = time(int(m.group(4)), int(m.group(5))) if m.group(4) else None
    except ValueError:
        return None, None
    return day, clock


def _yes(value: str) -> bool:
    return value.strip().casefold() in YES


def _repeat_word(value: str) -> str | None:
    v = value.strip()
    if not v:
        return None
    return WORDS.get(v.casefold()) or _repeat(v)


def lists_from_csv(text: str, settings: Settings, fallback: str) -> list[InList]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=delimiter))
    if len(rows) < 2:
        raise Problem("taken_import_empty", "Er staan geen taken in dit bestand")
    header = [_norm(h) for h in rows[0]]
    where: dict[str, int] = {}
    for col, names in COLUMNS.items():
        for i, h in enumerate(header):
            if h in names and col not in where and i not in where.values():
                where[col] = i
    if "title" not in where:
        raise Problem("taken_import_columns", "Ik vind geen kolom met de titel (Titel of Title)")
    zone = store.zone(settings)
    lists: dict[str, InList] = {}
    for n, row in enumerate(rows[1:]):

        def get(col: str, row: list[str] = row) -> str:
            i = where.get(col)
            return row[i].strip() if i is not None and i < len(row) else ""

        title = get("title")
        if not title:
            continue
        due, _ = _date(get("due"))
        rday, rclock = _date(get("reminder"))
        reminder = (
            datetime.combine(rday, rclock or time(9, 0), tzinfo=zone).astimezone(UTC)
            if rday
            else None
        )
        cday, cclock = _date(get("completed_at"))
        completed = (
            datetime.combine(cday, cclock or time(12, 0), tzinfo=zone).astimezone(UTC)
            if cday
            else None
        )
        mday, mclock = _date(get("created"))
        created = (
            datetime.combine(mday, mclock or time(12, 0), tzinfo=zone).astimezone(UTC)
            if mday
            else None
        )
        steps = []
        for i, part in enumerate(re.split(r"\s*\|\s*|\n", get("steps"))):
            part = part.strip()
            if not part:
                continue
            done = part.startswith(("[x]", "[X]", "✓", "✔"))
            part = re.sub(r"^(\[[ xX]\]|[✓✔])\s*", "", part)
            steps.append((str(i), part, done))
        name = get("list") or fallback
        lst = lists.setdefault(name.casefold(), InList(name=name))
        lst.tasks.append(
            In(
                key=f"csv:{name}\x1f{title}\x1f{get('created') or n}",
                title=title,
                note=get("note").replace("\\n", "\n"),
                done=_yes(get("done")) or completed is not None,
                completed_at=completed,
                important=_yes(get("important")),
                due=due,
                reminder=reminder,
                repeat=_repeat_word(get("repeat")),
                categories=[c.strip() for c in re.split(r"[,;]", get("categories")) if c.strip()],
                steps=steps,
                created=created,
            )
        )
    if not lists:
        raise Problem("taken_import_empty", "Er staan geen taken in dit bestand")
    return list(lists.values())


# --- iCalendar -----------------------------------------------------------------------------------


async def import_ics(
    session: AsyncSession, settings: Settings, c: DavCollection, text: str
) -> Result:
    result = Result()
    for uid, part in ical.split_calendar(text):
        todo = vtodo.parse(part, settings.timezone)
        if todo is None:
            result.skipped += 1
            continue
        created = await _store(session, settings, c, uid, part)
        if created is None:
            result.skipped += 1
        elif todo.parent:
            result.steps += 1
        elif created:
            result.tasks += 1
        else:
            result.updated += 1
    return result


async def import_text(
    session: AsyncSession,
    settings: Settings,
    user: User,
    text: str,
    filename: str,
    target: DavCollection | None,
) -> Result:
    body = text.lstrip("﻿").strip()
    if not body:
        raise Problem("taken_import_empty", "Het bestand is leeg")
    fallback = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename.strip()) or store.DEFAULT_NAME
    if body.upper().startswith("BEGIN:VCALENDAR"):
        if target is None:
            _cols, target = await store.lists(session, user)
        return await import_ics(session, settings, target, body)
    if body[:1] in "{[":
        try:
            value = json.loads(body)
        except ValueError as exc:
            raise Problem("taken_import_format", "Dit is geen geldige JSON") from exc
        lists = lists_from_json(value, settings, fallback)
    else:
        lists = lists_from_csv(body, settings, fallback)
    if target is None and len(lists) == 1 and lists[0].name == fallback and not filename:
        lists[0].default = True
    return await write_lists(session, settings, user, lists, target)


# --- Microsoft To Do via Graph -------------------------------------------------------------------


def _state_key(user_id: uuid.UUID) -> str:
    return f"{STATE_KEY}{user_id}"


async def _load(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = await session.get(Setting, _state_key(user_id), populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _save(session: AsyncSession, user_id: uuid.UUID, value: dict[str, Any]) -> None:
    row = await session.get(Setting, _state_key(user_id))
    if row is None:
        session.add(Setting(key=_state_key(user_id), value=value))
    else:
        row.value = dict(value)
    await session.commit()


async def ms_clear(session: AsyncSession, user_id: uuid.UUID) -> None:
    row = await session.get(Setting, _state_key(user_id))
    if row is not None and row.value.get("state") != "running":
        await session.delete(row)
        await session.commit()


def public(state: dict[str, Any]) -> dict[str, Any]:
    keep = ("state", "user_code", "verification_uri", "expires_at", "interval", "progress",
            "result", "error", "error_code")  # fmt: skip
    out = {k: state.get(k) for k in keep if state.get(k) is not None}
    out.setdefault("state", "idle")
    return out


def _error(response: httpx.Response) -> tuple[str, str]:
    try:
        d = response.json()
    except ValueError:
        return "", ""
    return str(d.get("error") or ""), str(d.get("error_description") or "").split("\r\n")[0]


async def ms_start(session: AsyncSession, settings: Settings, user: User) -> dict[str, Any]:
    state = await _load(session, user.id)
    if state.get("state") == "running":
        return public(state)
    client = client_id(settings, await plugins.read(session))
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as http:
            r = await http.post(f"{LOGIN}/devicecode", data={"client_id": client, "scope": SCOPE})
    except httpx.HTTPError as exc:
        raise Problem(
            "taken_ms_unreachable", "Microsoft is niet bereikbaar vanaf de server"
        ) from exc
    if r.status_code != 200:
        _code, text = _error(r)
        raise Problem("taken_ms_failed", f"Microsoft weigert: {text or r.status_code}")
    d = r.json()
    now = datetime.now(UTC)
    state = {
        "state": "waiting",
        "client": client,
        "device": seal(settings, f"taken-ms:{user.id}", str(d["device_code"])),
        "user_code": str(d["user_code"]),
        "verification_uri": str(d.get("verification_uri") or "https://microsoft.com/devicelogin"),
        "expires_at": (now + timedelta(seconds=int(d.get("expires_in") or 900))).isoformat(),
        "interval": int(d.get("interval") or 5),
    }
    await _save(session, user.id, state)
    return public(state)


async def ms_poll(session: AsyncSession, settings: Settings, user: User) -> dict[str, Any]:
    state = await _load(session, user.id)
    if state.get("state") != "waiting":
        if state.get("state") == "running" and _stale(state):
            state.update(state="error", error="Het overnemen stopte onderweg; begin opnieuw",
                         error_code="taken_ms_stopped")  # fmt: skip
            await _save(session, user.id, state)
        return public(state)
    expires = _when(state.get("expires_at"))
    if expires is not None and expires < datetime.now(UTC):
        state.update(state="error", error="De code is verlopen; begin opnieuw",
                     error_code="taken_ms_expired")  # fmt: skip
        await _save(session, user.id, state)
        return public(state)
    device = unseal(settings, f"taken-ms:{user.id}", state.get("device"))
    if not device:
        state.update(state="error", error="Begin opnieuw", error_code="taken_ms_restart")
        await _save(session, user.id, state)
        return public(state)
    data = {"grant_type": GRANT, "client_id": state.get("client") or DEFAULT_CLIENT,
            "device_code": device}  # fmt: skip
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as http:
            r = await http.post(f"{LOGIN}/token", data=data)
    except httpx.HTTPError:
        return public(state)  # volgende keer opnieuw
    if r.status_code != 200:
        code, text = _error(r)
        if code in ("authorization_pending", "slow_down"):
            return public(state)
        # (code voor de Engelse tekst in de web-app, Nederlandse tekst)
        error_code, message = {
            "authorization_declined": ("taken_ms_declined", "Je weigerde de toegang bij Microsoft"),
            "expired_token": ("taken_ms_expired", "De code is verlopen; begin opnieuw"),
            "bad_verification_code": ("taken_ms_restart", "Begin opnieuw"),
        }.get(code, ("taken_ms_failed", f"Microsoft weigert: {text or code or r.status_code}"))
        state.update(state="error", error=message, error_code=error_code)
        state.pop("device", None)
        await _save(session, user.id, state)
        return public(state)
    token = str(r.json().get("access_token") or "")
    state.pop("device", None)
    state.update(state="running", progress={"lists": 0, "tasks": 0},
                 started_at=datetime.now(UTC).isoformat())  # fmt: skip
    await _save(session, user.id, state)
    spawn(_run_ms(settings, user.id, token))
    return public(state)


def _stale(state: dict[str, Any]) -> bool:
    at = _when(state.get("beat_at") or state.get("started_at"))
    return at is not None and datetime.now(UTC) - at > timedelta(minutes=15)


_tasks: set[asyncio.Task] = set()


def spawn(work) -> None:
    task = asyncio.get_running_loop().create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class Graph:
    def __init__(self, http: httpx.AsyncClient, token: str):
        self.http = http
        self.headers = {"Authorization": f"Bearer {token}", "Prefer": 'outlook.timezone="UTC"'}

    async def get(self, url: str) -> dict[str, Any]:
        for attempt in range(5):
            r = await self.http.get(url, headers=self.headers)
            if r.status_code == 429 or r.status_code >= 500:
                wait = min(30.0, float(r.headers.get("Retry-After") or 2**attempt))
                await asyncio.sleep(wait)
                continue
            if r.status_code in (401, 403):
                raise Problem("taken_ms_denied", "Microsoft geeft geen toegang tot je taken")
            if r.status_code >= 400:
                raise Problem("taken_ms_failed", f"Microsoft Graph: {r.status_code}")
            return r.json()
        raise Problem("taken_ms_failed", "Microsoft Graph antwoordt niet")

    async def pages(self, url: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        next_url: str | None = url
        while next_url and len(out) < MAX_TASKS:
            d = await self.get(next_url)
            out += [v for v in d.get("value") or [] if isinstance(v, dict)]
            next_url = d.get("@odata.nextLink")
        return out

    async def tasks(self, list_id: str) -> list[dict[str, Any]]:
        base = f"{GRAPH}/me/todo/lists/{quote(list_id, safe='')}/tasks"
        try:
            return await self.pages(f"{base}?$top=100&$expand=checklistItems,linkedResources")
        except Problem as exc:
            if exc.code == "taken_ms_denied":
                raise
        # Zonder $expand (niet overal): de stappen per taak apart
        items = await self.pages(f"{base}?$top=100")
        for d in items:
            tid = quote(str(d.get("id") or ""), safe="")
            d["checklistItems"] = await self.pages(f"{base}/{tid}/checklistItems")
        return items

    async def attachments(self, list_id: str, task_id: str) -> list[FileRef]:
        base = (
            f"{GRAPH}/me/todo/lists/{quote(list_id, safe='')}/tasks/{quote(task_id, safe='')}"
            "/attachments"
        )
        return [
            FileRef(
                list_id,
                task_id,
                str(a.get("id") or ""),
                str(a.get("name") or "bijlage"),
                a.get("contentType"),
                int(a.get("size") or 0),
            )  # fmt: skip
            for a in await self.pages(base)
        ]

    async def content(self, ref: FileRef) -> bytes | None:
        url = (
            f"{GRAPH}/me/todo/lists/{quote(ref.list_id, safe='')}/tasks/"
            f"{quote(ref.task_id, safe='')}/attachments/{quote(ref.id, safe='')}"
        )
        d = await self.get(url)
        raw = d.get("contentBytes")
        if not isinstance(raw, str):
            return None
        try:
            data = base64.b64decode(raw, validate=False)
        except ValueError:
            return None
        return data if len(data) <= MAX_ATTACHMENT else None


async def fetch_microsoft(
    graph: Graph, settings: Settings, beat: Callable[[int, int], Awaitable[None]] | None = None
) -> list[InList]:
    out: list[InList] = []
    count = 0
    for lst in await graph.pages(f"{GRAPH}/me/todo/lists"):
        lid = str(lst.get("id") or "")
        if not lid:
            continue
        raw = await graph.tasks(lid)
        tasks = []
        for d in raw:
            t = from_graph(d, settings, lid)
            if d.get("hasAttachments"):
                t.files = await graph.attachments(lid, str(d.get("id") or ""))
            tasks.append(t)
        count += len(tasks)
        known = str(lst.get("wellknownListName") or "")
        name = str(lst.get("displayName") or "")
        if known == "flaggedEmails":
            name = name or "Gemarkeerde e-mail"
        out.append(InList(name=name, tasks=tasks, default=known == "defaultList"))
        if beat is not None:
            await beat(len(out), count)
    return out


async def _run_ms(settings: Settings, user_id: uuid.UUID, token: str) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.get(User, user_id)
        state = await _load(session, user_id)

        async def beat(lists: int, tasks: int) -> None:
            state.update(progress={"lists": lists, "tasks": tasks},
                         beat_at=datetime.now(UTC).isoformat())  # fmt: skip
            await _save(session, user_id, state)

        async def written(result: Result) -> None:
            done = result.tasks + result.updated
            progress = {**(state.get("progress") or {}), "written": done}
            state.update(progress=progress, beat_at=datetime.now(UTC).isoformat())
            await _save(session, user_id, state)

        try:
            if user is None:
                raise Problem("taken_ms_failed", "Gebruiker weg")
            async with httpx.AsyncClient(timeout=TIMEOUT) as http:
                graph = Graph(http, token)
                lists = await fetch_microsoft(graph, settings, beat)

                async def fetch(ref: FileRef) -> bytes | None:
                    return await graph.content(ref)

                result = await write_lists(session, settings, user, lists, None, fetch=fetch,
                                           progress=written)  # fmt: skip
            state.update(state="done", result=result.as_dict(), error=None, error_code=None)
        except Problem as exc:
            state.update(state="error", error=exc.message, error_code=exc.code)
        except Exception:  # noqa: BLE001
            log.exception("overnemen uit Microsoft To Do mislukt")
            state.update(state="error", error="Het overnemen liep mis; probeer het opnieuw",
                         error_code="taken_ms_error")  # fmt: skip
        state.update(finished_at=datetime.now(UTC).isoformat())
        await _save(session, user_id, state)
    events.publish([user_id], "taken", {"lists": []})
