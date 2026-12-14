"""Externe opslag (plugin `extern`, app/extern/, docs/externe-opslag.md). Alles voor de
ingelogde gebruiker, niet voor een gast. `path` is altijd vanaf de startmap van de verbinding.

    GET    /api/v1/extern/connections                → [verbinding] (zonder wachtwoord)
    POST   /api/v1/extern/connections                → verbinding (eerst testen)
    PUT    /api/v1/extern/connections/{id}           → verbinding (leeg wachtwoord = het oude)
    DELETE /api/v1/extern/connections/{id}           → 204
    POST   /api/v1/extern/test                       → {ok, entries} (zonder te bewaren)
    POST   /api/v1/extern/shares                     → {shares} (SMB: de shares van de server)
    GET    /api/v1/extern/{id}/list?path=            → {path, readonly, entries}
    POST   /api/v1/extern/{id}/link                  → {url} (downloaden of tonen, 10 min)
    GET    /api/v1/extern/{id}/file?path=&token=     → de inhoud (met Range vanaf een byte)
    PUT    /api/v1/extern/{id}/file?path=            → de body als bestand (overschrijft)
    POST   /api/v1/extern/{id}/mkdir                 → 204
    POST   /api/v1/extern/{id}/rename                → 204
    POST   /api/v1/extern/{id}/delete                → 204 (ook mappen met inhoud)
    POST   /api/v1/extern/{id}/to-files              → {copied} (naar een map in Bestanden)
    POST   /api/v1/extern/{id}/from-files            → {copied} (uit Bestanden hierheen)

Rechten: wat de server toestaat, en een verbinding met "alleen lezen" weigert elke wijziging
(extern_readonly). Fouten van de server worden vaste codes (extern_auth, extern_unreachable, …):
nooit de tekst van de server in een antwoord of log. Wel de naam van de NT-status van SMB en de
stap waar het misging (params nt_status en step, bugfixronde 1 van 8/12): vaste namen uit het
protocol, zodat de web-app login, share-lijst en "hosts allow" kan onderscheiden.
"""

from __future__ import annotations

import os
import posixpath
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

import anyio
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import extern, mime
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment as disposition
from app.errors import fail
from app.extern import Connection, ExternError, join
from app.models import User
from app.nas.vfs import IdVfs, VfsError
from app.security import CurrentUser, _decode, _encode
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/extern", tags=["extern"])
Cfg = Annotated[Settings, Depends(get_settings)]
LINK_MINUTES = 10
MAX_ITEMS = 10_000

HOST_KEY_TEXT = (
    "De server heeft een andere sleutel dan eerst: controleer de server, en wis dan de onthouden "
    "sleutel in de verbinding"
)
_STATUS = {
    "not_found": (404, "Niet gevonden"),
    "no_share": (
        404,
        "Deze share bestaat niet op de server. Laat Share leeg om alle shares te zien",
    ),
    "exists": (409, "Bestaat al"),
    "not_dir": (409, "Dit is geen map"),
    "is_dir": (409, "Dit is een map"),
    "not_empty": (409, "De map is niet leeg"),
    "denied": (403, "De server weigert dit"),
    "auth": (422, "De server weigert de login"),
    "unreachable": (502, "De server is niet bereikbaar"),
    "closed": (
        502,
        "De server verbreekt de verbinding meteen, nog voor het inloggen: hij laat dit adres "
        "niet toe (hosts allow)",
    ),
    "no_share_list": (
        403,
        "De server geeft zijn lijst met shares niet. Vul de naam van een share in bij de "
        "verbinding",
    ),
    "no_room": (507, "Geen ruimte meer op de server"),
    "invalid": (422, "Ongeldige naam of instelling"),
    "unsupported": (422, "De server ondersteunt dit niet"),
    "host_key": (409, HOST_KEY_TEXT),
    "too_many": (409, "Te veel verbindingen"),
    "server": (502, "Fout van de server"),
}


