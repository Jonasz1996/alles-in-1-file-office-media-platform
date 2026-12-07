"""Lijsten, taken en stappen van Taken uit de agenda-tabellen, plus de voorkeuren per gebruiker.

Een lijst is een agenda waarin taken passen (components bevat VTODO) en die geen abonnement is:
een eigen lijst van Taken (alleen VTODO), of een agenda met afspraken waarin ook al taken staan
(dan toont Taken hem pas als er een taak in staat). Gedeelde agenda's (dav_share) tellen mee,
met hun recht (read of write). Elke gebruiker krijgt de eerste keer de lijst "Taken" (slug
taken), waar een taak zonder lijst in komt.

Een stap is een VTODO met RELATED-TO naar een taak in dezelfde lijst (zoals Tasks.org
subtaken bewaart); een stap van een stap hoort bij de taak bovenaan.

Voorkeuren en Mijn dag staan per gebruiker in setting "taken:<id>" (geen migratie):
{"myday": {"day": "2026-12-07", "ids": [...]}, "earlier": {...}, "prefs": {...},
"groups": {lijst: groep}, "sort": {weergave: soort}, "hide_done": {weergave: true}}. Mijn dag
geldt één dag: de volgende dag schuift wat erin stond naar "earlier" (de suggesties "Eerder").
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.errors import fail
from app.models import DavCollection, DavObject, Node, Setting, User
from app.routers import caldav
from app.taken import vtodo

DEFAULT_SLUG = "taken"
DEFAULT_NAME = "Taken"
DEFAULT_COLOR = "#2563eb"
LIST_SLUG = "taken-"
MAX_OBJECTS = 5000
MAX_LISTS = 200
MAX_MYDAY = 500
PREFS_KEY = "taken:"
SORTS = ("custom", "important", "due", "myday", "title", "created")
SMART = ("important", "planned", "assigned", "all", "completed")
DEFAULT_PREFS: dict[str, Any] = {
    "smart": {
        "important": True,
        "planned": True,
        "assigned": True,
        "all": False,
        "completed": False,
    },  # fmt: skip
    "new_on_top": True,
    "starred_on_top": False,
    "myday_due_today": False,
    "confirm_delete": True,
    "hide_empty_smart": False,
}


@dataclass
class Item:
    obj: DavObject
    col: DavCollection
    todo: vtodo.Todo
    steps: list[Item] = field(default_factory=list)


@dataclass
class Board:
    lists: list[DavCollection]
    default: DavCollection | None
    items: list[Item]  # de taken (stappen hangen eronder)
    by_id: dict[uuid.UUID, Item]  # taken en stappen
    parent_of: dict[uuid.UUID, Item]  # stap → taak


def zone(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def today(settings: Settings, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(zone(settings)).date()


def writable(c: DavCollection) -> bool:
    return not c.source_url and caldav.access_of(c) in ("owner", "write")


def is_list(c: DavCollection) -> bool:
    return c.kind == "calendar" and not c.source_url and "VTODO" in c.components.split(",")


def only_tasks(c: DavCollection) -> bool:
    return c.components.split(",") == ["VTODO"]


# --- Lezen ---------------------------------------------------------------------------------------

# De gelezen taken per (object, etag, zone): een lijst opnieuw tonen leest niets opnieuw
_PARSED: OrderedDict[tuple[uuid.UUID, str, str], vtodo.Todo | None] = OrderedDict()
CACHE = 20000


def parsed(o: DavObject, tz: str) -> vtodo.Todo | None:
    key = (o.id, o.etag, tz)
    if key in _PARSED:
        _PARSED.move_to_end(key)
        return _PARSED[key]
    todo = vtodo.parse(o.data, tz)
    _PARSED[key] = todo
    if len(_PARSED) > CACHE:
        _PARSED.popitem(last=False)
    return todo


async def ensure_default(session: AsyncSession, user: User) -> DavCollection:
    """De lijst "Taken" van deze gebruiker; de eerste keer aangemaakt."""
    query = select(DavCollection).where(
        DavCollection.owner_id == user.id,
        DavCollection.kind == "calendar",
        DavCollection.slug == DEFAULT_SLUG,
    )
    found = await session.scalar(query)
    if found is not None:
        return found
    c = DavCollection(
        owner_id=user.id,
        kind="calendar",
        slug=DEFAULT_SLUG,
        name=DEFAULT_NAME,
        color=DEFAULT_COLOR,
        components="VTODO",
        seq=0,
    )
    try:
        async with session.begin_nested():
            session.add(c)
        await session.commit()
    except IntegrityError:  # tegelijk aangemaakt door een ander verzoek
        found = await session.scalar(query)
        assert found is not None
        return found
    return c


async def lists(session: AsyncSession, user: User) -> tuple[list[DavCollection], DavCollection]:
    """De lijsten die deze gebruiker ziet (eigen eerst, de standaardlijst vooraan) en de
    standaardlijst."""
    # Eerst de agenda's (de eerste keer maakt dat de agenda "Agenda" voor afspraken), dan pas
    # "Taken": anders zou een nieuwe gebruiker die Taken eerst opent geen agenda krijgen
    own = await caldav.collections(session, user, "calendar")
    default = await ensure_default(session, user)
    shared = await caldav.shared_with(session, user, "calendar")
    rows = [c for c in [*own, *shared] if is_list(c)]
    mixed = [c.id for c in rows if not only_tasks(c)]
    with_tasks: set[uuid.UUID] = set()
    if mixed:
        with_tasks = set(
            await session.scalars(
                select(DavObject.collection_id)
                .where(
                    DavObject.collection_id.in_(mixed),
                    DavObject.component == "VTODO",
                    DavObject.deleted.is_(False),
                )
                .distinct()
            )
        )
    shown = [c for c in rows if only_tasks(c) or c.id in with_tasks]
    if all(c.id != default.id for c in shown):
        shown.insert(0, default)
    shown.sort(key=lambda c: (c.id != default.id, caldav.owner_name_of(c) is not None))
    return shown[:MAX_LISTS], default


async def board(
    session: AsyncSession,
    user: User,
    settings: Settings,
    only: DavCollection | None = None,
) -> Board:
    """Alle taken (of die van één lijst) met hun stappen."""
    cols, default = await lists(session, user)
    if only is not None:
        cols = [c for c in cols if c.id == only.id] or [only]
    by_col = {c.id: c for c in cols}
    rows = (
        await session.scalars(
            select(DavObject)
            .where(
                DavObject.collection_id.in_(list(by_col)),
                DavObject.component == "VTODO",
                DavObject.deleted.is_(False),
            )
            .order_by(DavObject.updated_at.desc())
            .limit(MAX_OBJECTS)
        )
    ).all()
    by_id: dict[uuid.UUID, Item] = {}
    by_uid: dict[tuple[uuid.UUID, str], Item] = {}
    for o in rows:
        todo = parsed(o, settings.timezone)
        if todo is None:
            continue
        it = Item(o, by_col[o.collection_id], todo)
        by_id[o.id] = it
        if todo.uid:
            by_uid[(o.collection_id, todo.uid)] = it

    def top(it: Item) -> Item | None:
        seen = {it.obj.id}
        cur = it
        while cur.todo.parent:
            up = by_uid.get((cur.obj.collection_id, cur.todo.parent))
            if up is None or up.obj.id in seen:
                break
            seen.add(up.obj.id)
            cur = up
        return cur if cur is not it else None

    items: list[Item] = []
    parent_of: dict[uuid.UUID, Item] = {}
    for it in by_id.values():
        head = top(it)
        if head is None:
            items.append(it)
        else:
            head.steps.append(it)
            parent_of[it.obj.id] = head
    for it in items:
        it.steps.sort(key=step_key)
    return Board(cols, default, items, by_id, parent_of)


def step_key(it: Item) -> tuple:
    t = it.todo
    created = t.created.timestamp() if t.created else 0.0
    return (t.order is None, t.order or 0, created, t.title.casefold())


# --- Voorkeuren en Mijn dag ----------------------------------------------------------------------


def _key(user_id: uuid.UUID) -> str:
    return f"{PREFS_KEY}{user_id}"


async def load_prefs(session: AsyncSession, user_id: uuid.UUID, day: date) -> dict[str, Any]:
    """De voorkeuren, met Mijn dag van vandaag (een nieuwe dag: wat erin stond, gaat naar
    "earlier")."""
    row = await session.get(Setting, _key(user_id), populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    my = value.get("myday") if isinstance(value.get("myday"), dict) else {}
    if my.get("day") != day.isoformat():
        ids = [i for i in my.get("ids", []) if isinstance(i, str)]
        if ids:
            value["earlier"] = {"day": my.get("day"), "ids": ids[-MAX_MYDAY:]}
        value["myday"] = {"day": day.isoformat(), "ids": []}
    return value


async def save_prefs(session: AsyncSession, user_id: uuid.UUID, value: dict[str, Any]) -> None:
    row = await session.get(Setting, _key(user_id))
    if row is None:
        session.add(Setting(key=_key(user_id), value=value))
    else:
        row.value = dict(value)
    await session.commit()


def prefs_of(value: dict[str, Any]) -> dict[str, Any]:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_PREFS.items()}
    mine = value.get("prefs") if isinstance(value.get("prefs"), dict) else {}
    for k, v in mine.items():
        if k == "smart" and isinstance(v, dict):
            out["smart"].update({s: bool(on) for s, on in v.items() if s in SMART})
        elif k in DEFAULT_PREFS and isinstance(v, bool):
            out[k] = v
    return out


def myday_ids(value: dict[str, Any]) -> list[str]:
    my = value.get("myday") if isinstance(value.get("myday"), dict) else {}
    return [i for i in my.get("ids", []) if isinstance(i, str)]


def set_myday(value: dict[str, Any], obj_id: uuid.UUID, on: bool) -> bool:
    """Zet een taak in of uit Mijn dag; True als er iets veranderde."""
    ids = myday_ids(value)
    key = str(obj_id)
    if on and key not in ids:
        ids.append(key)
    elif not on and key in ids:
        ids.remove(key)
    else:
        return False
    value["myday"] = {**value.get("myday", {}), "ids": ids[-MAX_MYDAY:]}
    return True


def rename_myday(value: dict[str, Any], old: uuid.UUID, new: uuid.UUID) -> bool:
    changed = False
    for part in ("myday", "earlier"):
        block = value.get(part)
        if isinstance(block, dict) and str(old) in block.get("ids", []):
            block["ids"] = [str(new) if i == str(old) else i for i in block["ids"]]
            changed = True
    return changed


def earlier_ids(value: dict[str, Any]) -> list[str]:
    block = value.get("earlier") if isinstance(value.get("earlier"), dict) else {}
    return [i for i in block.get("ids", []) if isinstance(i, str)]


# --- Schrijven -----------------------------------------------------------------------------------


async def write(
    session: AsyncSession,
    settings: Settings,
    c: DavCollection,
    name: str,
    text: str,
    *,
    etag: str | None = None,
    new: bool = False,
) -> DavObject:
    """Bewaart via de CalDAV-weg (zelfde regels, de clients zien het bij de volgende sync).
    caldav.DavError als het niet mag."""
    await caldav.store_object(
        session,
        settings,
        c,
        name,
        text,
        if_match=f'"{etag}"' if etag else None,
        if_none_match="*" if new else None,
    )
    o = await caldav.live_object(session, c, name)
    assert o is not None
    return o


async def create(
    session: AsyncSession, settings: Settings, c: DavCollection, text: str, uid: str
) -> DavObject:
    return await write(session, settings, c, caldav.object_name(uid, "ics"), text, new=True)


async def remove(session: AsyncSession, c: DavCollection, o: DavObject) -> None:
    await caldav.remove_object(session, c, o.name)


async def uid_taken(session: AsyncSession, c: DavCollection, uid: str) -> bool:
    found = await session.scalar(
        select(DavObject.id).where(
            DavObject.collection_id == c.id,
            DavObject.uid == uid,
            DavObject.deleted.is_(False),
        )
    )
    return found is not None


def new_uid() -> str:
    return str(uuid.uuid4())


def order_for(items: list[Item], top: bool) -> int | None:
    """De plek van een nieuwe taak als de lijst een eigen volgorde heeft (anders None)."""
    orders = [it.todo.order for it in items if it.todo.order is not None]
    if not orders:
        return None
    return min(orders) - 1000 if top else max(orders) + 1000


async def new_list(
    session: AsyncSession, user: User, name: str, color: str | None = None
) -> DavCollection:
    """Een nieuwe eigen takenlijst (alleen VTODO); hoogstens MAX_LISTS."""
    count = len([c for c in await caldav.collections(session, user, "calendar") if only_tasks(c)])
    if count >= MAX_LISTS:
        raise fail(422, "taken_too_many", f"Hooguit {MAX_LISTS} lijsten", max=MAX_LISTS)
    c = DavCollection(
        owner_id=user.id,
        kind="calendar",
        slug=f"{LIST_SLUG}{uuid.uuid4().hex[:12]}",
        name=" ".join(name.split())[:200] or DEFAULT_NAME,
        color=color or DEFAULT_COLOR,
        components="VTODO",
        seq=0,
    )
    session.add(c)
    await session.commit()
    return c


FILES_ROOT = "Taken"


async def files_folder(session: AsyncSession, user: User, c: DavCollection) -> Node:
    """De map Taken/<lijst> in de eigen Bestanden: de bestaande, of een nieuwe."""
    from app.routers import files as files_router
    from app.thuis.store import safe_name

    root = await session.get(Node, user.root_id) if user.root_id else None
    if root is None:
        raise fail(422, "taken_no_files", "Je hebt geen eigen bestanden")
    parent = root
    for part in (FILES_ROOT, safe_name(c.name)):
        found = await files_router.sibling(session, parent.id, part)
        if found is not None and found.kind == "dir" and found.deleted_at is None:
            parent = found
            continue
        name = part if found is None else await files_router.free_name(session, parent.id, part)
        n = Node(parent_id=parent.id, owner_id=user.id, name=name, kind="dir")
        session.add(n)
        await session.flush()
        parent = n
    await session.commit()
    return parent
