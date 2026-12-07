"""Taken (plugin `taken`, vervangt Microsoft To Do; docs/taken.md).

Lijsten zijn agenda's waarin taken passen, taken VTODO's (app/taken): wat hier verandert, zien
Tasks.org en Thunderbird bij de volgende synchronisatie, en omgekeerd.

GET    /api/v1/taken/overview                → Overview: lijsten, tellers, voorkeuren
GET    /api/v1/taken/tasks?view=&list=&q=    → [TaskOut]; view: myday, important, planned,
                                               assigned, all, completed of list (met list=)
GET    /api/v1/taken/tasks/{id}              → TaskOut
POST   /api/v1/taken/tasks                   TaskIn → 201 TaskOut
PATCH  /api/v1/taken/tasks/{id}              TaskPatch (+ etag) → TaskOut | 409 taken_changed
POST   /api/v1/taken/tasks/{id}/done         {done} → {task, next}: een herhalende taak krijgt
                                               een nieuwe voor de volgende keer
POST   /api/v1/taken/tasks/{id}/move|copy    {list_id} → TaskOut
DELETE /api/v1/taken/tasks/{id}              → 204 (met de stappen)
POST   /api/v1/taken/tasks/{id}/steps        {title} → TaskOut
PATCH  /api/v1/taken/tasks/{id}/steps/{sid}  {title?, done?} → TaskOut
DELETE /api/v1/taken/tasks/{id}/steps/{sid}  → TaskOut
POST   /api/v1/taken/tasks/{id}/steps/{sid}/promote → TaskOut (de nieuwe taak)
PUT    /api/v1/taken/tasks/{id}/steps/order  {ids} → TaskOut
PUT    /api/v1/taken/lists/{id}/order        {ids} → 204 (eigen volgorde, X-APPLE-SORT-ORDER)
POST   /api/v1/taken/tasks/{id}/files?name=  (body = het bestand) → TaskOut; in Bestanden/Taken
GET    /api/v1/taken/tasks/{id}/files/{node} → het bestand (ook voor wie de lijst gedeeld kreeg)
DELETE /api/v1/taken/tasks/{id}/files/{node} → TaskOut (het bestand blijft in Bestanden)
GET    /api/v1/taken/suggestions             → Suggestions voor Mijn dag
POST   /api/v1/taken/lists                   ListIn → 201 ListOut
PATCH  /api/v1/taken/lists/{id}              ListPatch → ListOut
DELETE /api/v1/taken/lists/{id}              → 204 (alleen een eigen takenlijst)
POST   /api/v1/taken/lists/{id}/duplicate    → 201 ListOut (met de open taken)
GET    /api/v1/taken/lists/{id}/members      → [Person] (aan wie je kunt toewijzen)
GET    /api/v1/taken/lists/{id}/export.json|.csv, /export.json (alles)
PATCH  /api/v1/taken/prefs                   PrefsPatch → PrefsOut
POST   /api/v1/taken/import                  {data, name, list_id?} → ImportOut (JSON, CSV, .ics)
POST   /api/v1/taken/import/microsoft        → MsState: aanmelden met een code (Microsoft To Do)
GET    /api/v1/taken/import/microsoft        → MsState (wachten, bezig, klaar of fout)
DELETE /api/v1/taken/import/microsoft        → 204
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import events, notify, recur, reminders
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavShare, GroupMember, Node, User
from app.routers import caldav
from app.security import CurrentUser
from app.taken import overnemen, store, vtodo
from app.taken.store import Board, Item

router = APIRouter(prefix="/api/v1/taken", tags=["taken"])
Config = Annotated[Settings, Depends(get_settings)]
VIEWS = ("myday", "important", "planned", "assigned", "all", "completed", "list")
MAX_COMPLETED = 500
MAX_SEARCH = 300


# --- Modellen ------------------------------------------------------------------------------------


class Person(BaseModel):
    id: uuid.UUID
    name: str


class StepOut(BaseModel):
    id: uuid.UUID
    title: str
    done: bool
    etag: str


class FileOut(BaseModel):
    name: str
    node_id: uuid.UUID | None
    url: str | None  # een link van een andere app (geen bestand in Bestanden)
    mime: str | None


class TaskOut(BaseModel):
    id: uuid.UUID
    list_id: uuid.UUID
    etag: str
    title: str
    note: str
    done: bool
    completed_at: datetime | None
    important: bool
    due: date | None
    due_time: str | None  # "14:30" als de vervaldag een tijd heeft (uit een andere app)
    reminder: datetime | None
    repeat: str | None
    categories: list[str]
    steps: list[StepOut]
    files: list[FileOut]
    assignee: Person | None
    myday: bool
    created_at: datetime | None
    order: int | None
    writable: bool


class ListOut(BaseModel):
    id: uuid.UUID
    name: str
    color: str | None
    group: str | None
    open: int
    total: int
    permission: str  # owner, write of read
    owner_name: str | None
    is_default: bool
    # Ook een agenda met afspraken (de agenda "Agenda" met taken erin): weghalen gaat niet hier
    calendar: bool


class PrefsOut(BaseModel):
    smart: dict[str, bool]
    new_on_top: bool
    starred_on_top: bool
    myday_due_today: bool
    confirm_delete: bool
    hide_empty_smart: bool
    sort: dict[str, str]
    hide_done: dict[str, bool]


class Overview(BaseModel):
    today: date
    me: Person
    lists: list[ListOut]
    default_list: uuid.UUID
    counts: dict[str, int]
    prefs: PrefsOut
    groups: list[str]


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=vtodo.MAX_TITLE)
    list_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=vtodo.MAX_NOTE)
    important: bool = False
    myday: bool = False
    due: date | None = None
    reminder: datetime | None = None
    repeat: str | None = Field(default=None, max_length=300)
    categories: list[str] | None = Field(default=None, max_length=vtodo.MAX_CATEGORIES)


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=vtodo.MAX_TITLE)
    note: str | None = Field(default=None, max_length=vtodo.MAX_NOTE)
    important: bool | None = None
    myday: bool | None = None
    due: date | None = None
    reminder: datetime | None = None
    repeat: str | None = Field(default=None, max_length=300)
    categories: list[str] | None = Field(default=None, max_length=vtodo.MAX_CATEGORIES)
    assignee: uuid.UUID | None = None
    etag: str | None = Field(default=None, max_length=64)


class Done(BaseModel):
    done: bool


class DoneOut(BaseModel):
    task: TaskOut
    next: TaskOut | None = None


class Target(BaseModel):
    list_id: uuid.UUID


class StepIn(BaseModel):
    title: str = Field(min_length=1, max_length=vtodo.MAX_TITLE)


class StepPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=vtodo.MAX_TITLE)
    done: bool | None = None


class Order(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=store.MAX_OBJECTS)


class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    group: str | None = Field(default=None, max_length=60)


class ListPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    group: str | None = Field(default=None, max_length=60)


Sort = Literal["custom", "important", "due", "myday", "title", "created"]


class PrefsPatch(BaseModel):
    smart: dict[str, bool] | None = None
    new_on_top: bool | None = None
    starred_on_top: bool | None = None
    myday_due_today: bool | None = None
    confirm_delete: bool | None = None
    hide_empty_smart: bool | None = None
    # Per weergave (myday, important, ... of een lijst-id): sorteren en voltooide verbergen
    view: str | None = Field(default=None, max_length=40)
    sort: Sort | None = None
    hide_done: bool | None = None


class Suggestions(BaseModel):
    earlier: list[TaskOut]
    overdue: list[TaskOut]
    today: list[TaskOut]
    upcoming: list[TaskOut]
    recent: list[TaskOut]


class ImportIn(BaseModel):
    data: str = Field(min_length=1, max_length=50 * 1024 * 1024)
    name: str = Field(default="", max_length=255)
    list_id: uuid.UUID | None = None


class ImportOut(BaseModel):
    lists: int
    tasks: int
    steps: int
    updated: int
    skipped: int
    files: int = 0


class MsState(BaseModel):
    state: Literal["idle", "waiting", "running", "done", "error"]
    user_code: str | None = None
    verification_uri: str | None = None
    expires_at: datetime | None = None
    interval: int | None = None
    progress: dict[str, int] | None = None
    result: ImportOut | None = None
    error: str | None = None


# --- Hulp ----------------------------------------------------------------------------------------


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")


def _dav_fail(exc: caldav.DavError):
    if exc.status == 412:
        return fail(409, "taken_changed", "De taak is intussen gewijzigd; laad opnieuw")
    if exc.status == 403:
        return fail(403, "taken_read_only", "Deze lijst mag je alleen lezen")
    if exc.status == 404:
        return fail(404, "taken_not_found", "Die taak bestaat niet (meer)")
    return fail(422, "taken_invalid", exc.message or "Dat kan niet in deze lijst")


def _tz(settings: Settings) -> str:
    return settings.timezone


def _local_time(at: datetime, settings: Settings) -> str:
    return at.astimezone(store.zone(settings)).strftime("%H:%M")


def _aware(at: datetime, settings: Settings) -> datetime:
    """Een tijd zonder zone is een tijd in de zone van het platform."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=store.zone(settings))
    return at.astimezone(UTC).replace(microsecond=0)


