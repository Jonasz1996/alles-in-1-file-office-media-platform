"""Workouts (plugin workouts, docs/workouts.md): het tabblad Workouts in Sport, de vervanger van
wger. Alles is van één gebruiker (geen gasten).

GET    /api/v1/workouts/overview                 de laatste 12 weken, totalen, laatste gewicht
GET    /api/v1/workouts/exercises                standaard en eigen oefeningen
POST   /api/v1/workouts/exercises                ExerciseIn → oefening (eigen)
PATCH  /api/v1/workouts/exercises/{id}           ExerciseIn (alleen een eigen)
DELETE /api/v1/workouts/exercises/{id}           (alleen een eigen die nergens in staat)
GET    /api/v1/workouts/exercises/{id}/progress  per training: zwaarste set, geschat maximum
                                                 (1RM), volume; en de records
GET    /api/v1/workouts/exercises/{id}/last?before=  de sets van de vorige keer
GET    /api/v1/workouts/routines                 schema's
POST   /api/v1/workouts/routines                 RoutineIn → schema
GET    /api/v1/workouts/routines/{id}            schema met oefeningen per dag
PUT    /api/v1/workouts/routines/{id}            RoutineIn (alles vervangen)
DELETE /api/v1/workouts/routines/{id}
GET    /api/v1/workouts/sessions?before=&limit=  trainingen, nieuwste eerst
POST   /api/v1/workouts/sessions                 StartIn → training (met de sets van de dag
                                                 van het schema, nog niet gedaan)
GET    /api/v1/workouts/sessions/{id}            training met sets en wat je vorige keer deed
PUT    /api/v1/workouts/sessions/{id}            SessionIn (alles vervangen)
DELETE /api/v1/workouts/sessions/{id}
GET    /api/v1/workouts/weight                   lichaamsgewicht per dag
PUT    /api/v1/workouts/weight                   {day, weight, note}
DELETE /api/v1/workouts/weight/{day}
POST   /api/v1/workouts/weight/import            {text}: csv "datum,gewicht" (ook de export
                                                 van wger) → {added, updated, skipped}
POST   /api/v1/workouts/overnemen/wger           {url, key} → wat er overgenomen is

Fouten: 403 guest; 404 workouts_not_found; 409 workouts_in_use; 422 workouts_exercise,
workouts_standard, workouts_wger.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.models import (
    BodyWeight,
    User,
    WorkoutExercise,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from app.security import CurrentUser
from app.workouts import progress as prog
from app.workouts import standard, stats, wger

router = APIRouter(prefix="/api/v1/workouts", tags=["workouts"])

MAX_EXERCISES = 1000
MAX_ROUTINES = 200
MAX_ITEMS = 300
MAX_SETS = 500
PAGE = 30

Category = Literal["borst", "rug", "benen", "schouders", "armen", "buik", "cardio", "overig"]
Equipment = Literal["stang", "dumbbell", "machine", "kabel", "lichaam", "kettlebell", "band", ""]
Kind = Literal["weight", "reps", "time", "distance"]


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")


def _tz(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _missing() -> errors.HTTPException:
    return errors.fail(404, "workouts_not_found", "Niet gevonden")


async def _ensure(session: AsyncSession) -> None:
    try:
        await standard.ensure(session)
    except IntegrityError:
        # Twee verzoeken tegelijk: de ander zette ze er al in
        await session.rollback()


# --- oefeningen -----------------------------------------------------------------------------


class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: Category = "overig"
    equipment: Equipment = ""
    kind: Kind = "weight"
    notes: str = Field("", max_length=5000)
    muscles: list[str] = Field(default_factory=list, max_length=17)
    muscles2: list[str] = Field(default_factory=list, max_length=17)
    aliases: str = Field("", max_length=300)


def _muscles(values: list[str]) -> list[str]:
    bad = [m for m in values if m not in standard.MUSCLES]
    if bad:
        raise errors.fail(422, "workouts_muscle", "Onbekende spier")
    return list(dict.fromkeys(values))


def exercise_out(e: WorkoutExercise) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "name": e.name,
        "name_en": e.name_en,
        "category": e.category,
        "equipment": e.equipment,
        "kind": e.kind,
        "notes": e.notes,
        "own": e.owner_id is not None,
        "muscles": list(e.muscles or []),
        "muscles2": list(e.muscles2 or []),
        "aliases": e.aliases or "",
    }


def _visible(user: User):
    return or_(WorkoutExercise.owner_id == user.id, WorkoutExercise.owner_id.is_(None))


async def _exercise(session: AsyncSession, user: User, ex_id: uuid.UUID) -> WorkoutExercise:
    e = await session.get(WorkoutExercise, ex_id)
    if e is None or (e.owner_id is not None and e.owner_id != user.id):
        raise _missing()
    return e


async def _check_exercises(session: AsyncSession, user: User, ids: set[uuid.UUID]) -> None:
    if not ids:
        return
    found = set(
        (
            await session.scalars(
                select(WorkoutExercise.id).where(WorkoutExercise.id.in_(ids), _visible(user))
            )
        ).all()
    )
    if found != ids:
        raise errors.fail(422, "workouts_exercise", "Onbekende oefening")


@router.get("/exercises")
async def exercises(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    await _ensure(session)
    rows = (
        await session.scalars(
            select(WorkoutExercise).where(_visible(user)).order_by(WorkoutExercise.name)
        )
    ).all()
    return [exercise_out(e) for e in rows]


@router.post("/exercises", status_code=201)
async def create_exercise(body: ExerciseIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(
        select(func.count()).select_from(WorkoutExercise).where(WorkoutExercise.owner_id == user.id)
    )
    if (n or 0) >= MAX_EXERCISES:
        raise errors.fail(422, "workouts_too_many", "Te veel oefeningen")
    e = WorkoutExercise(
        owner_id=user.id,
        name=body.name.strip(),
        name_en="",
        category=body.category,
        equipment=body.equipment,
        kind=body.kind,
        notes=body.notes,
        muscles=_muscles(body.muscles),
        muscles2=_muscles(body.muscles2),
        aliases=body.aliases.strip(),
    )
    session.add(e)
    await session.commit()
    return exercise_out(e)


def _own(e: WorkoutExercise) -> None:
    if e.owner_id is None:
        raise errors.fail(
            422, "workouts_standard", "Een standaardoefening kun je niet wijzigen of weghalen"
        )


@router.patch("/exercises/{ex_id}")
async def edit_exercise(
    ex_id: uuid.UUID, body: ExerciseIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    _no_guest(user)
    e = await _exercise(session, user, ex_id)
    _own(e)
    e.name = body.name.strip()
    e.category = body.category
    e.equipment = body.equipment
    e.kind = body.kind
    e.notes = body.notes
    e.muscles = _muscles(body.muscles)
    e.muscles2 = _muscles(body.muscles2)
    e.aliases = body.aliases.strip()
    await session.commit()
    return exercise_out(e)


@router.delete("/exercises/{ex_id}", status_code=204)
async def delete_exercise(ex_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    _no_guest(user)
    e = await _exercise(session, user, ex_id)
    _own(e)
    used = await session.scalar(
        select(func.count()).select_from(WorkoutSet).where(WorkoutSet.exercise_id == e.id)
    )
    planned = await session.scalar(
        select(func.count())
        .select_from(WorkoutRoutineItem)
        .where(WorkoutRoutineItem.exercise_id == e.id)
    )
    if used or planned:
        raise errors.fail(409, "workouts_in_use", "Deze oefening staat in een schema of training")
    await session.delete(e)
    await session.commit()
    return Response(status_code=204)


async def _sets_by_session(
    session: AsyncSession, user: User, ex_id: uuid.UUID, limit: int | None = None
) -> list[tuple[WorkoutSession, list[WorkoutSet]]]:
    """De trainingen met deze oefening (oudste eerst), met hun gedane sets ervan."""
    q = (
        select(WorkoutSet, WorkoutSession)
        .join(WorkoutSession, WorkoutSession.id == WorkoutSet.session_id)
        .where(
            WorkoutSession.owner_id == user.id,
            WorkoutSet.exercise_id == ex_id,
            WorkoutSet.done.is_(True),
        )
        .order_by(WorkoutSession.started_at, WorkoutSet.position)
    )
    out: dict[uuid.UUID, tuple[WorkoutSession, list[WorkoutSet]]] = {}
    for st, ws in (await session.execute(q)).all():
        out.setdefault(ws.id, (ws, []))[1].append(st)
    rows = list(out.values())
    return rows[-limit:] if limit else rows


def _rows(sets: list[WorkoutSet]) -> list[stats.SetRow]:
    return [stats.SetRow(s.reps, s.weight, s.seconds, s.distance) for s in sets]


@router.get("/exercises/{ex_id}/progress")
async def progress(ex_id: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    e = await _exercise(session, user, ex_id)
    points = []
    rec: dict[str, Any] = {"best_weight": None, "best_e1rm": None, "volume": None, "max_reps": None}
    for ws, sets in await _sets_by_session(session, user, e.id):
        p = stats.summarize(_rows(sets))
        points.append(
            {
                "session_id": str(ws.id),
                "at": ws.started_at.isoformat(),
                "best_weight": p.best_weight,
                "best_e1rm": p.best_e1rm,
                "volume": p.volume,
                "max_reps": p.max_reps,
                "sets": p.sets,
                "seconds": p.seconds,
                "distance": p.distance,
            }
        )
        for k in ("best_weight", "best_e1rm", "volume", "max_reps"):
            v = getattr(p, k)
            if v and (rec[k] is None or v > rec[k]["value"]):
                rec[k] = {"value": v, "at": ws.started_at.isoformat(), "session_id": str(ws.id)}
    return {"exercise": exercise_out(e), "points": points, "records": rec}


@router.get("/exercises/{ex_id}/last")
async def last_sets(
    ex_id: uuid.UUID, user: CurrentUser, session: Session, before: datetime | None = None
) -> list[dict[str, Any]]:
    """De gedane sets van de vorige keer (voor `before`, anders nu)."""
    _no_guest(user)
    e = await _exercise(session, user, ex_id)
    prev = await _previous(session, user, [e.id], before or datetime.now(UTC))
    return prev.get(str(e.id), [])


# --- schema's -------------------------------------------------------------------------------


class ItemIn(BaseModel):
    day: str = Field("", max_length=60)
    exercise_id: uuid.UUID
    sets: int = Field(3, ge=1, le=20)
    reps: str = Field("", max_length=20)
    weight: float | None = Field(None, ge=0, le=2000)
    rest_s: int | None = Field(None, ge=0, le=3600)
    note: str = Field("", max_length=300)
    superset: str = Field("", max_length=4)
    rir: float | None = Field(None, ge=0, le=10)
    progression: dict[str, Any] | None = None


class RoutineIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field("", max_length=5000)
    archived: bool = False
    items: list[ItemIn] = Field(default_factory=list, max_length=MAX_ITEMS)
    start: date | None = None
    end: date | None = None
    # dag van het schema → weekdagen (0 = maandag)
    schedule: dict[str, list[int]] = Field(default_factory=dict)


def _schedule(body: RoutineIn) -> dict[str, list[int]]:
    days = {i.day.strip() for i in body.items}
    out: dict[str, list[int]] = {}
    for day, wds in list(body.schedule.items())[:20]:
        if day.strip() in days:
            out[day.strip()] = sorted({w for w in wds if isinstance(w, int) and 0 <= w <= 6})
    return {k: v for k, v in out.items() if v}


def _days(items: list[WorkoutRoutineItem]) -> list[str]:
    seen: list[str] = []
    for i in items:
        if i.day not in seen:
            seen.append(i.day)
    return seen


async def _routine(session: AsyncSession, user: User, rid: uuid.UUID) -> WorkoutRoutine:
    _no_guest(user)
    r = await session.get(WorkoutRoutine, rid)
    if r is None or r.owner_id != user.id:
        raise _missing()
    return r


async def _items(session: AsyncSession, rid: uuid.UUID) -> list[WorkoutRoutineItem]:
    return list(
        (
            await session.scalars(
                select(WorkoutRoutineItem)
                .where(WorkoutRoutineItem.routine_id == rid)
                .order_by(WorkoutRoutineItem.position)
            )
        ).all()
    )


async def routine_out(session: AsyncSession, r: WorkoutRoutine) -> dict[str, Any]:
    items = await _items(session, r.id)
    return {
        "id": str(r.id),
        "name": r.name,
        "description": r.description,
        "archived": r.archived,
        "start": r.start.isoformat() if r.start else None,
        "end": r.end.isoformat() if r.end else None,
        "schedule": dict(r.schedule or {}),
        "days": _days(items),
        "items": [
            {
                "id": str(i.id),
                "day": i.day,
                "exercise_id": str(i.exercise_id),
                "sets": i.sets,
                "reps": i.reps,
                "weight": i.weight,
                "rest_s": i.rest_s,
                "note": i.note,
                "superset": i.superset or "",
                "rir": i.rir,
                "progression": i.progression,
            }
            for i in items
        ],
    }


@router.get("/routines")
async def routines(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    rows = (
        await session.scalars(
            select(WorkoutRoutine)
            .where(WorkoutRoutine.owner_id == user.id)
            .order_by(WorkoutRoutine.archived, WorkoutRoutine.name)
        )
    ).all()
    return [await routine_out(session, r) for r in rows]


async def _save_items(session: AsyncSession, user: User, r: WorkoutRoutine, body: RoutineIn):
    await _check_exercises(session, user, {i.exercise_id for i in body.items})
    await session.execute(delete(WorkoutRoutineItem).where(WorkoutRoutineItem.routine_id == r.id))
    for pos, i in enumerate(body.items):
        session.add(
            WorkoutRoutineItem(
                routine_id=r.id,
                day=i.day.strip(),
                position=pos,
                exercise_id=i.exercise_id,
                sets=i.sets,
                reps=i.reps.strip(),
                weight=i.weight,
                rest_s=i.rest_s,
                note=i.note,
                superset=i.superset.strip().upper()[:4],
                rir=i.rir,
                progression=prog.check(i.progression),
            )
        )
    r.start = body.start
    r.end = body.end if body.end and (not body.start or body.end >= body.start) else None
    r.schedule = _schedule(body)


@router.post("/routines", status_code=201)
async def create_routine(body: RoutineIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(
        select(func.count()).select_from(WorkoutRoutine).where(WorkoutRoutine.owner_id == user.id)
    )
    if (n or 0) >= MAX_ROUTINES:
        raise errors.fail(422, "workouts_too_many", "Te veel schema's")
    r = WorkoutRoutine(
        owner_id=user.id,
        name=body.name.strip(),
        description=body.description,
        archived=body.archived,
    )
    session.add(r)
    await session.flush()
    await _save_items(session, user, r, body)
    await session.commit()
    return await routine_out(session, r)


@router.get("/routines/{rid}")
async def get_routine(rid: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    return await routine_out(session, await _routine(session, user, rid))


@router.put("/routines/{rid}")
async def put_routine(
    rid: uuid.UUID, body: RoutineIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    r = await _routine(session, user, rid)
    r.name = body.name.strip()
    r.description = body.description
    r.archived = body.archived
    r.updated_at = datetime.now(UTC)
    await _save_items(session, user, r, body)
    await session.commit()
    return await routine_out(session, r)


@router.delete("/routines/{rid}", status_code=204)
async def delete_routine(rid: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    r = await _routine(session, user, rid)
    await session.delete(r)
    await session.commit()
    return Response(status_code=204)


# --- trainingen -----------------------------------------------------------------------------


class SetIn(BaseModel):
    exercise_id: uuid.UUID
    reps: int | None = Field(None, ge=0, le=10000)
    weight: float | None = Field(None, ge=0, le=2000)
    seconds: int | None = Field(None, ge=0, le=86400)
    distance: float | None = Field(None, ge=0, le=1_000_000)
    rir: float | None = Field(None, ge=0, le=10)
    done: bool = True
    note: str = Field("", max_length=200)
    rest_s: int | None = Field(None, ge=0, le=7200)


class SessionIn(BaseModel):
    name: str = Field("", max_length=100)
    day: str = Field("", max_length=60)
    started_at: datetime
    ended_at: datetime | None = None
    notes: str = Field("", max_length=20000)
    impression: int | None = Field(None, ge=1, le=3)
    sets: list[SetIn] = Field(default_factory=list, max_length=MAX_SETS)


class StartIn(BaseModel):
    routine_id: uuid.UUID | None = None
    day: str = Field("", max_length=60)
    started_at: datetime | None = None


def set_out(s: WorkoutSet) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "exercise_id": str(s.exercise_id),
        "reps": s.reps,
        "weight": s.weight,
        "seconds": s.seconds,
        "distance": s.distance,
        "rir": s.rir,
        "done": s.done,
        "note": s.note,
        "rest_s": s.rest_s,
    }


async def _session(session: AsyncSession, user: User, sid: uuid.UUID) -> WorkoutSession:
    _no_guest(user)
    ws = await session.get(WorkoutSession, sid)
    if ws is None or ws.owner_id != user.id:
        raise _missing()
    return ws


async def _sets(session: AsyncSession, sid: uuid.UUID) -> list[WorkoutSet]:
    return list(
        (
            await session.scalars(
                select(WorkoutSet).where(WorkoutSet.session_id == sid).order_by(WorkoutSet.position)
            )
        ).all()
    )


async def _previous(
    session: AsyncSession, user: User, ex_ids: list[uuid.UUID], before: datetime
) -> dict[str, list[dict[str, Any]]]:
    """Wat je de vorige keer (voor `before`) per oefening deed: de gedane sets."""
    out: dict[str, list[dict[str, Any]]] = {}
    for ex_id in ex_ids:
        last = await session.scalar(
            select(WorkoutSession.id)
            .join(WorkoutSet, WorkoutSet.session_id == WorkoutSession.id)
            .where(
                WorkoutSession.owner_id == user.id,
                WorkoutSession.started_at < before,
                WorkoutSet.exercise_id == ex_id,
                WorkoutSet.done.is_(True),
            )
            .order_by(WorkoutSession.started_at.desc())
            .limit(1)
        )
        if last is None:
            continue
        rows = (
            await session.scalars(
                select(WorkoutSet)
                .where(
                    WorkoutSet.session_id == last,
                    WorkoutSet.exercise_id == ex_id,
                    WorkoutSet.done.is_(True),
                )
                .order_by(WorkoutSet.position)
            )
        ).all()
        out[str(ex_id)] = [set_out(s) for s in rows]
    return out


async def session_out(session: AsyncSession, user: User, ws: WorkoutSession) -> dict[str, Any]:
    sets = await _sets(session, ws.id)
    ex_ids = list(dict.fromkeys(s.exercise_id for s in sets))
    routine = await session.get(WorkoutRoutine, ws.routine_id) if ws.routine_id else None
    plan: list[dict[str, Any]] = []
    if routine is not None:
        for i in await _items(session, routine.id):
            if ws.day and i.day != ws.day:
                continue
            plan.append(
                {
                    "exercise_id": str(i.exercise_id),
                    "sets": i.sets,
                    "reps": i.reps,
                    "rest_s": i.rest_s,
                    "rir": i.rir,
                    "superset": i.superset or "",
                    "note": i.note,
                }
            )
    return {
        "id": str(ws.id),
        "name": ws.name,
        "day": ws.day,
        "routine_id": str(ws.routine_id) if ws.routine_id else None,
        "routine_name": routine.name if routine else None,
        "started_at": ws.started_at.isoformat(),
        "ended_at": ws.ended_at.isoformat() if ws.ended_at else None,
        "notes": ws.notes,
        "impression": ws.impression,
        "sets": [set_out(s) for s in sets],
        "previous": await _previous(session, user, ex_ids, ws.started_at),
        "plan": plan,
    }


async def records_in(session: AsyncSession, user: User, ws: WorkoutSession) -> list[dict[str, Any]]:
    """De persoonlijke records van deze training: per oefening de zwaarste set, het geschatte
    maximum en de meeste herhalingen, beter dan in elke training ervoor (een eerste keer telt
    niet)."""
    sets = [s for s in await _sets(session, ws.id) if s.done]
    out: list[dict[str, Any]] = []
    for ex_id in dict.fromkeys(s.exercise_id for s in sets):
        now = stats.summarize(_rows([s for s in sets if s.exercise_id == ex_id]))
        q = (
            select(WorkoutSet)
            .join(WorkoutSession, WorkoutSession.id == WorkoutSet.session_id)
            .where(
                WorkoutSession.owner_id == user.id,
                WorkoutSession.started_at < ws.started_at,
                WorkoutSet.exercise_id == ex_id,
                WorkoutSet.done.is_(True),
            )
        )
        before = list((await session.scalars(q)).all())
        if not before:
            continue
        old = stats.summarize(_rows(before))
        for key in ("best_weight", "best_e1rm", "max_reps"):
            a, b = getattr(now, key), getattr(old, key)
            if a is not None and b is not None and a > b:
                out.append({"exercise_id": str(ex_id), "kind": key, "value": a, "before": b})
    return out


def _volume(sets: list[WorkoutSet]) -> float:
    return round(sum((s.weight or 0) * (s.reps or 0) for s in sets if s.done), 1)


@router.get("/sessions")
async def sessions(
    user: CurrentUser,
    session: Session,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = PAGE,
) -> dict[str, Any]:
    _no_guest(user)
    q = select(WorkoutSession).where(WorkoutSession.owner_id == user.id)
    if before is not None:
        q = q.where(WorkoutSession.started_at < before)
    rows = (
        await session.scalars(q.order_by(WorkoutSession.started_at.desc()).limit(limit + 1))
    ).all()
    more = len(rows) > limit
    rows = rows[:limit]
    ids = [r.id for r in rows]
    sets: dict[uuid.UUID, list[WorkoutSet]] = {}
    if ids:
        for s in (
            await session.scalars(
                select(WorkoutSet)
                .where(WorkoutSet.session_id.in_(ids))
                .order_by(WorkoutSet.position)
            )
        ).all():
            sets.setdefault(s.session_id, []).append(s)
    names = {
        r.id: r.name
        for r in (
            await session.scalars(
                select(WorkoutRoutine).where(
                    WorkoutRoutine.id.in_({r.routine_id for r in rows if r.routine_id})
                )
            )
        ).all()
    }
    items = []
    for r in rows:
        mine = sets.get(r.id, [])
        items.append(
            {
                "id": str(r.id),
                "name": r.name,
                "day": r.day,
                "routine_name": names.get(r.routine_id) if r.routine_id else None,
                "started_at": r.started_at.isoformat(),
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
                "impression": r.impression,
                "sets": sum(1 for s in mine if s.done),
                "volume": _volume(mine),
                "exercise_ids": [str(x) for x in dict.fromkeys(s.exercise_id for s in mine)],
            }
        )
    return {
        "items": items,
        "cursor": rows[-1].started_at.isoformat() if more and rows else None,
    }


@router.post("/sessions", status_code=201)
async def start_session(body: StartIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    ws = WorkoutSession(
        owner_id=user.id,
        started_at=body.started_at or datetime.now(UTC),
        day=body.day.strip(),
        name="",
        notes="",
    )
    planned: list[WorkoutRoutineItem] = []
    if body.routine_id is not None:
        r = await _routine(session, user, body.routine_id)
        ws.routine_id = r.id
        ws.name = r.name[:100]
        planned = [i for i in await _items(session, r.id) if not ws.day or i.day == ws.day]
    session.add(ws)
    await session.flush()
    prev = await _previous(
        session, user, list(dict.fromkeys(i.exercise_id for i in planned)), ws.started_at
    )
    weeks = None
    if planned:
        r0 = await session.get(WorkoutRoutine, planned[0].routine_id)
        if r0 is not None and r0.start is not None:
            weeks = prog.weeks_between(r0.start, ws.started_at.date())
    pos = 0
    for i in planned:
        last = prev.get(str(i.exercise_id), [])
        p = prog.plan(i.sets, i.reps, i.weight, i.progression, last, weeks)
        for n in range(i.sets):
            before = last[n] if n < len(last) else (last[-1] if last else None)
            session.add(
                WorkoutSet(
                    session_id=ws.id,
                    exercise_id=i.exercise_id,
                    position=pos,
                    reps=p.reps if p.reps is not None else (before or {}).get("reps"),
                    weight=p.weight if p.weight is not None else (before or {}).get("weight"),
                    seconds=(before or {}).get("seconds"),
                    distance=(before or {}).get("distance"),
                    rir=None,
                    done=False,
                    note="",
                )
            )
            pos += 1
    await session.commit()
    return await session_out(session, user, ws)


@router.get("/sessions/{sid}")
async def get_session(sid: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    return await session_out(session, user, await _session(session, user, sid))


@router.put("/sessions/{sid}")
async def put_session(
    sid: uuid.UUID, body: SessionIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    ws = await _session(session, user, sid)
    await _check_exercises(session, user, {s.exercise_id for s in body.sets})
    ws.name = body.name.strip()
    ws.day = body.day.strip()
    ws.started_at = body.started_at
    ws.ended_at = body.ended_at if body.ended_at and body.ended_at >= body.started_at else None
    ws.notes = body.notes
    ws.impression = body.impression
    await session.execute(delete(WorkoutSet).where(WorkoutSet.session_id == ws.id))
    for pos, s in enumerate(body.sets):
        session.add(
            WorkoutSet(
                session_id=ws.id,
                exercise_id=s.exercise_id,
                position=pos,
                reps=s.reps,
                weight=s.weight,
                seconds=s.seconds,
                distance=s.distance,
                rir=s.rir,
                done=s.done,
                note=s.note,
                rest_s=s.rest_s,
            )
        )
    await session.commit()
    out = await session_out(session, user, ws)
    out["records"] = await records_in(session, user, ws)
    return out


@router.delete("/sessions/{sid}", status_code=204)
async def delete_session(sid: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    ws = await _session(session, user, sid)
    await session.delete(ws)
    await session.commit()
    return Response(status_code=204)


# --- overzicht ------------------------------------------------------------------------------


@router.get("/overview")
async def overview(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    _no_guest(user)
    tz = _tz(settings)
    today = datetime.now(UTC).astimezone(tz).date()
    monday = today - timedelta(days=today.weekday())
    first = monday - timedelta(weeks=11)
    since = datetime.combine(first, datetime.min.time(), tz)
    weeks = [
        {"week": (first + timedelta(weeks=i)).isoformat(), "sessions": 0, "volume": 0.0}
        for i in range(12)
    ]
    rows = (
        await session.scalars(
            select(WorkoutSession).where(
                WorkoutSession.owner_id == user.id, WorkoutSession.started_at >= since
            )
        )
    ).all()
    by_id = {r.id: r for r in rows}
    vol: dict[uuid.UUID, float] = {}
    if by_id:
        for s in (
            await session.scalars(
                select(WorkoutSet).where(
                    WorkoutSet.session_id.in_(list(by_id)), WorkoutSet.done.is_(True)
                )
            )
        ).all():
            vol[s.session_id] = vol.get(s.session_id, 0.0) + (s.weight or 0) * (s.reps or 0)
    for r in rows:
        d = r.started_at.astimezone(tz).date() if r.started_at.tzinfo else r.started_at.date()
        i = (d - first).days // 7
        if 0 <= i < 12:
            weeks[i]["sessions"] += 1
            weeks[i]["volume"] = round(weeks[i]["volume"] + vol.get(r.id, 0.0), 1)
    total = await session.scalar(
        select(func.count()).select_from(WorkoutSession).where(WorkoutSession.owner_id == user.id)
    )
    last_w = await session.scalar(
        select(BodyWeight)
        .where(BodyWeight.owner_id == user.id)
        .order_by(BodyWeight.day.desc())
        .limit(1)
    )
    routines_n = await session.scalar(
        select(func.count())
        .select_from(WorkoutRoutine)
        .where(WorkoutRoutine.owner_id == user.id, WorkoutRoutine.archived.is_(False))
    )
    return {
        "weeks": weeks,
        "total_sessions": total or 0,
        "this_week": weeks[-1]["sessions"],
        "routines": routines_n or 0,
        "last_weight": {"day": last_w.day.isoformat(), "weight": last_w.weight} if last_w else None,
    }


# --- lichaamsgewicht ------------------------------------------------------------------------


class WeightIn(BaseModel):
    day: date
    weight: float = Field(gt=0, le=700)
    note: str = Field("", max_length=200)


class WeightImport(BaseModel):
    text: str = Field(min_length=1, max_length=5_000_000)


def weight_out(w: BodyWeight) -> dict[str, Any]:
    return {"day": w.day.isoformat(), "weight": w.weight, "note": w.note}


@router.get("/weight")
async def weights(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    rows = (
        await session.scalars(
            select(BodyWeight).where(BodyWeight.owner_id == user.id).order_by(BodyWeight.day)
        )
    ).all()
    return [weight_out(w) for w in rows]


@router.put("/weight")
async def put_weight(body: WeightIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    w = await session.scalar(
        select(BodyWeight).where(BodyWeight.owner_id == user.id, BodyWeight.day == body.day)
    )
    if w is None:
        w = BodyWeight(owner_id=user.id, day=body.day, weight=body.weight, note=body.note)
        session.add(w)
    w.weight = round(body.weight, 2)
    w.note = body.note
    await session.commit()
    return weight_out(w)


@router.delete("/weight/{day}", status_code=204)
async def delete_weight(day: date, user: CurrentUser, session: Session) -> Response:
    _no_guest(user)
    await session.execute(
        delete(BodyWeight).where(BodyWeight.owner_id == user.id, BodyWeight.day == day)
    )
    await session.commit()
    return Response(status_code=204)


def parse_weight_csv(text: str) -> tuple[list[tuple[date, float]], int]:
    """Een csv met een datum en een gewicht per regel (komma of puntkomma; een kopregel mag).
    De datum als 2024-03-01, 01-03-2024 of 01/03/2024; een decimale komma mag."""
    sample = text[:2000]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    out: list[tuple[date, float]] = []
    skipped = 0
    for row in csv.reader(io.StringIO(text), delimiter=delim):
        if len(row) < 2:
            continue
        d = _parse_date(row[0].strip())
        try:
            w = float(row[1].strip().replace(",", "."))
        except ValueError:
            w = 0.0
        if d is None or not 0 < w <= 700:
            skipped += 1
            continue
        out.append((d, round(w, 2)))
    return out, skipped


def _parse_date(v: str) -> date | None:
    v = v[:10]
    try:
        return date.fromisoformat(v)
    except ValueError:
        pass
    for sep in ("-", "/", "."):
        parts = v.split(sep)
        if len(parts) == 3 and all(p.isdigit() for p in parts) and len(parts[2]) == 4:
            try:
                return date(int(parts[2]), int(parts[1]), int(parts[0]))
            except ValueError:
                return None
    return None


@router.post("/weight/import")
async def import_weight(body: WeightImport, user: CurrentUser, session: Session) -> dict[str, int]:
    _no_guest(user)
    rows, skipped = parse_weight_csv(body.text)
    have = {
        w.day: w
        for w in (
            await session.scalars(select(BodyWeight).where(BodyWeight.owner_id == user.id))
        ).all()
    }
    added = updated = 0
    for d, w in rows:
        if d in have:
            have[d].weight = w
            updated += 1
        else:
            have[d] = BodyWeight(owner_id=user.id, day=d, weight=w, note="")
            session.add(have[d])
            added += 1
    await session.commit()
    return {"added": added, "updated": updated, "skipped": skipped}


# --- overnemen uit wger ---------------------------------------------------------------------


class WgerIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    key: str = Field(min_length=1, max_length=200)


@router.post("/overnemen/wger")
async def take_over_wger(
    body: WgerIn,
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    _no_guest(user)
    from app.workouts import photos as photo_store

    async def photo(name: str, data: bytes) -> uuid.UUID:
        try:
            return await photo_store.store(session, settings, user, name, data)
        except photo_store.PhotoError as exc:
            raise wger.WgerError(f"foto: {exc}") from None

    try:
        s = await wger.take_over(session, user.id, body.url, body.key, _tz(settings), photo)
    except wger.WgerError as exc:
        await session.rollback()
        raise errors.fail(422, "workouts_wger", f"wger: {exc}") from None
    return {
        "version": s.version,
        "weights": s.weights,
        "exercises": s.exercises,
        "routines": s.routines,
        "sessions": s.sessions,
        "sets": s.sets,
        "skipped": s.skipped,
        "no_routines": s.no_routines,
        "measures": s.measures,
        "photos": s.photos,
        "source": s.source,
    }
