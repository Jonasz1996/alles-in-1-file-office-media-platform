"""Uitrusting van Sport: schoenen, een fiets, ski's, ... met een kilometerteller (zoals FitTrackee
en Strava). De routes staan in app/routers/sport_gear.py.

- Het totaal van een stuk = start_distance (wat er al op stond) + de afstand van alle gekoppelde
  activiteiten; ook de tijd, het aantal en de laatste keer.
- Standaard per sport: een nieuwe activiteit (import of zelf ingevoerd) van een sport in
  default_sports krijgt vanzelf de actieve stukken met die sport.
- Waarschuwing: met alert_distance (bijvoorbeeld 700 km voor loopschoenen) komt er één melding in
  het belletje als het totaal erover gaat (alerted_at); wie de grens verhoogt, krijgt een nieuwe.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import notify
from app.models import SportActivity, SportActivityGear, SportGear

# De soorten (FitTrackee: Shoes, Bike, Bike Trainer, Kayak_Boat, Skis, Snowshoes, Racket, Board,
# Paddle, Skates; plus "other")
KINDS = ("shoes", "bike", "trainer", "boat", "skis", "snowshoes", "racket", "board", "paddle",
         "skates", "other")  # fmt: skip


@dataclass
class Totals:
    count: int = 0
    distance: float = 0.0
    moving: float = 0.0
    last: date | None = None


async def totals(session: AsyncSession, gear_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Totals]:
    ids = list(gear_ids)
    out = {i: Totals() for i in ids}
    if not ids:
        return out
    A, L = SportActivity, SportActivityGear
    rows = await session.execute(
        select(L.gear_id, func.count(), func.sum(A.distance), func.sum(A.moving), func.max(A.day))
        .join(A, A.id == L.activity_id)
        .where(L.gear_id.in_(ids))
        .group_by(L.gear_id)
    )
    for gid, count, dist, moving, last in rows:
        out[gid] = Totals(count=count, distance=dist or 0.0, moving=moving or 0.0, last=last)
    return out


async def of_activities(
    session: AsyncSession, activity_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[SportGear]]:
    """De uitrusting per activiteit (op naam)."""
    ids = list(activity_ids)
    out: dict[uuid.UUID, list[SportGear]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = await session.execute(
        select(SportActivityGear.activity_id, SportGear)
        .join(SportGear, SportGear.id == SportActivityGear.gear_id)
        .where(SportActivityGear.activity_id.in_(ids))
        .order_by(SportGear.name)
    )
    for aid, g in rows:
        out[aid].append(g)
    return out


async def set_for(
    session: AsyncSession, owner: uuid.UUID, activity_id: uuid.UUID, gear_ids: Iterable[uuid.UUID]
) -> list[uuid.UUID]:
    """De uitrusting van een activiteit vervangen; alleen eigen stukken (de rest valt weg). Geeft
    de stukken die erbij kwamen (voor de waarschuwing)."""
    wanted = set(gear_ids)
    own = set(
        await session.scalars(
            select(SportGear.id).where(SportGear.owner_id == owner, SportGear.id.in_(wanted))
        )
    ) if wanted else set()  # fmt: skip
    have = set(
        await session.scalars(
            select(SportActivityGear.gear_id).where(SportActivityGear.activity_id == activity_id)
        )
    )
    gone = have - own
    if gone:
        await session.execute(
            delete(SportActivityGear).where(
                SportActivityGear.activity_id == activity_id,
                SportActivityGear.gear_id.in_(gone),
            )
        )
    new = own - have
    for gid in new:
        session.add(SportActivityGear(activity_id=activity_id, gear_id=gid))
    return list(new)


async def defaults(session: AsyncSession, row: SportActivity) -> list[uuid.UUID]:
    """De actieve stukken met de sport van de activiteit als standaard."""
    out = []
    for g in await session.scalars(
        select(SportGear).where(SportGear.owner_id == row.owner_id, SportGear.active.is_(True))
    ):
        if row.sport in (g.default_sports or []):
            out.append(g.id)
    return out


async def attach_defaults(session: AsyncSession, row: SportActivity) -> None:
    """Na een nieuwe activiteit (al bewaard): de standaarduitrusting erbij, en waarschuwen."""
    ids = await defaults(session, row)
    if not ids:
        return
    for gid in ids:
        session.add(SportActivityGear(activity_id=row.id, gear_id=gid))
    await session.commit()
    await check_alerts(session, row.owner_id, ids)


async def check_alerts(
    session: AsyncSession, owner: uuid.UUID, gear_ids: Iterable[uuid.UUID]
) -> None:
    """Eén melding per stuk dat over zijn grens ging (en nog niet gemeld was)."""
    ids = list(gear_ids)
    if not ids:
        return
    rows = list(
        await session.scalars(
            select(SportGear).where(
                SportGear.id.in_(ids),
                SportGear.alert_distance.is_not(None),
                SportGear.alerted_at.is_(None),
            )
        )
    )
    if not rows:
        return
    tot = await totals(session, [g.id for g in rows])
    hit = []
    for g in rows:
        total = (g.start_distance or 0.0) + tot[g.id].distance
        if g.alert_distance is not None and total >= g.alert_distance:
            g.alerted_at = datetime.now(UTC)
            hit.append((g, total))
    if not hit:
        return
    await session.commit()
    for g, total in hit:
        await notify.add(
            session,
            [owner],
            "gear",
            {"name": g.name, "km": round(total / 1000), "limit": round(g.alert_distance / 1000)},
            "/sport/uitrusting",
        )