def _fail(e: ExternError):
    status, text = _STATUS.get(e.code, (502, "Fout van de server"))
    code = "not_found" if e.code == "not_found" else f"extern_{e.code}"
    # De NT-status (bv. STATUS_LOGON_FAILURE) en de stap: vaste namen, nooit tekst van de server
    extra = {k: v for k, v in (("nt_status", e.status), ("step", e.step)) if v}
    return fail(status, code, text, **extra)


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


class ConnectionIn(BaseModel):
    name: str = Field("", max_length=100)
    kind: Literal["smb", "sftp", "ftp", "ftps", "nfs"]
    host: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9.:\-\[\]_]+$")
    port: int = Field(0, ge=0, le=65535)
    share: str = Field("", max_length=500)
    path: str = Field("/", max_length=2000)
    username: str = Field("", max_length=254)
    domain: str = Field("", max_length=100)
    uid: int = Field(1000, ge=0, le=4_294_967_294)
    gid: int = Field(1000, ge=0, le=4_294_967_294)
    readonly: bool = False
    password: str = Field("", max_length=1000)
    private_key: str = Field("", max_length=20_000)
    clear_password: bool = False
    clear_key: bool = False
    forget_host_key: bool = False


class TestIn(ConnectionIn):
    # Bij bewerken: het bewaarde wachtwoord en de sleutel van deze verbinding gebruiken
    id: str | None = Field(None, max_length=64)


def _data(body: ConnectionIn) -> dict[str, Any]:
    data = body.model_dump(exclude={"forget_host_key", "id"})
    if not data["port"]:
        data["port"] = extern.DEFAULT_PORT[body.kind]
    data["name"] = data["name"].strip() or f"{body.kind.upper()} {body.host}"
    try:
        data["path"] = extern.clean(data["path"])
    except ExternError as e:
        raise _fail(e) from None
    data["share"] = data["share"].strip()
    if body.forget_host_key:
        data["host_key"] = ""
    return data


async def _get(session, settings: Settings, user: User, cid: str) -> Connection:
    try:
        return await extern.connection(session, settings, user.id, cid)
    except ExternError as e:
        raise _fail(e) from None


def _writable(c: Connection) -> None:
    if c.readonly:
        raise fail(403, "extern_readonly", "Deze verbinding is alleen-lezen")


def _path(c: Connection, path: str) -> str:
    try:
        return join(c.path, path)
    except ExternError as e:
        raise _fail(e) from None


async def _remember(session, user: User, c: Connection, b) -> None:
    seen = str(getattr(b, "seen_host_key", "") or "")
    if seen and not c.host_key:
        await extern.remember_host_key(session, user.id, c.id, seen)
        c.host_key = seen


# -- verbindingen -------------------------------------------------------------------------------


@router.get("/connections")
async def list_connections(user: Me, session: Session, settings: Cfg) -> list[dict]:
    return [c.public() for c in await extern.connections(session, settings, user.id)]


def _probe(cid: str, data: dict[str, Any]) -> Connection:
    skip = ("clear_password", "clear_key")
    return Connection(id=cid, **{k: v for k, v in data.items() if k not in skip})


async def _try(c: Connection) -> tuple[list, str]:
    try:
        return await extern.test(c)
    except ExternError as e:
        raise _fail(e) from None


@router.post("/test")
async def test_connection(body: TestIn, user: Me, session: Session, settings: Cfg) -> dict:
    data = _data(body)
    c = _probe(body.id or "test", data)
    if body.id:
        old = await _get(session, settings, user, body.id)
        if not c.password and not body.clear_password:
            c.password = old.password
        if not c.private_key and not body.clear_key:
            c.private_key = old.private_key
        if not body.forget_host_key and (old.host, old.port, old.kind) == (c.host, c.port, c.kind):
            c.host_key = old.host_key
    entries, seen = await _try(c)
    return {"ok": True, "count": len(entries), "host_key": seen}


