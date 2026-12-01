"""NAS-sync op /beheer → Opslag (app/nassync.py): aan of uit, hoe vaak, en per gebruiker de map
op de NAS en hoe de laatste ronde ging.

GET  /api/v1/admin/nas                      → NasView (available: PLATFORM_NAS_DIR is gezet)
PUT  /api/v1/admin/nas                      NasSettings → NasView
PUT  /api/v1/admin/nas/users/{user_id}      NasUserIn → NasView (aan, uit, andere map)
POST /api/v1/admin/nas/users/{user_id}/confirm → 204: de volgende ronde mag wat de
     veiligheidsstop tegenhield toch doen (één keer)
POST /api/v1/admin/nas/run                  → 204: nu een ronde

Zonder PLATFORM_NAS_DIR geeft alles behalve GET 409 nas_off.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app import nassync
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import NasEntry, NasUser, Setting, User
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/nas", tags=["beheer"])
Conf = Annotated[Settings, Depends(get_settings)]


class NasSettings(BaseModel):
    enabled: bool = False
    every_min: int = Field(default=nassync.EVERY_MIN, ge=1, le=1440)


class NasUserOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    email: str
    folder: str | None  # None: deze gebruiker wordt niet gesynct
    enabled: bool
    last_run_at: datetime | None = None
    last_ok_at: datetime | None = None
    last_error: str | None = None
    held: str | None = None
    stats: dict[str, Any] | None = None


class NasView(NasSettings):
    available: bool
    dir: str | None
    users: list[NasUserOut]


class NasUserIn(BaseModel):
    enabled: bool
    folder: str | None = Field(default=None, max_length=255)


def _need(settings: Settings) -> None:
    if settings.nas_dir is None:
        raise fail(409, "nas_off", "Er is geen NAS ingesteld (PLATFORM_NAS_DIR)")


async def _view(session, settings: Settings) -> NasView:
    c = await nassync.conf(session)
    rows = {r.user_id: r for r in await session.scalars(select(NasUser))}
    users = (await session.scalars(select(User).order_by(User.display_name))).all()
    out = []
    for u in users:
        if u.role == "guest":
            continue
        r = rows.get(u.id)
        out.append(
            NasUserOut(
                user_id=u.id,
                display_name=u.display_name,
                email=u.email,
                folder=r.folder if r else None,
                enabled=bool(r and r.enabled),
                last_run_at=r.last_run_at if r else None,
                last_ok_at=r.last_ok_at if r else None,
                last_error=r.last_error if r else None,
                held=r.held if r else None,
                stats=r.stats if r else None,
            )
        )
    return NasView(
        enabled=c["enabled"],
        every_min=c["every_min"],
        available=settings.nas_dir is not None,
        dir=str(settings.nas_dir) if settings.nas_dir else None,
        users=out,
    )


@router.get("", response_model=NasView)
async def view(_: AdminUser, session: Session, settings: Conf):
    return await _view(session, settings)


@router.put("", response_model=NasView)
async def save(body: NasSettings, _: AdminUser, session: Session, settings: Conf):
    _need(settings)
    row = await session.get(Setting, nassync.KEY)
    value = body.model_dump()
    if row is None:
        session.add(Setting(key=nassync.KEY, value=value))
    else:
        row.value = value
    await session.commit()
    nassync.kick()
    return await _view(session, settings)


@router.put("/users/{user_id}", response_model=NasView)
async def user_save(
    user_id: uuid.UUID, body: NasUserIn, _: AdminUser, session: Session, settings: Conf
):
    _need(settings)
    user = await session.get(User, user_id)
    if user is None:
        raise fail(404, "not_found", "Gebruiker niet gevonden")
    try:
        folder = nassync.check_folder(body.folder or nassync.default_folder(user))
    except ValueError:
        raise fail(422, "invalid_input", "Ongeldige mapnaam", field="folder") from None
    taken = await session.scalar(
        select(NasUser.user_id).where(NasUser.folder == folder, NasUser.user_id != user_id)
    )
    if taken is not None:
        raise fail(409, "nas_folder_taken", "Die map op de NAS is al van iemand anders")
    row = await session.get(NasUser, user_id)
    if row is None:
        session.add(NasUser(user_id=user_id, folder=folder, enabled=body.enabled))
    else:
        if row.folder != folder:
            # Een andere map: de vorige toestand geldt daar niet; opnieuw beginnen
            await session.execute(delete(NasEntry).where(NasEntry.user_id == user_id))
            row.held = None
        row.folder, row.enabled = folder, body.enabled
    await session.commit()
    nassync.kick()
    return await _view(session, settings)


@router.post("/users/{user_id}/confirm", status_code=204)
async def confirm(user_id: uuid.UUID, _: AdminUser, session: Session, settings: Conf):
    _need(settings)
    row = await session.get(NasUser, user_id)
    if row is None:
        raise fail(404, "not_found", "Deze gebruiker wordt niet gesynct")
    row.confirm = True
    await session.commit()
    nassync.kick()
    return Response(status_code=204)


@router.post("/run", status_code=204)
async def run(_: AdminUser, settings: Conf):
    _need(settings)
    nassync.kick()
    return Response(status_code=204)