def _people(user: User) -> Person:
    return Person(id=user.id, name=user.display_name or user.email)


def task_out(it: Item, settings: Settings, myday: set[str]) -> TaskOut:
    t = it.todo
    assignee = None
    if t.assignee:
        try:
            assignee = Person(id=uuid.UUID(t.assignee), name=t.assignee_name or "")
        except ValueError:
            assignee = None
    files = []
    for f in t.files:
        node = None
        if f.node:
            try:
                node = uuid.UUID(f.node)
            except ValueError:
                node = None
        url = f.url if node is None and f.url.lower().startswith(("http://", "https://")) else None
        if node is None and url is None:
            continue
        files.append(FileOut(name=f.name, node_id=node, url=url, mime=f.mime))
    return TaskOut(
        id=it.obj.id,
        list_id=it.col.id,
        etag=it.obj.etag,
        title=t.title,
        note=t.note,
        done=t.done,
        completed_at=t.completed_at,
        important=t.important,
        due=t.due,
        due_time=_local_time(t.due_at, settings) if t.due_at else None,
        reminder=vtodo.reminder(t, _tz(settings)),
        repeat=t.repeat,
        categories=t.categories,
        steps=[
            StepOut(id=s.obj.id, title=s.todo.title, done=s.todo.done, etag=s.obj.etag)
            for s in it.steps
        ],  # fmt: skip
        files=files,
        assignee=assignee,
        myday=str(it.obj.id) in myday,
        created_at=t.created,
        order=t.order,
        writable=store.writable(it.col),
    )


async def _context(session, user: User, settings: Settings) -> tuple[Board, dict[str, Any], date]:
    day = store.today(settings)
    board = await store.board(session, user, settings)
    prefs = await store.load_prefs(session, user.id, day)
    return board, prefs, day


def _find(board: Board, task_id: uuid.UUID) -> Item:
    it = board.by_id.get(task_id)
    if it is None or task_id in board.parent_of:
        raise fail(404, "taken_not_found", "Die taak bestaat niet (meer)")
    return it


def _step(it: Item, step_id: uuid.UUID) -> Item:
    for s in it.steps:
        if s.obj.id == step_id:
            return s
    raise fail(404, "taken_step_not_found", "Die stap bestaat niet (meer)")


def _must_write(c: DavCollection) -> None:
    if not store.writable(c):
        raise fail(403, "taken_read_only", "Deze lijst mag je alleen lezen")


def _list(board: Board, list_id: uuid.UUID | None) -> DavCollection:
    if list_id is None:
        assert board.default is not None
        return board.default
    for c in board.lists:
        if c.id == list_id:
            return c
    raise fail(404, "taken_list_not_found", "Die lijst bestaat niet (meer)")