@router.post("/shares")
async def list_shares(body: TestIn, user: Me, session: Session, settings: Cfg) -> dict:
    """SMB: de shares van de server, om er een te kiezen in het formulier (zoals Dolphin met
    smb://server/). Met het bewaarde wachtwoord als het om een bestaande verbinding gaat."""
    if body.kind != "smb":
        raise fail(422, "extern_invalid", "Alleen voor SMB")
    data = _data(body)
    data["share"] = ""
    c = _probe(body.id or "shares", data)
    if body.id:
        old = await _get(session, settings, user, body.id)
        if not c.password and not body.clear_password:
            c.password = old.password
    b = extern.backend(c)
    try:
        await b.connect()
        shares = [e.name for e in await b.list("/")]
    except ExternError as e:
        raise _fail(e) from None
    finally:
        await b.close()
    return {"shares": shares}


@router.post("/connections", status_code=201)
async def create_connection(
    body: ConnectionIn, user: Me, session: Session, settings: Cfg, test: bool = True
) -> dict:
    data = _data(body)
    seen = ""
    if test:
        _, seen = await _try(_probe("test", data))
    if seen:
        data["host_key"] = seen
    try:
        c = await extern.save(session, settings, user.id, data)
    except ExternError as e:
        raise _fail(e) from None
    return c.public()


@router.put("/connections/{cid}")
async def update_connection(
    cid: str, body: ConnectionIn, user: Me, session: Session, settings: Cfg
) -> dict:
    data = _data(body)
    try:
        c = await extern.save(session, settings, user.id, data, cid)
    except ExternError as e:
        raise _fail(e) from None
    return c.public()


@router.delete("/connections/{cid}", status_code=204)
async def delete_connection(cid: str, user: Me, session: Session) -> Response:
    try:
        await extern.remove(session, user.id, cid)
    except ExternError as e:
        raise _fail(e) from None
    return Response(status_code=204)


# -- bladeren -----------------------------------------------------------------------------------


@router.get("/{cid}/list")
async def list_dir(
    cid: str, user: Me, session: Session, settings: Cfg, path: str = Query("/", max_length=4000)
) -> dict:
    c = await _get(session, settings, user, cid)
    where = _path(c, path)
    try:
        async with extern.pool.get(user.id, c) as b:
            await _remember(session, user, c, b)
            entries = await b.list(where)
    except ExternError as e:
        raise _fail(e) from None
    entries.sort(key=lambda e: (not e.is_dir, e.name.casefold()))
    return {
        "path": extern.clean(path),
        "readonly": c.readonly,
        "entries": [e.public() for e in entries[:MAX_ITEMS]],
        "truncated": len(entries) > MAX_ITEMS,
    }


class PathIn(BaseModel):
    path: str = Field(max_length=4000)


@router.post("/{cid}/link")
async def file_link(cid: str, body: PathIn, user: Me, session: Session, settings: Cfg) -> dict:
    c = await _get(session, settings, user, cid)
    _path(c, body.path)
    token = _encode(settings, {"sub": str(user.id), "typ": "extern", "c": cid,
                               "p": extern.clean(body.path)}, LINK_MINUTES)  # fmt: skip
    return {"url": f"/api/v1/extern/{cid}/file?path={quote(extern.clean(body.path))}&token={token}"}


