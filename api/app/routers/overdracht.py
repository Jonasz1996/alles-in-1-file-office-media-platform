"""Overdracht (plugin `overdracht`, docs/overdracht.md): de Gokapi- en WeTransfer-vervanger.

Versturen: bestanden uploaden en een downloadlink delen, met een maximum aantal downloads,
een vervaldatum en een wachtwoord (alle drie optioneel), en een log van elke download (tijd,
IP, user-agent). Ontvangen: een ontvangstlink waarmee iemand zonder account bestanden bij jou
zet, met een maximum aantal bestanden en bytes. Geen grens op de grootte van een bestand: het
uploaden is hervatbaar (tus, zoals in Bestanden) en alleen je quotum en de schijf tellen.

De bestanden zijn gewone bestanden in Bestanden, in de map Overdrachten/<titel> (of
Overdrachten/Ontvangen/<titel>): ontdubbeling, quotum, virusscan en previews komen mee, en wat
je daar zelf toevoegt of weghaalt, zit ook in de overdracht.

Ingelogd (eigenaar):
    GET    /api/v1/overdracht                       → [overdracht] (beheerder: ?alle=1)
    POST   /api/v1/overdracht                       {kind, title, ...} → overdracht (201)
    GET    /api/v1/overdracht/{id}                  → overdracht met files en log
    PATCH  /api/v1/overdracht/{id}                  {title?, message?, max_downloads?, ...}
    DELETE /api/v1/overdracht/{id}?bestanden=1      → 204 (bestanden naar de prullenbak)
    DELETE /api/v1/overdracht/{id}/log              → 204
    POST   /api/v1/overdracht/{id}/tus              tus-create zonder groottegrens; daarna
                                                    gewoon /api/v1/tus/{upload} (HEAD/PATCH)
Publiek (de pagina /o/<token>, zonder account):
    POST   /api/v1/overdracht/publiek/open          {token, password?} → {key, expires_in, info}
    GET    /api/v1/overdracht/publiek/info          → info (Bearer of ?key=)
    GET    /api/v1/overdracht/publiek/bestand/{id}  → het bestand (telt als download)
    GET    /api/v1/overdracht/publiek/zip           → alles als zip (telt als één download)
    GET    /api/v1/overdracht/publiek/direct/{token}/{id}/{naam}  directe link (hotlink, alleen
                                                    zonder wachtwoord; telt als download)
    POST/HEAD/PATCH/DELETE /api/v1/overdracht/publiek/tus[/{upload}]   ontvangen (tus)

Tellen: een download telt één keer, bij het begin (geen Range, of Range vanaf 0); een
hervatte download (Range verder dan 0) en HEAD tellen niet. Het maximum wordt atomair
gecontroleerd (UPDATE ... WHERE downloads < max), zodat twee tegelijk er nooit één te veel geven.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, events, notify, photodate
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment
from app.models import Node, Share, Transfer, TransferLog, Upload, User
from app.routers import archive, uploads
from app.routers import files as files_router
from app.routers.files import Gone, Store, Utc, clean_name, send_file
from app.routers.uploads import Tus, Uploader
from app.security import (
    KEY_EXPIRED,
    CurrentUser,
    RateLimiter,
    check_password,
    client_ip,
    link_key,
    new_password_hash,
    password_print,
    read_link_key,
)
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/overdracht", tags=["overdracht"])
log = logging.getLogger("platform.overdracht")
_bearer = HTTPBearer(auto_error=False)

FOLDER = "Overdrachten"
RECEIVED = "Ontvangen"
MIN_PASSWORD = 6
MAX_LIST = 5000  # zoveel bestanden toont de downloadpagina hooguit
LOG_SHOWN = 500
MAX_DEPTH = 10  # submappen bij het uploaden van een map

NOT_FOUND = {"message": "Deze overdracht bestaat niet (meer)", "code": "transfer_not_found"}
EXPIRED = {"message": "Deze overdracht is verlopen", "code": "transfer_expired"}
USED_UP = {
    "message": "Deze overdracht is al zo vaak gedownload als toegestaan",
    "code": "transfer_used_up",
}
FULL = {"message": "Deze ontvangstlink zit vol", "code": "transfer_full"}
PASSWORD_REQUIRED = {
    "message": "Voor deze overdracht is een wachtwoord nodig",
    "code": "password_required",
}
WRONG_PASSWORD = {"message": "Wachtwoord klopt niet", "code": "wrong_password"}
RATE_LIMITED = {"message": "Te veel pogingen; probeer het straks opnieuw", "code": "rate_limited"}
WRONG_KIND = {"message": "Dat kan niet met deze overdracht", "code": "wrong_kind"}

open_limiter = RateLimiter(30, 60, RATE_LIMITED)
upload_limiter = RateLimiter(200, 3600, RATE_LIMITED)
password_limiter = RateLimiter(
    10,
    600,
    {
        "message": "Te vaak een fout wachtwoord; probeer het over een paar minuten opnieuw",
        "code": "rate_limited",
    },
)
_password_locks: dict[uuid.UUID, asyncio.Lock] = {}


# --- modellen -----------------------------------------------------------------------------


class FileOut(BaseModel):
    id: uuid.UUID
    path: str
    size: int
    mime: str | None = None


class LogOut(BaseModel):
    at: Utc
    event: str
    name: str | None
    size: int | None
    counted: bool
    ip: str
    user_agent: str


class TransferOut(BaseModel):
    id: uuid.UUID
    kind: Literal["send", "receive"]
    url: str
    title: str
    message: str
    folder_id: uuid.UUID | None
    has_password: bool
    expires_at: Utc | None
    max_downloads: int | None
    downloads: int
    max_files: int | None
    max_bytes: int | None
    delete_files: bool
    notify: bool
    created_at: Utc
    ended_at: Utc | None
    state: Literal["open", "expired", "used_up", "ended"]
    file_count: int = 0
    total_bytes: int = 0
    last_event: Utc | None = None
    owner_name: str | None = None
    files: list[FileOut] | None = None
    log: list[LogOut] | None = None


class NewTransfer(BaseModel):
    kind: Literal["send", "receive"] = "send"
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(default="", max_length=5000)
    # Een bestaande eigen map versturen (uit Bestanden) in plaats van een nieuwe
    folder_id: uuid.UUID | None = None
    password: str | None = Field(default=None, max_length=200)
    expires_at: datetime | None = None
    max_downloads: int | None = Field(default=None, ge=1, le=1_000_000)
    max_files: int | None = Field(default=None, ge=1, le=1_000_000)
    max_bytes: int | None = Field(default=None, ge=1)
    delete_files: bool | None = None
    notify: bool = False


class TransferChange(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    message: str | None = Field(default=None, max_length=5000)
    # "" haalt het wachtwoord weg
    password: str | None = Field(default=None, max_length=200)
    # null = geen vervaldatum / onbeperkt; weglaten laat het staan
    expires_at: datetime | None = None
    max_downloads: int | None = Field(default=None, ge=1, le=1_000_000)
    max_files: int | None = Field(default=None, ge=1, le=1_000_000)
    max_bytes: int | None = Field(default=None, ge=1)
    delete_files: bool | None = None
    notify: bool | None = None
    # De teller terug op 0 (opnieuw openzetten na "op")
    reset_downloads: bool = False


class PublicInfo(BaseModel):
    kind: Literal["send", "receive"]
    title: str
    message: str
    owner_name: str
    expires_at: Utc | None
    downloads_left: int | None
    files: list[FileOut]
    total_bytes: int
    # Ontvangen: hoeveel er nog bij mag (None = onbeperkt)
    files_left: int | None = None
    bytes_left: int | None = None


class Opened(BaseModel):
    key: str
    expires_in: int
    info: PublicInfo


class OpenBody(BaseModel):
    token: str = Field(max_length=200)
    password: str | None = Field(default=None, max_length=200)


# --- hulp ---------------------------------------------------------------------------------


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def state_of(t: Transfer, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if t.ended_at is not None:
        return "ended"
    if t.expires_at is not None and _utc(t.expires_at) <= now:
        return "expired"
    if t.kind == "send" and t.max_downloads is not None and t.downloads >= t.max_downloads:
        return "used_up"
    return "open"


def _closed(t: Transfer) -> None:
    state = state_of(t)
    if state == "used_up":
        raise errors.fail(410, **USED_UP)
    if state != "open":
        raise errors.fail(410, **EXPIRED)


async def _password(body_password: str | None) -> str | None:
    if not body_password:
        return None
    if len(body_password) < MIN_PASSWORD:
        raise errors.fail(
            422,
            "password_too_short",
            f"Een wachtwoord heeft minstens {MIN_PASSWORD} tekens",
            min=MIN_PASSWORD,
        )
    return await new_password_hash(body_password)


async def _dir(session: AsyncSession, owner: User, parent: Node, name: str, fresh: bool) -> Node:
    """Een map met deze naam in parent: de bestaande (fresh=False), of een nieuwe met een vrije
    naam (fresh=True: "Foto's (2)")."""
    name = clean_name(name)
    if not fresh:
        found = await files_router.sibling(session, parent.id, name)
        if found is not None and found.kind == "dir" and found.deleted_at is None:
            return found
    candidate, i = name, 1
    while await files_router.sibling(session, parent.id, candidate):
        i += 1
        candidate = files_router.numbered(name, i)
    folder = Node(parent_id=parent.id, owner_id=owner.id, name=candidate, kind="dir")
    session.add(folder)
    await session.flush()
    return folder


def _safe_title(title: str) -> str:
    title = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", title).strip(" .")
    return title[:120] or "Bestandsoverdracht"


async def _new_folder(session: AsyncSession, user: User, kind: str, title: str) -> Node:
    root = await session.get(Node, user.root_id)
    if root is None:
        raise errors.fail(409, "no_root", "Je hebt geen eigen bestanden")
    base = await _dir(session, user, root, FOLDER, fresh=False)
    if kind == "receive":
        base = await _dir(session, user, base, RECEIVED, fresh=False)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    folder = await _dir(session, user, base, f"{_safe_title(title)} ({stamp})", fresh=True)
    return folder


async def _files(session: AsyncSession, folder_id: uuid.UUID | None) -> list[FileOut]:
    """De bestanden onder de map (niet uit de prullenbak), met het pad onder de map."""
    if folder_id is None:
        return []
    folder = await session.get(Node, folder_id)
    if folder is None or folder.deleted_at is not None:
        return []
    found = files_router.tree(folder_id, live=True)
    rows = (
        await session.execute(
            select(Node.id, Node.parent_id, Node.name, Node.kind, Node.size, Node.mime)
            .join(found, Node.id == found.c.id)
            .order_by(found.c.depth, Node.search_name)
            .limit(MAX_LIST * 2)
        )
    ).all()
    paths: dict[uuid.UUID, str] = {folder_id: ""}
    out: list[FileOut] = []
    for row in rows:
        if row.id == folder_id or row.parent_id not in paths:
            continue
        path = f"{paths[row.parent_id]}{row.name}"
        if row.kind == "dir":
            paths[row.id] = path + "/"
        elif row.kind == "file":
            out.append(FileOut(id=row.id, path=path, size=row.size, mime=row.mime))
            if len(out) >= MAX_LIST:
                break
    return out


def _url(t: Transfer) -> str:
    return f"/o/{t.token}"


async def _out(
    session: AsyncSession, t: Transfer, detail: bool = False, owner_name: str | None = None
) -> TransferOut:
    files = await _files(session, t.folder_id)
    last = await session.scalar(
        select(func.max(TransferLog.at)).where(
            TransferLog.transfer_id == t.id, TransferLog.event.in_(("download", "zip", "upload"))
        )
    )
    out = TransferOut(
        id=t.id,
        kind=t.kind,  # type: ignore[arg-type]
        url=_url(t),
        title=t.title,
        message=t.message,
        folder_id=t.folder_id,
        has_password=t.password_hash is not None,
        expires_at=t.expires_at,
        max_downloads=t.max_downloads,
        downloads=t.downloads,
        max_files=t.max_files,
        max_bytes=t.max_bytes,
        delete_files=t.delete_files,
        notify=t.notify,
        created_at=t.created_at,
        ended_at=t.ended_at,
        state=state_of(t),  # type: ignore[arg-type]
        file_count=len(files),
        total_bytes=sum(f.size for f in files),
        last_event=last,
        owner_name=owner_name,
    )
    if detail:
        out.files = files
        rows = (
            await session.scalars(
                select(TransferLog)
                .where(TransferLog.transfer_id == t.id)
                .order_by(TransferLog.at.desc())
                .limit(LOG_SHOWN)
            )
        ).all()
        out.log = [
            LogOut(
                at=r.at,
                event=r.event,
                name=r.name,
                size=r.size,
                counted=r.counted,
                ip=r.ip,
                user_agent=r.user_agent,
            )
            for r in rows
        ]
    return out


async def _own(session: AsyncSession, user: User, transfer_id: uuid.UUID) -> Transfer:
    t = await session.get(Transfer, transfer_id, populate_existing=True)
    if t is None or (t.owner_id != user.id and user.role != "admin"):
        raise errors.fail(404, **NOT_FOUND)
    return t


def _log(
    session: AsyncSession,
    t: Transfer,
    request: Request | None,
    event: str,
    name: str | None = None,
    size: int | None = None,
    counted: bool = False,
) -> None:
    ip = client_ip(request) if request is not None else ""
    agent = (request.headers.get("user-agent", "") if request is not None else "")[:500]
    session.add(
        TransferLog(
            transfer_id=t.id,
            at=datetime.now(UTC),
            event=event,
            name=name[:255] if name else None,
            size=size,
            counted=counted,
            ip=ip[:45],
            user_agent=agent,
        )
    )


async def _tell(session: AsyncSession, t: Transfer, event: str, name: str | None) -> None:
    """Na de commit: live bijwerken bij de eigenaar en (als hij dat wil) een melding."""
    events.publish([t.owner_id], "overdracht", {"id": str(t.id)})
    if t.notify:
        await notify.add(
            session,
            [t.owner_id],
            "transfer",
            {"title": t.title, "event": event, "name": name or ""},
            link=f"/overdracht/{t.id}",
        )


# --- ingelogd -----------------------------------------------------------------------------


@router.get("")
async def list_transfers(
    user: CurrentUser, session: Session, alle: bool = False
) -> list[TransferOut]:
    """Je eigen overdrachten, nieuwste eerst. Een beheerder ziet met ?alle=1 die van iedereen."""
    query = select(Transfer).order_by(Transfer.created_at.desc())
    if not (alle and user.role == "admin"):
        query = query.where(Transfer.owner_id == user.id)
    rows = (await session.scalars(query.limit(1000))).all()
    names: dict[uuid.UUID, str] = {}
    if alle and user.role == "admin":
        owners = {r.owner_id for r in rows}
        if owners:
            names = dict(
                (
                    await session.execute(
                        select(User.id, User.display_name).where(User.id.in_(owners))
                    )
                ).all()
            )
    return [await _out(session, t, owner_name=names.get(t.owner_id)) for t in rows]


@router.post("", status_code=201)
async def create(body: NewTransfer, user: CurrentUser, session: Session) -> TransferOut:
    if user.role == "guest" or user.root_id is None:
        raise errors.fail(403, "guest", "Een gast kan geen overdracht maken")
    if body.folder_id is not None:
        found = await files_router.get_live_dir(session, user, body.folder_id, "owner")
        folder = found.node
        if folder.parent_id is None:
            raise errors.fail(422, "root", "Je hoofdmap kan je niet als overdracht versturen")
        own_folder = True
    else:
        folder = await _new_folder(session, user, body.kind, body.title)
        own_folder = False
    t = Transfer(
        owner_id=user.id,
        token=secrets.token_urlsafe(24),
        kind=body.kind,
        title=body.title.strip(),
        message=body.message.strip(),
        folder_id=folder.id,
        password_hash=await _password(body.password),
        expires_at=body.expires_at,
        max_downloads=body.max_downloads if body.kind == "send" else None,
        max_files=body.max_files if body.kind == "receive" else None,
        max_bytes=body.max_bytes if body.kind == "receive" else None,
        # Een bestaande map uit Bestanden blijft standaard staan; een nieuwe overdracht ruimt op
        delete_files=body.delete_files if body.delete_files is not None else not own_folder,
        notify=body.notify,
        created_at=datetime.now(UTC),
    )
    if body.kind == "receive":
        # De uploadlink erachter (tus via een link, zoals /s/<token>); zijn token gaat nooit
        # naar buiten: de ontvangstpagina gebruikt het token van de overdracht
        share = Share(
            node_id=folder.id,
            owner_id=user.id,
            token=secrets.token_urlsafe(32),
            permission="upload",
            label=f"Overdracht: {t.title}"[:100],
            expires_at=body.expires_at,
        )
        session.add(share)
        await session.flush()
        t.share_id = share.id
    session.add(t)
    await session.commit()
    if not own_folder:
        await files_router.notify(session, folder, "node.created")
    return await _out(session, t, detail=True)


@router.get("/{transfer_id:uuid}")
async def get_transfer(transfer_id: uuid.UUID, user: CurrentUser, session: Session) -> TransferOut:
    return await _out(session, await _own(session, user, transfer_id), detail=True)


@router.patch("/{transfer_id:uuid}")
async def change(
    transfer_id: uuid.UUID, body: TransferChange, user: CurrentUser, session: Session
) -> TransferOut:
    t = await _own(session, user, transfer_id)
    sent = body.model_fields_set
    if body.title is not None:
        t.title = body.title.strip()
    if body.message is not None:
        t.message = body.message.strip()
    if body.password is not None:
        t.password_hash = await _password(body.password)
    if "expires_at" in sent:
        t.expires_at = body.expires_at
    if "max_downloads" in sent:
        t.max_downloads = body.max_downloads
    if "max_files" in sent:
        t.max_files = body.max_files
    if "max_bytes" in sent:
        t.max_bytes = body.max_bytes
    if body.delete_files is not None:
        t.delete_files = body.delete_files
    if body.notify is not None:
        t.notify = body.notify
    if body.reset_downloads:
        t.downloads = 0
    # Opnieuw open als de nieuwe grenzen het toelaten (en de map er nog is)
    if t.ended_at is not None:
        folder = t.folder_id and await session.get(Node, t.folder_id)
        t.ended_at = None
        if (
            state_of(t) != "open"
            or not folder
            or folder.deleted_at is not None
            or await files_router.is_trashed(session, folder)
        ):
            t.ended_at = datetime.now(UTC)
    if t.share_id is not None:
        share = await session.get(Share, t.share_id)
        if share is not None:
            share.expires_at = t.expires_at if t.ended_at is None else datetime.now(UTC)
    await session.commit()
    events.publish([t.owner_id], "overdracht", {"id": str(t.id)})
    return await _out(session, t, detail=True)


@router.delete("/{transfer_id:uuid}", status_code=204)
async def remove(
    transfer_id: uuid.UUID, user: CurrentUser, session: Session, bestanden: bool = False
) -> None:
    """De overdracht weg (met zijn log); met ?bestanden=1 ook de map naar de prullenbak."""
    t = await _own(session, user, transfer_id)
    folder = t.folder_id and await session.get(Node, t.folder_id)
    if t.share_id is not None:
        await session.execute(delete(Share).where(Share.id == t.share_id))
    await session.delete(t)
    trashed = False
    if bestanden and folder and folder.deleted_at is None and folder.parent_id is not None:
        folder.deleted_at = datetime.now(UTC)
        trashed = True
    await session.commit()
    if trashed:
        await files_router.notify(session, folder, "node.deleted")
    events.publish([t.owner_id], "overdracht", {"id": str(t.id)})


@router.delete("/{transfer_id:uuid}/log", status_code=204)
async def clear_log(transfer_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    t = await _own(session, user, transfer_id)
    await session.execute(delete(TransferLog).where(TransferLog.transfer_id == t.id))
    await session.commit()


async def _subdir(session: AsyncSession, owner: User, folder: Node, path: str) -> Node:
    """De submap voor een bestand uit een geüploade map (metadata "path": "a/b")."""
    parts = [p for p in path.replace("\\", "/").split("/") if p.strip()][:MAX_DEPTH]
    target = folder
    for part in parts:
        target = await _dir(session, owner, target, part, fresh=False)
    if parts:
        await session.commit()
    return target


@router.post("/{transfer_id:uuid}/tus", status_code=201)
async def tus_create(
    transfer_id: uuid.UUID,
    _: Tus,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    upload_length: Annotated[int, Header()],
    upload_metadata: Annotated[str | None, Header()] = None,
) -> Response:
    """Een bestand in de overdracht, zonder de grens MAX_UPLOAD_BYTES van Bestanden (alleen het
    quotum en de schijf tellen). Daarna gaat het verder over /api/v1/tus/{upload}."""
    t = await _own(session, user, transfer_id)
    if t.owner_id != user.id or t.folder_id is None:
        raise errors.fail(404, **NOT_FOUND)
    if upload_length < 0:
        raise errors.fail(400, "bad_length", "Upload-Length mag niet negatief zijn")
    meta = uploads.parse_metadata(upload_metadata)
    name = clean_name(meta.get("filename", ""))
    found = await files_router.get_live_dir(session, user, t.folder_id, "owner")
    parent = await _subdir(session, user, found.node, meta.get("path", ""))
    upload = await uploads.start(
        session,
        settings,
        user,
        parent,
        name,
        "rename",
        upload_length,
        created_by=user.id,
        client_mtime=photodate.from_ms(meta.get("lastmodified")),
    )
    headers = uploads._headers(upload, Location=f"/api/v1/tus/{upload.id}")
    if upload_length == 0:
        node = await uploads.finish(session, settings, blobs, Uploader(user=user), upload)
        headers["Platform-Node-Id"] = str(node.id)
    return Response(status_code=201, headers=headers)


# --- publiek ------------------------------------------------------------------------------


async def _public_info(session: AsyncSession, t: Transfer) -> PublicInfo:
    owner = await session.get(User, t.owner_id)
    files = await _files(session, t.folder_id) if t.kind == "send" else []
    info = PublicInfo(
        kind=t.kind,  # type: ignore[arg-type]
        title=t.title,
        message=t.message,
        owner_name=owner.display_name if owner else "",
        expires_at=t.expires_at,
        downloads_left=(
            max(0, t.max_downloads - t.downloads) if t.max_downloads is not None else None
        ),
        files=files,
        total_bytes=sum(f.size for f in files),
    )
    if t.kind == "receive":
        count, size = await _received(session, t)
        info.files_left = max(0, t.max_files - count) if t.max_files is not None else None
        info.bytes_left = max(0, t.max_bytes - size) if t.max_bytes is not None else None
    return info


async def _received(session: AsyncSession, t: Transfer) -> tuple[int, int]:
    """Hoeveel bestanden en bytes er al via deze ontvangstlink kwamen of onderweg zijn: de
    bestanden in de map en de lopende uploads van de link."""
    files = await _files(session, t.folder_id)
    pending = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Upload.size), 0)).where(
                Upload.share_id == t.share_id, Upload.node_id.is_(None)
            )
        )
    ).one()
    return len(files) + int(pending[0] or 0), sum(f.size for f in files) + int(pending[1] or 0)


async def _live(session: AsyncSession, t: Transfer | None) -> Transfer:
    """Bestaat hij, is de eigenaar niet geblokkeerd en de map er nog?"""
    if t is None:
        raise errors.fail(404, **NOT_FOUND)
    owner = await session.get(User, t.owner_id)
    if owner is None or owner.disabled_at is not None:
        raise errors.fail(404, **NOT_FOUND)
    folder = t.folder_id and await session.get(Node, t.folder_id)
    if not folder or folder.deleted_at is not None:
        raise errors.fail(410, **EXPIRED)
    if await files_router.is_trashed(session, folder):
        raise errors.fail(410, **EXPIRED)
    return t


@router.post("/publiek/open")
async def public_open(
    body: OpenBody,
    request: Request,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Opened:
    ip = client_ip(request)
    open_limiter.check(ip)
    if not body.token:
        raise errors.fail(404, **NOT_FOUND)
    t = await _live(
        session, await session.scalar(select(Transfer).where(Transfer.token == body.token))
    )
    _closed(t)
    if t.password_hash is not None:
        password_limiter.refuse(str(t.id))
        if not body.password:
            raise errors.fail(401, **PASSWORD_REQUIRED)
        await session.commit()
        async with _password_locks.setdefault(t.id, asyncio.Lock()):
            password_limiter.refuse(str(t.id))
            if not await check_password(t.password_hash, body.password):
                password_limiter.add(str(t.id))
                _log(session, t, request, "password")
                await session.commit()
                raise errors.fail(401, **WRONG_PASSWORD)
    key, expires_in = link_key(settings, t.id, t.password_hash, t.expires_at)
    _log(session, t, request, "open")
    await session.commit()
    return Opened(key=key, expires_in=expires_in, info=await _public_info(session, t))


async def current_transfer(
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    key: Annotated[str | None, Query(max_length=2000)] = None,
) -> Transfer:
    raw = creds.credentials if creds is not None else key
    if not raw:
        raise errors.fail(401, **KEY_EXPIRED)
    transfer_id, fingerprint = read_link_key(settings, raw)
    t = await _live(session, await session.get(Transfer, transfer_id, populate_existing=True))
    if fingerprint != password_print(t.password_hash):
        raise errors.fail(401, **KEY_EXPIRED)
    return t


CurrentTransfer = Annotated[Transfer, Depends(current_transfer)]


@router.get("/publiek/info")
async def public_info(t: CurrentTransfer, session: Session) -> PublicInfo:
    _closed(t)
    return await _public_info(session, t)


def _counts(request: Request) -> bool:
    """Telt dit verzoek als download? Alleen GET, en niet als het een hervatting is."""
    if request.method != "GET":
        return False
    rng = request.headers.get("range", "").replace(" ", "").lower()
    return not rng or rng.startswith("bytes=0-")


async def _take(session: AsyncSession, t: Transfer) -> None:
    """Eén download afnemen, atomair: op = 410."""
    result = await session.execute(
        update(Transfer)
        .where(
            Transfer.id == t.id,
            Transfer.ended_at.is_(None),
            (Transfer.max_downloads.is_(None)) | (Transfer.downloads < Transfer.max_downloads),
        )
        .values(downloads=Transfer.downloads + 1)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        await session.rollback()
        raise errors.fail(410, **USED_UP)


async def _inside(session: AsyncSession, t: Transfer, node_id: uuid.UUID) -> Node:
    """Het bestand, als het onder de map van de overdracht ligt (en niet in de prullenbak)."""
    node = await session.get(Node, node_id)
    if node is None or node.kind != "file" or node.deleted_at is not None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    step = node
    for _ in range(64):
        if step.parent_id is None:
            break
        if step.parent_id == t.folder_id:
            return node
        step = await session.get(Node, step.parent_id)
        if step is None or step.deleted_at is not None:
            break
    raise errors.fail(404, "not_found", "Niet gevonden")


async def _download(
    request: Request,
    t: Transfer,
    node_id: uuid.UUID,
    session: AsyncSession,
    settings: Settings,
    inline: bool,
) -> Response:
    if t.kind != "send":
        raise errors.fail(403, **WRONG_KIND)
    counted = _counts(request)
    if counted:
        _closed(t)
    elif state_of(t) in ("expired", "ended"):
        # Een hervatting (of HEAD) mag ook nog na de laatste telbare download
        raise errors.fail(410, **EXPIRED)
    node = await _inside(session, t, node_id)
    if counted:
        await _take(session, t)
    if request.method == "GET":
        event = "download" if counted else "resume"
        _log(session, t, request, event, node.name, node.size, counted)
    await session.commit()
    if counted:
        await _tell(session, t, "download", node.name)
    await session.close()
    return await send_file(node, settings, None, inline)


@router.get("/publiek/bestand/{node_id}")
@router.head("/publiek/bestand/{node_id}", include_in_schema=False)
async def public_file(
    node_id: uuid.UUID,
    request: Request,
    t: CurrentTransfer,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    return await _download(request, t, node_id, session, settings, inline=False)


@router.get("/publiek/direct/{token}/{node_id}/{name}")
@router.head("/publiek/direct/{token}/{node_id}/{name}", include_in_schema=False)
async def public_direct(
    token: str,
    node_id: uuid.UUID,
    name: str,
    request: Request,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Directe link naar één bestand (zoals een hotlink in Gokapi): alleen zonder wachtwoord.
    Telt als download; afbeeldingen en video openen in de browser."""
    t = await _live(session, await session.scalar(select(Transfer).where(Transfer.token == token)))
    if t.password_hash is not None:
        raise errors.fail(401, **PASSWORD_REQUIRED)
    return await _download(request, t, node_id, session, settings, inline=True)