async def _target(session, user: User, board: Board, list_id: uuid.UUID) -> DavCollection:
    """Een lijst om iets in te zetten: ook een eigen of gedeelde agenda waar nog geen taak in
    staat (die toont Taken pas als er een taak in staat)."""
    for c in board.lists:
        if c.id == list_id:
            return c
    own = await caldav.collections(session, user, "calendar")
    shared = await caldav.shared_with(session, user, "calendar")
    for c in [*own, *shared]:
        if c.id == list_id and store.is_list(c):
            return c
    raise fail(404, "taken_list_not_found", "Die lijst bestaat niet (meer)")


def _check_repeat(repeat: str | None) -> str | None:
    if repeat is None or not repeat.strip():
        return None
    value = repeat.strip().upper().removeprefix("RRULE:")
    if not vtodo.RRULE.match(value) or recur.parse_rule(value) is None:
        raise fail(422, "taken_repeat", "Die herhaling ken ik niet", field="repeat")
    return value


async def _reload(session, user: User, settings: Settings, obj_id: uuid.UUID) -> TaskOut:
    board, prefs, _day = await _context(session, user, settings)
    return task_out(_find(board, obj_id), settings, set(store.myday_ids(prefs)))


async def _save_task(
    session, settings: Settings, it: Item, text: str, etag: str | None = None
) -> None:
    try:
        await store.write(session, settings, it.col, it.obj.name, text, etag=etag)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc


async def _changed(session, user: User, *cols: DavCollection) -> None:
    """Wie deze lijsten ziet (ook jijzelf in een ander tabblad) laadt opnieuw. Pas na de commit
    (store.write commit zelf)."""
    users: list[uuid.UUID] = [user.id]
    for c in {c.id: c for c in cols}.values():
        users += await reminders.recipients(session, c)
    events.publish(dict.fromkeys(users), "taken", {"lists": [str(c.id) for c in cols]})


def _new_order(board: Board, c: DavCollection, prefs: dict[str, Any]) -> int | None:
    items = [it for it in board.items if it.col.id == c.id]
    return store.order_for(items, bool(store.prefs_of(prefs)["new_on_top"]))


# --- Overzicht en weergaven ----------------------------------------------------------------------


def _counts(board: Board, prefs: dict[str, Any], day: date, me: str) -> dict[str, int]:
    my = set(store.myday_ids(prefs))
    due_today = store.prefs_of(prefs)["myday_due_today"]
    open_items = [it for it in board.items if not it.todo.done]
    return {
        "myday": sum(
            1
            for it in open_items
            if str(it.obj.id) in my
            or (due_today and it.todo.due is not None and it.todo.due <= day)
        ),
        "important": sum(1 for it in open_items if it.todo.important),
        "planned": sum(1 for it in open_items if it.todo.due is not None or it.todo.alarms),
        "assigned": sum(1 for it in open_items if it.todo.assignee == me),
        "all": len(open_items),
        "completed": sum(1 for it in board.items if it.todo.done),
    }


@router.get("/overview", response_model=Overview)
async def overview(user: CurrentUser, session: Session, settings: Config) -> Overview:
    _no_guest(user)
    board, prefs, day = await _context(session, user, settings)
    await store.save_prefs(session, user.id, prefs)
    groups_of = prefs.get("groups") if isinstance(prefs.get("groups"), dict) else {}
    out = []
    for c in board.lists:
        mine = [it for it in board.items if it.col.id == c.id]
        out.append(
            ListOut(
                id=c.id,
                name=c.name,
                color=c.color,
                group=groups_of.get(str(c.id)) or None,
                open=sum(1 for it in mine if not it.todo.done),
                total=len(mine),
                permission=caldav.access_of(c),
                owner_name=caldav.owner_name_of(c),
                is_default=board.default is not None and c.id == board.default.id,
                calendar=not store.only_tasks(c),
            )
        )
    assert board.default is not None
    return Overview(
        today=day,
        me=_people(user),
        lists=out,
        default_list=board.default.id,
        counts=_counts(board, prefs, day, str(user.id)),
        prefs=_prefs_out(prefs),
        groups=sorted({g for g in groups_of.values() if g}, key=str.casefold),
    )


def _prefs_out(prefs: dict[str, Any]) -> PrefsOut:
    p = store.prefs_of(prefs)
    sort = prefs.get("sort") if isinstance(prefs.get("sort"), dict) else {}
    hide = prefs.get("hide_done") if isinstance(prefs.get("hide_done"), dict) else {}
    return PrefsOut(
        smart=p["smart"],
        new_on_top=p["new_on_top"],
        starred_on_top=p["starred_on_top"],
        myday_due_today=p["myday_due_today"],
        confirm_delete=p["confirm_delete"],
        hide_empty_smart=p["hide_empty_smart"],
        sort={k: v for k, v in sort.items() if v in store.SORTS},
        hide_done={k: bool(v) for k, v in hide.items()},
    )


def _matches(it: Item, needle: str) -> bool:
    t = it.todo
    hay = [t.title, t.note, *t.categories, *(s.todo.title for s in it.steps)]
    return any(needle in _fold(h) for h in hay)


def _fold(text: str) -> str:
    return " ".join(text.casefold().split())


