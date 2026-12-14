"""SFTP (plugin nas-sftp, docs/nas-protocollen.md): de bestanden van het platform via SFTP.

Een asyncssh-server in het API-proces, alleen SFTP (geen shell, geen scp, geen doorsturen).
Inloggen met e-mailadres en app-wachtwoord; wat iemand mag, staat in Beheer → NAS-toegang
(app/nas/access.py). De hostsleutel staat in DATA_ROOT/nas/ (gedeeld in het cluster, dus elke
node heeft dezelfde vingerafdruk).

Lezen gaat rechtstreeks uit de blob. Schrijven gaat naar een tijdelijk bestand naast de blobs; bij
het sluiten wordt het één keer gehasht en neergezet (vervangen = de oude inhoud wordt een versie).

De taak `serve` draait zolang de plugin aan staat (app/plugins/runtime.py) en start de server
opnieuw als de poort in de instellingen verandert.
"""

from __future__ import annotations

import asyncio
import logging
import os
import posixpath
import shutil
import stat as statmod
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import anyio.to_thread
import asyncssh
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.nas import access
from app.nas.vfs import Entry, Vfs, VfsError

log = logging.getLogger("app.nas.sftp")

PLUGIN = "nas-sftp"
DEFAULT_PORT = 2222
CHECK_S = 5.0
MAX_READ = 256 * 1024

_ERRORS: dict[str, type[asyncssh.SFTPError]] = {
    "not_found": asyncssh.SFTPNoSuchFile,
    "exists": asyncssh.SFTPFileAlreadyExists,
    "not_dir": asyncssh.SFTPNotADirectory,
    "is_dir": asyncssh.SFTPFileIsADirectory,
    "not_empty": asyncssh.SFTPDirNotEmpty,
    "denied": asyncssh.SFTPPermissionDenied,
    "no_room": asyncssh.SFTPNoSpaceOnFilesystem,
    "invalid": asyncssh.SFTPInvalidFilename,
}


def _sftp_error(e: VfsError) -> asyncssh.SFTPError:
    return _ERRORS.get(e.kind, asyncssh.SFTPFailure)(str(e))


def key_path(settings: Settings) -> Path:
    return plugins.state_dir(settings, "nas") / "ssh_host_ed25519_key"


