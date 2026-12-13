"""Workouts, deel 2 (plugin workouts, docs/workouts.md): wat wger nog meer had, en extra's.

GET    /api/v1/workouts/templates                 kant-en-klare schema's
POST   /api/v1/workouts/templates/{n}             → een schema van sjabloon n
POST   /api/v1/workouts/routines/{id}/copy        → een kopie van het schema
GET    /api/v1/workouts/routines/{id}/ical        de geplande dagen als iCalendar
GET    /api/v1/workouts/calendar?month=YYYY-MM    trainingen, geplande dagen, gewicht en (met de
                                                  plugin sport) activiteiten per dag
GET    /api/v1/workouts/stats?weeks=4             sets en volume per spier, totalen, reeksen
GET    /api/v1/workouts/trophies                  trofeeën: behaald (wanneer) of hoe ver
GET    /api/v1/workouts/profile                   kg/lb, lengte, geboortejaar, ... en de stang
PUT    /api/v1/workouts/profile
GET    /api/v1/workouts/measures                  lichaamsmaten per soort
POST   /api/v1/workouts/measures                  {name, unit} → soort
PATCH  /api/v1/workouts/measures/{cat}            {name, unit}
DELETE /api/v1/workouts/measures/{cat}
PUT    /api/v1/workouts/measures/{cat}/values     {day, value, note}
DELETE /api/v1/workouts/measures/{cat}/values/{day}
GET    /api/v1/workouts/photos                    voortgangsfoto's (met previews)
POST   /api/v1/workouts/photos                    multipart file, day, note → in Bestanden
PATCH  /api/v1/workouts/photos/{id}               {day, note}
DELETE /api/v1/workouts/photos/{id}               (het bestand blijft in Bestanden)
GET    /api/v1/workouts/export?what=sets|weight|measures|json   alles als csv of json
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, previews
from app.config import Settings, get_settings
from app.db import Session
from app.models import (
    Blob,
    BodyWeight,
    Node,
    Setting,
    User,
    WorkoutExercise,
    WorkoutMeasure,
    WorkoutMeasureCat,
    WorkoutPhoto,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from app.routers.workouts import _ensure, _items, _no_guest, _routine, _tz, routine_out
from app.security import CurrentUser
from app.workouts import photos as photo_store
from app.workouts import standard

router = APIRouter(prefix="/api/v1/workouts", tags=["workouts"])

MAX_CATS = 50
MAX_PHOTOS = 2000
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def _missing() -> errors.HTTPException:
    return errors.fail(404, "workouts_not_found", "Niet gevonden")


# --- sjablonen en kopiëren --------------------------------------------------------------------


@router.get("/templates")
async def templates(user: CurrentUser) -> list[dict[str, Any]]:
    _no_guest(user)
    out = []
    for n, (name, name_en, about, items) in enumerate(standard.TEMPLATES):
        days = list(dict.fromkeys(i[0] for i in items))
        out.append(
            {
                "n": n,
                "name": name,
                "name_en": name_en,
                "about": about,
                "days": days,
                "items": [
                    {
                        "day": d,
                        "exercise_id": str(standard.standard_id(ex)),
                        "sets": sets,
                        "reps": reps,
                    }
                    for d, ex, sets, reps, _p in items
                ],
            }
        )
    return out


@router.post("/templates/{n}", status_code=201)
async def from_template(n: int, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    if not 0 <= n < len(standard.TEMPLATES):
        raise _missing()
    await _ensure(session)
    name, _en, about, items = standard.TEMPLATES[n]
    r = WorkoutRoutine(owner_id=user.id, name=name, description=about, archived=False)
    session.add(r)
    await session.flush()
    for pos, (day, ex, sets, reps, prog) in enumerate(items):
        session.add(
            WorkoutRoutineItem(
                routine_id=r.id,
                day=day,
                position=pos,
                exercise_id=standard.standard_id(ex),
                sets=sets,
                reps=reps,
                weight=None,
                rest_s=180 if reps == "5" else 90,
                note="",
                superset="",
                progression=dict(prog) if prog else None,
            )
        )
    await session.commit()
    return await routine_out(session, r)


@router.post("/routines/{rid}/copy", status_code=201)
async def copy_routine(rid: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    src = await _routine(session, user, rid)
    r = WorkoutRoutine(
        owner_id=user.id,
        name=f"{src.name} (kopie)"[:100],
        description=src.description,
        archived=False,
        schedule=dict(src.schedule or {}),
    )
    session.add(r)
    await session.flush()
    for i in await _items(session, src.id):
        session.add(
            WorkoutRoutineItem(
                routine_id=r.id, day=i.day, position=i.position, exercise_id=i.exercise_id,
                sets=i.sets, reps=i.reps, weight=i.weight, rest_s=i.rest_s, note=i.note,
                superset=i.superset, rir=i.rir, progression=i.progression,
            )
        )  # fmt: skip
    await session.commit()
    return await routine_out(session, r)


def _ical_text(v: str) -> str:
    return v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


@router.get("/routines/{rid}/ical")
async def routine_ical(
    rid: uuid.UUID,
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    r = await _routine(session, user, rid)
    items = await _items(session, r.id)
    names = {
        e.id: e.name
        for e in (
            await session.scalars(
                select(WorkoutExercise).where(
                    WorkoutExercise.id.in_({i.exercise_id for i in items})
                )
            )
        ).all()
    }
    today = datetime.now(UTC).astimezone(_tz(settings)).date()
    start = r.start or today
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//platform//workouts//NL"]
    for day, wds in (r.schedule or {}).items():
        if not wds:
            continue
        first = start
        while first.weekday() not in wds:
            first += timedelta(days=1)
        rule = "FREQ=WEEKLY;BYDAY=" + ",".join(WEEKDAYS[w] for w in sorted(wds))
        if r.end:
            rule += f";UNTIL={r.end.strftime('%Y%m%d')}"
        mine = [i for i in items if i.day == day]
        desc = "\n".join(
            f"{names.get(i.exercise_id, '?')}: {i.sets} × {i.reps or '–'}"
            + (f" @ {i.weight:g} kg" if i.weight else "")
            for i in mine
        )
        uid = uuid.uuid5(r.id, day or "-")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@workouts",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{first.strftime('%Y%m%d')}",
            f"RRULE:{rule}",
            f"SUMMARY:{_ical_text(r.name + (' · ' + day if day else ''))}",
            f"DESCRIPTION:{_ical_text(desc)}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    name = "".join(c for c in r.name if c.isalnum() or c in " -_")[:60] or "schema"
    return Response(
        "\r\n".join(lines) + "\r\n",
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.ics"'},
    )


# --- kalender, statistieken, trofeeën ---------------------------------------------------------


async def _sessions_with_sets(
    session: AsyncSession, user: User, since: datetime | None = None
) -> list[tuple[WorkoutSession, list[WorkoutSet]]]:
    q = select(WorkoutSession).where(WorkoutSession.owner_id == user.id)
    if since is not None:
        q = q.where(WorkoutSession.started_at >= since)
    rows = list((await session.scalars(q.order_by(WorkoutSession.started_at))).all())
    by: dict[uuid.UUID, list[WorkoutSet]] = defaultdict(list)
    ids = [r.id for r in rows]
    for i in range(0, len(ids), 500):
        for s in (
            await session.scalars(
                select(WorkoutSet).where(
                    WorkoutSet.session_id.in_(ids[i : i + 500]), WorkoutSet.done.is_(True)
                )
            )
        ).all():
            by[s.session_id].append(s)
    return [(r, by.get(r.id, [])) for r in rows]


def _local_day(dt: datetime, tz) -> date:
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(tz).date()


@router.get("/calendar")
async def calendar(
    request: Request,
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
) -> dict[str, Any]:
    _no_guest(user)
    tz = _tz(settings)
    y, m = int(month[:4]), int(month[5:])
    if not 1 <= m <= 12:
        raise errors.fail(422, "workouts_month", "Ongeldige maand")
    first = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    days: dict[str, dict[str, Any]] = {}

    def at(d: date) -> dict[str, Any]:
        return days.setdefault(
            d.isoformat(), {"sessions": [], "planned": [], "activities": [], "weight": None}
        )

    lo = datetime.combine(first - timedelta(days=1), datetime.min.time(), UTC)
    hi = datetime.combine(nxt + timedelta(days=1), datetime.min.time(), UTC)
    for ws in (
        await session.scalars(
            select(WorkoutSession).where(
                WorkoutSession.owner_id == user.id,
                WorkoutSession.started_at >= lo,
                WorkoutSession.started_at < hi,
            )
        )
    ).all():
        d = _local_day(ws.started_at, tz)
        if first <= d < nxt:
            at(d)["sessions"].append(
                {
                    "id": str(ws.id),
                    "title": ws.name or "",
                    "day": ws.day,
                    "routine": bool(ws.routine_id),
                }
            )
    for w in (
        await session.scalars(
            select(BodyWeight).where(
                BodyWeight.owner_id == user.id, BodyWeight.day >= first, BodyWeight.day < nxt
            )
        )
    ).all():
        at(w.day)["weight"] = w.weight
    for r in (
        await session.scalars(
            select(WorkoutRoutine).where(
                WorkoutRoutine.owner_id == user.id, WorkoutRoutine.archived.is_(False)
            )
        )
    ).all():
        sched = r.schedule or {}
        if not sched:
            continue
        d = first
        while d < nxt:
            if (r.start is None or d >= r.start) and (r.end is None or d <= r.end):
                for label, wds in sched.items():
                    if d.weekday() in wds:
                        at(d)["planned"].append(
                            {"routine_id": str(r.id), "name": r.name, "day": label}
                        )
            d += timedelta(days=1)
    plugins = getattr(request.app.state, "plugins", None)
    if plugins is not None and "sport" in plugins.active():
        from app.models import SportActivity

        for a in (
            await session.scalars(
                select(SportActivity).where(
                    SportActivity.owner_id == user.id,
                    SportActivity.day >= first,
                    SportActivity.day < nxt,
                )
            )
        ).all():
            if a.day is not None:
                at(a.day)["activities"].append({"id": str(a.id), "name": a.name, "sport": a.sport})
    return {"month": month, "days": days}


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def streaks(weeks: set[date], this_week: date) -> tuple[int, int]:
    """(huidige, langste) reeks weken na elkaar met minstens één training. De huidige telt
    vanaf deze week, of vanaf vorige week als je deze week nog niet trainde."""
    if not weeks:
        return 0, 0
    longest = run = 0
    prev: date | None = None
    for w in sorted(weeks):
        run = run + 1 if prev is not None and (w - prev).days == 7 else 1
        longest = max(longest, run)
        prev = w
    cur = 0
    w = this_week if this_week in weeks else this_week - timedelta(days=7)
    while w in weeks:
        cur += 1
        w -= timedelta(days=7)
    return cur, longest


@router.get("/stats")
async def statistics(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    weeks: Annotated[int, Query(ge=1, le=104)] = 4,
) -> dict[str, Any]:
    _no_guest(user)
    tz = _tz(settings)
    today = datetime.now(UTC).astimezone(tz).date()
    since = datetime.combine(_week(today) - timedelta(weeks=weeks - 1), datetime.min.time(), tz)
    every = await _sessions_with_sets(session, user)
    exs = {
        e.id: e
        for e in (
            await session.scalars(
                select(WorkoutExercise).where(
                    (WorkoutExercise.owner_id == user.id) | WorkoutExercise.owner_id.is_(None)
                )
            )
        ).all()
    }
    muscles: dict[str, dict[str, float]] = {
        m: {"sets": 0.0, "volume": 0.0} for m in standard.MUSCLES
    }
    count: dict[uuid.UUID, int] = defaultdict(int)
    total_kg = 0.0
    minutes: list[float] = []
    recent = 0
    for ws, sets in every:
        vol = sum((s.weight or 0) * (s.reps or 0) for s in sets)
        total_kg += vol
        if ws.ended_at and ws.ended_at > ws.started_at:
            minutes.append((ws.ended_at - ws.started_at).total_seconds() / 60)
        for ex_id in {s.exercise_id for s in sets}:
            count[ex_id] += 1
        start = ws.started_at if ws.started_at.tzinfo else ws.started_at.replace(tzinfo=UTC)
        if start < since:
            continue
        recent += 1
        for s in sets:
            e = exs.get(s.exercise_id)
            if e is None:
                continue
            v = (s.weight or 0) * (s.reps or 0)
            for m in e.muscles or []:
                if m in muscles:
                    muscles[m]["sets"] += 1
                    muscles[m]["volume"] += v
            for m in e.muscles2 or []:
                if m in muscles:
                    muscles[m]["sets"] += 0.5
                    muscles[m]["volume"] += v / 2
    week_set = {_week(_local_day(ws.started_at, tz)) for ws, _ in every}
    cur, longest = streaks(week_set, _week(today))
    top = sorted(count.items(), key=lambda kv: -kv[1])[:5]
    return {
        "weeks": weeks,
        "sessions": recent,
        "muscles": {
            m: {"sets": round(v["sets"], 1), "volume": round(v["volume"], 1)}
            for m, v in muscles.items()
        },
        "total_sessions": len(every),
        "total_kg": round(total_kg, 1),
        "avg_minutes": round(sum(minutes) / len(minutes)) if minutes else None,
        "streak": cur,
        "longest_streak": longest,
        "top": [{"exercise_id": str(k), "sessions": v} for k, v in top],
    }


# (id, drempel) per soort; de teksten staan in de web-app
TROPHIES: tuple[tuple[str, str, float], ...] = (
    ("first", "sessions", 1),
    ("sessions-10", "sessions", 10),
    ("sessions-50", "sessions", 50),
    ("sessions-100", "sessions", 100),
    ("sessions-250", "sessions", 250),
    ("sessions-500", "sessions", 500),
    ("streak-4", "streak", 4),
    ("streak-12", "streak", 12),
    ("streak-26", "streak", 26),
    ("streak-52", "streak", 52),
    ("tonnes-1", "kg", 1_000),
    ("tonnes-10", "kg", 10_000),
    ("tonnes-100", "kg", 100_000),
    ("tonnes-1000", "kg", 1_000_000),
    ("early", "early", 1),
    ("night", "night", 1),
    ("weekend-10", "weekend", 10),
    ("bench-bodyweight", "bench", 1.0),
    ("squat-1.5", "squat", 1.5),
    ("deadlift-2", "deadlift", 2.0),
    ("weigh-30", "weighed", 30),
)


@router.get("/trophies")
async def trophies(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[dict[str, Any]]:
    _no_guest(user)
    tz = _tz(settings)
    every = await _sessions_with_sets(session, user)
    weights = list(
        (
            await session.scalars(
                select(BodyWeight).where(BodyWeight.owner_id == user.id).order_by(BodyWeight.day)
            )
        ).all()
    )
    reached: dict[str, str] = {}
    progress: dict[str, float] = defaultdict(float)
    n = 0
    kg = 0.0
    weekend = 0
    weeks: set[date] = set()
    lifts = {
        "bench": standard.standard_id("Bankdrukken"),
        "squat": standard.standard_id("Squat"),
        "deadlift": standard.standard_id("Deadlift"),
    }

    def body_on(d: date) -> float | None:
        best = None
        for w in weights:
            if w.day <= d:
                best = w.weight
        return best if best is not None else (weights[0].weight if weights else None)

    def hit(kind: str, value: float, when: str) -> None:
        progress[kind] = max(progress[kind], value)
        for tid, k, need in TROPHIES:
            if k == kind and value >= need and tid not in reached:
                reached[tid] = when

    for ws, sets in every:
        local = (
            ws.started_at if ws.started_at.tzinfo else ws.started_at.replace(tzinfo=UTC)
        ).astimezone(tz)
        when = local.date().isoformat()
        n += 1
        kg += sum((s.weight or 0) * (s.reps or 0) for s in sets)
        hit("sessions", n, when)
        hit("kg", kg, when)
        weeks.add(_week(local.date()))
        hit("streak", streaks(weeks, _week(local.date()))[0], when)
        if local.hour < 7:
            hit("early", 1, when)
        if local.hour >= 21:
            hit("night", 1, when)
        if local.weekday() >= 5:
            weekend += 1
            hit("weekend", weekend, when)
        body = body_on(local.date())
        if body:
            for kind, ex_id in lifts.items():
                best = max(
                    (s.weight or 0 for s in sets if s.exercise_id == ex_id and s.reps), default=0
                )
                if best:
                    hit(kind, round(best / body, 2), when)
    for i, w in enumerate(weights, start=1):
        hit("weighed", i, w.day.isoformat())
    out = []
    for tid, kind, need in TROPHIES:
        out.append(
            {
                "id": tid,
                "kind": kind,
                "need": need,
                "earned": reached.get(tid),
                "progress": min(1.0, round(progress[kind] / need, 3)) if need else 1.0,
                "value": progress[kind],
            }
        )
    return out


# --- profiel -------------------------------------------------------------------------------


class ProfileIn(BaseModel):
    unit: Literal["kg", "lb"] = "kg"
    height_cm: float | None = Field(None, ge=50, le=260)
    birth_year: int | None = Field(None, ge=1900, le=2100)
    sex: Literal["m", "v", ""] = ""
    activity: float = Field(1.375, ge=1.0, le=2.5)
    goal_per_week: int = Field(3, ge=0, le=14)
    bar_kg: float = Field(20, ge=0, le=50)
    plates: list[float] = Field(default_factory=lambda: [25, 20, 15, 10, 5, 2.5, 1.25])
    rest_s: int = Field(90, ge=0, le=900)
    sound: bool = True


def _profile_key(user: User) -> str:
    return f"workouts:{user.id}"


@router.get("/profile")
async def get_profile(user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    row = await session.get(Setting, _profile_key(user))
    base = ProfileIn().model_dump()
    if row is not None and isinstance(row.value, dict):
        try:
            base = ProfileIn(**{**base, **row.value}).model_dump()
        except ValueError:
            pass
    return base


@router.put("/profile")
async def put_profile(body: ProfileIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    data = body.model_dump()
    data["plates"] = sorted({round(p, 2) for p in body.plates if 0 < p <= 50}, reverse=True)[:12]
    row = await session.get(Setting, _profile_key(user))
    if row is None:
        session.add(Setting(key=_profile_key(user), value=data))
    else:
        row.value = data
    await session.commit()
    return data


# --- lichaamsmaten -------------------------------------------------------------------------


class CatIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    unit: str = Field("", max_length=12)


class MeasureIn(BaseModel):
    day: date
    value: float = Field(ge=-100000, le=100000)
    note: str = Field("", max_length=200)


async def _cat(session: AsyncSession, user: User, cat_id: uuid.UUID) -> WorkoutMeasureCat:
    _no_guest(user)
    c = await session.get(WorkoutMeasureCat, cat_id)
    if c is None or c.owner_id != user.id:
        raise _missing()
    return c


@router.get("/measures")
async def measures(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    cats = list(
        (
            await session.scalars(
                select(WorkoutMeasureCat)
                .where(WorkoutMeasureCat.owner_id == user.id)
                .order_by(WorkoutMeasureCat.position, WorkoutMeasureCat.name)
            )
        ).all()
    )
    vals: dict[uuid.UUID, list[WorkoutMeasure]] = defaultdict(list)
    if cats:
        for v in (
            await session.scalars(
                select(WorkoutMeasure)
                .where(WorkoutMeasure.cat_id.in_([c.id for c in cats]))
                .order_by(WorkoutMeasure.day)
            )
        ).all():
            vals[v.cat_id].append(v)
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "unit": c.unit,
            "values": [
                {"day": v.day.isoformat(), "value": v.value, "note": v.note} for v in vals[c.id]
            ],
        }
        for c in cats
    ]


@router.post("/measures", status_code=201)
async def create_cat(body: CatIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(
        select(func.count())
        .select_from(WorkoutMeasureCat)
        .where(WorkoutMeasureCat.owner_id == user.id)
    )
    if (n or 0) >= MAX_CATS:
        raise errors.fail(422, "workouts_too_many", "Te veel soorten maten")
    c = WorkoutMeasureCat(
        owner_id=user.id, name=body.name.strip(), unit=body.unit.strip(), position=n or 0
    )
    session.add(c)
    await session.commit()
    return {"id": str(c.id), "name": c.name, "unit": c.unit, "values": []}


@router.patch("/measures/{cat_id}")
async def edit_cat(
    cat_id: uuid.UUID, body: CatIn, user: CurrentUser, session: Session
) -> dict[str, str]:
    c = await _cat(session, user, cat_id)
    c.name = body.name.strip()
    c.unit = body.unit.strip()
    await session.commit()
    return {"id": str(c.id), "name": c.name, "unit": c.unit}


@router.delete("/measures/{cat_id}", status_code=204)
async def delete_cat(cat_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    c = await _cat(session, user, cat_id)
    await session.delete(c)
    await session.commit()
    return Response(status_code=204)


@router.put("/measures/{cat_id}/values")
async def put_measure(
    cat_id: uuid.UUID, body: MeasureIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    c = await _cat(session, user, cat_id)
    v = await session.scalar(
        select(WorkoutMeasure).where(WorkoutMeasure.cat_id == c.id, WorkoutMeasure.day == body.day)
    )
    if v is None:
        v = WorkoutMeasure(cat_id=c.id, day=body.day, value=body.value, note=body.note)
        session.add(v)
    v.value = body.value
    v.note = body.note
    await session.commit()
    return {"day": v.day.isoformat(), "value": v.value, "note": v.note}


@router.delete("/measures/{cat_id}/values/{day}", status_code=204)
async def delete_measure(
    cat_id: uuid.UUID, day: date, user: CurrentUser, session: Session
) -> Response:
    c = await _cat(session, user, cat_id)
    await session.execute(
        delete(WorkoutMeasure).where(WorkoutMeasure.cat_id == c.id, WorkoutMeasure.day == day)
    )
    await session.commit()
    return Response(status_code=204)


# --- voortgangsfoto's ----------------------------------------------------------------------


class PhotoPatch(BaseModel):
    day: date | None = None
    note: str | None = Field(None, max_length=300)


@router.get("/photos")
async def photos(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[dict[str, Any]]:
    _no_guest(user)
    rows = (
        await session.execute(
            select(
                WorkoutPhoto,
                Node.name,
                Node.blob_id,
                Node.deleted_at,
                Blob.preview,
                Blob.preview_meta,
            )
            .join(Node, Node.id == WorkoutPhoto.node_id)
            .outerjoin(Blob, Blob.sha256 == Node.blob_id)
            .where(WorkoutPhoto.owner_id == user.id)
            .order_by(WorkoutPhoto.day.desc())
        )
    ).all()
    secret = previews.url_key(settings)
    exp = previews.expiry(period=previews.url_period(settings))
    out = []
    for p, name, sha, deleted, state, meta in rows:
        if deleted is not None:
            continue
        sizes = ((meta or {}).get("sizes") or []) if state == "ready" else []
        thumb = (
            previews.url(secret, sha, previews.THUMB, exp)
            if sha and previews.THUMB in sizes
            else None
        )
        big = None
        for size in (previews.DISPLAY, previews.LARGE, previews.THUMB):
            if sha and size in sizes:
                big = previews.url(secret, sha, size, exp)
                break
        out.append(
            {
                "id": str(p.id),
                "day": p.day.isoformat(),
                "note": p.note,
                "node_id": str(p.node_id),
                "name": name,
                "thumb": thumb,
                "large": big,
            }
        )
    return out


@router.post("/photos", status_code=201)
async def add_photo(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File()],
    day: Annotated[date, Form()],
    note: Annotated[str, Form(max_length=300)] = "",
) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(
        select(func.count()).select_from(WorkoutPhoto).where(WorkoutPhoto.owner_id == user.id)
    )
    if (n or 0) >= MAX_PHOTOS:
        raise errors.fail(422, "workouts_too_many", "Te veel foto's")
    if not (file.content_type or "").startswith("image/"):
        raise errors.fail(422, "workouts_photo", "Alleen foto's")
    data = await file.read(photo_store.MAX_PHOTO + 1)
    if len(data) > photo_store.MAX_PHOTO:
        raise errors.fail(413, "workouts_photo", "De foto is te groot")
    name = (file.filename or "").rsplit("/", 1)[-1].strip() or f"{day.isoformat()}.jpg"
    try:
        node_id = await photo_store.store(session, settings, user, name, data)
    except photo_store.PhotoError as exc:
        raise errors.fail(422, "workouts_photo", str(exc).capitalize()) from None
    p = WorkoutPhoto(owner_id=user.id, node_id=node_id, day=day, note=note.strip())
    session.add(p)
    await session.commit()
    return {"id": str(p.id), "day": p.day.isoformat(), "note": p.note, "node_id": str(node_id)}


async def _photo(session: AsyncSession, user: User, pid: uuid.UUID) -> WorkoutPhoto:
    _no_guest(user)
    p = await session.get(WorkoutPhoto, pid)
    if p is None or p.owner_id != user.id:
        raise _missing()
    return p


@router.patch("/photos/{pid}")
async def edit_photo(
    pid: uuid.UUID, body: PhotoPatch, user: CurrentUser, session: Session
) -> dict[str, str]:
    p = await _photo(session, user, pid)
    if body.day is not None:
        p.day = body.day
    if body.note is not None:
        p.note = body.note.strip()
    await session.commit()
    return {"id": str(p.id), "day": p.day.isoformat(), "note": p.note}


@router.delete("/photos/{pid}", status_code=204)
async def delete_photo(pid: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    p = await _photo(session, user, pid)
    await session.delete(p)
    await session.commit()
    return Response(status_code=204)


# --- exporteren ----------------------------------------------------------------------------


def _csv(rows: list[list[Any]], name: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerows(rows)
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


@router.get("/export")
async def export(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    what: Literal["sets", "weight", "measures", "json"] = "json",
) -> Response:
    _no_guest(user)
    tz = _tz(settings)
    exs = {
        e.id: e
        for e in (
            await session.scalars(
                select(WorkoutExercise).where(
                    (WorkoutExercise.owner_id == user.id) | WorkoutExercise.owner_id.is_(None)
                )
            )
        ).all()
    }
    weights = list(
        (
            await session.scalars(
                select(BodyWeight).where(BodyWeight.owner_id == user.id).order_by(BodyWeight.day)
            )
        ).all()
    )
    if what == "weight":
        return _csv(
            [["datum", "gewicht_kg", "notitie"]]
            + [[w.day.isoformat(), w.weight, w.note] for w in weights],
            "gewicht",
        )
    cats = await measures(user, session)
    if what == "measures":
        rows = [["soort", "eenheid", "datum", "waarde", "notitie"]]
        for c in cats:
            rows += [[c["name"], c["unit"], v["day"], v["value"], v["note"]] for v in c["values"]]
        return _csv(rows, "lichaamsmaten")
    every = await _sessions_with_sets(session, user)
    if what == "sets":
        rows = [
            [
                "datum",
                "training",
                "oefening",
                "set",
                "herhalingen",
                "gewicht_kg",
                "seconden",
                "meter",
                "rir",
                "notitie",
            ]
        ]
        for ws, sets in every:
            local = _local_day(ws.started_at, tz).isoformat()
            per: dict[uuid.UUID, int] = defaultdict(int)
            for s in sorted(sets, key=lambda x: x.position):
                per[s.exercise_id] += 1
                e = exs.get(s.exercise_id)
                rows.append(
                    [
                        local,
                        ws.name or ws.day,
                        e.name if e else "?",
                        per[s.exercise_id],
                        s.reps,
                        s.weight,
                        s.seconds,
                        s.distance,
                        s.rir,
                        s.note,
                    ]
                )
        return _csv(rows, "trainingen")
    routines = list(
        (
            await session.scalars(select(WorkoutRoutine).where(WorkoutRoutine.owner_id == user.id))
        ).all()
    )
    data = {
        "exported_at": datetime.now(UTC).isoformat(),
        "exercises": [
            {
                "id": str(e.id),
                "name": e.name,
                "category": e.category,
                "kind": e.kind,
                "own": e.owner_id is not None,
                "muscles": e.muscles,
                "muscles2": e.muscles2,
            }
            for e in exs.values()
            if e.owner_id is not None
        ],
        "routines": [await routine_out(session, r) for r in routines],
        "sessions": [
            {
                "id": str(ws.id),
                "name": ws.name,
                "day": ws.day,
                "started_at": ws.started_at.isoformat(),
                "ended_at": ws.ended_at.isoformat() if ws.ended_at else None,
                "notes": ws.notes,
                "impression": ws.impression,
                "sets": [
                    {
                        "exercise": exs[s.exercise_id].name if s.exercise_id in exs else "?",
                        "exercise_id": str(s.exercise_id),
                        "reps": s.reps,
                        "weight": s.weight,
                        "seconds": s.seconds,
                        "distance": s.distance,
                        "rir": s.rir,
                        "rest_s": s.rest_s,
                    }
                    for s in sorted(sets, key=lambda x: x.position)
                ],
            }
            for ws, sets in every
        ],
        "weight": [{"day": w.day.isoformat(), "weight": w.weight, "note": w.note} for w in weights],
        "measures": cats,
    }
    return Response(
        json.dumps(data, ensure_ascii=False, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="workouts.json"'},
    )
