"""Afvalkalender (plugin afvalkalender, app/afval.py): postcode en straat zoeken bij
recycleapp.be en een adres als agenda-abonnement toevoegen. Wijzigen (naam, kleur, interval),
verversen en opzeggen gaat zoals bij elk abonnement (/api/v1/agenda/collections/…)."""

from __future__ import annotations

import contextlib
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import afval, db, subscriptions
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import DavCollection
from app.routers import caldav
from app.routers.agenda import COLOR, CollectionOut, Minutes, _out, refuse_twice
from app.security import CurrentUser

log = logging.getLogger("platform.agenda")
router = APIRouter(prefix="/api/v1/afval", tags=["afvalkalender"])
Config = Annotated[Settings, Depends(get_settings)]
DEFAULT_COLOR = "#2e7d32"
DEFAULT_MINUTES = 24 * 60


class Zipcode(BaseModel):
    id: str
    code: str
    name: str


class Street(BaseModel):
    id: str
    name: str
    # De postcode-regel (deelgemeente) waar de straat bij hoort
    zipcode_id: str
    city: str = ""


class AfvalIn(BaseModel):
    zipcode_id: str = Field(min_length=1, max_length=200)
    street_id: str = Field(min_length=1, max_length=500)
    house_number: str = Field(min_length=1, max_length=20)
    name: str | None = Field(default=None, max_length=200)
    color: str | None = Field(default=None, pattern=COLOR)
    refresh_minutes: Minutes | None = None


def _bad_gateway(exc: subscriptions.SubscribeError):
    return fail(502, "afval_bron", str(exc))


@router.get("/postcodes", response_model=list[Zipcode])
async def postcodes(
    user: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=60)]
) -> list[Zipcode]:
    try:
        return [Zipcode(**z) for z in await afval.zipcodes(q)]
    except subscriptions.SubscribeError as exc:
        raise _bad_gateway(exc) from exc


@router.get("/straten", response_model=list[Street])
async def straten(
    user: CurrentUser,
    postcode: Annotated[str, Query(min_length=4, max_length=10)],
    q: Annotated[str, Query(min_length=2, max_length=100)],
) -> list[Street]:
    """Straten in alle deelgemeenten van de postcode (bv. 9506), met hun postcode-regel."""
    try:
        return [Street(**s) for s in await afval.streets_in(postcode, q)]
    except subscriptions.SubscribeError as exc:
        raise _bad_gateway(exc) from exc


@router.post("", status_code=201, response_model=CollectionOut)
async def add(
    body: AfvalIn, user: CurrentUser, session: Session, settings: Config
) -> CollectionOut:
    """Het adres als abonnement (standaard één keer per dag ververst); meteen opgehaald. Kent
    recycleapp.be het adres niet, dan 422 en wordt er niets bewaard."""
    count = await session.scalar(
        select(func.count())
        .select_from(DavCollection)
        .where(DavCollection.owner_id == user.id, DavCollection.source_url.is_not(None))
    )
    if (count or 0) >= subscriptions.PER_USER:
        limit = subscriptions.PER_USER
        raise fail(422, "too_many", f"Hooguit {limit} abonnementen", max=limit)
    number = body.house_number.strip()
    url = afval.make_url(body.zipcode_id.strip(), body.street_id.strip(), number)
    await refuse_twice(session, user, url, "house_number")
    await caldav.collections(session, user, "calendar")
    c = DavCollection(
        owner_id=user.id,
        kind="calendar",
        slug=f"afval-{uuid.uuid4().hex[:12]}",
        name=((body.name or "").strip() or "Afvalkalender")[:200],
        color=body.color or DEFAULT_COLOR,
        components="VEVENT",
        seq=0,
        source_url=url,
        refresh_minutes=body.refresh_minutes or DEFAULT_MINUTES,
    )
    session.add(c)
    await session.commit()
    try:
        items = await subscriptions.refresh(session, settings, c)
    except subscriptions.SubscribeError as exc:
        await _forget(session, c)
        raise fail(422, "agenda_subscribe_failed", str(exc), field="house_number") from exc
    except Exception as exc:
        if db.unavailable(exc):
            # De database viel even weg (Jonas 8-12: de DB-VIP weigerde even): 503 met een
            # duidelijke melding (errors.database_down); het halve abonnement weg als dat lukt
            with contextlib.suppress(Exception):
                await _forget(session, c)
            raise
        # Iets onverwachts (Jonas 8-12 kreeg "Fout 500"): in het log met traceback, en de
        # reden in de web-app in plaats van een kale 500; er blijft niets half staan
        log.exception("Afvalkalender toevoegen mislukt (%s)", c.source_url)
        await _forget(session, c)
        reason = f"{type(exc).__name__}: {exc}"[:200]
        raise fail(
            422, "agenda_subscribe_failed", f"Toevoegen mislukt: {reason}", field="house_number"
        ) from exc
    return _out(c, items)


async def _forget(session, c: DavCollection) -> None:
    await session.rollback()
    still = await session.get(DavCollection, c.id)
    if still is not None:
        await session.delete(still)
        await session.commit()