def host_key(settings: Settings) -> asyncssh.SSHKey:
    """De hostsleutel; de eerste keer gemaakt (ed25519)."""
    path = key_path(settings)
    if path.exists():
        return asyncssh.read_private_key(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    key = asyncssh.generate_private_key("ssh-ed25519")
    tmp = path.with_suffix(".tmp")
    key.write_private_key(str(tmp))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return key


def fingerprint(settings: Settings) -> str | None:
    """SHA256-vingerafdruk van de hostsleutel (voor Beheer), of None als die er nog niet is."""
    path = key_path(settings)
    if not path.exists():
        return None
    return asyncssh.read_private_key(str(path)).get_fingerprint("sha256")


def _attrs(entry: Entry, writable: bool) -> asyncssh.SFTPAttrs:
    if entry.is_dir:
        mode = statmod.S_IFDIR | (0o755 if writable else 0o555)
        kind = asyncssh.FILEXFER_TYPE_DIRECTORY
    else:
        mode = statmod.S_IFREG | (0o644 if writable else 0o444)
        kind = asyncssh.FILEXFER_TYPE_REGULAR
    seconds = int(entry.mtime.timestamp())
    return asyncssh.SFTPAttrs(
        type=kind,
        size=entry.size,
        permissions=mode,
        uid=1000,
        gid=1000,
        owner="platform",
        group="platform",
        mtime=seconds,
        atime=seconds,
        nlink=1,
    )


def _longname(entry: Entry, attrs: asyncssh.SFTPAttrs) -> str:
    mode = statmod.filemode(attrs.permissions or 0)
    when = entry.mtime.astimezone().strftime("%b %d %H:%M")
    return f"{mode} 1 platform platform {entry.size:>12} {when} {entry.name}"


def _path(raw: bytes) -> str:
    text = raw.decode("utf-8", "surrogateescape")
    return posixpath.normpath("/" + text.lstrip("/")) if text not in ("", ".") else "/"


@dataclass
class _Handle:
    path: str
    write: bool
    fd: int
    tmp: Path | None = None
    size: int = 0
    dirty: bool = False
    mtime: datetime | None = field(default=None)


class _Files(asyncssh.SFTPServer):
    def __init__(self, chan: asyncssh.SSHServerChannel, settings: Settings) -> None:
        conn = chan.get_connection()
        user_id, level = conn.get_extra_info("nas_user")
        transfer = conn.get_extra_info("nas_transfer")
        if transfer is not None:  # een overdracht (app/overdracht_nas.py): alleen die map
            from app.overdracht_nas import TransferVfs

            peer = conn.get_extra_info("peername") or ("?",)
            self.vfs: Vfs = TransferVfs(settings, transfer, str(peer[0]), "sftp")
        else:
            self.vfs = Vfs(settings, user_id, level == "write")
        super().__init__(chan)

    async def _do(self, coro):
        try:
            return await coro
        except VfsError as e:
            raise _sftp_error(e) from None

    # -- paden en mappen ----------------------------------------------------------------------

    def realpath(self, path: bytes) -> bytes:
        return _path(path).encode()

    async def stat(self, path: bytes) -> asyncssh.SFTPAttrs:
        entry = await self._do(self.vfs.stat(_path(path)))
        return _attrs(entry, self.vfs.writable)

    lstat = stat

    async def scandir(self, path: bytes) -> AsyncIterator[asyncssh.SFTPName]:
        where = _path(path)
        here = await self._do(self.vfs.stat(where))
        entries = await self._do(self.vfs.listdir(where))
        for name, entry in ((".", here), ("..", here), *((e.name, e) for e in entries)):
            attrs = _attrs(entry, self.vfs.writable)
            shown = Entry(name, entry.is_dir, entry.size, entry.mtime, entry.id)
            yield asyncssh.SFTPName(name.encode(), _longname(shown, attrs).encode(), attrs)

    async def mkdir(self, path: bytes, attrs: asyncssh.SFTPAttrs) -> None:
        await self._do(self.vfs.mkdir(_path(path)))

    async def rmdir(self, path: bytes) -> None:
        await self._do(self.vfs.remove(_path(path), folder=True))

    async def remove(self, path: bytes) -> None:
        await self._do(self.vfs.remove(_path(path), folder=False))

    async def rename(self, oldpath: bytes, newpath: bytes) -> None:
        await self._do(self.vfs.rename(_path(oldpath), _path(newpath), overwrite=False))

    async def posix_rename(self, oldpath: bytes, newpath: bytes) -> None:
        await self._do(self.vfs.rename(_path(oldpath), _path(newpath), overwrite=True))

    async def setstat(self, path: bytes, attrs: asyncssh.SFTPAttrs) -> None:
        # Rechten, eigenaar en tijden zet het platform zelf; stil negeren (zoals veel NAS'en)
        await self._do(self.vfs.stat(_path(path)))

    # -- bestanden ----------------------------------------------------------------------------

    async def open(self, path: bytes, pflags: int, attrs: asyncssh.SFTPAttrs) -> _Handle:
        where = _path(path)
        write = bool(pflags & (asyncssh.FXF_WRITE | asyncssh.FXF_APPEND | asyncssh.FXF_CREAT))
        try:
            entry: Entry | None = await self.vfs.stat(where)
        except VfsError as e:
            if e.kind != "not_found":
                raise _sftp_error(e) from None
            entry = None
        if entry is not None and entry.is_dir:
            raise asyncssh.SFTPFileIsADirectory("Dit is een map")
        if not write:
            if entry is None:
                raise asyncssh.SFTPNoSuchFile("Niet gevonden")
            blob, size = await self._do(self.vfs.content(where))
            fd = await anyio.to_thread.run_sync(os.open, str(blob), os.O_RDONLY)
            return _Handle(where, False, fd, size=size)
        if not self.vfs.writable:
            raise asyncssh.SFTPPermissionDenied("Alleen lezen")
        if entry is None and not pflags & asyncssh.FXF_CREAT:
            raise asyncssh.SFTPNoSuchFile("Niet gevonden")
        if entry is not None and pflags & asyncssh.FXF_EXCL:
            raise asyncssh.SFTPFileAlreadyExists("Bestaat al")
        tmp = self.vfs.new_temp()
        keep = entry is not None and not pflags & asyncssh.FXF_TRUNC
        if keep:
            blob, _ = await self._do(self.vfs.content(where))
            await anyio.to_thread.run_sync(shutil.copyfile, blob, tmp)
        fd = await anyio.to_thread.run_sync(os.open, str(tmp), os.O_RDWR)
        size = os.fstat(fd).st_size
        # Nieuw of leeggemaakt: dat is al een wijziging (ook als er niets geschreven wordt)
        return _Handle(where, True, fd, tmp=tmp, size=size, dirty=not keep)

    async def read(self, file_obj: object, offset: int, size: int) -> bytes:
        h = _handle(file_obj)
        return await anyio.to_thread.run_sync(os.pread, h.fd, min(size, MAX_READ), offset)

    async def write(self, file_obj: object, offset: int, data: bytes) -> int:
        h = _handle(file_obj)
        if not h.write:
            raise asyncssh.SFTPPermissionDenied("Alleen lezen geopend")
        await anyio.to_thread.run_sync(os.pwrite, h.fd, data, offset)
        h.size = max(h.size, offset + len(data))
        h.dirty = True
        return len(data)

    async def fstat(self, file_obj: object) -> asyncssh.SFTPAttrs:
        h = _handle(file_obj)
        entry = await self._do(self.vfs.stat(h.path)) if not h.write else None
        if entry is None:
            entry = Entry(posixpath.basename(h.path), False, h.size, datetime.now().astimezone(),
                          uuid.UUID(int=0))  # fmt: skip
        return _attrs(entry, self.vfs.writable)

    async def fsetstat(self, file_obj: object, attrs: asyncssh.SFTPAttrs) -> None:
        h = _handle(file_obj)
        if h.write and attrs.size is not None:
            await anyio.to_thread.run_sync(os.ftruncate, h.fd, attrs.size)
            h.size, h.dirty = attrs.size, True

    async def close(self, file_obj: object) -> None:
        h = _handle(file_obj)
        os.close(h.fd)
        if not h.write or h.tmp is None:
            return
        if not h.dirty:
            await anyio.Path(h.tmp).unlink(missing_ok=True)
            return
        await self._do(self.vfs.put(h.path, h.tmp))


def _handle(obj: object) -> _Handle:
    if not isinstance(obj, _Handle):
        raise asyncssh.SFTPInvalidHandle("Ongeldige handle")
    return obj


class _Server(asyncssh.SSHServer):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.conn: asyncssh.SSHServerConnection | None = None

    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self.conn = conn

    def begin_auth(self, username: str) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return True

    async def validate_password(self, username: str, password: str) -> bool:
        assert self.conn is not None
        peer = self.conn.get_extra_info("peername") or ("?",)
        maker = async_sessionmaker(get_engine(self.settings), expire_on_commit=False)
        from app import overdracht_nas

        if overdracht_nas.is_login(username):
            async with maker() as session:
                t = await overdracht_nas.login(session, username, password, str(peer[0]))
            if t is None:
                log.info("sftp: overdracht %s geweigerd vanaf %s", username, peer[0])
                return False
            self.conn.set_extra_info(nas_user=(t.owner_id, "read"), nas_transfer=t)
            log.info("sftp: overdracht %s ingelogd vanaf %s", username, peer[0])
            return True
        async with maker() as session:
            got = await access.login(session, username, password, str(peer[0]), "sftp")
        if got is None:
            log.info("sftp: inloggen geweigerd voor %s vanaf %s", username, peer[0])
            return False
        user, level = got
        self.conn.set_extra_info(nas_user=(user.id, level))
        log.info("sftp: %s ingelogd vanaf %s (%s)", user.email, peer[0], level)
        return True


def port_of(state: dict) -> int:
    value = plugins.options_of(state, PLUGIN).get("port")
    try:
        port = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


async def start(settings: Settings, port: int, host: str = "") -> asyncssh.SSHAcceptor:
    key = await anyio.to_thread.run_sync(host_key, settings)
    return await asyncssh.create_server(
        lambda: _Server(settings),
        host,
        port,
        server_host_keys=[key],
        sftp_factory=lambda chan: _Files(chan, settings),
        allow_scp=False,
        agent_forwarding=False,
        x11_forwarding=False,
        allow_pty=False,
        line_editor=False,
        keepalive_interval=60,
        login_timeout=30,
    )


async def serve(settings: Settings) -> None:
    """De taak van de plugin: luisteren op de poort uit de instellingen, en opnieuw starten als
    die verandert. Stopt (geannuleerd) als de plugin uit gaat."""
    server: asyncssh.SSHAcceptor | None = None
    port = 0
    try:
        while True:
            maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            wanted = port_of(state)
            if wanted != port:
                if server is not None:
                    server.close()
                    await server.wait_closed()
                server = await start(settings, wanted)
                port = wanted
                log.info("sftp: luistert op poort %s", port)
            await asyncio.sleep(CHECK_S)
    finally:
        if server is not None:
            server.close()