@router.get("/{cid}/file")
async def read_file(
    cid: str,
    request: Request,
    session: Session,
    settings: Cfg,
    path: str = Query(max_length=4000),
    token: str = Query(max_length=4000),
    download: bool = False,
):
    try:
        claims = _decode(settings, token, "extern")
    except Exception:  # noqa: BLE001 - verlopen of vals
        raise fail(401, "key_expired", "Open het bestand opnieuw") from None
    if claims.get("c") != cid or claims.get("p") != extern.clean(path):
        raise fail(401, "key_expired", "Open het bestand opnieuw")
    user = await session.get(User, uuid.UUID(claims["sub"]))
    if user is None or user.disabled_at is not None:
        raise fail(401, "key_expired", "Open het bestand opnieuw")
    c = await _get(session, settings, user, cid)
    where = _path(c, path)
    await session.commit()
    b = extern.backend(c)
    try:
        await b.connect()
        entry = await b.stat(where)
    except ExternError as e:
        await extern._close(b)
        raise _fail(e) from None
    if entry.is_dir:
        await extern._close(b)
        raise _fail(ExternError("is_dir"))
    start = 0
    rng = request.headers.get("range", "")
    if rng.startswith("bytes=") and "," not in rng:
        first = rng[6:].split("-", 1)[0]
        if first.isdigit() and 0 < int(first) < entry.size:
            start = int(first)
    name = posixpath.basename(where)
    kind = mime.by_name(name) or "application/octet-stream"
    headers = {
        "Content-Disposition": disposition(name) if download else _inline(name),
        "Accept-Ranges": "bytes",
        "Content-Length": str(entry.size - start),
        "Cache-Control": "private, no-store",
        # Zoals downloads uit Bestanden: een html of svg van een server draait nooit als pagina
        "Content-Security-Policy": "sandbox",
        "X-Content-Type-Options": "nosniff",
    }
    status = 200
    if start:
        status = 206
        headers["Content-Range"] = f"bytes {start}-{entry.size - 1}/{entry.size}"

    async def body():
        try:
            async for chunk in b.read(where, start):
                yield chunk
        finally:
            await extern._close(b)

    return StreamingResponse(body(), status_code=status, media_type=kind, headers=headers)


def _inline(name: str) -> str:
    return f"inline; filename*=UTF-8''{quote(name)}"


def _temp(settings: Settings) -> Path:
    blobs = BlobStore(settings.blob_dir)
    Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=blobs.tmp, prefix="extern-")
    os.close(fd)
    return Path(name)


@router.put("/{cid}/file", status_code=204)
async def write_file(
    cid: str,
    request: Request,
    user: Me,
    session: Session,
    settings: Cfg,
    path: str = Query(max_length=4000),
) -> Response:
    c = await _get(session, settings, user, cid)
    _writable(c)
    where = _path(c, path)
    if where == extern.clean(c.path):
        raise _fail(ExternError("invalid"))
    await session.commit()
    tmp = _temp(settings)
    try:
        async with await anyio.open_file(tmp, "wb") as f:
            async for chunk in request.stream():
                await f.write(chunk)
        async with extern.pool.get(user.id, c) as b:
            await b.write(where, tmp)
    except ExternError as e:
        raise _fail(e) from None
    finally:
        tmp.unlink(missing_ok=True)
    return Response(status_code=204)


@router.post("/{cid}/mkdir", status_code=204)
async def make_dir(cid: str, body: PathIn, user: Me, session: Session, settings: Cfg) -> Response:
    c = await _get(session, settings, user, cid)
    _writable(c)
    where = _path(c, body.path)
    try:
        async with extern.pool.get(user.id, c) as b:
            await b.mkdir(where)
    except ExternError as e:
        raise _fail(e) from None
    return Response(status_code=204)


class RenameIn(BaseModel):
    path: str = Field(max_length=4000)
    to: str = Field(max_length=4000)


@router.post("/{cid}/rename", status_code=204)
async def rename(cid: str, body: RenameIn, user: Me, session: Session, settings: Cfg) -> Response:
    c = await _get(session, settings, user, cid)
    _writable(c)
    old, new = _path(c, body.path), _path(c, body.to)
    root = extern.clean(c.path)
    if root in (old, new):
        raise _fail(ExternError("invalid"))
    try:
        async with extern.pool.get(user.id, c) as b:
            await b.rename(old, new)
    except ExternError as e:
        raise _fail(e) from None
    return Response(status_code=204)


class PathsIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=1000)


