"""Sport → Uitrusting (plugin sport): schoenen, een fiets, ... met een kilometerteller
(app/sport/gear.py). Alleen eigen uitrusting; een gast heeft er geen (403 guest).

GET    /sport/gear             de uitrusting met totalen (afstand, tijd, aantal, laatste keer)
POST   /sport/gear             {name, kind, notes?, active?, start_distance?, alert_distance?,
                               default_sports?}
PATCH  /sport/gear/{id}        dezelfde velden; een hogere grens geeft opnieuw een melding
DELETE /sport/gear/{id}        het stuk weg (van de activiteiten ook; die zelf blijven)

De uitrusting van één activiteit wijzig je met PATCH /sport/activities/{id} {gear: [ids]}.
Fouten: 403 guest; 404 not_found; 422 invalid_input.
"""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select

from app import errors
from app.db import Session
from app.models import SportActivityGear, SportGear
from app.routers.photos import owner_only
from app.routers.sport import Sport
from app.security import CurrentUser
from app.sport import gear

router = APIRouter(prefix="/api/v1/sport/gear", tags=["sport"])
NOT_FOUND = {"message": "Uitrusting niet gevonden", "code": "not_found"}


class GearOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    notes: str
    active: bool
    start_distance: float
    alert_distance: float | None
    default_sports: list[str]
    # Totaal = start_distance + de activiteiten
    distance: float
    moving: float
    count: int
    last: date | None
    over: bool


class GearIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="other", max_length=16)
    notes: str = Field(default="", max_length=5000)
    active: bool = True
    start_distance: float = Field(default=0.0, ge=0, le=1_000_000_000)
    alert_distance: float | None = Field(default=None, gt=0, le=1_000_000_000)
    default_sports: list[Sport] = Field(default_factory=list, max_length=40)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in gear.KINDS:
            raise ValueError("onbekende soort")
        return v


class GearPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: str | None = Field(default=None, max_length=16)
    notes: str | None = Field(default=None, max_length=5000)
    active: bool | None = None
    start_distance: float | None = Field(default=None, ge=0, le=1_000_000_000)
    alert_distance: float | None = Field(default=None, gt=0, le=1_000_000_000)
    default_sports: list[Sport] | None = Field(default=None, max_length=40)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str | None) -> str | None:
        if v is not None and v not in gear.KINDS:
            raise ValueError("onbekende soort")
        return v


def out(g: SportGear, t: gear.Totals) -> GearOut:
    total = (g.start_distance or 0.0) + t.distance
    return GearOut(
        id=g.id,
        name=g.name,
        kind=g.kind,
        notes=g.notes,
        active=g.active,
        start_distance=g.start_distance or 0.0,
        alert_distance=g.alert_distance,
        default_sports=list(g.default_sports or []),
        distance=total,
        moving=t.moving,
        count=t.count,
        last=t.last,
        over=g.alert_distance is not None and total >= g.alert_distance,
    )


async def _own(session, user, gear_id: uuid.UUID) -> SportGear:
    g = await session.get(SportGear, gear_id)
    if g is None or g.owner_id != user.id:
        raise errors.fail(404, **NOT_FOUND)
    return g


@router.get("")
async def list_gear(user: CurrentUser, session: Session) -> list[GearOut]:
    """Actief eerst, dan op naam."""
    owner_only(user)
    rows = list(
        await session.scalars(
            select(SportGear)
            .where(SportGear.owner_id == user.id)
            .order_by(SportGear.active.desc(), SportGear.name)
        )
    )
    tot = await gear.totals(session, [g.id for g in rows])
    return [out(g, tot[g.id]) for g in rows]


@router.post("", status_code=201)
async def add_gear(body: GearIn, user: CurrentUser, session: Session) -> GearOut:
    owner_only(user)
    g = SportGear(
        owner_id=user.id,
        name=body.name.strip(),
        kind=body.kind,
        notes=body.notes,
        active=body.active,
        start_distance=body.start_distance,
        alert_distance=body.alert_distance,
        default_sports=list(dict.fromkeys(body.default_sports)),
    )
    session.add(g)
    await session.commit()
    return out(g, gear.Totals())


@router.patch("/{gear_id}")
async def patch_gear(
    gear_id: uuid.UUID, body: GearPatch, user: CurrentUser, session: Session
) -> GearOut:
    owner_only(user)
    g = await _own(session, user, gear_id)
    sent = body.model_fields_set
    if body.name is not None:
        g.name = body.name.strip() or g.name
    if body.kind is not None:
        g.kind = body.kind
    if body.notes is not None:
        g.notes = body.notes
    if body.active is not None:
        g.active = body.active
    if body.start_distance is not None:
        g.start_distance = body.start_distance
    if "alert_distance" in sent and body.alert_distance != g.alert_distance:
        g.alert_distance = body.alert_distance
        # Een nieuwe (of geen) grens: opnieuw waarschuwen als hij overschreden wordt
        g.alerted_at = None
    if body.default_sports is not None:
        g.default_sports = list(dict.fromkeys(body.default_sports))
    await session.commit()
    await gear.check_alerts(session, user.id, [g.id])
    await session.refresh(g)
    tot = await gear.totals(session, [g.id])
    return out(g, tot[g.id])


@router.delete("/{gear_id}", status_code=204)
async def delete_gear(gear_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    owner_only(user)
    g = await _own(session, user, gear_id)
    await session.execute(delete(SportActivityGear).where(SportActivityGear.gear_id == g.id))
    await session.delete(g)
    await session.commit()
