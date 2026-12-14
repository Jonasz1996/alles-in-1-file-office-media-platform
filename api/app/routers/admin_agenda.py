"""Alle agenda-abonnementen voor de beheerder (BACKLOG punt 40): welke adressen de server elk
uur ophaalt, van wie, en of dat lukt. De fouten staan bovenaan.

GET    /api/v1/admin/agenda/subscriptions              → SubscriptionsOut (hoogstens LIMIT)
POST   /api/v1/admin/agenda/subscriptions/{id}/refresh → AdminSubscription: nu opnieuw ophalen
                                                         (met de rechten van de eigenaar); een
                                                         fout staat dan in refresh_error
POST   /api/v1/admin/agenda/subscriptions/cleanup      → {removed}: de mislukte pogingen weg
DELETE /api/v1/admin/agenda/subscriptions/{id}         → 204; het abonnement weg, zoals de
                                                         eigenaar het zelf kan opzeggen

Het adres staat er wel bij: de server haalt het op, dus de beheerder mag zien waarheen. Een bron
van een plugin (afval:recycleapp?… van de afvalkalender) krijgt `plugin`, zodat de web-app
"Afvalkalender (recycleapp.be)" kan tonen in plaats van het interne adres.

Mislukte pogingen (bugfixronde 1 van 8/12, Jonas zag in Beveiliging een abonnement met een fout
van recycleapp.be): een abonnement dat nooit iets ophaalde (geen source_hash, geen items) en een
fout heeft. Zo bleef er vóór 8-12 een half abonnement staan als het toevoegen van een
afvalkalender onverwacht mislukte. Opruimen gebeurt alleen met de knop (de beheerder kiest).
"""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from app import subscriptions as subs
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavObject, User
from app.routers.files import Utc, to_utc
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/agenda", tags=["beheer"])
Config = Annotated[Settings, Depends(get_settings)]
LIMIT = 1000
log = logging.getLogger("platform.agenda")


class AdminSubscription(BaseModel):
    id: uuid.UUID
    name: str
    url: str
    owner_name: str
    owner_email: str
    items: int
    refreshed_at: Utc | None
    refresh_error: str | None
    # Het schema van een bron van een plugin ("afval" = de afvalkalender), anders None
    plugin: str | None = None
    # Nooit iets opgehaald en een fout: een mislukte poging (kan weg met Opruimen)
    stale: bool = False


class SubscriptionsOut(BaseModel):
    subscriptions: list[AdminSubscription]
    # Hoeveel er een fout hebben (voor de kop)
    failing: int
    # Hoeveel mislukte pogingen er zijn (de knop Opruimen)
    stale: int = 0


def _items():
    return (
        select(func.count())
        .where(DavObject.collection_id == DavCollection.id, DavObject.deleted.is_(False))
        .correlate(DavCollection)
        .scalar_subquery()
    )


def is_stale(c: DavCollection, items: int) -> bool:
    """Nooit gelukt: geen inhoud ooit opgehaald (source_hash komt er bij het eerste gelukte
    ophalen), geen items en een fout."""
    return c.source_hash is None and not items and c.refresh_error is not None


def _row(c: DavCollection, owner_name: str, owner_email: str, items: int) -> AdminSubscription:
    url = c.source_url or ""
    return AdminSubscription(
        id=c.id,
        name=c.name,
        url=url,
        owner_name=owner_name,
        owner_email=owner_email,
        items=items,
        refreshed_at=to_utc(c.refreshed_at) if c.refreshed_at else None,
        refresh_error=c.refresh_error,
        plugin=subs.plugin_scheme(url),
        stale=is_stale(c, items),
    )


@router.get("/subscriptions", response_model=SubscriptionsOut)
async def subscriptions(admin: AdminUser, session: Session) -> SubscriptionsOut:
    rows = (
        await session.execute(
            select(DavCollection, User.display_name, User.email, _items())
            .join(User, User.id == DavCollection.owner_id)
            .where(DavCollection.source_url.is_not(None))
            .order_by(DavCollection.refresh_error.is_(None), DavCollection.name, DavCollection.id)
            .limit(LIMIT)
        )
    ).all()
    out = [_row(c, name, email, count or 0) for c, name, email, count in rows]
    return SubscriptionsOut(
        subscriptions=out,
        failing=sum(1 for s in out if s.refresh_error is not None),
        stale=sum(1 for s in out if s.stale),
    )


@router.post("/subscriptions/cleanup")
async def cleanup(admin: AdminUser, session: Session) -> dict[str, int]:
    """Alle mislukte pogingen weg (zie is_stale); de rest blijft staan."""
    rows = (
        await session.execute(
            select(DavCollection, _items()).where(
                DavCollection.source_url.is_not(None),
                DavCollection.source_hash.is_(None),
                DavCollection.refresh_error.is_not(None),
            )
        )
    ).all()
    gone = [c for c, count in rows if is_stale(c, count or 0)]
    for c in gone:
        await session.delete(c)
    await session.commit()
    if gone:
        # Zonder adressen of namen: een adres kan een sleutel bevatten
        log.info("Agenda: %d mislukte abonnementen opgeruimd door een beheerder", len(gone))
    return {"removed": len(gone)}


@router.post("/subscriptions/{collection_id}/refresh", response_model=AdminSubscription)
async def refresh(
    collection_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config
) -> AdminSubscription:
    """Nu opnieuw ophalen, met de rechten van de eigenaar (een adres in het eigen netwerk alleen
    als die beheerder is). Lukt het niet, dan staat de reden in refresh_error (geen fout)."""
    c = await session.get(DavCollection, collection_id)
    if c is None or c.source_url is None:
        raise fail(404, "not_found", "Dat abonnement bestaat niet")
    owner = await session.get(User, c.owner_id)
    try:
        await subs.refresh(
            session, settings, c, allow_lan=owner is not None and owner.role == "admin"
        )
    except subs.SubscribeError:
        pass  # de reden staat in c.refresh_error
    count = await session.scalar(
        select(func.count())
        .select_from(DavObject)
        .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
    )
    name, email = (owner.display_name, owner.email) if owner is not None else ("", "")
    return _row(c, name, email, count or 0)


@router.delete("/subscriptions/{collection_id}", status_code=204)
async def remove(collection_id: uuid.UUID, admin: AdminUser, session: Session) -> None:
    c = await session.get(DavCollection, collection_id)
    if c is None or c.source_url is None:
        raise fail(404, "not_found", "Dat abonnement bestaat niet")
    await session.delete(c)
    await session.commit()
