"""Toestel zoeken (plugin toestel-zoeken, docs/toestel-zoeken.md): waar je toestel is, laten
rinkelen (ook op stil) met een bericht erbij, en nu de plek vragen.

Voor de web-app (met de login van de gebruiker; alleen eigen toestellen, geen gasten):

GET    /api/v1/toestel-zoeken/overview                → Overview: toestellen met hun laatste plek
POST   /api/v1/toestel-zoeken/devices                 RegisterIn → {device, token, created}: de
                                                        app meldt dit toestel aan (eigen sleutel)
PATCH  /api/v1/toestel-zoeken/devices/{id}            {name} → DeviceOut
DELETE /api/v1/toestel-zoeken/devices/{id}            → 204 (met de plekken; sleutel ongeldig)
GET    /api/v1/toestel-zoeken/devices/{id}/locations?hours=24 → [LocationOut], oudste eerst
POST   /api/v1/toestel-zoeken/devices/{id}/commands   {kind: ring|stop|locate, message?} → 201
GET    /api/v1/toestel-zoeken/tiles/{z}/{x}/{y}       een kaarttegel via de server (cache 30 dagen)

Voor het toestel (Authorization: Bearer tz_..., de sleutel van POST /devices):

POST   /api/v1/toestel-zoeken/device/report           ReportIn → {commands}: plek en stand melden
GET    /api/v1/toestel-zoeken/device/commands         → {commands} (staan daarna op "delivered")
POST   /api/v1/toestel-zoeken/device/commands/{id}    {status: busy|done|failed, detail?} → 204
GET    /api/v1/toestel-zoeken/device/stream           text/event-stream: "event: opdracht" per
                                                        opdracht, ": ping" om de 25 s, "event: uit"
                                                        als het toestel verwijderd of uitgezet is
DELETE /api/v1/toestel-zoeken/device                  → 204: uitgezet op het toestel (sleutel weg)

Fouten: 401 toestel_token; 403 guest; 404 not_found, toestel_tiles_off; 409 toestel_off;
422 toestel_bad_location, toestel_bad_name; 502 toestel_tiles_failed.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, events, plugins
from app.config import Settings, get_settings
from app.db import Session, get_engine
from app.geo import places as geo_places
from app.models import FindCommand, FindDevice, FindLocation, User
from app.routers.files import GUEST, Utc
from app.security import CurrentUser
from app.sport import tiles as tilecache
from app.toestel import service

router = APIRouter(prefix="/api/v1/toestel-zoeken", tags=["toestel-zoeken"])
Config = Annotated[Settings, Depends(get_settings)]

NOT_FOUND = {"message": "Dit toestel bestaat niet (meer)", "code": "not_found"}
OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
OSM_ATTRIBUTION = "© OpenStreetMap-bijdragers"
PING = 25.0
STREAM_MAX = 3600.0
RETRY_MS = 10_000
MAX_HOURS = 24 * 31
RECENT_COMMANDS = 5


# --- Modellen ------------------------------------------------------------------------------------


class LocationOut(BaseModel):
    at: Utc
    lat: float
    lon: float
    accuracy: float | None = None
    altitude: float | None = None
    speed: float | None = None
    bearing: float | None = None
    provider: str = ""
    battery: int | None = None
    reason: str = "schedule"


class PlaceOut(BaseModel):
    name: str | None = None
    admin1: str | None = None
    country: str | None = None


class CommandOut(BaseModel):
    id: uuid.UUID
    kind: str
    message: str
    status: str
    created_at: Utc
    delivered_at: Utc | None = None
    done_at: Utc | None = None
    detail: str = ""


class DeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    model: str
    os: str
    app_version: str
    enabled: bool
    created_at: Utc
    last_seen_at: Utc | None = None
    battery: int | None = None
    charging: bool | None = None
    network: str = ""
    interval_min: int | None = None
    direct: bool = False
    online: bool = False
    problem: str = ""
    last: LocationOut | None = None
    place: PlaceOut | None = None
    commands: list[CommandOut] = Field(default_factory=list)


class Overview(BaseModel):
    devices: list[DeviceOut]
    tiles: bool
    attribution: str | None = None
    keep_days: int


class RegisterIn(BaseModel):
    install_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    name: str = Field(default="", max_length=200)
    model: str = Field(default="", max_length=200)
    os: str = Field(default="", max_length=100)
    app_version: str = Field(default="", max_length=40)


class RegisterOut(BaseModel):
    device: DeviceOut
    token: str
    created: bool


class DevicePatch(BaseModel):
    name: str = Field(max_length=200)


class CommandIn(BaseModel):
    kind: Literal["ring", "stop", "locate"]
    message: str = Field(default="", max_length=300)


class ReportIn(BaseModel):
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0, le=1_000_000)
    altitude: float | None = Field(default=None, ge=-100_000, le=100_000)
    speed: float | None = Field(default=None, ge=0, le=10_000)
    bearing: float | None = Field(default=None, ge=0, le=360)
    provider: str = Field(default="", max_length=40)
    at: datetime | None = None
    battery: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    network: str | None = Field(default=None, max_length=40)
    interval_min: int | None = Field(default=None, ge=1, le=1440)
    direct: bool | None = None
    app_version: str | None = Field(default=None, max_length=40)
    reason: Literal["schedule", "locate", "app"] = "schedule"
    problem: str = Field(default="", max_length=80)


class DeviceCommand(BaseModel):
    id: uuid.UUID
    kind: str
    message: str
    created_at: Utc


class CommandsOut(BaseModel):
    commands: list[DeviceCommand]


class AckIn(BaseModel):
    status: Literal["busy", "done", "failed"]
    detail: str = Field(default="", max_length=300)


# --- Hulp ----------------------------------------------------------------------------------------


def _no_guests(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, **GUEST)


async def _own(session: AsyncSession, user: User, device_id: uuid.UUID) -> FindDevice:
    device = await session.get(FindDevice, device_id)
    if device is None or device.user_id != user.id:
        raise errors.fail(404, **NOT_FOUND)
    return device


async def _options(session: AsyncSession) -> dict[str, Any]:
    return plugins.options_of(await plugins.read(session), service.PLUGIN)


def _template(options: dict[str, Any]) -> str | None:
    url = str(options.get("tiles_url", OSM) or "").strip()
    return url if url and tilecache.valid_template(url) else None


def _location_out(row: FindLocation) -> LocationOut:
    return LocationOut(
        at=row.at,
        lat=row.lat,
        lon=row.lon,
        accuracy=row.accuracy,
        altitude=row.altitude,
        speed=row.speed,
        bearing=row.bearing,
        provider=row.provider,
        battery=row.battery,
        reason=row.reason,
    )


def _command_out(row: FindCommand) -> CommandOut:
    return CommandOut(
        id=row.id,
        kind=row.kind,
        message=row.message,
        status=row.status,
        created_at=row.created_at,
        delivered_at=row.delivered_at,
        done_at=row.done_at,
        detail=row.detail,
    )


def _place(settings: Settings, lat: float, lon: float) -> PlaceOut | None:
    """De plaats bij een plek uit de plaatsen van de fotokaart (zonder internet); None zonder
    geladen plaatsen of op zee."""
    found = geo_places.get(settings)
    if found is None:
        return None
    place = found.lookup(lat, lon)
    if place.cc is None:
        return None
    country = found.countries([place.cc]).get(place.cc)
    return PlaceOut(name=place.name, admin1=place.admin1, country=country or place.cc)


async def _device_out(
    session: AsyncSession, settings: Settings, device: FindDevice, *, with_place: bool = True
) -> DeviceOut:
    last = await session.scalar(
        select(FindLocation)
        .where(FindLocation.device_id == device.id)
        .order_by(FindLocation.at.desc())
        .limit(1)
    )
    commands = (
        await session.scalars(
            select(FindCommand)
            .where(FindCommand.device_id == device.id)
            .order_by(FindCommand.created_at.desc())
            .limit(RECENT_COMMANDS)
        )
    ).all()
    return DeviceOut(
        id=device.id,
        name=device.name,
        model=device.model,
        os=device.os,
        app_version=device.app_version,
        enabled=device.token_hash is not None,
        created_at=device.created_at,
        last_seen_at=device.last_seen_at,
        battery=device.battery,
        charging=device.charging,
        network=device.network,
        interval_min=device.interval_min,
        direct=device.direct,
        online=service.online(device.id),
        problem=device.problem,
        last=_location_out(last) if last else None,
        place=_place(settings, last.lat, last.lon) if last and with_place else None,
        commands=[_command_out(c) for c in commands],
    )


async def _device(request: Request, session: Session) -> FindDevice:
    """Het toestel van de sleutel in Authorization (de endpoints onder /device)."""
    device = await service.device_for(session, service.bearer(request.headers.get("authorization")))
    if device is None:
        raise errors.fail(
            401,
            "toestel_token",
            "Dit toestel is niet (meer) aangemeld bij Toestel zoeken",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return device


Device = Annotated[FindDevice, Depends(_device)]


# --- Voor de web-app -----------------------------------------------------------------------------


@router.get("/overview")
async def overview(user: CurrentUser, session: Session, settings: Config) -> Overview:
    _no_guests(user)
    options = await _options(session)
    rows = (
        await session.scalars(
            select(FindDevice).where(FindDevice.user_id == user.id).order_by(FindDevice.created_at)
        )
    ).all()
    devices = [await _device_out(session, settings, d) for d in rows]
    template = _template(options)
    attribution = str(options.get("tiles_attribution", OSM_ATTRIBUTION) or "").strip()
    return Overview(
        devices=devices,
        tiles=template is not None,
        attribution=(attribution or None) if template else None,
        keep_days=service.keep_days(options),
    )


@router.post("/devices")
async def register(
    body: RegisterIn, user: CurrentUser, session: Session, settings: Config
) -> RegisterOut:
    _no_guests(user)
    device, token, created = await service.register(
        session,
        user.id,
        body.install_id,
        name=body.name or body.model,
        model=body.model,
        os=body.os,
        app_version=body.app_version,
    )
    await session.commit()
    # Een stroom met de oude sleutel stopt bij de volgende controle; de pagina laadt opnieuw
    service.changed(user.id, device.id)
    out = await _device_out(session, settings, device, with_place=False)
    return RegisterOut(device=out, token=token, created=created)


@router.patch("/devices/{device_id}")
async def rename(
    device_id: uuid.UUID, body: DevicePatch, user: CurrentUser, session: Session, settings: Config
) -> DeviceOut:
    _no_guests(user)
    device = await _own(session, user, device_id)
    name = service.clean_name(body.name)
    if not name:
        raise errors.fail(422, "toestel_bad_name", "Geef het toestel een naam")
    device.name = name
    await session.commit()
    service.changed(user.id, device.id)
    return await _device_out(session, settings, device)


@router.delete("/devices/{device_id}", status_code=204)
async def remove(device_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    _no_guests(user)
    device = await _own(session, user, device_id)
    await session.execute(delete(FindLocation).where(FindLocation.device_id == device.id))
    await session.execute(delete(FindCommand).where(FindCommand.device_id == device.id))
    await session.delete(device)
    await session.commit()
    service.disconnect(device_id)
    service.changed(user.id, device_id)
    return Response(status_code=204)


@router.get("/devices/{device_id}/locations")
async def locations(
    device_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    hours: Annotated[int, Query(ge=1, le=MAX_HOURS)] = 24,
) -> list[LocationOut]:
    _no_guests(user)
    device = await _own(session, user, device_id)
    since = datetime.now(UTC) - timedelta(hours=hours)
    rows = (
        await session.scalars(
            select(FindLocation)
            .where(FindLocation.device_id == device.id, FindLocation.at >= since)
            .order_by(FindLocation.at.desc())
            .limit(service.MAX_POINTS)
        )
    ).all()
    return [_location_out(r) for r in reversed(rows)]


@router.post("/devices/{device_id}/commands", status_code=201)
async def command(
    device_id: uuid.UUID, body: CommandIn, user: CurrentUser, session: Session
) -> CommandOut:
    _no_guests(user)
    device = await _own(session, user, device_id)
    if device.token_hash is None:
        raise errors.fail(409, "toestel_off", "Toestel zoeken staat uit op dit toestel")
    row = await service.create_command(
        session, device, body.kind, message=body.message, user_id=user.id
    )
    await session.commit()
    service.wake(device.id)
    service.changed(user.id, device.id)
    return _command_out(row)


@router.get("/tiles/{z}/{x}/{y}")
async def tile(
    z: Annotated[int, Path(ge=0, le=tilecache.MAX_ZOOM)],
    x: int,
    y: int,
    user: CurrentUser,
    session: Session,
    settings: Config,
) -> Response:
    _no_guests(user)
    template = _template(await _options(session))
    await session.commit()
    if template is None:
        raise errors.fail(404, "toestel_tiles_off", "Er is geen kaartbron ingesteld")
    if not (0 <= x < (1 << z) and 0 <= y < (1 << z)):
        raise errors.fail(404, **NOT_FOUND)
    try:
        data, mime = await tilecache.tile(settings, template, z, x, y)
    except tilecache.TileError as e:
        raise errors.fail(502, "toestel_tiles_failed", "De kaartbron gaf geen tegel") from e
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})


# --- Voor het toestel ----------------------------------------------------------------------------


def _device_commands(rows: list[FindCommand]) -> CommandsOut:
    return CommandsOut(
        commands=[
            DeviceCommand(id=c.id, kind=c.kind, message=c.message, created_at=c.created_at)
            for c in rows
        ]
    )


@router.post("/device/report")
async def report(body: ReportIn, device: Device, session: Session) -> CommandsOut:
    if (body.lat is None) != (body.lon is None):
        raise errors.fail(422, "toestel_bad_location", "Een plek heeft zowel lat als lon")
    data = body.model_dump()
    if body.at is not None:
        data["at"] = body.at if body.at.tzinfo else body.at.replace(tzinfo=UTC)
    await service.report(session, device, data)
    rows = await service.take_pending(session, device.id)
    user_id, device_id = device.user_id, device.id
    await session.commit()
    service.changed(user_id, device_id)
    return _device_commands(rows)


@router.get("/device/commands")
async def device_commands(device: Device, session: Session) -> CommandsOut:
    rows = await service.take_pending(session, device.id)
    user_id, device_id = device.user_id, device.id
    await session.commit()
    if rows:
        service.changed(user_id, device_id)
    return _device_commands(rows)


@router.post("/device/commands/{command_id}", status_code=204)
async def ack(command_id: uuid.UUID, body: AckIn, device: Device, session: Session) -> Response:
    row = await session.get(FindCommand, command_id)
    if row is None or row.device_id != device.id:
        raise errors.fail(404, "not_found", "Deze opdracht bestaat niet (meer)")
    if row.status in ("pending", "delivered", "busy"):
        now = datetime.now(UTC)
        row.status = body.status
        row.detail = body.detail[:300]
        if row.delivered_at is None:
            row.delivered_at = now
        if body.status != "busy":
            row.done_at = now
    device.last_seen_at = datetime.now(UTC)
    user_id, device_id = device.user_id, device.id
    await session.commit()
    service.changed(user_id, device_id)
    return Response(status_code=204)


@router.delete("/device", status_code=204)
async def switch_off(device: Device, session: Session) -> Response:
    """Uitgezet in de app: de sleutel weg; de plekken blijven tot je het toestel verwijdert."""
    device.token_hash = None
    device.direct = False
    user_id, device_id = device.user_id, device.id
    await session.commit()
    service.disconnect(device_id)
    service.changed(user_id, device_id)
    return Response(status_code=204)


def _sse(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, separators=(',', ':'), ensure_ascii=False)}\n\n"


async def _check(
    settings: Settings, device_id: uuid.UUID, token_hash: str
) -> tuple[bool, list[dict[str, Any]]]:
    """Mag de stroom nog open (zelfde sleutel, gebruiker niet geblokkeerd)? En wat er klaarstaat
    (staat daarna op "delivered"). Een eigen, korte sessie: de stroom houdt geen
    databaseverbinding vast."""
    async with AsyncSession(get_engine(settings), expire_on_commit=False) as session:
        device = await session.scalar(
            select(FindDevice)
            .join(User, User.id == FindDevice.user_id)
            .where(FindDevice.id == device_id, User.disabled_at.is_(None))
        )
        if device is None or device.token_hash != token_hash:
            return False, []
        rows = await service.take_pending(session, device_id)
        user_id = device.user_id
        await session.commit()
    if rows:
        service.changed(user_id, device_id)
    return True, [service.command_out(r) for r in rows]


async def _stream(
    settings: Settings, device_id: uuid.UUID, user_id: uuid.UUID, token_hash: str
) -> AsyncIterator[str]:
    """Tot de server stopt, het toestel weggaat, het uur om is (het toestel verbindt dan
    opnieuw) of de sleutel niet meer geldt. Een opdracht wekt de stroom (service.wake); om de
    PING seconden stilte kijkt hij ook zelf in de database (een opdracht van een ander proces).
    De pagina van de gebruiker hoort het als de stroom open of dicht gaat (online)."""
    try:
        async with aclosing(_stream_open(settings, device_id, user_id, token_hash)) as chunks:
            async for chunk in chunks:
                yield chunk
    finally:
        service.changed(user_id, device_id)


async def _stream_open(
    settings: Settings, device_id: uuid.UUID, user_id: uuid.UUID, token_hash: str
) -> AsyncIterator[str]:
    with events.hub.subscribe(device_id) as sub:
        service.changed(user_id, device_id)
        incoming = aiter(sub)
        yield f"retry: {RETRY_MS}\n\n"
        pending: asyncio.Future | None = None
        end = time.monotonic() + STREAM_MAX
        try:
            ok, ready = await _check(settings, device_id, token_hash)
            if not ok:
                yield _sse("uit", {})
                return
            for item in ready:
                yield _sse("opdracht", item)
            while (left := end - time.monotonic()) > 0:
                pending = pending or asyncio.ensure_future(anext(incoming, None))
                done, _ = await asyncio.wait({pending}, timeout=min(PING, left))
                if done:
                    event, pending = pending.result(), None
                    if event is None:
                        return
                    if event["type"] == "uit":
                        yield _sse("uit", {})
                        return
                    if event["type"] != "opdracht":
                        continue
                ok, ready = await _check(settings, device_id, token_hash)
                if not ok:
                    yield _sse("uit", {})
                    return
                for item in ready:
                    yield _sse("opdracht", item)
                if not done:
                    yield ": ping\n\n"
        finally:
            if pending is not None:
                pending.cancel()


@router.get("/device/stream")
async def stream(device: Device, session: Session, settings: Config) -> StreamingResponse:
    device.last_seen_at = datetime.now(UTC)
    device_id, token_hash = device.id, device.token_hash or ""
    user_id = device.user_id
    await session.commit()  # de stroom kan lang openstaan: geen databaseverbinding vasthouden
    return StreamingResponse(
        _stream(settings, device_id, user_id, token_hash),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
