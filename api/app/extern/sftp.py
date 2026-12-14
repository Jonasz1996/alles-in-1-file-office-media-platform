"""SFTP-client voor Externe opslag (asyncssh, dezelfde bibliotheek als de SFTP-server nas-sftp).

De sleutel van de server wordt de eerste keer onthouden (zoals `ssh` dat vraagt); daarna weigert
de verbinding een andere sleutel (code host_key), tot de gebruiker hem in de verbinding wist.
"""

from __future__ import annotations

import posixpath
import stat as statmod
from collections.abc import AsyncIterator
from pathlib import Path

import asyncssh

from app.extern.base import (
    CHUNK,
    TIMEOUT,
    Backend,
    ExternError,
    RemoteEntry,
    file_chunks,
    from_timestamp,
)


def _err(e: Exception) -> ExternError:
    if isinstance(e, asyncssh.SFTPError):
        code = {
            asyncssh.sftp.FX_NO_SUCH_FILE: "not_found",
            asyncssh.sftp.FX_PERMISSION_DENIED: "denied",
            asyncssh.sftp.FX_FILE_ALREADY_EXISTS: "exists",
            asyncssh.sftp.FX_NO_SPACE_ON_FILESYSTEM: "no_room",
            asyncssh.sftp.FX_DIR_NOT_EMPTY: "not_empty",
            asyncssh.sftp.FX_NOT_A_DIRECTORY: "not_dir",
            asyncssh.sftp.FX_FILE_IS_A_DIRECTORY: "is_dir",
            asyncssh.sftp.FX_OP_UNSUPPORTED: "unsupported",
        }.get(e.code, "server")
        return ExternError(code, f"sftp {e.code}")
    if isinstance(e, asyncssh.HostKeyNotVerifiable):
        return ExternError("host_key")
    if isinstance(e, asyncssh.PermissionDenied):
        return ExternError("auth")
    if isinstance(e, (OSError, TimeoutError, asyncssh.Error)):
        return ExternError("unreachable", type(e).__name__)
    return ExternError("server", type(e).__name__)


class SftpBackend(Backend):
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        private_key: str = "",
        host_key: str = "",
    ) -> None:
        self.host, self.port = host, port or 22
        self.username, self.password = username, password
        self.private_key = private_key
        self.host_key = host_key
        # Na connect: de sleutel van de server (OpenSSH-formaat), om te onthouden
        self.seen_host_key = ""
        self._conn: asyncssh.SSHClientConnection | None = None
        self._sftp: asyncssh.SFTPClient | None = None

    async def connect(self) -> None:
        known = None
        if self.host_key:
            try:
                known = ([asyncssh.import_public_key(self.host_key)], [], [])
            except (asyncssh.KeyImportError, ValueError):
                known = None
        keys = None
        if self.private_key:
            try:
                keys = [asyncssh.import_private_key(self.private_key, self.password or None)]
            except (asyncssh.KeyImportError, ValueError) as e:
                raise ExternError("invalid", "sleutel") from e
        try:
            self._conn = await asyncssh.connect(
                self.host,
                self.port,
                username=self.username,
                password=self.password or None,
                client_keys=keys,
                known_hosts=known,
                connect_timeout=TIMEOUT,
                login_timeout=TIMEOUT,
                agent_path=None,
                preferred_auth=("publickey", "password", "keyboard-interactive")
                if keys
                else ("password", "keyboard-interactive"),
            )
            key = self._conn.get_server_host_key()
            if key is not None:
                self.seen_host_key = key.export_public_key().decode().strip()
            self._sftp = await self._conn.start_sftp_client()
        except Exception as e:  # noqa: BLE001 - een vaste code
            await self.close()
            raise _err(e) from None

    async def close(self) -> None:
        if self._sftp is not None:
            self._sftp.exit()
            self._sftp = None
        if self._conn is not None:
            self._conn.close()
            try:
                await self._conn.wait_closed()
            except Exception:  # noqa: BLE001 - weg is weg
                pass
            self._conn = None

    @property
    def sftp(self) -> asyncssh.SFTPClient:
        if self._sftp is None:
            raise ExternError("unreachable")
        return self._sftp

    @staticmethod
    def _entry(name: str, attrs: asyncssh.SFTPAttrs) -> RemoteEntry:
        is_dir = attrs.permissions is not None and statmod.S_ISDIR(attrs.permissions)
        if attrs.type is not None and attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY:
            is_dir = True
        return RemoteEntry(name, is_dir, 0 if is_dir else int(attrs.size or 0),
                           from_timestamp(attrs.mtime))  # fmt: skip

    async def list(self, path: str) -> list[RemoteEntry]:
        try:
            out = []
            for item in await self.sftp.readdir(path):
                name = item.filename if isinstance(item.filename, str) else item.filename.decode()
                if name in (".", ".."):
                    continue
                attrs = item.attrs
                if attrs.permissions is not None and statmod.S_ISLNK(attrs.permissions):
                    try:
                        attrs = await self.sftp.stat(posixpath.join(path, name))
                    except asyncssh.SFTPError:
                        continue
                out.append(self._entry(name, attrs))
            return out
        except asyncssh.SFTPError as e:
            raise _err(e) from None

    async def stat(self, path: str) -> RemoteEntry:
        try:
            attrs = await self.sftp.stat(path)
        except asyncssh.SFTPError as e:
            raise _err(e) from None
        return self._entry(posixpath.basename(path) or "/", attrs)

    async def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        try:
            async with self.sftp.open(path, "rb") as f:
                if offset:
                    await f.seek(offset)
                while True:
                    chunk = await f.read(CHUNK)
                    if not chunk:
                        return
                    yield chunk
        except asyncssh.SFTPError as e:
            raise _err(e) from None

    async def write(self, path: str, src: Path) -> None:
        try:
            async with self.sftp.open(path, "wb") as f:
                async for chunk in file_chunks(src, CHUNK):
                    await f.write(chunk)
        except asyncssh.SFTPError as e:
            raise _err(e) from None

    async def mkdir(self, path: str) -> None:
        try:
            await self.sftp.mkdir(path)
        except asyncssh.SFTPError as e:
            if await self._exists(path):
                raise ExternError("exists") from None
            raise _err(e) from None

    async def _exists(self, path: str) -> bool:
        try:
            await self.sftp.stat(path)
            return True
        except asyncssh.SFTPError:
            return False

    async def remove(self, path: str, is_dir: bool) -> None:
        try:
            if is_dir:
                await self.sftp.rmdir(path)
            else:
                await self.sftp.remove(path)
        except asyncssh.SFTPError as e:
            if is_dir and e.code == asyncssh.sftp.FX_FAILURE:
                raise ExternError("not_empty") from None
            raise _err(e) from None

    async def rename(self, old: str, new: str) -> None:
        try:
            if await self._exists(new):
                raise ExternError("exists")
            await self.sftp.rename(old, new)
        except asyncssh.SFTPError as e:
            raise _err(e) from None
