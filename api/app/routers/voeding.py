"""Voeding (plugin voeding, docs/voeding.md): het voedingsdeel van wger, en meer.

GET    /api/v1/voeding/items?q=                  eigen voedingsmiddelen (favorieten eerst)
POST   /api/v1/voeding/items                     {name, brand, barcode, kcal, ...} per 100 g
PATCH  /api/v1/voeding/items/{id}
DELETE /api/v1/voeding/items/{id}                 409 voeding_in_use als het in gebruik is
GET    /api/v1/voeding/zoeken?q=                 Open Food Facts (niets bewaard)
GET    /api/v1/voeding/barcode/{code}            eigen, anders Open Food Facts (en bewaard)
GET    /api/v1/voeding/plans                     plannen met doelen en maaltijden
POST   /api/v1/voeding/plans                     {name, goals..., meals: [{name, time, items}]}
PUT    /api/v1/voeding/plans/{id}
DELETE /api/v1/voeding/plans/{id}
GET    /api/v1/voeding/dagboek?day=              wat je at, totalen, doelen, geplande maaltijden
POST   /api/v1/voeding/dagboek                   {day, time, meal, item_id, grams, note}
PATCH  /api/v1/voeding/dagboek/{id}
DELETE /api/v1/voeding/dagboek/{id}
POST   /api/v1/voeding/dagboek/maaltijd          {day, meal_id} → alles van een geplande maaltijd
GET    /api/v1/voeding/overzicht?days=30         totalen per dag
POST   /api/v1/voeding/overnemen/wger            {url, key} → wat er overgenomen is

Fouten: voeding_not_found, voeding_in_use, voeding_off, voeding_wger, voeding_too_many.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.models import FoodItem, FoodLog, FoodMeal, FoodMealItem, FoodPlan, User
from app.security import CurrentUser
from app.text import fold
from app.voeding import off
from app.voeding import wger as vw
from app.workouts import wger as w

router = APIRouter(prefix="/api/v1/voeding", tags=["voeding"])

MAX_ITEMS = 20_000
MAX_PLANS = 100
NUTRIENTS = ("kcal", "protein", "carbs", "sugar", "fat", "sat_fat", "fiber", "salt")


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")


def _tz(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _missing() -> errors.HTTPException:
    return errors.fail(404, "voeding_not_found", "Niet gevonden")


# --- voedingsmiddelen -----------------------------------------------------------------------


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    brand: str = Field("", max_length=120)
    barcode: str = Field("", max_length=32, pattern=r"^[0-9]*$")
    kcal: float = Field(0, ge=0, le=1000)
    protein: float = Field(0, ge=0, le=100)
    carbs: float = Field(0, ge=0, le=100)
    sugar: float | None = Field(None, ge=0, le=100)
    fat: float = Field(0, ge=0, le=100)
    sat_fat: float | None = Field(None, ge=0, le=100)
    fiber: float | None = Field(None, ge=0, le=100)
    salt: float | None = Field(None, ge=0, le=100)
    unit_name: str = Field("", max_length=40)
    unit_g: float | None = Field(None, gt=0, le=5000)
    favorite: bool = False
    source: str = Field("eigen", pattern=r"^(eigen|off)$")
    source_id: str = Field("", max_length=64)


class ItemPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    brand: str | None = Field(None, max_length=120)
    barcode: str | None = Field(None, max_length=32, pattern=r"^[0-9]*$")
    kcal: float | None = Field(None, ge=0, le=1000)
    protein: float | None = Field(None, ge=0, le=100)
    carbs: float | None = Field(None, ge=0, le=100)
    sugar: float | None = Field(None, ge=0, le=100)
    fat: float | None = Field(None, ge=0, le=100)
    sat_fat: float | None = Field(None, ge=0, le=100)
    fiber: float | None = Field(None, ge=0, le=100)
    salt: float | None = Field(None, ge=0, le=100)
    unit_name: str | None = Field(None, max_length=40)
    unit_g: float | None = Field(None, gt=0, le=5000)
    favorite: bool | None = None


def item_out(i: FoodItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "name": i.name,
        "brand": i.brand,
        "barcode": i.barcode,
        **{k: getattr(i, k) for k in NUTRIENTS},
        "unit_name": i.unit_name,
        "unit_g": i.unit_g,
        "favorite": i.favorite,
        "source": i.source,
    }


async def _item(session: AsyncSession, user: User, iid: uuid.UUID) -> FoodItem:
    _no_guest(user)
    i = await session.get(FoodItem, iid)
    if i is None or i.owner_id != user.id:
        raise _missing()
    return i


@router.get("/items")
async def items(
    user: CurrentUser,
    session: Session,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=5000)] = 200,
) -> list[dict[str, Any]]:
    _no_guest(user)
    rows = (await session.scalars(select(FoodItem).where(FoodItem.owner_id == user.id))).all()
    words = fold(q).split()
    hits = [i for i in rows if all(wd in fold(f"{i.name} {i.brand} {i.barcode}") for wd in words)]
    # Wat je vaak eet, eerst: favorieten, dan hoe vaak in het dagboek
    used = dict(
        (
            await session.execute(
                select(FoodLog.item_id, func.count())
                .where(FoodLog.owner_id == user.id)
                .group_by(FoodLog.item_id)
            )
        ).all()
    )
    hits.sort(key=lambda i: (not i.favorite, -used.get(i.id, 0), fold(i.name)))
    return [dict(item_out(i), used=used.get(i.id, 0)) for i in hits[:limit]]


async def _count_items(session: AsyncSession, user: User) -> None:
    n = await session.scalar(
        select(func.count()).select_from(FoodItem).where(FoodItem.owner_id == user.id)
    )
    if (n or 0) >= MAX_ITEMS:
        raise errors.fail(422, "voeding_too_many", "Te veel voedingsmiddelen")


@router.post("/items", status_code=201)
async def create_item(body: ItemIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    if body.barcode:
        same = await session.scalar(
            select(FoodItem).where(FoodItem.owner_id == user.id, FoodItem.barcode == body.barcode)
        )
        if same is not None and body.source == "off":
            return item_out(same)  # al bewaard
    await _count_items(session, user)
    i = FoodItem(owner_id=user.id, **body.model_dump())
    i.name = i.name.strip()
    session.add(i)
    await session.commit()
    return item_out(i)


@router.patch("/items/{iid}")
async def edit_item(
    iid: uuid.UUID, body: ItemPatch, user: CurrentUser, session: Session
) -> dict[str, Any]:
    i = await _item(session, user, iid)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None and k in ("name", "brand", "barcode", "kcal", "protein", "carbs", "fat",
                               "unit_name", "favorite"):  # fmt: skip
            continue
        setattr(i, k, v.strip() if isinstance(v, str) else v)
    await session.commit()
    return item_out(i)


@router.delete("/items/{iid}", status_code=204)
async def delete_item(
    iid: uuid.UUID,
    user: CurrentUser,
    session: Session,
    force: bool = False,
) -> Response:
    i = await _item(session, user, iid)
    used = await session.scalar(
        select(func.count()).select_from(FoodLog).where(FoodLog.item_id == i.id)
    )
    used = (used or 0) + (
        await session.scalar(
            select(func.count()).select_from(FoodMealItem).where(FoodMealItem.item_id == i.id)
        )
        or 0
    )
    if used and not force:
        raise errors.fail(409, "voeding_in_use", "Staat in je dagboek of een plan", n=used)
    await session.delete(i)
    await session.commit()
    return Response(status_code=204)


@router.get("/zoeken")
async def search_off(
    user: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=100)]
) -> list[dict[str, Any]]:
    _no_guest(user)
    try:
        return await off.search(q.strip())
    except off.OffError as exc:
        raise errors.fail(502, "voeding_off", str(exc)) from None


@router.get("/barcode/{code}")
async def by_barcode(
    user: CurrentUser,
    session: Session,
    code: Annotated[str, Path(pattern=r"^[0-9]{6,14}$")],
) -> dict[str, Any]:
    _no_guest(user)
    mine = await session.scalar(
        select(FoodItem).where(FoodItem.owner_id == user.id, FoodItem.barcode == code)
    )
    if mine is not None:
        return item_out(mine)
    try:
        found = await off.barcode(code)
    except off.OffError as exc:
        raise errors.fail(502, "voeding_off", str(exc)) from None
    if found is None:
        raise errors.fail(404, "voeding_not_found", "Onbekende streepjescode")
    await _count_items(session, user)
    i = FoodItem(owner_id=user.id, favorite=False, **found)
    session.add(i)
    await session.commit()
    return item_out(i)


# --- plannen -------------------------------------------------------------------------------


class MealItemIn(BaseModel):
    item_id: uuid.UUID
    grams: float = Field(gt=0, le=10000)


class MealIn(BaseModel):
    name: str = Field("", max_length=60)
    time: str = Field("", pattern=r"^$|^([01][0-9]|2[0-3]):[0-5][0-9]$")
    items: list[MealItemIn] = Field(default_factory=list, max_length=60)


class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    goal_kcal: float | None = Field(None, ge=0, le=20000)
    goal_protein: float | None = Field(None, ge=0, le=2000)
    goal_carbs: float | None = Field(None, ge=0, le=2000)
    goal_fat: float | None = Field(None, ge=0, le=2000)
    goal_fiber: float | None = Field(None, ge=0, le=500)
    only_log: bool = False
    start: date | None = None
    end: date | None = None
    meals: list[MealIn] = Field(default_factory=list, max_length=20)


def _totals(rows: list[tuple[FoodItem, float]]) -> dict[str, float]:
    t = dict.fromkeys(NUTRIENTS, 0.0)
    for it, grams in rows:
        f = grams / 100
        for k in NUTRIENTS:
            t[k] += (getattr(it, k) or 0) * f
    return {k: round(v, 1) for k, v in t.items()}


def _goals(p: FoodPlan | None) -> dict[str, float | None] | None:
    if p is None:
        return None
    return {
        "kcal": p.goal_kcal,
        "protein": p.goal_protein,
        "carbs": p.goal_carbs,
        "fat": p.goal_fat,
        "fiber": p.goal_fiber,
    }


async def plan_out(session: AsyncSession, p: FoodPlan) -> dict[str, Any]:
    meals = list(
        (
            await session.scalars(
                select(FoodMeal).where(FoodMeal.plan_id == p.id).order_by(FoodMeal.position)
            )
        ).all()
    )
    rows = []
    if meals:
        rows = (
            await session.execute(
                select(FoodMealItem, FoodItem)
                .join(FoodItem, FoodItem.id == FoodMealItem.item_id)
                .where(FoodMealItem.meal_id.in_([m.id for m in meals]))
                .order_by(FoodMealItem.position)
            )
        ).all()
    per: dict[uuid.UUID, list[tuple[FoodMealItem, FoodItem]]] = defaultdict(list)
    for mi, it in rows:
        per[mi.meal_id].append((mi, it))
    out_meals = []
    every: list[tuple[FoodItem, float]] = []
    for m in meals:
        mine = [(it, mi.grams) for mi, it in per[m.id]]
        every += mine
        out_meals.append(
            {
                "id": str(m.id),
                "name": m.name,
                "time": m.time,
                "items": [{"item": item_out(it), "grams": mi.grams} for mi, it in per[m.id]],
                "totals": _totals(mine),
            }
        )
    return {
        "id": str(p.id),
        "name": p.name,
        "goals": _goals(p),
        "only_log": p.only_log,
        "start": p.start.isoformat() if p.start else None,
        "end": p.end.isoformat() if p.end else None,
        "meals": out_meals,
        "totals": _totals(every),
    }


async def _plan(session: AsyncSession, user: User, pid: uuid.UUID) -> FoodPlan:
    _no_guest(user)
    p = await session.get(FoodPlan, pid)
    if p is None or p.owner_id != user.id:
        raise _missing()
    return p


async def _save_plan(session: AsyncSession, user: User, p: FoodPlan, body: PlanIn) -> None:
    p.name = body.name.strip()
    p.goal_kcal = body.goal_kcal
    p.goal_protein = body.goal_protein
    p.goal_carbs = body.goal_carbs
    p.goal_fat = body.goal_fat
    p.goal_fiber = body.goal_fiber
    p.only_log = body.only_log
    p.start = body.start
    p.end = body.end if not (body.start and body.end and body.end < body.start) else None
    await session.flush()
    await session.execute(delete(FoodMeal).where(FoodMeal.plan_id == p.id))
    ids = {mi.item_id for m in body.meals for mi in m.items}
    ok = set()
    if ids:
        ok = set(
            (
                await session.scalars(
                    select(FoodItem.id).where(FoodItem.owner_id == user.id, FoodItem.id.in_(ids))
                )
            ).all()
        )
    if ids - ok:
        raise _missing()
    for pos, m in enumerate(body.meals):
        fm = FoodMeal(plan_id=p.id, name=m.name.strip(), time=m.time, position=pos)
        session.add(fm)
        await session.flush()
        for ipos, mi in enumerate(m.items):
            session.add(
                FoodMealItem(meal_id=fm.id, item_id=mi.item_id, grams=mi.grams, position=ipos)
            )


@router.get("/plans")
async def plans(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    rows = (
        await session.scalars(
            select(FoodPlan).where(FoodPlan.owner_id == user.id).order_by(FoodPlan.name)
        )
    ).all()
    return [await plan_out(session, p) for p in rows]


@router.post("/plans", status_code=201)
async def create_plan(body: PlanIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(
        select(func.count()).select_from(FoodPlan).where(FoodPlan.owner_id == user.id)
    )
    if (n or 0) >= MAX_PLANS:
        raise errors.fail(422, "voeding_too_many", "Te veel plannen")
    p = FoodPlan(owner_id=user.id, name=body.name)
    session.add(p)
    await _save_plan(session, user, p, body)
    await session.commit()
    return await plan_out(session, p)


@router.put("/plans/{pid}")
async def put_plan(
    pid: uuid.UUID, body: PlanIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    p = await _plan(session, user, pid)
    await _save_plan(session, user, p, body)
    await session.commit()
    return await plan_out(session, p)


@router.delete("/plans/{pid}", status_code=204)
async def delete_plan(pid: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    p = await _plan(session, user, pid)
    await session.delete(p)
    await session.commit()
    return Response(status_code=204)


async def active_plan(session: AsyncSession, user: User, day: date) -> FoodPlan | None:
    rows = (
        await session.scalars(
            select(FoodPlan).where(
                FoodPlan.owner_id == user.id,
                or_(FoodPlan.start.is_(None), FoodPlan.start <= day),
                or_(FoodPlan.end.is_(None), FoodPlan.end >= day),
            )
        )
    ).all()
    if not rows:
        return None
    return max(rows, key=lambda p: (p.start or date.min, p.name))


# --- dagboek -------------------------------------------------------------------------------


class LogIn(BaseModel):
    day: date
    time: str = Field("", pattern=r"^$|^([01][0-9]|2[0-3]):[0-5][0-9]$")
    meal: str = Field("", max_length=60)
    item_id: uuid.UUID
    grams: float = Field(gt=0, le=10000)
    note: str = Field("", max_length=200)


class LogPatch(BaseModel):
    day: date | None = None
    time: str | None = Field(None, pattern=r"^$|^([01][0-9]|2[0-3]):[0-5][0-9]$")
    meal: str | None = Field(None, max_length=60)
    grams: float | None = Field(None, gt=0, le=10000)
    note: str | None = Field(None, max_length=200)


class FromMeal(BaseModel):
    day: date
    meal_id: uuid.UUID
    time: str = Field("", pattern=r"^$|^([01][0-9]|2[0-3]):[0-5][0-9]$")


def log_out(entry: FoodLog, it: FoodItem) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "day": entry.day.isoformat(),
        "time": entry.time,
        "meal": entry.meal,
        "grams": entry.grams,
        "note": entry.note,
        "item": item_out(it),
        "totals": _totals([(it, entry.grams)]),
    }


@router.get("/dagboek")
async def diary(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    day: date | None = None,
) -> dict[str, Any]:
    _no_guest(user)
    d = day or datetime.now(UTC).astimezone(_tz(settings)).date()
    rows = (
        await session.execute(
            select(FoodLog, FoodItem)
            .join(FoodItem, FoodItem.id == FoodLog.item_id)
            .where(FoodLog.owner_id == user.id, FoodLog.day == d)
            .order_by(FoodLog.time, FoodLog.meal)
        )
    ).all()
    plan = await active_plan(session, user, d)
    return {
        "day": d.isoformat(),
        "entries": [log_out(e, it) for e, it in rows],
        "totals": _totals([(it, e.grams) for e, it in rows]),
        "goals": _goals(plan),
        "plan": await plan_out(session, plan) if plan is not None else None,
    }


@router.post("/dagboek", status_code=201)
async def add_log(body: LogIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    it = await _item(session, user, body.item_id)
    e = FoodLog(owner_id=user.id, **body.model_dump())
    e.meal = e.meal.strip()
    session.add(e)
    await session.commit()
    return log_out(e, it)


async def _log(session: AsyncSession, user: User, lid: uuid.UUID) -> FoodLog:
    _no_guest(user)
    e = await session.get(FoodLog, lid)
    if e is None or e.owner_id != user.id:
        raise _missing()
    return e


@router.patch("/dagboek/{lid}")
async def edit_log(
    lid: uuid.UUID, body: LogPatch, user: CurrentUser, session: Session
) -> dict[str, Any]:
    e = await _log(session, user, lid)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(e, k, v.strip() if isinstance(v, str) else v)
    await session.commit()
    it = await session.get(FoodItem, e.item_id)
    assert it is not None
    return log_out(e, it)


@router.delete("/dagboek/{lid}", status_code=204)
async def delete_log(lid: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    e = await _log(session, user, lid)
    await session.delete(e)
    await session.commit()
    return Response(status_code=204)


@router.post("/dagboek/maaltijd", status_code=201)
async def log_meal(body: FromMeal, user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    m = await session.get(FoodMeal, body.meal_id)
    if m is None:
        raise _missing()
    await _plan(session, user, m.plan_id)
    rows = (
        await session.execute(
            select(FoodMealItem, FoodItem)
            .join(FoodItem, FoodItem.id == FoodMealItem.item_id)
            .where(FoodMealItem.meal_id == m.id)
            .order_by(FoodMealItem.position)
        )
    ).all()
    out = []
    for mi, it in rows:
        e = FoodLog(
            owner_id=user.id,
            day=body.day,
            time=body.time or m.time,
            meal=m.name,
            item_id=it.id,
            grams=mi.grams,
            note="",
        )
        session.add(e)
        out.append((e, it))
    await session.commit()
    return [log_out(e, it) for e, it in out]


@router.get("/overzicht")
async def overview(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> dict[str, Any]:
    _no_guest(user)
    today = datetime.now(UTC).astimezone(_tz(settings)).date()
    first = today - timedelta(days=days - 1)
    rows = (
        await session.execute(
            select(FoodLog, FoodItem)
            .join(FoodItem, FoodItem.id == FoodLog.item_id)
            .where(FoodLog.owner_id == user.id, FoodLog.day >= first, FoodLog.day <= today)
        )
    ).all()
    per: dict[date, list[tuple[FoodItem, float]]] = defaultdict(list)
    for e, it in rows:
        per[e.day].append((it, e.grams))
    plan = await active_plan(session, user, today)
    out = [{"day": d.isoformat(), **_totals(per[d])} for d in sorted(per)]
    avg = {k: round(sum(x[k] for x in out) / len(out), 1) for k in NUTRIENTS} if out else None
    return {"days": out, "average": avg, "goals": _goals(plan)}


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
    try:
        s = await vw.take_over(session, user.id, body.url, body.key, _tz(settings))
    except w.WgerError as exc:
        await session.rollback()
        raise errors.fail(422, "voeding_wger", f"wger: {exc}") from None
    return {
        "plans": s.plans,
        "meals": s.meals,
        "items": s.items,
        "log": s.log,
        "skipped": s.skipped,
        "source": s.source,
    }
