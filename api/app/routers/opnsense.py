"""OPNsense (plugin opnsense, docs/opnsense.md): de config van de firewall exporteren, bewaren
met versies, vergelijken en terugzetten. Alleen voor beheerders.

GET    /api/v1/opnsense/status            → de instellingen (zonder geheim), de stand van de
       geplande back-up, het aantal versies
POST   /api/v1/opnsense/test              → {ok}: werkt de verbinding met de API-sleutel?
POST   /api/v1/opnsense/backup            → {version, new}: nu een versie nemen
GET    /api/v1/opnsense/versions          → {items}: nieuwste eerst
GET    /api/v1/opnsense/versions/{id}/download          → de config.xml
POST   /api/v1/opnsense/versions/{id}/download {password} → versleuteld zoals OPNsense
PATCH  /api/v1/opnsense/versions/{id} {note?, pinned?}
DELETE /api/v1/opnsense/versions/{id}
GET    /api/v1/opnsense/versions/{id}/diff?with=<id>   → wat er veranderde (standaard: tegenover
       de versie ervoor)
POST   /api/v1/opnsense/import (multipart: file, password?, note?) → {version, new}
POST   /api/v1/opnsense/import/bestand {file_id, password?, note?} → {version, new}
POST   /api/v1/opnsense/versions/{id}/bestanden {password?} → node: als bestand in de map
       OPNsense van je bestanden
GET    /api/v1/opnsense/versions/{id}/restore → {api: {possible, reason?}}: staat deze versie nog
       in de geschiedenis van OPNsense (dan kan terugzetten via de API)?
POST   /api/v1/opnsense/versions/{id}/restore {method: api|login, reboot, keep_console, url?,
       username?, password?, verify_tls?} → {message}
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import anyio
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import errors, plugins, vertaal
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, Node, OpnsenseBackup, User
from app.opnsense import backup, client, config
from app.routers import files as files_router
from app.routers.files import NodeOut, Store, get_access, one_out, place_file
from app.security import AdminUser
from app.storage import TooLarge

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/opnsense", tags=["opnsense"], dependencies=[Depends(vertaal.taal)]
)

FOLDER = "OPNsense"
MAX_UPLOAD = config.MAX_BYTES + 1024 * 1024

Config = Annotated[Settings, Depends(get_settings)]


def _fail(e: client.OpnError | config.ConfigError) -> Exception:
    params = getattr(e, "params", None) or {}
    return errors.fail(e.status, e.code, e.message, **params)


async def _options(session) -> dict[str, Any]:
    return backup.options(await plugins.read(session, fresh=True))


def _tz(settings: Settings) -> ZoneInfo | Any:
    try:
        return ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001
        return UTC


def _out(row: OpnsenseBackup) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "created_at": backup.iso(row.created_at),
        "source": row.source,
        "hostname": row.hostname,
        "revision_at": backup.iso(row.revision_at),
        "revision_user": row.revision_user,
        "revision_desc": row.revision_desc,
        "size": row.size,
        "note": row.note,
        "pinned": row.pinned,
    }


async def _row(session, version_id: uuid.UUID) -> OpnsenseBackup:
    row = await session.get(OpnsenseBackup, version_id)
    if row is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    return row


async def _xml(session, settings: Settings, row: OpnsenseBackup) -> bytes:
    try:
        return await backup.content(session, settings, row)
    except config.ConfigError as e:
        raise _fail(e) from None


def _name(settings: Settings, row: OpnsenseBackup) -> str:
    at = backup.aware(row.revision_at or row.created_at) or datetime.now(UTC)
    return config.file_name(row.hostname, at.astimezone(_tz(settings)))


# --- stand en verbinding ----------------------------------------------------------------------


@router.get("/status")
async def status(admin: AdminUser, session: Session) -> dict[str, Any]:
    opts = await _options(session)
    t = client.target(opts)
    state = await backup.read_state(session)
    hours = backup.hours_of(opts)
    # De naam van de firewall uit wat OPNsense zelf gaf (niet uit een ingelezen export)
    latest = await session.scalar(
        select(OpnsenseBackup)
        .where(OpnsenseBackup.source != "import")
        .order_by(OpnsenseBackup.created_at.desc())
        .limit(1)
    )
    next_at = None
    if hours and t.ready:
        last = state.get("last_run_at")
        if last:
            wait = backup.RETRY if state.get("failures") else timedelta(hours=hours)
            try:
                at = backup.aware(datetime.fromisoformat(str(last)))
                next_at = backup.iso(at + min(wait, timedelta(hours=hours))) if at else None
            except ValueError:
                next_at = None
    return {
        "configured": t.ready,
        "url": t.url,
        "verify_tls": t.verify,
        "interval_hours": hours,
        "keep": backup.keep_of(opts),
        "last_run_at": state.get("last_run_at"),
        "last_ok_at": state.get("last_ok_at"),
        "last_error": state.get("last_error"),
        "last_error_code": state.get("last_error_code"),
        "next_run_at": next_at,
        "count": await backup.count(session),
        "hostname": latest.hostname if latest is not None else "",
    }


@router.post("/test")
async def test(admin: AdminUser, session: Session) -> dict[str, Any]:
    try:
        await client.test(client.target(await _options(session)))
    except client.OpnError as e:
        raise _fail(e) from None
    return {"ok": True}


@router.post("/backup")
async def take_now(admin: AdminUser, session: Session, settings: Config) -> dict[str, Any]:
    opts = await _options(session)
    try:
        row, new = await backup.take(session, settings, opts, "manual", admin.id)
    except client.OpnError as e:
        raise _fail(e) from None
    log.info("OPNsense: versie genomen door %s (nieuw: %s)", admin.email, new)
    return {"version": _out(row), "new": new}


# --- versies ----------------------------------------------------------------------------------


@router.get("/versions")
async def versions(admin: AdminUser, session: Session) -> dict[str, Any]:
    rows = await session.scalars(
        select(OpnsenseBackup)
        .order_by(OpnsenseBackup.created_at.desc(), OpnsenseBackup.id.desc())
        .limit(backup.KEEP_MAX * 2)
    )
    return {"items": [_out(r) for r in rows.all()]}


@router.get("/versions/{version_id}/download")
async def download(
    version_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config
) -> Response:
    row = await _row(session, version_id)
    xml = await _xml(session, settings, row)
    return _file(xml, _name(settings, row), "application/xml")


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


def _file(data: bytes, name: str, mime: str) -> Response:
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/versions/{version_id}/download")
async def download_encrypted(
    version_id: uuid.UUID, body: PasswordIn, admin: AdminUser, session: Session, settings: Config
) -> Response:
    row = await _row(session, version_id)
    xml = await _xml(session, settings, row)
    data = await asyncio.to_thread(config.encrypt, xml, body.password)
    return _file(data, _name(settings, row), "application/octet-stream")


class VersionPatch(BaseModel):
    note: str | None = Field(default=None, max_length=300)
    pinned: bool | None = None


@router.patch("/versions/{version_id}")
async def change(
    version_id: uuid.UUID, body: VersionPatch, admin: AdminUser, session: Session
) -> dict[str, Any]:
    row = await _row(session, version_id)
    if body.note is not None:
        row.note = body.note.strip()
    if body.pinned is not None:
        row.pinned = body.pinned
    await session.commit()
    return _out(row)


@router.delete("/versions/{version_id}", status_code=204)
async def remove(version_id: uuid.UUID, admin: AdminUser, session: Session) -> Response:
    row = await _row(session, version_id)
    await session.delete(row)
    await session.commit()
    log.info("OPNsense: versie %s verwijderd door %s", version_id, admin.email)
    return Response(status_code=204)


@router.get("/versions/{version_id}/diff")
async def diff(
    version_id: uuid.UUID,
    admin: AdminUser,
    session: Session,
    settings: Config,
    with_: Annotated[uuid.UUID | None, Query(alias="with")] = None,
) -> dict[str, Any]:
    row = await _row(session, version_id)
    if with_ is not None:
        other = await _row(session, with_)
    else:
        other = await session.scalar(
            select(OpnsenseBackup)
            .where(
                (OpnsenseBackup.created_at < row.created_at)
                | ((OpnsenseBackup.created_at == row.created_at) & (OpnsenseBackup.id < row.id))
            )
            .order_by(OpnsenseBackup.created_at.desc(), OpnsenseBackup.id.desc())
            .limit(1)
        )
    if other is None:
        return {"from": None, "to": _out(row), "lines": [], "cut": False, "added": 0, "removed": 0}
    # Altijd van oud naar nieuw
    older = (backup.aware(other.created_at), str(other.id)) <= (
        backup.aware(row.created_at),
        str(row.id),
    )
    old, new = (other, row) if older else (row, other)
    a = await _xml(session, settings, old)
    b = await _xml(session, settings, new)
    result = await asyncio.to_thread(config.diff, a, b, _name(settings, old), _name(settings, new))
    return {"from": _out(old), "to": _out(new), **result}


# --- inlezen ----------------------------------------------------------------------------------


async def _keep(session, settings: Settings, data: bytes, password: str, note: str, admin: User):
    if config.is_encrypted(data):
        if not password:
            raise errors.fail(
                422, "opnsense_encrypted", "Dit bestand is versleuteld: geef het wachtwoord"
            )
        try:
            data = await asyncio.to_thread(config.decrypt, data, password)
        except config.ConfigError as e:
            raise _fail(e) from None
    try:
        info = await asyncio.to_thread(config.info, data)
    except config.ConfigError as e:
        raise _fail(e) from None
    opts = await _options(session)
    row, new = await backup.store(
        session,
        settings,
        data,
        info,
        "import",
        user_id=admin.id,
        note=note.strip(),
        keep=backup.keep_of(opts),
    )
    log.info("OPNsense: config ingelezen door %s (nieuw: %s)", admin.email, new)
    return {"version": _out(row), "new": new}


@router.post("/import", status_code=201)
async def import_file(
    admin: AdminUser,
    session: Session,
    settings: Config,
    file: Annotated[UploadFile, File()],
    password: Annotated[str, Form(max_length=200)] = "",
    note: Annotated[str, Form(max_length=300)] = "",
) -> dict[str, Any]:
    data = bytearray()
    while chunk := await file.read(256 * 1024):
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise errors.fail(413, "too_large", "Te groot (hooguit 50 MB)")
    return await _keep(session, settings, bytes(data), password, note, admin)


class FromFilesIn(BaseModel):
    file_id: uuid.UUID
    password: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=300)


@router.post("/import/bestand", status_code=201)
async def import_node(
    body: FromFilesIn, admin: AdminUser, session: Session, settings: Config, blobs: Store
) -> dict[str, Any]:
    node = (await get_access(session, admin, body.file_id, "read")).node
    if node.kind != "file" or not node.blob_id:
        raise errors.fail(422, "not_a_file", "Alleen bestanden")
    blob = await session.get(Blob, node.blob_id)
    if blob is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    if blob.size > MAX_UPLOAD:
        raise errors.fail(413, "too_large", "Te groot (hooguit 50 MB)")
    data = await anyio.Path(blobs.path(blob.sha256)).read_bytes()
    note = body.note or node.name
    return await _keep(session, settings, data, body.password, note, admin)


# --- naar Bestanden ---------------------------------------------------------------------------


class ToFilesIn(BaseModel):
    password: str = Field(default="", max_length=200)


async def _folder(session, user: User) -> Node:
    if not user.root_id:
        raise errors.fail(404, "folder_not_found", "Map niet gevonden")
    found = await files_router.sibling(session, user.root_id, FOLDER)
    if found is not None and found.kind == "dir" and found.deleted_at is None:
        return found
    name = FOLDER if found is None else await files_router.free_name(session, user.root_id, FOLDER)
    folder = Node(parent_id=user.root_id, owner_id=user.id, name=name, kind="dir")
    session.add(folder)
    await session.flush()
    return folder


@router.post("/versions/{version_id}/bestanden", status_code=201)
async def to_files(
    version_id: uuid.UUID,
    body: ToFilesIn,
    admin: AdminUser,
    session: Session,
    settings: Config,
    blobs: Store,
) -> NodeOut:
    row = await _row(session, version_id)
    data = await _xml(session, settings, row)
    if body.password:
        data = await asyncio.to_thread(config.encrypt, data, body.password)

    async def chunks():
        yield data

    try:
        tmp, sha, size = await blobs.receive(chunks(), MAX_UPLOAD)
    except TooLarge:
        raise errors.fail(413, "too_large", "Te groot (hooguit 50 MB)") from None
    try:
        folder = await _folder(session, admin)
        placed = await place_file(
            session,
            blobs,
            admin,
            folder,
            files_router.clean_name(_name(settings, row)),
            "rename",
            sha,
            size,
            tmp,
            actor=admin,
            tz=settings.timezone,
        )
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    return await one_out(session, admin, placed)


# --- terugzetten ------------------------------------------------------------------------------


def _in_history(row: OpnsenseBackup, items: list[dict[str, Any]]) -> str | None:
    if not row.revision_time:
        return None
    for item in items:
        if item["time"] == row.revision_time or item["id"] == f"config-{row.revision_time}.xml":
            return item["id"]
    return None


@router.get("/versions/{version_id}/restore")
async def restore_options(
    version_id: uuid.UUID, admin: AdminUser, session: Session
) -> dict[str, Any]:
    row = await _row(session, version_id)
    t = client.target(await _options(session))
    out: dict[str, Any] = {"url": t.url, "verify_tls": t.verify}
    if not t.ready:
        out["api"] = {"possible": False, "code": "opnsense_not_configured"}
        return out
    try:
        found = _in_history(row, await client.history(t))
    except client.OpnError as e:
        out["api"] = {"possible": False, "code": e.code, "reason": vertaal.here(e.message)}
        return out
    if found is None:
        out["api"] = {
            "possible": False,
            "code": "opnsense_not_in_history",
            "reason": vertaal.here("Deze versie staat niet meer in de geschiedenis van OPNsense"),
        }
    else:
        out["api"] = {"possible": True}
    return out


class RestoreIn(BaseModel):
    method: Literal["api", "login"]
    reboot: bool = True
    keep_console: bool = True
    url: str = Field(default="", max_length=300)
    username: str = Field(default="", max_length=100)
    password: str = Field(default="", max_length=200)
    verify_tls: bool | None = None


@router.post("/versions/{version_id}/restore")
async def restore(
    version_id: uuid.UUID, body: RestoreIn, admin: AdminUser, session: Session, settings: Config
) -> dict[str, Any]:
    row = await _row(session, version_id)
    t = client.target(await _options(session))
    try:
        if body.method == "api":
            found = _in_history(row, await client.history(t))
            if found is None:
                raise client.OpnError(
                    "opnsense_not_in_history",
                    "Deze versie staat niet meer in de geschiedenis van OPNsense",
                    409,
                )
            await client.revert(t, found)
            message = "Teruggezet in OPNsense."
            if body.reboot:
                await client.reboot(t)
                message += " OPNsense herstart nu."
        else:
            if not body.username or not body.password:
                raise errors.fail(
                    422, "invalid_input", "Geef de gebruikersnaam en het wachtwoord van OPNsense"
                )
            xml = await _xml(session, settings, row)
            message = await client.gui_restore(
                body.url or t.url,
                body.username,
                body.password,
                xml,
                verify=t.verify if body.verify_tls is None else body.verify_tls,
                reboot_after=body.reboot,
                keep_console=body.keep_console,
            )
    except client.OpnError as e:
        log.warning("OPNsense: terugzetten mislukt door %s (%s)", admin.email, e.code)
        raise _fail(e) from None
    log.info("OPNsense: versie %s teruggezet door %s (%s)", version_id, admin.email, body.method)
    return {"message": re.sub(r"\s+", " ", message).strip()}
