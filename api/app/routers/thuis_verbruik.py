"""Thuis → Verbruik (plugin thuis-verbruik, app/thuis/verbruik.py, docs/thuis.md): de P1-meter
en andere meters uit Home Assistant.

    GET  /api/v1/thuis/verbruik/entiteiten             → {items} (sensoren van HA die passen)
    GET  /api/v1/thuis/verbruik/overzicht?periode=dag|week|maand|jaar|uur&dagen=30
                                                       → {meters: [{id, title, soort, eenheid,
                                                          tarief, now, total, cost, series}]}
    POST /api/v1/thuis/verbruik/meters/{id}/nu          → {value} (nu lezen en bewaren)
    POST /api/v1/thuis/verbruik/meters/{id}/historiek   {dagen} → {added} (uit HA)
    /api/v1/thuis/verbruik/meters                      de meters zelf (crud.py)
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, store
from app.thuis import verbruik as V
from app.thuis.crud import Cfg, Me

router = APIRouter(prefix="/api/v1/thuis/verbruik", tags=["thuis"])


def _ha(e: V.HaError):
    return fail(502, "thuis_ha", str(e))


@router.get("/entiteiten")
async def entities(user: Me) -> dict[str, Any]:
    try:
        return {"items": await V.entities()}
    except V.HaError as e:
        raise _ha(e) from None


@router.get("/overzicht")
async def overview(
    user: Me,
    session: Session,
    settings: Cfg,
    periode: Literal["uur", "dag", "week", "maand", "jaar"] = "dag",
    dagen: int = 30,
) -> dict[str, Any]:
    tz = ZoneInfo(settings.timezone)
    dagen = max(1, min(dagen, 3660))
    since = store.now() - timedelta(days=dagen)
    out = []
    for m in await store.items(session, user.id, ("meter",), archived=False):
        d = m.data or {}
        soort = d.get("soort") or "teller"
        pts = await V.points_of(session, m.id, since)
        ser = V.series(pts, soort, periode, tz, since)
        total = round(sum(p["value"] for p in ser), 3) if soort in V.COUNTERS else None
        tarief = d.get("tarief")
        out.append(
            {
                "id": str(m.id),
                "title": m.title,
                "soort": soort,
                "eenheid": d.get("eenheid") or "",
                "entity_id": d.get("entity_id"),
                "tarief": tarief,
                "kleur": d.get("kleur"),
                "now": pts[-1][1] if pts else None,
                "now_at": pts[-1][0].isoformat() if pts else None,
                "total": total,
                "cost": round(total * float(tarief), 2) if total is not None and tarief else None,
                "series": ser,
            }
        )
    return {"meters": out, "periode": periode, "dagen": dagen}


async def _meter(session, user, item_id: uuid.UUID) -> HomeItem:
    try:
        return await store.own(session, user.id, item_id, ("meter",))
    except store.NotFound:
        raise crud.not_found() from None


class BackfillIn(BaseModel):
    dagen: int = Field(30, ge=1, le=V.MAX_BACKFILL_DAYS)


meters = APIRouter(prefix="/api/v1/thuis/verbruik/meters", tags=["thuis"])


@meters.post("/{item_id}/nu")
async def now(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    m = await _meter(session, user, item_id)
    try:
        value, unit = await V.state((m.data or {}).get("entity_id") or "")
    except V.HaError as e:
        raise _ha(e) from None
    if value is None:
        raise fail(422, "thuis_ha", "Deze sensor heeft nu geen getal")
    if unit and not (m.data or {}).get("eenheid"):
        m.data = {**(m.data or {}), "eenheid": unit}
    await V.sample(session, m, value)
    await session.commit()
    return {"value": value, "unit": unit}


@meters.post("/{item_id}/historiek")
async def history(
    item_id: uuid.UUID, body: BackfillIn, user: Me, session: Session
) -> dict[str, Any]:
    m = await _meter(session, user, item_id)
    try:
        return {"added": await V.backfill(session, m, body.dagen)}
    except V.HaError as e:
        raise _ha(e) from None


def meter_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    last = next((x for x in logs if x.kind == "stand"), None)
    return {"now": last.value if last else None, "readings": len(logs)}


meters = crud.build(
    "/api/v1/thuis/verbruik/meters", ("meter",), meter_summary, router=meters, log_limit=200
)
