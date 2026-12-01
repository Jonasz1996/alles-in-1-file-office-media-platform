"""De bestanden van één gebruiker als een eenvoudig bestandssysteem, voor de NAS-protocollen.

Alles gaat via dezelfde functies als /api/v1/files en WebDAV (app/routers/files.py, dav.py):
quotum, versies (vervangen houdt de oude inhoud als versie), prullenbak (verwijderen gaat erheen),
sloten, zoeken en live updates werken dus precies zo. Elke bewerking opent een eigen korte
databasesessie; tussen twee bewerkingen houdt een protocol niets vast.

Paden zijn "/a/b" vanaf de hoofdmap van de gebruiker. Wat gedeeld is met de gebruiker staat
(nog) niet in de boom, zoals bij WebDAV.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anyio
import anyio.to_thread
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import Node, User
from app.routers import dav, files
from app.storage import BlobStore

READ_CHUNK = 1024 * 1024


class VfsError(Exception):
    """kind: not_found, exists, not_dir, is_dir, not_empty, denied, no_room, invalid."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


@dataclass(frozen=True)
class Entry:
    name: str
    is_dir: bool
    size: int
    mtime: datetime
    id: uuid.UUID


def _entry(node: Node, name: str | None = None) -> Entry:
    mtime = node.modified_at
    if mtime.tzinfo is None:
        mtime = mtime.replace(tzinfo=UTC)
    return Entry(
        name=name if name is not None else node.name,
        is_dir=node.kind == "dir",
        size=0 if node.kind == "dir" else int(node.size or 0),
        mtime=mtime,
        id=node.id,
    )


def _from_http(e: HTTPException) -> VfsError:
    detail = e.detail if isinstance(e.detail, dict) else {}
    message = str(detail.get("message") or e.detail)
    code = str(detail.get("code") or "")
    if e.status_code == 404:
        return VfsError("not_found", message)
    if e.status_code == 409 or code == "name_taken":
        return VfsError("exists", message)
    if e.status_code in (413, 507) or "quota" in code or code == "no_room":
        return VfsError("no_room", message)
    if e.status_code in (401, 403):
        return VfsError("denied", message)
    return VfsError("invalid", message)


def _from_dav(e: dav.DavError) -> VfsError:
    kinds = {404: "not_found", 409: "not_found", 403: "denied", 405: "exists", 412: "exists"}
    return VfsError(kinds.get(e.status, "invalid"), e.message)


def parts_of(path: str) -> list[str]:
    try:
        return dav.segments(path.replace("\\", "/"))
    except dav.DavError as e:
        raise VfsError("invalid", e.message) from None


