"""NAS-sync op /beheer → Opslag (app/nassync.py): aan of uit, hoe vaak, en per gebruiker de map
op de NAS en hoe de laatste ronde ging.

GET  /api/v1/admin/nas                      → NasView (available: PLATFORM_NAS_DIR is gezet)
PUT  /api/v1/admin/nas                      NasSettings → NasView
PUT  /api/v1/admin/nas/users/{user_id}      NasUserIn → NasView (aan, uit, andere map)
POST /api/v1/admin/nas/users/{user_id}/confirm → 204: de volgende ronde mag wat de
     veiligheidsstop tegenhield toch doen (één keer)
POST /api/v1/admin/nas/run                  → 204: nu een ronde
PUT  /api/v1/admin/nas/maps/{library_id}    NasMapIn → NasView: een bibliotheek op de NAS
     (NAS-map, één kopie), of weer uit. Zonder rij blijft een bibliotheek in de blob-opslag.
POST /api/v1/admin/nas/maps/{library_id}/confirm → 204 (zoals bij een gebruiker)

Zonder PLATFORM_NAS_DIR geeft alles behalve GET 409 nas_off.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app import nassync
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import MediaLibrary, NasEntry, NasMap, NasMapEntry, NasUser, Setting, User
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


class NasMapOut(BaseModel):
    library_id: uuid.UUID
    name: str
    kind: str
    folder: str | None  # None: de bibliotheek staat in de blob-opslag
    enabled: bool
    files: int = 0  # bestanden die al op de NAS staan (na de laatste ronde)
    last_run_at: datetime | None = None
    last_ok_at: datetime | None = None
    last_error: str | None = None
    held: str | None = None
    stats: dict[str, Any] | None = None


class NasView(NasSettings):
    available: bool
    dir: str | None
    users: list[NasUserOut]
    maps: list[NasMapOut] = []


class NasMapIn(BaseModel):
    enabled: bool
    folder: str = Field(min_length=1, max_length=255)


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
    maps = {r.library_id: r for r in await session.scalars(select(NasMap))}
    counts = dict(
        (
            await session.execute(
                select(NasMapEntry.library_id, func.count())
                .where(NasMapEntry.kind == "file")
                .group_by(NasMapEntry.library_id)
            )
        ).all()
    )
    libs = (await session.scalars(select(MediaLibrary).order_by(MediaLibrary.name))).all()
    out_maps = []
    for lib in libs:
        m = maps.get(lib.id)
        out_maps.append(
            NasMapOut(
                library_id=lib.id,
                name=lib.name,
                kind=lib.kind,
                folder=m.folder if m else None,
                enabled=bool(m and m.enabled),
                files=counts.get(lib.id, 0),
                last_run_at=m.last_run_at if m else None,
                last_ok_at=m.last_ok_at if m else None,
                last_error=m.last_error if m else None,
                held=m.held if m else None,
                stats=m.stats if m else None,
            )
        )
    return NasView(
        maps=out_maps,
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
    if taken is not None or any(
        nassync.overlaps(folder, m) for m in await session.scalars(select(NasMap.folder))
    ):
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


@router.put("/maps/{library_id}", response_model=NasView)
async def map_save(
    library_id: uuid.UUID, body: NasMapIn, _: AdminUser, session: Session, settings: Conf
):
    """Een bibliotheek op de NAS zetten (of de sync ervan aan en uit). Wat er al in de
    bibliotheek staat, gaat bij de eerste ronde naar de NAS, en pas als het daar heel staat, uit
    de blob-opslag (één kopie). Uitzetten verhuist niets terug: de bestanden blijven op de NAS
    gelezen worden, alleen de sync stopt."""
    _need(settings)
    lib = await session.get(MediaLibrary, library_id)
    if lib is None:
        raise fail(404, "not_found", "Bibliotheek niet gevonden")
    try:
        folder = nassync.check_path(body.folder)
    except ValueError:
        raise fail(422, "invalid_input", "Ongeldige mapnaam", field="folder") from None
    others = await session.scalars(select(NasMap.folder).where(NasMap.library_id != library_id))
    users = await session.scalars(select(NasUser.folder))
    if any(nassync.overlaps(folder, f) for f in [*others, *users]):
        raise fail(409, "nas_folder_taken", "Die map op de NAS is al van iemand anders")
    row = await session.get(NasMap, library_id)
    if row is None:
        session.add(NasMap(library_id=library_id, folder=folder, enabled=body.enabled))
    else:
        if row.folder != folder:
            used = await session.scalar(
                select(NasMapEntry.path).where(NasMapEntry.library_id == library_id).limit(1)
            )
            if used is not None:
                # De blobs wijzen al naar bestanden in de oude map: niet zomaar verleggen
                raise fail(
                    409, "nas_map_in_use", "Deze bibliotheek staat al op de NAS in een andere map"
                )
            row.held = None
        row.folder, row.enabled = folder, body.enabled
    await session.commit()
    nassync.kick()
    return await _view(session, settings)


@router.post("/maps/{library_id}/confirm", status_code=204)
async def map_confirm(library_id: uuid.UUID, _: AdminUser, session: Session, settings: Conf):
    _need(settings)
    row = await session.get(NasMap, library_id)
    if row is None:
        raise fail(404, "not_found", "Deze bibliotheek staat niet op de NAS")
    row.confirm = True
    await session.commit()
    nassync.kick()
    return Response(status_code=204)
