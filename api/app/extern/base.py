"""Wat elke verbinding van Externe opslag kan (plugin `extern`, docs/externe-opslag.md).

Een backend praat met één server (SMB, SFTP, FTP/FTPS of NFS) en werkt met paden "/a/b" vanaf
de startmap van de verbinding. Fouten worden een `ExternError` met een vaste code: nooit de tekst
van de server in een antwoord of log (die kan een pad of gebruikersnaam bevatten).
"""

from __future__ import annotations

import posixpath
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anyio

CHUNK = 1024 * 1024
TIMEOUT = 20.0


class ExternError(Exception):
    """code: not_found, exists, not_dir, is_dir, not_empty, denied, auth, unreachable,
    no_room, invalid, unsupported, server, host_key, closed (de server verbreekt de verbinding
    meteen), no_share_list (de server geeft zijn shares niet).

    status: de code van het protocol als die er is (bij SMB de naam, bv. STATUS_LOGON_FAILURE),
    step: waar het misging (connect, negotiate, login, shares, share). Beide zijn vaste namen
    uit het protocol, nooit tekst van de server: ze mogen in een antwoord (bugfixronde 1 van
    8/12, punt 5)."""

    def __init__(self, code: str, detail: str = "", *, status: str = "", step: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.status = status
        self.step = step


@dataclass(frozen=True)
class RemoteEntry:
    name: str
    is_dir: bool
    size: int
    mtime: datetime | None

    def public(self) -> dict:
        return {
            "name": self.name,
            "is_dir": self.is_dir,
            "size": self.size,
            "mtime": self.mtime.astimezone(UTC).isoformat() if self.mtime else None,
        }


def clean(path: str) -> str:
    """Een pad "/a/b" zonder "..", dubbele slashes of een slash op het einde."""
    path = (path or "/").replace("\\", "/")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ExternError("invalid", "..")
    for p in parts:
        if "\0" in p or len(p) > 255:
            raise ExternError("invalid", "naam")
    return "/" + "/".join(parts)


def join(base: str, path: str) -> str:
    """Het pad op de server: de startmap van de verbinding + het pad in de app."""
    path = clean(path)
    base = clean(base or "/")
    return clean(posixpath.join(base, path.lstrip("/")))


def split(path: str) -> tuple[str, str]:
    path = clean(path)
    if path == "/":
        raise ExternError("invalid", "hoofdmap")
    parent, name = posixpath.split(path)
    return parent or "/", name


def from_timestamp(ts: float | int | None) -> datetime | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), UTC)
    except (OverflowError, OSError, ValueError):
        return None


class Backend:
    """Een open verbinding. Elke methode krijgt paden zoals de server ze ziet (join al gedaan)."""

    async def connect(self) -> None:  # pragma: no cover - elke backend zelf
        raise NotImplementedError

    async def close(self) -> None:
        return None

    async def list(self, path: str) -> list[RemoteEntry]:
        raise NotImplementedError

    async def stat(self, path: str) -> RemoteEntry:
        raise NotImplementedError

    def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        raise NotImplementedError

    async def write(self, path: str, src: Path) -> None:
        """Het bestand src op path zetten (bestaat het al: overschrijven)."""
        raise NotImplementedError

    async def mkdir(self, path: str) -> None:
        raise NotImplementedError

    async def remove(self, path: str, is_dir: bool) -> None:
        """Een bestand, of een lege map."""
        raise NotImplementedError

    async def rename(self, old: str, new: str) -> None:
        raise NotImplementedError

    # -- samengesteld -------------------------------------------------------------------------

    async def remove_tree(self, path: str) -> None:
        entry = await self.stat(path)
        if entry.is_dir:
            for child in await self.list(path):
                await self.remove_tree(posixpath.join(path, child.name))
        await self.remove(path, entry.is_dir)

    async def download(self, path: str, dest: Path) -> int:
        size = 0
        async with await anyio.open_file(dest, "wb") as f:
            async for chunk in self.read(path):
                await f.write(chunk)
                size += len(chunk)
        return size


async def file_chunks(src: Path, size: int) -> AsyncIterator[bytes]:
    """Een lokaal bestand in stukken, zonder de event loop te blokkeren."""
    async with await anyio.open_file(src, "rb") as f:
        while chunk := await f.read(size):
            yield chunk
