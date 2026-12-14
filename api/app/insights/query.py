"""Een vraag van een tegel (Query) omzetten in één SELECT over één bron (sources.py).

- Periode: `hours` terug vanaf nu (None = alles, alleen bij een bron met all_time).
- `group`: een indeling, of "time" (per minuut, uur, dag, week of maand; "auto" kiest op de
  periode). Met group "time" kan `split` een tweede indeling zijn: één reeks per waarde (de
  grootste `SPLIT_MAX`).
- `filters`: per indeling de waarden die mogen (zoals klikken op een staaf in Power BI).
- Een gewone gebruiker ziet alleen zijn eigen rijen; een bron voor de beheerder geeft hem 403.
- `compare`: ook het totaal van de periode ervoor (voor het verschil op een KPI-tegel).

Een bron `file:<node-id>` is een eigen CSV- of Excel-bestand (datasets.py): dezelfde vraag, maar
gerekend in Python over het gelezen bestand.

Elk antwoord blijft CACHE_S seconden in het geheugen van het proces (per gebruiker en vraag):
een dashboard dat open staat, vraagt niet elke keer opnieuw aan de database.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import dbdialect
from app.config import Settings
from app.errors import fail
from app.insights import datasets, sources
from app.insights.sources import Bucket, Ctx, Source
from app.models import User

CACHE_S = 60.0
CACHE_MAX = 500
TIMEOUT_S = 20.0
SPLIT_MAX = 6
ROWS_MAX = 2000
# Bron Systeem: tot zoveel uur de punten per minuut, daarna die per uur
RAW_HOURS = 48


class Query(BaseModel):
    source: str = Field(max_length=64)
    measure: str = Field(max_length=32)
    group: str | None = Field(default=None, max_length=32)
    bucket: Literal["auto", "minute", "hour", "day", "week", "month"] = "auto"
    split: str | None = Field(default=None, max_length=32)
    hours: int | None = Field(default=720, ge=1, le=24 * 366 * 10)
    filters: dict[str, list[str]] = Field(default_factory=dict, max_length=8)
    user_id: uuid.UUID | None = None
    limit: int = Field(default=12, ge=1, le=100)
    compare: bool = False


class Point(BaseModel):
    key: str
    series: str | None = None
    value: float


class Result(BaseModel):
    unit: str
    rows: list[Point] = Field(default_factory=list)
    total: float | None = None
    previous: float | None = None
    bucket: str | None = None


def auto_bucket(hours: int | None) -> Bucket:
    if hours is None:
        return "month"
    if hours <= 6:
        return "minute"
    if hours <= 48:
        return "hour"
    if hours <= 24 * 92:
        return "day"
    if hours <= 24 * 400:
        return "week"
    return "month"


def _ctx(session: AsyncSession, tz: str, hours: int | None, source: Source) -> Ctx:
    try:
        zone = ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - een onbekende tijdzone: dan UTC
        zone, tz = ZoneInfo("UTC"), "UTC"
    offset = zone.utcoffset(datetime.now()) or timedelta()
    res = "m" if hours is not None and hours <= RAW_HOURS else "h"
    return Ctx(dbdialect.name_of(session), tz, int(offset.total_seconds() // 60), res)


def check(q: Query, user: User) -> Source:
    """De bron, maat en indelingen bestaan en de gebruiker mag de bron zien."""
    source = sources.SOURCES.get(q.source)
    if source is None:
        raise fail(422, "insights_source_unknown", "Onbekende bron", source=q.source)
    if source.admin and user.role != "admin":
        raise fail(403, "insights_admin_only", "Alleen voor de beheerder", source=q.source)
    if source.measure(q.measure) is None:
        raise fail(422, "insights_measure_unknown", "Onbekende maat", measure=q.measure)
    for key in (q.group, q.split, *q.filters):
        if key is not None and key != "time" and source.dim(key) is None:
            raise fail(422, "insights_dim_unknown", "Onbekende indeling", dim=key)
    if q.split is not None and q.group != "time":
        raise fail(422, "insights_split_needs_time", "Een tweede indeling kan alleen per tijd")
    if q.hours is None and not source.all_time:
        raise fail(422, "insights_period_needed", "Kies een periode voor deze bron")
    return source


def _base(
    source: Source, ctx: Ctx, q: Query, user: User, since: datetime | None, until: datetime
) -> list[Any]:
    """De voorwaarden: bron, maat, eigenaar, periode en filters."""
    measure = source.measure(q.measure)
    assert measure is not None
    where: list[Any] = [w(ctx) for w in source.where]
    if measure.where is not None:
        where.append(measure.where(ctx))
    if source.owner is not None:
        if user.role != "admin":
            where.append(source.owner(ctx) == user.id)
        elif q.user_id is not None:
            where.append(source.owner(ctx) == q.user_id)
    col = source.time(ctx)
    if since is not None:
        where.extend((col >= since, col < until))
    for key, values in q.filters.items():
        dim = source.dim(key)
        if dim is not None and values:
            where.append(dim.expr(ctx).in_(values[:50]))
    return where


def _value(v: Any) -> float:
    try:
        return round(float(v or 0), 4)
    except (TypeError, ValueError):
        return 0.0


async def _total(
    session: AsyncSession, source: Source, ctx: Ctx, where: list[Any], agg: Any
) -> float:
    stmt = select(agg).select_from(source.table).where(*where)
    return _value(await session.scalar(stmt))


async def run(
    session: AsyncSession, q: Query, user: User, tz: str, settings: Settings | None = None
) -> Result:
    if q.source.startswith(datasets.PREFIX):
        if settings is None:
            raise fail(422, "insights_source_unknown", "Onbekende bron", source=q.source)
        table = await datasets.load(session, settings, user, q.source)
        return Result(**datasets.run(table, q, datasets.now_local(tz), auto_bucket))
    source = check(q, user)
    measure = source.measure(q.measure)
    assert measure is not None
    ctx = _ctx(session, tz, q.hours, source)
    now = datetime.now(UTC)
    since = now - timedelta(hours=q.hours) if q.hours is not None else None
    where = _base(source, ctx, q, user, since, now)
    agg = measure.expr(ctx).label("v")
    result = Result(unit=measure.unit)

    if q.group is None:
        result.total = await _total(session, source, ctx, where, agg)
    elif q.group == "time":
        unit: Bucket = auto_bucket(q.hours) if q.bucket == "auto" else q.bucket
        if source.key == "systeem" and ctx.res == "h" and unit == "minute":
            unit = "hour"
        result.bucket = unit
        key = sources.bucket(ctx, source.time(ctx), unit).label("k")
        cols: list[Any] = [key]
        group: list[Any] = [key]
        if q.split is not None:
            split_dim = source.dim(q.split)
            assert split_dim is not None
            series = split_dim.expr(ctx).label("s")
            top = (
                select(series)
                .select_from(source.table)
                .where(*where)
                .group_by(series)
                .order_by(desc(measure.expr(ctx)))
                .limit(SPLIT_MAX)
            )
            names = [r for r in (await session.scalars(top)).all()]
            where = [*where, split_dim.expr(ctx).in_(names)]
            cols.append(series)
            group.append(series)
        stmt = (
            select(*cols, agg)
            .select_from(source.table)
            .where(*where)
            .group_by(*group)
            .order_by(key)
            .limit(ROWS_MAX)
        )
        for row in (await session.execute(stmt)).all():
            result.rows.append(
                Point(
                    key=str(row.k),
                    series=None if q.split is None else str(row.s if row.s is not None else ""),
                    value=_value(row.v),
                )
            )
        result.total = await _total(session, source, ctx, where, measure.expr(ctx))
    else:
        dim = source.dim(q.group)
        assert dim is not None
        key = dim.expr(ctx).label("k")
        stmt = (
            select(key, agg)
            .select_from(source.table)
            .where(*where)
            .group_by(key)
            .order_by(desc("v"))
            .limit(q.limit)
        )
        for row in (await session.execute(stmt)).all():
            result.rows.append(Point(key="" if row.k is None else str(row.k), value=_value(row.v)))
        result.total = await _total(session, source, ctx, where, measure.expr(ctx))

    if q.compare and since is not None:
        before = _base(source, ctx, q, user, since - timedelta(hours=q.hours or 0), since)
        result.previous = await _total(session, source, ctx, before, measure.expr(ctx))
    return result


# --- Cache ---------------------------------------------------------------------------------

_cache: dict[str, tuple[float, Result]] = {}


def _key(q: Query, user: User) -> str:
    return f"{user.id}|{user.role}|{json.dumps(q.model_dump(mode='json'), sort_keys=True)}"


async def cached(
    session: AsyncSession, q: Query, user: User, tz: str, settings: Settings | None = None
) -> Result:
    key = _key(q, user)
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < CACHE_S:
        return hit[1]
    try:
        result = await asyncio.wait_for(run(session, q, user, tz, settings), TIMEOUT_S)
    except TimeoutError:
        raise fail(504, "insights_timeout", "Deze vraag duurde te lang") from None
    if len(_cache) >= CACHE_MAX:
        for old in sorted(_cache, key=lambda k: _cache[k][0])[: CACHE_MAX // 4]:
            _cache.pop(old, None)
    _cache[key] = (now, result)
    return result


def clear_cache() -> None:
    _cache.clear()
