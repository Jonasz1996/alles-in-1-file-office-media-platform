"""Beheer → NAS-toegang (plugin "nas", docs/nas-protocollen.md): per gebruiker en per protocol
geen toegang, lezen, of lezen en schrijven, en hoe je verbindt.

GET /api/v1/admin/nas-access             → NasAccessOut
PUT /api/v1/admin/nas-access/{user_id}   LevelIn → NasAccessOut | 404 user_not_found
                                         | 422 nas_protocol_unknown

Alleen gekoppeld als de plugin aan staat (app/plugins/runtime.py).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import User
from app.nas import access
from app.plugins import catalog
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/nas-access", tags=["beheer"])
Conf = Annotated[Settings, Depends(get_settings)]

# protocol → plugin; alleen wat er in de catalogus staat, verschijnt in /beheer
PLUGINS = {"sftp": "nas-sftp", "ftp": "nas-ftp", "nfs": "nas-nfs", "smb": "nas-smb"}


class ProtocolOut(BaseModel):
    id: str
    plugin: str
    on: bool
    port: int | None = None
    fingerprint: str | None = None


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    levels: dict[str, access.Level]


class NasAccessOut(BaseModel):
    protocols: list[ProtocolOut]
    users: list[UserOut]


class LevelIn(BaseModel):
    protocol: str
    level: access.Level


def _protocols(state: dict, settings: Settings) -> list[ProtocolOut]:
    out = []
    known = catalog.by_id()
    for proto, plugin_id in PLUGINS.items():
        if plugin_id not in known:
            continue
        item = ProtocolOut(id=proto, plugin=plugin_id, on=plugins.is_on(state, plugin_id))
        if proto == "sftp":
            from app.nas import sftp  # alleen als de plugin bestaat; licht

            item.port = sftp.port_of(state)
            item.fingerprint = sftp.fingerprint(settings)
        elif proto == "ftp":
            from app.nas import ftp

            item.port = ftp.conf_of(state).port
        elif proto == "nfs":
            from app.nas import nfs

            item.port = nfs.port_of(state)
        elif proto == "smb":
            from app.nas import smb

            item.port = smb.port_of(state)
        out.append(item)
    return out


async def _overview(session, settings: Settings) -> NasAccessOut:
    state = await plugins.read(session)
    protocols = _protocols(state, settings)
    value = await access.load(session)
    users = await session.scalars(
        select(User).where(User.role != "guest", User.disabled_at.is_(None)).order_by(User.email)
    )
    return NasAccessOut(
        protocols=protocols,
        users=[
            UserOut(
                id=u.id,
                email=u.email,
                name=u.display_name,
                levels={p.id: access.level(value, u.id, p.id) for p in protocols},
            )
            for u in users
        ],
    )


@router.get("", response_model=NasAccessOut)
async def overview(admin: AdminUser, session: Session, settings: Conf) -> NasAccessOut:
    return await _overview(session, settings)


@router.put("/{user_id}", response_model=NasAccessOut)
async def set_level(
    user_id: uuid.UUID, body: LevelIn, admin: AdminUser, session: Session, settings: Conf
) -> NasAccessOut:
    if body.protocol not in PLUGINS or PLUGINS[body.protocol] not in catalog.by_id():
        raise fail(422, "nas_protocol_unknown", "Onbekend protocol", field="protocol")
    user = await session.get(User, user_id)
    if user is None or user.role == "guest":
        raise fail(404, "user_not_found", "Gebruiker niet gevonden")
    await access.set_level(session, user.id, body.protocol, body.level)
    return await _overview(session, settings)
