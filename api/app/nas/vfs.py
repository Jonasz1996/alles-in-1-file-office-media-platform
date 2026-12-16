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

from app import errors
from app.config import Settings
from app.db import get_engine
from app.models import Node, User
from app.routers import dav, files
from app.storage import BlobStore

READ_CHUNK = 1024 * 1024


class VfsError(Exception):
    """kind: not_found, exists, not_dir, is_dir, not_empty, denied, no_room, invalid."""

    def __init__(self, kind: str, message: str = "", english: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind
        # De Engelse tekst als de fout van de API komt (op code, errors_en.json); anders leeg
        self.english = english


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
    params = detail.get("params") if isinstance(detail.get("params"), dict) else {}
    english = errors.fill(errors.english_texts().get(code, ""), params)
    if e.status_code == 404:
        return VfsError("not_found", message, english)
    if e.status_code == 409 or code == "name_taken":
        return VfsError("exists", message, english)
    if e.status_code in (413, 507) or "quota" in code or code == "no_room":
        return VfsError("no_room", message, english)
    if e.status_code in (401, 403):
        return VfsError("denied", message, english)
    return VfsError("invalid", message, english)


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


EMPTY_SHA = hashlib.sha256(b"").hexdigest()


class IdVfs(Vfs):
    """Dezelfde bestanden, maar op id in plaats van pad (NFS werkt met file handles). Elke
    bewerking controleert of de gebruiker er nog bij mag, en of het niet in de prullenbak ligt.
    root_id: een share (plugin nas-shares): die map is "/" in plaats van de eigen hoofdmap."""

    def __init__(
        self,
        settings: Settings,
        user_id: uuid.UUID,
        writable: bool,
        root_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(settings, user_id, writable)
        self.root_id = root_id

    @staticmethod
    async def _live(session: AsyncSession, user: User, node_id: uuid.UUID, need: str) -> Node:
        try:
            found = await files.get_tree_access(session, user, node_id, need)  # type: ignore[arg-type]
        except HTTPException as e:
            raise VfsError("not_found" if e.status_code in (404, 422) else "denied") from None
        node = found.node
        if node.deleted_at is not None or await files.is_trashed(session, node):
            raise VfsError("not_found")
        return node

    async def root(self) -> Entry:
        async with self._session() as (session, user):
            assert user.root_id is not None
            root = self.root_id or user.root_id
            return _entry(await self._live(session, user, root, "read"), "/")

    async def entry(self, node_id: uuid.UUID) -> Entry:
        async with self._session() as (session, user):
            return _entry(await self._live(session, user, node_id, "read"))

    async def lookup(self, dir_id: uuid.UUID, name: str) -> Entry:
        async with self._session() as (session, user):
            folder = await self._live(session, user, dir_id, "read")
            if folder.kind != "dir":
                raise VfsError("not_dir")
            if name == ".":
                return _entry(folder)
            if name == "..":
                parent = folder.parent_id or folder.id
                if folder.id in (user.root_id, self.root_id):
                    parent = folder.id
                return _entry(await self._live(session, user, parent, "read"))
            node = await files.sibling(session, folder.id, name)
            if node is None:
                raise VfsError("not_found")
            return _entry(node)

    async def children(self, dir_id: uuid.UUID) -> list[Entry]:
        async with self._session() as (session, user):
            folder = await self._live(session, user, dir_id, "read")
            if folder.kind != "dir":
                raise VfsError("not_dir")
            rows = await session.scalars(
                select(Node)
                .where(Node.parent_id == folder.id, Node.deleted_at.is_(None))
                .order_by(Node.name, Node.id)
            )
            return [_entry(n) for n in rows if n.kind in ("dir", "file")]

    async def content_of(self, node_id: uuid.UUID) -> tuple[Path, int]:
        async with self._session() as (session, user):
            node = await self._live(session, user, node_id, "read")
            if node.kind == "dir":
                raise VfsError("is_dir")
            if not node.blob_id:
                return Path(os.devnull), 0
            return self.blobs.path(node.blob_id), int(node.size or 0)

    async def mkdir_in(self, dir_id: uuid.UUID, name: str) -> Entry:
        self._write()
        async with self._session() as (session, user):
            folder = await self._live(session, user, dir_id, "write")
            if await files.sibling(session, folder.id, name) is not None:
                raise VfsError("exists")
            out = await files.new_folder(folder.id, files.NewFolder(name=name), user, session)
            node = await session.get(Node, out.id)
            assert node is not None
            return _entry(node)

    async def create_in(self, dir_id: uuid.UUID, name: str, *, exclusive: bool) -> Entry:
        """Een leeg bestand (bestaat het al: dat bestand, of exists bij exclusive)."""
        self._write()
        async with self._session() as (session, user):
            folder = await self._live(session, user, dir_id, "write")
            existing = await files.sibling(session, folder.id, name)
            if existing is not None:
                if exclusive or existing.kind == "dir":
                    raise VfsError("exists" if exclusive else "is_dir")
                return _entry(existing)
            files.clean_name(name)
        tmp = self.new_temp()
        try:
            async with self._session() as (session, user):
                folder = await self._live(session, user, dir_id, "write")
                node = await files.place_file(
                    session, self.blobs, user, folder, files.clean_name(name), "fail",
                    EMPTY_SHA, 0, tmp, actor=user, tz=self.settings.timezone,
                )  # fmt: skip
                return _entry(node)
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)

    async def replace(self, node_id: uuid.UUID, tmp: Path) -> Entry:
        """Nieuwe inhoud voor dit bestand (de oude wordt een versie; een leeg bestand niet)."""
        self._write()
        try:
            sha, size = await anyio.to_thread.run_sync(_hash, tmp)
            limit = self.settings.max_upload_bytes
            if limit and size > limit:
                raise VfsError("no_room", "Bestand is te groot")
            async with self._session() as (session, user):
                node = await self._live(session, user, node_id, "write")
                if node.kind != "file" or node.parent_id is None:
                    raise VfsError("is_dir")
                if node.blob_id == sha:
                    return _entry(node)
                parent = await session.get(Node, node.parent_id)
                assert parent is not None
                owner = await session.get(User, node.owner_id)
                assert owner is not None
                placed = await files.place_file(
                    session, self.blobs, owner, parent, node.name, "replace", sha, size, tmp,
                    actor=user, only=node.id, exact=True, squash=EMPTY_SHA,
                    tz=self.settings.timezone,
                )  # fmt: skip
                return _entry(placed)
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)

    async def remove_in(self, dir_id: uuid.UUID, name: str, *, folder: bool) -> None:
        self._write()
        async with self._session() as (session, user):
            parent = await self._live(session, user, dir_id, "write")
            node = await files.sibling(session, parent.id, name)
            if node is None:
                raise VfsError("not_found")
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

    async def rename_in(
        self, from_dir: uuid.UUID, name: str, to_dir: uuid.UUID, new_name: str
    ) -> None:
        """Hernoemen of verplaatsen; een bestaand bestand op de plek van bestemming gaat naar de
        prullenbak (zoals rename(2))."""
        self._write()
        async with self._session() as (session, user):
            source_dir = await self._live(session, user, from_dir, "write")
            target_dir = await self._live(session, user, to_dir, "write")
            node = await files.sibling(session, source_dir.id, name)
            if node is None:
                raise VfsError("not_found")
            files.clean_name(new_name)
            existing = await files.sibling(session, target_dir.id, new_name)
            if existing is not None and existing.id != node.id:
                if existing.kind == "dir":
                    raise VfsError("exists")
                await files.trash(existing.id, user, session)
            change = files.Change(
                name=new_name if new_name != node.name else None,
                parent_id=target_dir.id if target_dir.id != node.parent_id else None,
            )
            if change.name is not None or change.parent_id is not None:
                await files.change(node.id, change, user, session, self.blobs)