class Vfs:
    def __init__(self, settings: Settings, user_id: uuid.UUID, writable: bool) -> None:
        self.settings = settings
        self.user_id = user_id
        self.writable = writable
        self.blobs = BlobStore(settings.blob_dir)
        self._maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[tuple[AsyncSession, User]]:
        async with self._maker() as session:
            user = await session.get(User, self.user_id)
            if user is None or user.disabled_at is not None or user.root_id is None:
                raise VfsError("denied", "Dit account kan niet meer")
            try:
                yield session, user
            except HTTPException as e:
                raise _from_http(e) from None
            except dav.DavError as e:
                raise _from_dav(e) from None

    def _write(self) -> None:
        if not self.writable:
            raise VfsError("denied", "Alleen lezen")

    @staticmethod
    async def _node(session: AsyncSession, user: User, parts: list[str]) -> Node:
        node = await dav.walk(session, user, parts)
        if node is None:
            raise VfsError("not_found", "/".join(parts))
        return node

    # -- lezen --------------------------------------------------------------------------------

    async def stat(self, path: str) -> Entry:
        parts = parts_of(path)
        async with self._session() as (session, user):
            node = await self._node(session, user, parts)
            return _entry(node, "/" if not parts else None)

    async def listdir(self, path: str) -> list[Entry]:
        parts = parts_of(path)
        async with self._session() as (session, user):
            folder = await self._node(session, user, parts)
            if folder.kind != "dir":
                raise VfsError("not_dir")
            rows = await session.scalars(
                select(Node)
                .where(Node.parent_id == folder.id, Node.deleted_at.is_(None))
                .order_by(Node.name)
            )
            return [_entry(n) for n in rows]

    async def content(self, path: str) -> tuple[Path, int]:
        """Het bestand met de inhoud (de blob) en de grootte, om te lezen."""
        parts = parts_of(path)
        async with self._session() as (session, user):
            node = await self._node(session, user, parts)
            if node.kind == "dir":
                raise VfsError("is_dir")
            if not node.blob_id:
                return Path(os.devnull), 0
            return self.blobs.path(node.blob_id), int(node.size or 0)

    # -- schrijven ----------------------------------------------------------------------------

    async def mkdir(self, path: str) -> Entry:
        self._write()
        parts = parts_of(path)
        async with self._session() as (session, user):
            parent, name = await dav.parent_and_name(session, user, parts)
            if await files.sibling(session, parent.id, name) is not None:
                raise VfsError("exists")
            out = await files.new_folder(parent.id, files.NewFolder(name=name), user, session)
            node = await session.get(Node, out.id)
            assert node is not None
            return _entry(node)

    async def remove(self, path: str, *, folder: bool) -> None:
        """Naar de prullenbak. folder: alleen een (lege) map, zoals rmdir; anders een bestand."""
        self._write()
        parts = parts_of(path)
        if not parts:
            raise VfsError("denied", "De hoofdmap kan niet weg")
        async with self._session() as (session, user):
            node = await self._node(session, user, parts)
            if folder and node.kind != "dir":
                raise VfsError("not_dir")
            if not folder and node.kind == "dir":
                raise VfsError("is_dir")
            if folder:
                child = await session.scalar(
                    select(Node.id).where(Node.parent_id == node.id, Node.deleted_at.is_(None))
                )
                if child is not None:
                    raise VfsError("not_empty")
            await files.trash(node.id, user, session)

    async def rename(self, old: str, new: str, *, overwrite: bool) -> None:
        self._write()
        src, dst = parts_of(old), parts_of(new)
        if not src or not dst:
            raise VfsError("denied", "De hoofdmap kan niet")
        async with self._session() as (session, user):
            node = await self._node(session, user, src)
            parent, name = await dav.parent_and_name(session, user, dst)
            files.clean_name(name)
            existing = await files.sibling(session, parent.id, name)
            if existing is not None and existing.id != node.id:
                if not overwrite:
                    raise VfsError("exists")
                if existing.kind == "dir":
                    raise VfsError("is_dir")
                await files.trash(existing.id, user, session)
            change = files.Change(
                name=name if name != node.name else None,
                parent_id=parent.id if parent.id != node.parent_id else None,
            )
            if change.name is not None or change.parent_id is not None:
                await files.change(node.id, change, user, session, self.blobs)

    def new_temp(self) -> Path:
        """Een leeg tijdelijk bestand naast de blobs (zelfde schijf: daarna alleen verplaatsen)."""
        Path(self.blobs.tmp).mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self.blobs.tmp, prefix="nas-")
        os.close(fd)
        return Path(name)

    async def put(self, path: str, tmp: Path, mtime: datetime | None = None) -> Entry:
        """Zet het tijdelijke bestand tmp als bestand op path (bestaat het al, dan wordt de oude
        inhoud een versie). Quotum en uploadlimiet zoals bij een upload. tmp is daarna weg."""
        self._write()
        parts = parts_of(path)
        try:
            sha, size = await anyio.to_thread.run_sync(_hash, tmp)
            limit = self.settings.max_upload_bytes
            if limit and size > limit:
                raise VfsError("no_room", "Bestand is te groot")
            async with self._session() as (session, user):
                parent, name = await dav.parent_and_name(session, user, parts)
                existing = await files.sibling(session, parent.id, name)
                if existing is not None and existing.kind == "dir":
                    raise VfsError("is_dir")
                node = await files.place_file(
                    session,
                    self.blobs,
                    user,
                    parent,
                    files.clean_name(name),
                    "replace",
                    sha,
                    size,
                    tmp,
                    actor=user,
                    client_mtime=mtime,
                    tz=self.settings.timezone,
                )
                node = await dav.set_mtime(session, node.id, mtime)
                return _entry(node)
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)


def _hash(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(READ_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size