@router.get("/tasks", response_model=list[TaskOut])
async def tasks(
    user: CurrentUser,
    session: Session,
    settings: Config,
    view: Annotated[str, Query(max_length=20)] = "list",
    list_id: Annotated[uuid.UUID | None, Query(alias="list")] = None,
    q: Annotated[str, Query(max_length=200)] = "",
) -> list[TaskOut]:
    _no_guest(user)
    if view not in VIEWS:
        raise fail(422, "taken_view", "Die weergave bestaat niet", field="view")
    board, prefs, day = await _context(session, user, settings)
    my = set(store.myday_ids(prefs))
    due_today = store.prefs_of(prefs)["myday_due_today"]
    me = str(user.id)
    needle = _fold(q)
    items = board.items
    if needle:
        found = [it for it in items if _matches(it, needle)]
        return [task_out(it, settings, my) for it in found[:MAX_SEARCH]]
    if view == "list":
        c = _list(board, list_id)
        items = [it for it in items if it.col.id == c.id]
    elif view == "myday":
        items = [
            it
            for it in items
            if str(it.obj.id) in my
            or (due_today and not it.todo.done and it.todo.due is not None and it.todo.due <= day)
        ]
    elif view == "important":
        items = [it for it in items if it.todo.important and not it.todo.done]
    elif view == "planned":
        items = [it for it in items if not it.todo.done and (it.todo.due or it.todo.alarms)]
    elif view == "assigned":
        items = [it for it in items if it.todo.assignee == me and not it.todo.done]
    elif view == "all":
        items = [it for it in items if not it.todo.done]
    elif view == "completed":
        items = sorted(
            (it for it in items if it.todo.done),
            key=lambda it: it.todo.completed_at or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )[:MAX_COMPLETED]
    return [task_out(it, settings, my) for it in items]