@router.get("/publiek/zip")
async def public_zip(
    request: Request,
    t: CurrentTransfer,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """Alles in één zip (telt als één download)."""
    if t.kind != "send":
        raise errors.fail(403, **WRONG_KIND)
    _closed(t)
    folder = await session.get(Node, t.folder_id)
    entries = await archive.entries_of(session, [folder], BlobStore(settings.blob_dir))
    # Zonder de map zelf: de bestanden staan bovenaan in de zip
    prefix = f"{entries[0].path}/" if entries else ""
    entries = [
        archive.Entry(e.path[len(prefix) :], e.kind, e.source, e.modified_at)
        for e in entries[1:]
        if e.path.startswith(prefix)
    ]
    await _take(session, t)
    total = sum(f.size for f in await _files(session, t.folder_id))
    _log(session, t, request, "zip", f"{t.title}.zip", total, True)
    await session.commit()
    await _tell(session, t, "download", f"{t.title}.zip")
    await session.close()
    return StreamingResponse(
        archive._stream(entries),
        media_type="application/zip",
        headers={
            "Content-Disposition": attachment(f"{_safe_title(t.title)}.zip", "overdracht.zip"),
            "Cache-Control": "no-store",
        },
    )


# --- ontvangen via een link (tus) ---------------------------------------------------------


async def _receiver(session: AsyncSession, t: Transfer) -> Share:
    if t.kind != "receive" or t.share_id is None:
        raise errors.fail(403, **WRONG_KIND)
    share = await session.get(Share, t.share_id, populate_existing=True)
    if share is None:
        raise errors.fail(410, **EXPIRED)
    return share


def _room(t_id: uuid.UUID, share_id: uuid.UUID, folder_id: uuid.UUID, size: int):
    """Controle onder het slot van de eigenaar (uploads.start): de link is nog open en er past
    nog een bestand van deze grootte in."""
    link_ok = uploads.link_open(share_id, folder_id)

    async def check(session: AsyncSession) -> None:
        await link_ok(session)
        t = await session.get(Transfer, t_id, populate_existing=True)
        if t is None or state_of(t) != "open":
            raise Gone
        count, used = await _received(session, t)
        if (t.max_files is not None and count + 1 > t.max_files) or (
            t.max_bytes is not None and used + size > t.max_bytes
        ):
            raise errors.fail(413, **FULL, headers=uploads._headers())

    return check


@router.options("/publiek/tus")
async def tus_options(settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    return uploads.capabilities(settings)


@router.post("/publiek/tus", status_code=201)
async def public_tus_create(
    request: Request,
    _: Tus,
    t: CurrentTransfer,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    upload_length: Annotated[int, Header()],
    upload_metadata: Annotated[str | None, Header()] = None,
) -> Response:
    _closed(t)
    share = await _receiver(session, t)
    upload_limiter.check(client_ip(request))
    if upload_length < 0:
        raise errors.fail(400, "bad_length", "Upload-Length mag niet negatief zijn")
    meta = uploads.parse_metadata(upload_metadata)
    name = clean_name(meta.get("filename", ""))
    owner = await session.get(User, t.owner_id)
    folder = await session.get(Node, t.folder_id)
    try:
        upload = await uploads.start(
            session,
            settings,
            owner,
            folder,
            name,
            "rename",
            upload_length,
            created_by=None,
            share_id=share.id,
            guard=_room(t.id, share.id, folder.id, upload_length),
            client_mtime=photodate.from_ms(meta.get("lastmodified")),
        )
    except Gone:
        raise errors.fail(410, **EXPIRED, headers=uploads._headers()) from None
    headers = uploads._headers(upload, Location=f"/api/v1/overdracht/publiek/tus/{upload.id}")
    if upload_length == 0:
        await uploads.finish(session, settings, blobs, Uploader(link=share), upload)
        await _received_one(session, t.id, request, name, 0)
    return Response(status_code=201, headers=headers)


async def _received_one(
    session: AsyncSession, t_id: uuid.UUID, request: Request, name: str, size: int
) -> None:
    t = await session.get(Transfer, t_id, populate_existing=True)
    if t is None:
        return
    _log(session, t, request, "upload", name, size, False)
    await session.commit()
    await _tell(session, t, "upload", name)


@router.head("/publiek/tus/{upload_id}")
async def public_tus_head(
    upload_id: uuid.UUID,
    _: Tus,
    t: CurrentTransfer,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    share = await _receiver(session, t)
    return await uploads.status(session, settings, blobs, Uploader(link=share), upload_id)


@router.patch("/publiek/tus/{upload_id}")
async def public_tus_patch(
    upload_id: uuid.UUID,
    request: Request,
    _: Tus,
    t: CurrentTransfer,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    upload_offset: Annotated[int, Header()],
    content_type: Annotated[str | None, Header()] = None,
) -> Response:
    share = await _receiver(session, t)
    t_id = t.id
    upload = await session.get(Upload, upload_id)
    fresh = upload is not None and upload.node_id is None
    name, size = (upload.name, upload.size) if upload is not None else ("", 0)
    response = await uploads.receive(
        session, settings, blobs, Uploader(link=share), upload_id, request, upload_offset,
        content_type,
    )  # fmt: skip
    if fresh and response.headers.get("Upload-Offset") == str(size):
        await _received_one(session, t_id, request, name, size)
    return response


@router.delete("/publiek/tus/{upload_id}", status_code=204)
async def public_tus_delete(
    upload_id: uuid.UUID,
    _: Tus,
    t: CurrentTransfer,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    share = await _receiver(session, t)
    return await uploads.cancel(session, settings, Uploader(link=share), upload_id)
