"""Alle agenda-abonnementen voor de beheerder (BACKLOG punt 40): welke adressen de server elk
uur ophaalt, van wie, en of dat lukt. De fouten staan bovenaan.

GET    /api/v1/admin/agenda/subscriptions        → SubscriptionsOut (hoogstens LIMIT)
DELETE /api/v1/admin/agenda/subscriptions/{id}   → 204; het abonnement weg, zoals de eigenaar
                                                   het zelf kan opzeggen

Het adres staat er wel bij: de server haalt het op, dus de beheerder mag zien waarheen.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavObject, User
from app.routers.files import Utc, to_utc
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/agenda", tags=["beheer"])
LIMIT = 1000


class AdminSubscription(BaseModel):
    id: uuid.UUID
    name: str
    url: str
    owner_name: str
    owner_email: str
    items: int
    refreshed_at: Utc | None
    refresh_error: str | None


class SubscriptionsOut(BaseModel):
    subscriptions: list[AdminSubscription]
    # Hoeveel er een fout hebben (voor de kop)
    failing: int


@router.get("/subscriptions", response_model=SubscriptionsOut)
async def subscriptions(admin: AdminUser, session: Session) -> SubscriptionsOut:
    items = (
        select(func.count())
        .where(DavObject.collection_id == DavCollection.id, DavObject.deleted.is_(False))
        .correlate(DavCollection)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(DavCollection, User.display_name, User.email, items)
            .join(User, User.id == DavCollection.owner_id)
            .where(DavCollection.source_url.is_not(None))
            .order_by(DavCollection.refresh_error.is_(None), DavCollection.name, DavCollection.id)
            .limit(LIMIT)
        )
    ).all()
    out = [
        AdminSubscription(
            id=c.id,
            name=c.name,
            url=c.source_url or "",
            owner_name=owner_name,
            owner_email=owner_email,
            items=count or 0,
            refreshed_at=to_utc(c.refreshed_at) if c.refreshed_at else None,
            refresh_error=c.refresh_error,
        )
        for c, owner_name, owner_email, count in rows
    ]
    return SubscriptionsOut(
        subscriptions=out, failing=sum(1 for s in out if s.refresh_error is not None)
    )


@router.delete("/subscriptions/{collection_id}", status_code=204)
async def remove(collection_id: uuid.UUID, admin: AdminUser, session: Session) -> None:
    c = await session.get(DavCollection, collection_id)
    if c is None or c.source_url is None:
        raise fail(404, "not_found", "Dat abonnement bestaat niet")
    await session.delete(c)
    await session.commit()