@router.get("/tasks/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    return await _reload(session, user, settings, task_id)


# --- Taken maken en wijzigen ---------------------------------------------------------------------


@router.post("/tasks", status_code=201, response_model=TaskOut)
async def create_task(
    body: TaskIn, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    title = " ".join(body.title.split())
    if not title:
        raise fail(422, "taken_title", "Geef de taak een titel", field="title")
    board, prefs, day = await _context(session, user, settings)
    c = await _target(session, user, board, body.list_id) if body.list_id else _list(board, None)
    _must_write(c)
    repeat = _check_repeat(body.repeat)
    due = body.due if body.due is not None or repeat is None else day
    uid = store.new_uid()
    text = vtodo.build(
        uid,
        title,
        note=body.note,
        important=body.important or None,
        due=due,
        reminder=_aware(body.reminder, settings) if body.reminder else None,
        repeat=repeat,
        categories=body.categories,
        order=_new_order(board, c, prefs),
    )
    try:
        o = await store.create(session, settings, c, text, uid)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    if body.myday and store.set_myday(prefs, o.id, True):
        await store.save_prefs(session, user.id, prefs)
    await _changed(session, user, c)
    return await _reload(session, user, settings, o.id)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: uuid.UUID,
    body: TaskPatch,
    user: CurrentUser,
    session: Session,
    settings: Config,
    if_match: Annotated[str | None, Header()] = None,
) -> TaskOut:
    _no_guest(user)
    board, prefs, day = await _context(session, user, settings)
    it = _find(board, task_id)
    sent = body.model_fields_set
    changes: dict[str, Any] = {}
    if "title" in sent and body.title is not None:
        title = " ".join(body.title.split())
        if not title:
            raise fail(422, "taken_title", "Geef de taak een titel", field="title")
        changes["title"] = title
    if "note" in sent:
        changes["note"] = body.note or ""
    if "important" in sent and body.important is not None:
        changes["important"] = body.important
    if "due" in sent:
        changes["due"] = body.due
    if "reminder" in sent:
        changes["reminder"] = _aware(body.reminder, settings) if body.reminder else None
    if "repeat" in sent:
        changes["repeat"] = _check_repeat(body.repeat)
        if changes["repeat"] and "due" not in changes and it.todo.due is None:
            changes["due"] = day  # zoals To Do: herhalen begint vandaag
    if "categories" in sent:
        changes["categories"] = body.categories or []
    if "assignee" in sent:
        changes["assignee"] = await _assignee(session, user, it.col, body.assignee)
    if changes:
        _must_write(it.col)
        etag = body.etag or (if_match.strip().removeprefix("W/").strip('"') if if_match else None)
        text = vtodo.edit(it.obj.data, **changes)
        await _save_task(session, settings, it, text, etag)
        if "reminder" in changes:
            it.obj.reminded_for = None  # een nieuwe herinnering gaat opnieuw
            await session.commit()
        if changes.get("assignee") and changes["assignee"][0] != str(user.id):
            title = changes.get("title", it.todo.title)
            await notify.add(
                session,
                [uuid.UUID(changes["assignee"][0])],
                "todo",
                {"by": user.display_name, "title": title, "list": it.col.name},
                f"/taken/{it.col.id}/{it.obj.id}",
            )
    if "myday" in sent and body.myday is not None:
        if store.set_myday(prefs, it.obj.id, body.myday):
            await store.save_prefs(session, user.id, prefs)
    if changes or "myday" in sent:
        await _changed(session, user, *([it.col] if changes else []))
    return await _reload(session, user, settings, it.obj.id)


async def _members(session, c: DavCollection) -> list[User]:
    ids = [c.owner_id]
    ids += [
        u
        for u in await session.scalars(
            select(DavShare.grantee_id).where(
                DavShare.collection_id == c.id, DavShare.grantee_id.is_not(None)
            )
        )
        if u is not None
    ]
    ids += list(
        await session.scalars(
            select(GroupMember.user_id)
            .join(DavShare, DavShare.group_id == GroupMember.group_id)
            .where(DavShare.collection_id == c.id)
        )
    )
    unique = list(dict.fromkeys(ids))
    rows = (await session.scalars(select(User).where(User.id.in_(unique)))).all()
    by_id = {u.id: u for u in rows}
    return [by_id[i] for i in unique if i in by_id]


async def _assignee(
    session, user: User, c: DavCollection, who: uuid.UUID | None
) -> tuple[str, str] | None:
    if who is None:
        return None
    for member in await _members(session, c):
        if member.id == who:
            return str(member.id), member.display_name or member.email
    raise fail(422, "taken_assignee", "Die persoon kan deze lijst niet zien", field="assignee")


@router.post("/tasks/{task_id}/done", response_model=DoneOut)
async def set_done(
    task_id: uuid.UUID, body: Done, user: CurrentUser, session: Session, settings: Config
) -> DoneOut:
    """Afvinken (of weer open). Een herhalende taak: deze wordt af (zonder herhaling) en er komt
    een nieuwe voor de volgende keer, met de stappen weer open en de herinnering mee
    verschoven, zoals in To Do."""
    _no_guest(user)
    board, prefs, day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    t = it.todo
    next_id: uuid.UUID | None = None
    if body.done and not t.done and t.repeat:
        next_id = await _repeat(session, settings, board, it, day)
    changes: dict[str, Any] = {"done": body.done}
    if body.done and t.repeat:
        changes["repeat"] = None
    await _save_task(session, settings, it, vtodo.edit(it.obj.data, **changes))
    await _changed(session, user, it.col)
    task = await _reload(session, user, settings, it.obj.id)
    nxt = await _reload(session, user, settings, next_id) if next_id else None
    return DoneOut(task=task, next=nxt)


async def _repeat(
    session, settings: Settings, board: Board, it: Item, day: date
) -> uuid.UUID | None:
    t = it.todo
    assert t.repeat is not None
    count = vtodo.count_of(t.repeat)
    if count is not None and count <= 1:
        return None
    base = t.due or day
    nxt = recur.next_date(t.repeat, base, base)
    if nxt is None:
        return None
    shift = timedelta(days=(nxt - base).days)
    changes: dict[str, Any] = {
        "due": nxt,
        "repeat": vtodo.with_count(t.repeat, count - 1) if count else t.repeat,
        "done": False,
    }
    if any(a.at is not None for a in t.alarms):
        first = vtodo.reminder(t, settings.timezone)
        changes["reminder"] = first + shift if first else None
    uid = store.new_uid()
    try:
        o = await store.create(
            session, settings, it.col, vtodo.clone(it.obj.data, uid, **changes), uid
        )
        for s in it.steps:
            step_uid = store.new_uid()
            text = vtodo.clone(s.obj.data, step_uid, parent=uid, done=False)
            await store.create(session, settings, it.col, text, step_uid)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    return o.id


async def _move_items(
    session, settings: Settings, it: Item, target: DavCollection, keep: bool
) -> uuid.UUID:
    """De taak (en haar stappen) in een andere lijst; keep: kopiëren (nieuwe UID's)."""
    uid = it.todo.uid or store.new_uid()
    if keep or await store.uid_taken(session, target, uid):
        uid = store.new_uid()
    try:
        text = vtodo.clone(it.obj.data, uid) if uid != it.todo.uid else it.obj.data
        if keep:
            text = vtodo.edit(text, done=False) if it.todo.done else text
        else:
            text = vtodo.edit(text, done=it.todo.done) if it.todo.done else text
        o = await store.create(session, settings, target, text, uid)
        for s in it.steps:
            sid = s.todo.uid or store.new_uid()
            if keep or uid != it.todo.uid or await store.uid_taken(session, target, sid):
                sid = store.new_uid()
                step_text = vtodo.clone(s.obj.data, sid, parent=uid, done=s.todo.done)
            else:
                step_text = s.obj.data
            await store.create(session, settings, target, step_text, sid)
        if not keep:
            for s in it.steps:
                await store.remove(session, it.col, s.obj)
            await store.remove(session, it.col, it.obj)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    return o.id


@router.post("/tasks/{task_id}/move", response_model=TaskOut)
async def move_task(
    task_id: uuid.UUID, body: Target, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    target = await _target(session, user, board, body.list_id)
    if target.id == it.col.id:
        return task_out(it, settings, set(store.myday_ids(prefs)))
    _must_write(it.col)
    _must_write(target)
    new_id = await _move_items(session, settings, it, target, keep=False)
    if store.rename_myday(prefs, it.obj.id, new_id):
        await store.save_prefs(session, user.id, prefs)
    await _changed(session, user, it.col, target)
    return await _reload(session, user, settings, new_id)


@router.post("/tasks/{task_id}/copy", status_code=201, response_model=TaskOut)
async def copy_task(
    task_id: uuid.UUID, body: Target, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    target = await _target(session, user, board, body.list_id)
    _must_write(target)
    new_id = await _move_items(session, settings, it, target, keep=True)
    await _changed(session, user, target)
    return await _reload(session, user, settings, new_id)


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(
    task_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> Response:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    try:
        for s in it.steps:
            await store.remove(session, it.col, s.obj)
        await store.remove(session, it.col, it.obj)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    if store.set_myday(prefs, it.obj.id, False):
        await store.save_prefs(session, user.id, prefs)
    await _changed(session, user, it.col)
    return Response(status_code=204)


# --- Stappen -------------------------------------------------------------------------------------


@router.post("/tasks/{task_id}/steps", response_model=TaskOut)
async def add_step(
    task_id: uuid.UUID, body: StepIn, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    title = " ".join(body.title.split())
    if not title:
        raise fail(422, "taken_title", "Geef de stap een titel", field="title")
    if len(it.steps) >= 100:
        raise fail(422, "taken_too_many", "Hooguit 100 stappen", max=100)
    if not it.todo.uid:
        raise fail(422, "taken_invalid", "Deze taak heeft geen UID")
    orders = [s.todo.order for s in it.steps if s.todo.order is not None]
    order = (max(orders) + 1000) if orders else len(it.steps) * 1000
    uid = store.new_uid()
    text = vtodo.build(uid, title, parent=it.todo.uid, order=order)
    try:
        await store.create(session, settings, it.col, text, uid)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


@router.patch("/tasks/{task_id}/steps/{step_id}", response_model=TaskOut)
async def edit_step(
    task_id: uuid.UUID,
    step_id: uuid.UUID,
    body: StepPatch,
    user: CurrentUser,
    session: Session,
    settings: Config,
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    s = _step(it, step_id)
    _must_write(it.col)
    changes: dict[str, Any] = {}
    if body.title is not None:
        title = " ".join(body.title.split())
        if not title:
            raise fail(422, "taken_title", "Geef de stap een titel", field="title")
        changes["title"] = title
    if body.done is not None:
        changes["done"] = body.done
    if changes:
        await _save_task(session, settings, s, vtodo.edit(s.obj.data, **changes))
        await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


@router.delete("/tasks/{task_id}/steps/{step_id}", response_model=TaskOut)
async def delete_step(
    task_id: uuid.UUID, step_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    s = _step(it, step_id)
    _must_write(it.col)
    try:
        await store.remove(session, it.col, s.obj)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


@router.post("/tasks/{task_id}/steps/{step_id}/promote", response_model=TaskOut)
async def promote_step(
    task_id: uuid.UUID, step_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    """Een stap wordt een eigen taak in dezelfde lijst (To Do: "Promoveren tot taak")."""
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    s = _step(it, step_id)
    _must_write(it.col)
    text = vtodo.edit(s.obj.data, parent=None, order=_new_order(board, it.col, prefs))
    await _save_task(session, settings, s, text)
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, s.obj.id)


@router.put("/tasks/{task_id}/steps/order", response_model=TaskOut)
async def order_steps(
    task_id: uuid.UUID, body: Order, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    await _apply_order(session, settings, it.steps, body.ids)
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


async def _apply_order(session, settings: Settings, items: list[Item], ids: list[uuid.UUID]):
    by_id = {it.obj.id: it for it in items}
    wanted = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
    rest = [it for it in items if it.obj.id not in set(ids)]
    for n, it in enumerate([*wanted, *rest]):
        order = (n + 1) * 1000
        if it.todo.order == order:
            continue
        await _save_task(session, settings, it, vtodo.edit(it.obj.data, order=order))


@router.put("/lists/{list_id}/order", status_code=204)
async def order_list(
    list_id: uuid.UUID, body: Order, user: CurrentUser, session: Session, settings: Config
) -> Response:
    """De eigen volgorde van een lijst (slepen): X-APPLE-SORT-ORDER, zoals Tasks.org."""
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    _must_write(c)
    await _apply_order(session, settings, [it for it in board.items if it.col.id == c.id], body.ids)
    await _changed(session, user, c)
    return Response(status_code=204)


# --- Bijlagen ------------------------------------------------------------------------------------

MAX_FILE = 100 * 1024 * 1024
MAX_FILES = 20


@router.post("/tasks/{task_id}/files", response_model=TaskOut)
async def add_file(
    task_id: uuid.UUID,
    request: Request,
    user: CurrentUser,
    session: Session,
    settings: Config,
    name: Annotated[str, Query(min_length=1, max_length=255)],
    content_length: Annotated[int | None, Header()] = None,
) -> TaskOut:
    """Een bestand bij de taak: het komt in Bestanden/Taken/<lijst> van wie het toevoegt; wie
    de lijst kan zien, kan het via de taak openen."""
    from app.routers import files as files_router

    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    if len([f for f in it.todo.files if f.node]) >= MAX_FILES:
        raise fail(422, "taken_too_many", f"Hooguit {MAX_FILES} bestanden", max=MAX_FILES)
    if content_length is not None and content_length > MAX_FILE:
        raise fail(413, "taken_file_too_large", "Hooguit 100 MB per bestand")
    folder = await store.files_folder(session, user, it.col)
    blobs = files_router.store(settings)
    tmp, sha, size = await files_router.receive_body(
        session, settings, blobs, request, user, user, content_length
    )
    try:
        if size > MAX_FILE:
            raise fail(413, "taken_file_too_large", "Hooguit 100 MB per bestand")
        node = await files_router.place_file(
            session,
            blobs,
            user,
            folder,
            files_router.clean_name(name),
            "rename",
            sha,
            size,
            tmp,
            actor=user,
        )
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    attach = vtodo.Attach(url=f"urn:uuid:{node.id}", name=node.name, node=str(node.id),
                          mime=node.mime)  # fmt: skip
    mine = [f for f in it.todo.files if f.node]
    await _save_task(session, settings, it, vtodo.edit(it.obj.data, files=[*mine, attach]))
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


@router.get("/tasks/{task_id}/files/{node_id}")
async def get_file(
    task_id: uuid.UUID,
    node_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    settings: Config,
    inline: bool = False,
) -> Response:
    from app.routers import files as files_router

    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    if str(node_id) not in {f.node for f in it.todo.files}:
        raise fail(404, "taken_file_not_found", "Dat bestand hoort niet (meer) bij deze taak")
    node = await session.get(Node, node_id)
    if node is None or node.deleted_at is not None or node.kind != "file":
        raise fail(404, "taken_file_not_found", "Dat bestand staat niet meer in Bestanden")
    await session.close()
    return await files_router.send_file(node, settings, None, inline)


@router.delete("/tasks/{task_id}/files/{node_id}", response_model=TaskOut)
async def remove_file(
    task_id: uuid.UUID, node_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    it = _find(board, task_id)
    _must_write(it.col)
    keep = [f for f in it.todo.files if f.node and f.node != str(node_id)]
    await _save_task(session, settings, it, vtodo.edit(it.obj.data, files=keep))
    await _changed(session, user, it.col)
    return await _reload(session, user, settings, it.obj.id)


# --- Mijn dag: suggesties ------------------------------------------------------------------------


@router.get("/suggestions", response_model=Suggestions)
async def suggestions(user: CurrentUser, session: Session, settings: Config) -> Suggestions:
    """Wat in Mijn dag kan: wat er vroeger in stond, te laat, vandaag, binnenkort en nieuw."""
    _no_guest(user)
    board, prefs, day = await _context(session, user, settings)
    my = set(store.myday_ids(prefs))
    earlier = set(store.earlier_ids(prefs))
    open_items = [it for it in board.items if not it.todo.done and str(it.obj.id) not in my]
    used: set[uuid.UUID] = set()

    def pick(cond, key=None, limit: int = 15) -> list[TaskOut]:
        found = [it for it in open_items if it.obj.id not in used and cond(it)]
        if key is not None:
            found.sort(key=key)
        found = found[:limit]
        used.update(it.obj.id for it in found)
        return [task_out(it, settings, my) for it in found]

    recent_from = datetime.now(UTC) - timedelta(days=3)
    return Suggestions(
        earlier=pick(lambda it: str(it.obj.id) in earlier),
        overdue=pick(
            lambda it: it.todo.due is not None and it.todo.due < day, key=lambda it: it.todo.due
        ),  # fmt: skip
        today=pick(lambda it: it.todo.due == day),
        upcoming=pick(
            lambda it: it.todo.due is not None and day < it.todo.due <= day + timedelta(days=7),
            key=lambda it: it.todo.due,
        ),
        recent=pick(
            lambda it: it.todo.created is not None and it.todo.created >= recent_from,
            key=lambda it: -(it.todo.created.timestamp() if it.todo.created else 0),
        ),
    )


# --- Lijsten -------------------------------------------------------------------------------------


def _list_out(board: Board, c: DavCollection, prefs: dict[str, Any]) -> ListOut:
    groups_of = prefs.get("groups") if isinstance(prefs.get("groups"), dict) else {}
    mine = [it for it in board.items if it.col.id == c.id]
    return ListOut(
        id=c.id,
        name=c.name,
        color=c.color,
        group=groups_of.get(str(c.id)) or None,
        open=sum(1 for it in mine if not it.todo.done),
        total=len(mine),
        permission=caldav.access_of(c),
        owner_name=caldav.owner_name_of(c),
        is_default=board.default is not None and c.id == board.default.id,
        calendar=not store.only_tasks(c),
    )


def _set_group(prefs: dict[str, Any], list_id: uuid.UUID, group: str | None) -> None:
    groups = dict(prefs.get("groups") or {})
    clean = " ".join((group or "").split())[:60]
    if clean:
        groups[str(list_id)] = clean
    else:
        groups.pop(str(list_id), None)
    prefs["groups"] = groups


@router.post("/lists", status_code=201, response_model=ListOut)
async def create_list(
    body: ListIn, user: CurrentUser, session: Session, settings: Config
) -> ListOut:
    _no_guest(user)
    c = await store.new_list(session, user, body.name, body.color)
    board, prefs, _day = await _context(session, user, settings)
    if body.group:
        _set_group(prefs, c.id, body.group)
        await store.save_prefs(session, user.id, prefs)
    await _changed(session, user)
    return _list_out(board, _list(board, c.id), prefs)


@router.patch("/lists/{list_id}", response_model=ListOut)
async def edit_list(
    list_id: uuid.UUID, body: ListPatch, user: CurrentUser, session: Session, settings: Config
) -> ListOut:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    sent = body.model_fields_set
    if ("name" in sent and body.name) or ("color" in sent and body.color):
        if caldav.access_of(c) != "owner":
            raise fail(403, "taken_not_owner", "Alleen de eigenaar kan de lijst wijzigen")
        if body.name:
            c.name = " ".join(body.name.split())[:200] or c.name
        if body.color:
            c.color = body.color
        c.updated_at = datetime.now(UTC)
        await caldav.bump(session, c)
        await session.commit()
    if "group" in sent:
        _set_group(prefs, c.id, body.group)
        await store.save_prefs(session, user.id, prefs)
    await _changed(session, user, c)
    board, prefs, _day = await _context(session, user, settings)
    return _list_out(board, _list(board, list_id), prefs)


@router.delete("/lists/{list_id}", status_code=204)
async def delete_list(
    list_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> Response:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    if caldav.access_of(c) != "owner":
        raise fail(403, "taken_not_owner", "Alleen de eigenaar kan de lijst weghalen")
    if not store.only_tasks(c):
        raise fail(
            409, "taken_list_is_calendar", "Dit is ook een agenda; haal hem weg in je agenda-app"
        )
    if board.default is not None and c.id == board.default.id:
        raise fail(409, "taken_list_default", "De lijst Taken kan niet weg")
    gone = {str(it.obj.id) for it in board.items if it.col.id == c.id}
    users = await reminders.recipients(session, c)
    await session.delete(c)
    await session.commit()
    events.publish(dict.fromkeys([user.id, *users]), "taken", {"lists": [str(list_id)]})
    ids = [i for i in store.myday_ids(prefs) if i not in gone]
    prefs["myday"] = {**prefs.get("myday", {}), "ids": ids}
    _set_group(prefs, c.id, None)
    await store.save_prefs(session, user.id, prefs)
    return Response(status_code=204)


@router.post("/lists/{list_id}/duplicate", status_code=201, response_model=ListOut)
async def duplicate_list(
    list_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> ListOut:
    """Een kopie van de lijst met de open taken (en hun stappen)."""
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    copy = await store.new_list(session, user, f"{c.name} (kopie)", c.color)
    for it in [it for it in board.items if it.col.id == c.id and not it.todo.done]:
        await _move_items(session, settings, it, copy, keep=True)
    await _changed(session, user)
    board, prefs, _day = await _context(session, user, settings)
    return _list_out(board, _list(board, copy.id), prefs)


@router.get("/lists/{list_id}/members", response_model=list[Person])
async def members(
    list_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> list[Person]:
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    return [_people(u) for u in await _members(session, c)]


# --- Exporteren ----------------------------------------------------------------------------------


def _export_task(it: Item, settings: Settings, my: set[str]) -> dict[str, Any]:
    t = it.todo
    rem = vtodo.reminder(t, settings.timezone)
    return {
        "title": t.title,
        "note": t.note,
        "done": t.done,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        "important": t.important,
        "due": t.due.isoformat() if t.due else None,
        "reminder": rem.isoformat() if rem else None,
        "repeat": t.repeat,
        "categories": t.categories,
        "steps": [{"title": s.todo.title, "done": s.todo.done} for s in it.steps],
        "created_at": t.created.isoformat() if t.created else None,
        "myday": str(it.obj.id) in my,
    }


def _export(board: Board, cols: list[DavCollection], settings, prefs) -> dict[str, Any]:
    my = set(store.myday_ids(prefs))
    return {
        "taken": 1,
        "exported_at": datetime.now(UTC).isoformat(),
        "lists": [
            {
                "name": c.name,
                "color": c.color,
                "tasks": [
                    _export_task(it, settings, my) for it in board.items if it.col.id == c.id
                ],
            }
            for c in cols
        ],
    }


def _download(body: str, name: str, media: str) -> Response:
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "-" for ch in name).strip() or "taken"
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{safe}{_ext(media)}"'},
    )


def _ext(media: str) -> str:
    return ".csv" if "csv" in media else ".json"


@router.get("/export.json")
async def export_all(user: CurrentUser, session: Session, settings: Config) -> Response:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    data = _export(board, board.lists, settings, prefs)
    return _download(json.dumps(data, ensure_ascii=False, indent=2), "taken", "application/json")


@router.get("/lists/{list_id}/export.json")
async def export_list_json(
    list_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> Response:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    data = _export(board, [c], settings, prefs)
    return _download(json.dumps(data, ensure_ascii=False, indent=2), c.name, "application/json")


CSV_COLUMNS = (
    "Lijst",
    "Titel",
    "Notitie",
    "Vervaldatum",
    "Herinnering",
    "Belangrijk",
    "Voltooid",
    "Voltooid op",
    "Herhalen",
    "Categorieën",
    "Stappen",
    "Gemaakt",
)


@router.get("/lists/{list_id}/export.csv")
async def export_list_csv(
    list_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> Response:
    _no_guest(user)
    board, prefs, _day = await _context(session, user, settings)
    c = _list(board, list_id)
    out = io.StringIO()
    out.write("﻿")  # Excel herkent dan UTF-8
    w = csv.writer(out, delimiter=";")
    w.writerow(CSV_COLUMNS)
    my = set(store.myday_ids(prefs))
    for it in [it for it in board.items if it.col.id == c.id]:
        row = _export_task(it, settings, my)
        steps = " | ".join(("[x] " if s["done"] else "[ ] ") + s["title"] for s in row["steps"])
        w.writerow(
            [
                c.name,
                row["title"],
                row["note"],
                row["due"] or "",
                row["reminder"] or "",
                "ja" if row["important"] else "",
                "ja" if row["done"] else "",
                row["completed_at"] or "",
                row["repeat"] or "",
                ", ".join(row["categories"]),
                steps,
                row["created_at"] or "",
            ]
        )
    return _download(out.getvalue(), c.name, "text/csv; charset=utf-8")


# --- Voorkeuren ----------------------------------------------------------------------------------


@router.patch("/prefs", response_model=PrefsOut)
async def edit_prefs(
    body: PrefsPatch, user: CurrentUser, session: Session, settings: Config
) -> PrefsOut:
    _no_guest(user)
    prefs = await store.load_prefs(session, user.id, store.today(settings))
    mine = dict(prefs.get("prefs") or {})
    sent = body.model_fields_set
    if body.smart is not None:
        smart = dict(mine.get("smart") or {})
        smart.update({k: bool(v) for k, v in body.smart.items() if k in store.SMART})
        mine["smart"] = smart
    for key in ("new_on_top", "starred_on_top", "myday_due_today", "confirm_delete",
                "hide_empty_smart"):  # fmt: skip
        if key in sent and getattr(body, key) is not None:
            mine[key] = bool(getattr(body, key))
    prefs["prefs"] = mine
    if body.view:
        if body.sort is not None:
            prefs["sort"] = {**(prefs.get("sort") or {}), body.view: body.sort}
        if body.hide_done is not None:
            prefs["hide_done"] = {**(prefs.get("hide_done") or {}), body.view: body.hide_done}
    await store.save_prefs(session, user.id, prefs)
    await _changed(session, user)
    return _prefs_out(prefs)


# --- Overnemen -----------------------------------------------------------------------------------


@router.post("/import", response_model=ImportOut)
async def import_file(
    body: ImportIn, user: CurrentUser, session: Session, settings: Config
) -> ImportOut:
    """Een bestand overnemen: JSON (Microsoft Graph, zoals Graph Explorer het geeft, of een
    export van Taken), CSV (bv. uit Excel) of iCalendar (.ics met taken). Opnieuw overnemen
    dubbelt niets: een taak die er al is (zelfde UID of id), wordt bijgewerkt."""
    _no_guest(user)
    board, _prefs, _day = await _context(session, user, settings)
    target = await _target(session, user, board, body.list_id) if body.list_id else None
    if target is not None:
        _must_write(target)
    try:
        result = await overnemen.import_text(session, settings, user, body.data, body.name, target)
    except overnemen.Problem as exc:
        raise fail(422, exc.code, exc.message, field="data") from exc
    await _changed(session, user)
    return ImportOut(**result.as_dict())


@router.post("/import/microsoft", response_model=MsState)
async def ms_start(user: CurrentUser, session: Session, settings: Config) -> MsState:
    """Aanmelden bij Microsoft met een code (device code): de pagina toont de code en het adres;
    daarna haalt het platform alle lijsten, taken, stappen en bijlagen op (Tasks.Read)."""
    _no_guest(user)
    try:
        state = await overnemen.ms_start(session, settings, user)
    except overnemen.Problem as exc:
        raise fail(422, exc.code, exc.message) from exc
    return MsState(**state)


@router.get("/import/microsoft", response_model=MsState)
async def ms_poll(user: CurrentUser, session: Session, settings: Config) -> MsState:
    _no_guest(user)
    return MsState(**await overnemen.ms_poll(session, settings, user))


@router.delete("/import/microsoft", status_code=204)
async def ms_stop(user: CurrentUser, session: Session) -> Response:
    _no_guest(user)
    await overnemen.ms_clear(session, user.id)
    return Response(status_code=204)
