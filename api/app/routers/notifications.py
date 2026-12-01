"""Meldingen voor de web-app (BACKLOG punt 7; app/notify.py).

GET    /api/v1/notifications              → NotificationsOut (nieuwste eerst, max. 50; unread)
POST   /api/v1/notifications/read         → 204; {"ids": [...]} of {"all": true}
DELETE /api/v1/notifications/{id}         → 204

GET kijkt ook of je opslag bijna vol is (notify.quota): zo komt die melding zonder dat een
upload hoeft te wachten.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from app import notify
from app.db import Session
from app.errors import fail
from app.models import Notification
from app.routers.auth import used_bytes
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/notifications", tags=["meldingen"])
PAGE = 50


class NotificationOut(BaseModel):
    id: uuid.UUID
    at: datetime
    kind: str
    params: dict[str, Any]
    link: str | None
    read: bool


class NotificationsOut(BaseModel):
    items: list[NotificationOut]
    unread: int


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=PAGE)
    all: bool = False


@router.get("", response_model=NotificationsOut)
async def notifications(user: CurrentUser, session: Session) -> NotificationsOut:
    user_id, quota = user.id, user.quota_bytes
    if quota:
        left = quota - await used_bytes(session, user_id)
        await session.commit()  # geen open leestransactie terwijl notify.add schrijft
        await notify.quota(session, user_id, quota, left)
    rows = await session.scalars(
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.at.desc(), Notification.id.desc())
        .limit(PAGE)
    )
    unread = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )
    return NotificationsOut(
        items=[
            NotificationOut(
                id=n.id,
                at=n.at,
                kind=n.kind,
                params=n.params or {},
                link=n.link,
                read=n.read_at is not None,
            )
            for n in rows
        ],
        unread=int(unread or 0),
    )


@router.post("/read", status_code=204)
async def mark_read(body: ReadIn, user: CurrentUser, session: Session) -> Response:
    if not body.all and not body.ids:
        raise fail(422, "invalid_input", "Geef ids of all", field="ids")
    query = (
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    if not body.all:
        query = query.where(Notification.id.in_(body.ids))
    await session.execute(query)
    await session.commit()
    return Response(status_code=204)


@router.delete("/{notification_id}", status_code=204)
async def remove(notification_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    result = await session.execute(
        delete(Notification).where(
            Notification.id == notification_id, Notification.user_id == user.id
        )
    )
    if not result.rowcount:
        raise fail(404, "not_found", "Niet gevonden")
    await session.commit()
    return Response(status_code=204)
