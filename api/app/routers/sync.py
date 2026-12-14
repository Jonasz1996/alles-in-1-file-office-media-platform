"""Synchroniseren (plugin `sync`, app/sync/, docs/synchroniseren.md): het platform als
Syncthing-apparaat. Alles voor de ingelogde gebruiker (geen gast): de eigen apparaten en mappen. De
motor (app/sync/engine.py) leest de configuratie elke paar seconden; wat hij ziet (verbindingen,
wachtende apparaten en mappen, de stand per map) komt uit setting "sync:status".

    GET    /api/v1/sync                          → overzicht (apparaten, mappen, wachtend)
    GET    /api/v1/sync/qr.svg                   → QR-code van het apparaat-ID van het platform
    POST   /api/v1/sync/devices                  → apparaat toevoegen
    PUT    /api/v1/sync/devices/{id}             → apparaat wijzigen
    DELETE /api/v1/sync/devices/{id}             → 204 (ook uit de mappen)
    POST   /api/v1/sync/pending/devices/ignore   → 204 (dit apparaat niet meer melden)
    POST   /api/v1/sync/folders                  → map toevoegen
    PUT    /api/v1/sync/folders/{id}             → map wijzigen
    DELETE /api/v1/sync/folders/{id}             → 204 (de bestanden blijven)
    POST   /api/v1/sync/folders/{id}/{actie}     → 204 (scan, override, revert, reset)
    GET    /api/v1/sync/folders/{id}/changes     → recente wijzigingen
    POST   /api/v1/sync/pending/folders/accept   → map (aannemen)
    POST   /api/v1/sync/pending/folders/ignore   → 204
    GET    /api/v1/sync/conflicts                → conflictkopieën in je mappen
    POST   /api/v1/sync/identity                 → (beheerder) ID van een Syncthing overnemen
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import anyio.to_thread
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import Node, Setting, SyncDevice, SyncFile, SyncFolder, User
from app.routers import files
from app.security import AdminUser, CurrentUser
from app.sync import ident, manage, qr, store
from app.sync.engine import IGNORED_KEY, STATUS_KEY, auto_addresses, options, write_setting

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])
Cfg = Annotated[Settings, Depends(get_settings)]
FRESH_S = 15.0
ADDRESS = r"^(dynamic|tcp[46]?://[A-Za-z0-9.:\-\[\]_]+)$"
FolderType = Literal["sendreceive", "sendonly", "receiveonly"]
Order = Literal[
    "random", "alphabetic", "smallestFirst", "largestFirst", "oldestFirst", "newestFirst"
]


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


def _manage(e: manage.ManageError):
    return fail(e.status, e.code, str(e))


def _device_id(text: str) -> str:
    try:
        return ident.format_id(ident.parse_id(text))
    except ident.BadDeviceId:
        raise fail(422, "sync_bad_device_id", "Dit is geen geldig apparaat-ID") from None


async def _status(session) -> dict[str, Any]:
    row = await session.get(Setting, STATUS_KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


# -- overzicht ------------------------------------------------------------------------------------


@router.get("")
async def overview(user: Me, session: Session, settings: Cfg, request: Request) -> dict[str, Any]:
    status = await _status(session)
    # Het adres voor je apparaten: wat de beheerder invulde, anders tcp://<VIP>:<poort>
    state = await plugins.read(session)
    addresses = options(state)["addresses"]
    if not addresses:
        found = auto_addresses(settings, state, request.url.hostname)
        addresses = [found] if found else []
    running = bool(status) and time.time() - float(status.get("at") or 0) < FRESH_S
    identity = await anyio.to_thread.run_sync(ident.load, settings)
    devices = list(
        await session.scalars(
            select(SyncDevice).where(SyncDevice.user_id == user.id).order_by(SyncDevice.name)
        )
    )
    folders = list(
        await session.scalars(
            select(SyncFolder).where(SyncFolder.user_id == user.id).order_by(SyncFolder.label)
        )
    )
    conns = (status.get("connections") or {}) if running else {}
    folder_status = (status.get("folders") or {}) if running else {}
    mine = {d.device_id for d in devices}
    out_devices = []
    for d in devices:
        completion = {}
        for f in folders:
            if d.device_id in (f.devices or []):
                summary = (folder_status.get(f.folder_id) or {}).get("summary") or {}
                pct = (summary.get("completion") or {}).get(d.device_id)
                if pct is not None:
                    completion[f.folder_id] = pct
        out_devices.append({
            "id": str(d.id), "device_id": d.device_id, "name": d.name,
            "addresses": d.addresses or ["dynamic"], "paused": d.paused,
            "auto_accept": d.auto_accept, "connection": conns.get(d.device_id),
            "last_seen": d.last_seen.isoformat() if d.last_seen else None,
            "last_address": d.last_address,
            "dial_error": (status.get("dial_errors") or {}).get(d.device_id) if running else None,
            "completion": completion,
        })  # fmt: skip
    out_folders = []
    for f in folders:
        path = None
        if f.node_id is not None:
            node = await session.get(Node, f.node_id)
            if node is not None and node.deleted_at is None:
                chain = await files.ancestors(session, node)
                path = "/".join(n.name for n in chain[1:])
        out_folders.append({
            "id": str(f.id), "folder_id": f.folder_id, "label": f.label,
            "node_id": str(f.node_id) if f.node_id else None, "path": path, "type": f.type,
            "devices": [x for x in (f.devices or []) if x in mine], "paused": f.paused,
            "rescan_s": f.rescan_s, "ignore_delete": f.ignore_delete, "ignore": f.ignore,
            "max_conflicts": f.max_conflicts, "order": f.order,
            "status": folder_status.get(f.folder_id),
        })  # fmt: skip
    pending_devices = [
        {"device_id": k, **v}
        for k, v in (status.get("pending_devices") or {}).items()
        if k not in mine
    ]
    pending_folders = []
    for dev_id, offered in (status.get("pending_folders") or {}).items():
        if dev_id not in mine:
            continue
        name = next((d.name for d in devices if d.device_id == dev_id), dev_id[:7])
        for folder_id, info in offered.items():
            own = next((f for f in folders if f.folder_id == folder_id), None)
            if own is not None and dev_id in (own.devices or []):
                continue
            pending_folders.append({
                "device_id": dev_id, "device_name": name, "folder_id": folder_id,
                "label": info.get("label") or folder_id, "time": info.get("time"),
                "existing": str(own.id) if own is not None else None,
            })  # fmt: skip
    nearby = sorted(k for k in (status.get("discovered") or {}) if k not in mine)
    return {
        "running": running,
        "node": status.get("node"),
        "device_id": identity.device_id,
        "name": status.get("name") or "Platform",
        "port": status.get("port") or 0,
        "listen_error": status.get("listen_error") or "",
        "addresses": addresses,
        "devices": out_devices,
        "folders": out_folders,
        "pending_devices": pending_devices if running else [],
        "pending_folders": pending_folders if running else [],
        "nearby": nearby if running else [],
        "is_admin": user.role == "admin",
    }


@router.get("/qr.svg")
async def qr_svg(user: Me, settings: Cfg) -> Response:
    identity = await anyio.to_thread.run_sync(ident.load, settings)
    return Response(
        qr.svg(identity.device_id),
        media_type="image/svg+xml",
        headers={"Cache-Control": "private, max-age=300"},
    )


# -- apparaten -------------------------------------------------------------------------------------


class DeviceIn(BaseModel):
    device_id: str = Field(min_length=52, max_length=80)
    name: str = Field("", max_length=200)
    addresses: list[Annotated[str, Field(max_length=300, pattern=ADDRESS)]] = Field(
        default_factory=lambda: ["dynamic"], max_length=20
    )
    paused: bool = False
    auto_accept: bool = False


class DeviceChange(BaseModel):
    name: str | None = Field(None, max_length=200)
    addresses: list[Annotated[str, Field(max_length=300, pattern=ADDRESS)]] | None = Field(
        None, max_length=20
    )
    paused: bool | None = None
    auto_accept: bool | None = None


async def _own_device(session, user: User, device_pk: uuid.UUID) -> SyncDevice:
    row = await session.get(SyncDevice, device_pk)
    if row is None or row.user_id != user.id:
        raise fail(404, "not_found", "Apparaat niet gevonden")
    return row


@router.post("/devices", status_code=201)
async def add_device(body: DeviceIn, user: Me, session: Session, settings: Cfg) -> dict:
    dev_id = _device_id(body.device_id)
    identity = await anyio.to_thread.run_sync(ident.load, settings)
    if dev_id == identity.device_id:
        raise fail(422, "sync_own_device", "Dit is het apparaat-ID van het platform zelf")
    taken = await session.scalar(
        select(SyncDevice).where(SyncDevice.user_id == user.id, SyncDevice.device_id == dev_id)
    )
    if taken is not None:
        raise fail(409, "sync_device_exists", "Dit apparaat staat er al")
    status = await _status(session)
    pending = (status.get("pending_devices") or {}).get(dev_id) or {}
    row = SyncDevice(
        user_id=user.id,
        device_id=dev_id,
        name=(body.name.strip() or pending.get("name") or dev_id[:7])[:200],
        addresses=body.addresses or ["dynamic"],
        paused=body.paused,
        auto_accept=body.auto_accept,
    )
    session.add(row)
    await session.commit()
    return {"id": str(row.id), "device_id": dev_id}


@router.put("/devices/{device_pk}")
async def change_device(
    device_pk: uuid.UUID, body: DeviceChange, user: Me, session: Session
) -> dict:
    row = await _own_device(session, user, device_pk)
    if body.name is not None:
        row.name = body.name.strip()[:200] or row.device_id[:7]
    if body.addresses is not None:
        row.addresses = body.addresses or ["dynamic"]
    if body.paused is not None:
        row.paused = body.paused
    if body.auto_accept is not None:
        row.auto_accept = body.auto_accept
    await session.commit()
    return {"id": str(row.id)}


@router.delete("/devices/{device_pk}", status_code=204)
async def remove_device(device_pk: uuid.UUID, user: Me, session: Session) -> None:
    row = await _own_device(session, user, device_pk)
    folders = await session.scalars(select(SyncFolder).where(SyncFolder.user_id == user.id))
    for f in folders:
        if row.device_id in (f.devices or []):
            f.devices = [d for d in f.devices if d != row.device_id]
    await session.delete(row)
    await session.commit()


class IgnoreDevice(BaseModel):
    device_id: str = Field(min_length=52, max_length=80)


async def _ignored(session) -> tuple[Setting | None, dict]:
    row = await session.get(Setting, IGNORED_KEY, populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    value.setdefault("devices", {})
    value.setdefault("folders", {})
    return row, {"devices": dict(value["devices"]), "folders": dict(value["folders"])}


@router.post("/pending/devices/ignore", status_code=204)
async def ignore_device(body: IgnoreDevice, user: Me, session: Session) -> None:
    dev_id = _device_id(body.device_id)
    _row, value = await _ignored(session)
    value["devices"][dev_id] = {"time": time.time(), "by": str(user.id)}
    await write_setting(session, IGNORED_KEY, value)
    await session.commit()


# -- mappen ----------------------------------------------------------------------------------------


class FolderIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    folder_id: str | None = Field(None, max_length=64)
    node_id: uuid.UUID | None = None
    type: FolderType = "sendreceive"
    devices: list[str] = Field(default_factory=list, max_length=100)
    paused: bool = False
    rescan_s: int = Field(60, ge=0, le=7 * 24 * 3600)
    ignore_delete: bool = False
    ignore: str = Field("", max_length=50_000)
    max_conflicts: int = Field(10, ge=-1, le=1000)
    order: Order = "random"


class FolderChange(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=200)
    type: FolderType | None = None
    devices: list[str] | None = Field(None, max_length=100)
    paused: bool | None = None
    rescan_s: int | None = Field(None, ge=0, le=7 * 24 * 3600)
    ignore_delete: bool | None = None
    ignore: str | None = Field(None, max_length=50_000)
    max_conflicts: int | None = Field(None, ge=-1, le=1000)
    order: Order | None = None


async def _own_folder(session, user: User, folder_pk: uuid.UUID) -> SyncFolder:
    row = await session.get(SyncFolder, folder_pk)
    if row is None or row.user_id != user.id:
        raise fail(404, "not_found", "Map niet gevonden")
    return row


async def _devices_of(session, user: User, wanted: list[str]) -> list[str]:
    ids = {_device_id(d) for d in wanted}
    known = set(
        await session.scalars(
            select(SyncDevice.device_id).where(
                SyncDevice.user_id == user.id, SyncDevice.device_id.in_(ids)
            )
        )
    )
    if ids - known:
        raise fail(422, "sync_unknown_device", "Voeg het apparaat eerst toe")
    return sorted(ids)


@router.post("/folders", status_code=201)
async def add_folder(body: FolderIn, user: Me, session: Session) -> dict:
    devices = await _devices_of(session, user, body.devices)
    try:
        row = await manage.create_folder(
            session, user, folder_id=body.folder_id or manage.new_folder_id(),
            label=body.label.strip(), node_id=body.node_id, devices=devices, type=body.type,
            paused=body.paused, rescan_s=body.rescan_s, ignore_delete=body.ignore_delete,
            ignore=body.ignore, max_conflicts=body.max_conflicts, order=body.order,
        )  # fmt: skip
    except manage.ManageError as e:
        raise _manage(e) from None
    return {"id": str(row.id), "folder_id": row.folder_id}


@router.put("/folders/{folder_pk}")
async def change_folder(
    folder_pk: uuid.UUID, body: FolderChange, user: Me, session: Session
) -> dict:
    row = await _own_folder(session, user, folder_pk)
    if body.devices is not None:
        row.devices = await _devices_of(session, user, body.devices)
    for key in ("type", "paused", "rescan_s", "ignore_delete", "ignore", "max_conflicts", "order"):
        value = getattr(body, key)
        if value is not None:
            setattr(row, key, value)
    if body.label is not None:
        row.label = body.label.strip()[:200]
    await session.commit()
    return {"id": str(row.id)}


@router.delete("/folders/{folder_pk}", status_code=204)
async def remove_folder(folder_pk: uuid.UUID, user: Me, session: Session) -> None:
    row = await _own_folder(session, user, folder_pk)
    await session.delete(row)
    await session.commit()


@router.post("/folders/{folder_pk}/{action}", status_code=204)
async def folder_action(
    folder_pk: uuid.UUID,
    action: Literal["scan", "override", "revert", "reset"],
    user: Me,
    session: Session,
) -> None:
    row = await _own_folder(session, user, folder_pk)
    if action == "override" and row.type != "sendonly":
        raise fail(409, "sync_not_sendonly", "Alleen voor een map die alleen verzendt")
    if action == "revert" and row.type != "receiveonly":
        raise fail(409, "sync_not_receiveonly", "Alleen voor een map die alleen ontvangt")
    row.requested = action
    await session.commit()


@router.get("/folders/{folder_pk}/changes")
async def changes(folder_pk: uuid.UUID, user: Me, session: Session, settings: Cfg) -> list[dict]:
    row = await _own_folder(session, user, folder_pk)
    found = await session.scalars(
        select(SyncFile)
        .where(SyncFile.folder_id == row.id, SyncFile.device == store.LOCAL)
        .order_by(SyncFile.sequence.desc())
        .limit(50)
    )
    identity = await anyio.to_thread.run_sync(ident.load, settings)
    names = {identity.short: "platform"}
    for d in await session.scalars(select(SyncDevice).where(SyncDevice.user_id == user.id)):
        try:
            names[ident.short_id(ident.parse_id(d.device_id))] = d.name
        except ident.BadDeviceId:
            continue
    out = []
    for f in found:
        by = store.u64(f.modified_by)
        node = await session.get(Node, f.node_id) if f.node_id and not f.deleted else None
        live = node is not None and node.deleted_at is None
        out.append({
            "name": f.name, "deleted": f.deleted, "dir": f.type == 1, "size": f.size,
            "modified": datetime.fromtimestamp(f.modified_s, UTC).isoformat(),
            "by": names.get(by, ident.short_text(by)), "by_platform": by == identity.short,
            "node_id": str(node.id) if live else None,
            "parent_id": str(node.parent_id) if live and node.parent_id else None,
        })  # fmt: skip
    return out


class PendingFolder(BaseModel):
    device_id: str = Field(min_length=52, max_length=80)
    folder_id: str = Field(min_length=1, max_length=64)
    label: str = Field("", max_length=200)
    node_id: uuid.UUID | None = None
    type: FolderType = "sendreceive"


@router.post("/pending/folders/accept", status_code=201)
async def accept_folder(body: PendingFolder, user: Me, session: Session, settings: Cfg) -> dict:
    dev_id = (await _devices_of(session, user, [body.device_id]))[0]
    try:
        row = await manage.accept_folder(
            settings, user.id, dev_id, body.folder_id, body.label or body.folder_id,
            node_id=body.node_id, type=body.type,
        )  # fmt: skip
    except manage.ManageError as e:
        raise _manage(e) from None
    return {"id": str(row.id), "folder_id": row.folder_id}


@router.post("/pending/folders/ignore", status_code=204)
async def ignore_folder(body: PendingFolder, user: Me, session: Session) -> None:
    dev_id = (await _devices_of(session, user, [body.device_id]))[0]
    _row, value = await _ignored(session)
    per = dict(value["folders"].get(dev_id) or {})
    per[body.folder_id] = {"time": time.time(), "by": str(user.id)}
    value["folders"][dev_id] = per
    await write_setting(session, IGNORED_KEY, value)
    await session.commit()


@router.get("/conflicts")
async def conflicts(user: Me, session: Session) -> list[dict]:
    folders = {
        f.id: f
        for f in await session.scalars(select(SyncFolder).where(SyncFolder.user_id == user.id))
    }
    if not folders:
        return []
    found = await session.scalars(
        select(SyncFile)
        .where(
            SyncFile.folder_id.in_(list(folders)),
            SyncFile.device == store.LOCAL,
            SyncFile.deleted.is_(False),
            SyncFile.name.contains(".sync-conflict-"),
        )
        .order_by(SyncFile.name)
        .limit(500)
    )
    out = []
    for f in found:
        node = await session.get(Node, f.node_id) if f.node_id else None
        if node is None or node.deleted_at is not None:
            continue
        out.append({
            "folder": str(f.folder_id), "label": folders[f.folder_id].label, "name": f.name,
            "node_id": str(node.id), "parent_id": str(node.parent_id) if node.parent_id else None,
            "size": f.size, "modified": datetime.fromtimestamp(f.modified_s, UTC).isoformat(),
        })  # fmt: skip
    return out


# -- identiteit (beheerder) ---------------------------------------------------------------------


class IdentityIn(BaseModel):
    cert: str = Field(min_length=100, max_length=20_000)
    key: str = Field(min_length=100, max_length=20_000)


@router.post("/identity")
async def take_identity(body: IdentityIn, admin: AdminUser, settings: Cfg) -> dict:
    """Het certificaat en de sleutel van een bestaande Syncthing (cert.pem, key.pem): het
    platform krijgt dan zijn apparaat-ID, en de andere apparaten verbinden voortaan hier."""
    try:
        identity = await anyio.to_thread.run_sync(
            ident.replace, settings, body.cert.encode(), body.key.encode()
        )
    except ValueError:
        raise fail(
            422, "sync_bad_identity", "Certificaat en sleutel horen niet bij elkaar"
        ) from None
    return {"device_id": identity.device_id}
