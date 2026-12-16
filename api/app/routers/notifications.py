"""Meldingen voor de web-app (BACKLOG punt 7; app/notify.py).

GET    /api/v1/notifications              → NotificationsOut (nieuwste eerst, max. 50; unread)
POST   /api/v1/notifications/read         → 204; {"ids": [...]} of {"all": true}
DELETE /api/v1/notifications/{id}         → 204

GET kijkt ook of je opslag bijna vol is (notify.quota): zo komt die melding zonder dat een
upload hoeft te wachten. Voor een beheerder kijkt GET ook naar de datadisk van deze node
(notify.disk, BACKLOG punt 16): meer dan cluster.DISK_FULL % vol geeft één melding per dag.
"""

from __future__ import annotations

import asyncio
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from app import notify, vertaal
from app.cluster import DISK_FULL
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import Notification
from app.routers.auth import used_bytes
from app.security import CurrentUser

router = APIRouter(
    prefix="/api/v1/notifications", tags=["meldingen"], dependencies=[Depends(vertaal.taal)]
)


def _params(params: dict[str, Any]) -> dict[str, Any]:
    """De reden van een melding (een mislukte taak, download …) in de taal van de app."""
    if isinstance(params.get("reason"), str):
        return {**params, "reason": vertaal.here(params["reason"])}
    return params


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


def disk_usage(path: Path) -> tuple[int, int]:
    """(gebruikt, totaal) van de schijf onder path; los, zodat tests hem kunnen vervangen."""
    found = shutil.disk_usage(path)
    return found.used, found.total


_backups_forgotten = False


async def _forget_backups_once(session) -> None:
    """Geslaagde reservekopieën zijn stil sinds testronde 13/12 (cli.tell_backup), maar de oude
    meldingen verdwenen pas bij de volgende geslaagde kopie: na de update toonde het dashboard nog
    "Reservekopie van de database gelukt ×27" (online-test 13/12). Eén keer per proces opruimen."""
    global _backups_forgotten
    if _backups_forgotten:
        return
    _backups_forgotten = True
    await session.commit()  # geen open leestransactie terwijl forget_kind schrijft
    await notify.forget_kind(session, "backup", lambda p: p.get("state") != "failed")


@router.get("", response_model=NotificationsOut)
async def notifications(
    user: CurrentUser, session: Session, settings: Annotated[Settings, Depends(get_settings)]
) -> NotificationsOut:
    user_id, quota, admin = user.id, user.quota_bytes, user.role == "admin"
    if quota:
        left = quota - await used_bytes(session, user_id)
        await session.commit()  # geen open leestransactie terwijl notify.add schrijft
        await notify.quota(session, user_id, quota, left)
    if admin:
        try:
            found = await asyncio.to_thread(disk_usage, settings.data_dir)
        except OSError:
            found = None
        if found is not None:
            await session.commit()
            used, total = found
            await notify.disk(session, user_id, settings.node_name, used, total, DISK_FULL)
    await _forget_backups_once(session)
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
                params=_params(n.params or {}),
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