@router.post("/{cid}/delete", status_code=204)
async def delete(cid: str, body: PathsIn, user: Me, session: Session, settings: Cfg) -> Response:
    c = await _get(session, settings, user, cid)
    _writable(c)
    targets = [_path(c, p) for p in body.paths]
    if extern.clean(c.path) in targets:
        raise _fail(ExternError("invalid"))
    try:
        async with extern.pool.get(user.id, c) as b:
            for where in targets:
                await b.remove_tree(where)
    except ExternError as e:
        raise _fail(e) from None
    return Response(status_code=204)


# -- kopiëren van en naar Bestanden ---------------------------------------------------------------


class ToFilesIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=1000)
    folder_id: uuid.UUID


def _vfs_fail(e: VfsError):
    status = {"not_found": 404, "denied": 403, "no_room": 507, "exists": 409}.get(e.kind, 409)
    return fail(status, "not_found" if e.kind == "not_found" else f"extern_files_{e.kind}",
                "Bestanden weigert dit")  # fmt: skip


@router.post("/{cid}/to-files")
async def to_files(cid: str, body: ToFilesIn, user: Me, session: Session, settings: Cfg) -> dict:
    """De gekozen bestanden en mappen (met inhoud) naar een map in Bestanden. Bestaat een
    bestand daar al, dan wordt de oude inhoud een versie."""
    c = await _get(session, settings, user, cid)
    sources = [_path(c, p) for p in body.paths]
    await session.commit()
    vfs = IdVfs(settings, user.id, writable=True)
    copied = 0

    async def put_file(b, where: str, dir_id: uuid.UUID, name: str) -> None:
        nonlocal copied
        tmp = vfs.new_temp()
        try:
            await b.download(where, tmp)
            entry = await vfs.create_in(dir_id, name, exclusive=False)
            await vfs.replace(entry.id, tmp)
        finally:
            tmp.unlink(missing_ok=True)
        copied += 1

    async def put(b, where: str, dir_id: uuid.UUID) -> None:
        nonlocal copied
        if copied >= MAX_ITEMS:
            return
        entry = await b.stat(where)
        name = posixpath.basename(where) or c.name
        if not entry.is_dir:
            await put_file(b, where, dir_id, name)
            return
        try:
            sub = await vfs.mkdir_in(dir_id, name)
            sub_id = sub.id
        except VfsError as e:
            if e.kind != "exists":
                raise
            sub_id = (await vfs.lookup(dir_id, name)).id
        for child in await b.list(where):
            await put(b, posixpath.join(where, child.name), sub_id)

    try:
        async with extern.pool.get(user.id, c) as b:
            for where in sources:
                await put(b, where, body.folder_id)
    except ExternError as e:
        raise _fail(e) from None
    except VfsError as e:
        raise _vfs_fail(e) from None
    return {"copied": copied}


class FromFilesIn(BaseModel):
    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    path: str = Field("/", max_length=4000)


@router.post("/{cid}/from-files")
async def from_files(
    cid: str, body: FromFilesIn, user: Me, session: Session, settings: Cfg
) -> dict:
    """Bestanden en mappen uit Bestanden naar deze map op de server (bestaand = overschrijven)."""
    c = await _get(session, settings, user, cid)
    _writable(c)
    target = _path(c, body.path)
    await session.commit()
    vfs = IdVfs(settings, user.id, writable=False)
    copied = 0

    async def send(b, node_id: uuid.UUID, where: str) -> None:
        nonlocal copied
        if copied >= MAX_ITEMS:
            return
        entry = await vfs.entry(node_id)
        dest = posixpath.join(where, entry.name)
        if entry.is_dir:
            try:
                await b.mkdir(dest)
            except ExternError as e:
                if e.code != "exists":
                    raise
            for child in await vfs.children(node_id):
                await send(b, child.id, dest)
            return
        src, _size = await vfs.content_of(node_id)
        await b.write(dest, src)
        copied += 1

    try:
        async with extern.pool.get(user.id, c) as b:
            for node_id in body.node_ids:
                await send(b, node_id, target)
    except ExternError as e:
        raise _fail(e) from None
    except VfsError as e:
        raise _vfs_fail(e) from None
    return {"copied": copied}
