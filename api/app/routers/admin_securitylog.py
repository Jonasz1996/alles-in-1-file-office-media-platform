"""Het beveiligingslog voor de beheerder (BACKLOG punt 2; app/securitylog.py).

GET /api/v1/admin/security/events?kind=&user_id=&before=   → EventsOut (nieuwste eerst, 100 per
                                                            pagina; before = cursor)
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app import securitylog
from app.db import Session
from app.errors import fail
from app.models import SecurityEvent, User
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/security", tags=["beheer"])
PAGE = 100


class EventOut(BaseModel):
    id: uuid.UUID
    at: datetime
    kind: str
    user_id: uuid.UUID | None
    user_name: str | None
    actor_name: str | None
    email: str | None
    ip: str | None
    detail: str | None


class EventsOut(BaseModel):
    events: list[EventOut]
    # Voor de volgende pagina: ?before=<dit>
    next: datetime | None
    kinds: list[str]


@router.get("/events", response_model=EventsOut)
async def events(
    admin: AdminUser,
    session: Session,
    kind: Annotated[str | None, Query(max_length=32)] = None,
    user_id: uuid.UUID | None = None,
    before: datetime | None = None,
) -> EventsOut:
    if kind is not None and kind not in securitylog.KINDS:
        raise fail(422, "invalid_input", "Onbekende soort", field="kind")
    query = select(SecurityEvent).order_by(SecurityEvent.at.desc(), SecurityEvent.id.desc())
    if kind is not None:
        query = query.where(SecurityEvent.kind == kind)
    if user_id is not None:
        query = query.where(SecurityEvent.user_id == user_id)
    if before is not None:
        query = query.where(SecurityEvent.at < before)
    rows = list(await session.scalars(query.limit(PAGE + 1)))
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    ids = {r.user_id for r in rows if r.user_id} | {r.actor_id for r in rows if r.actor_id}
    names = (
        dict(
            (
                await session.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
            ).all()
        )
        if ids
        else {}
    )
    return EventsOut(
        events=[
            EventOut(
                id=r.id,
                at=r.at,
                kind=r.kind,
                user_id=r.user_id,
                user_name=names.get(r.user_id) if r.user_id else None,
                actor_name=names.get(r.actor_id) if r.actor_id else None,
                email=r.email,
                ip=r.ip,
                detail=r.detail,
            )
            for r in rows
        ],
        next=rows[-1].at if more and rows else None,
        kinds=list(securitylog.KINDS),
    )
