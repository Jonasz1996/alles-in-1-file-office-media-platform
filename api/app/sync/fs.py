"""De bestanden van een gedeelde map in het platform, voor de motor van Synchroniseren.

Alles gaat via dezelfde functies als uploaden en WebDAV (app/routers/files.py): quotum, versies
(vervangen houdt de oude inhoud als versie), prullenbak (verwijderen gaat erheen), zoeken en live
updates werken zo vanzelf. Geen uploadlimiet (zoals Overdracht): een video van 20 GB van je
telefoon moet ook kunnen. Elke bewerking opent een eigen korte databasesessie.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import uuid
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

READ = 1024 * 1024
EMPTY_SHA = hashlib.sha256(b"").hexdigest()


class FsError(Exception):
    """kind: gone (map of bestand weg), exists, not_empty, no_room, invalid, denied."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def _from_http(e: HTTPException) -> FsError:
    detail = e.detail if isinstance(e.detail, dict) else {}
    code = str(detail.get("code") or "")
    message = str(detail.get("message") or e.detail)
    if e.status_code == 404:
        return FsError("gone", message)
    if e.status_code == 409 or code == "name_taken":
        return FsError("exists", message)
    if e.status_code in (413, 507) or "quota" in code or code == "no_room":
        return FsError("no_room", message)
    if e.status_code == 422:
        return FsError("invalid", message)
    return FsError("denied", message)


@dataclass(frozen=True)
class Item:
    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    is_dir: bool
    size: int
    blob: str | None
    modified: datetime


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def to_ns(value: datetime) -> tuple[int, int]:
    """(seconden, nanoseconden) zoals Syncthing; de database kent microseconden."""
    value = utc(value)
    return int(value.replace(microsecond=0).timestamp()), value.microsecond * 1000


def from_ns(seconds: int, nanos: int) -> datetime:
    micro = min(max(0, nanos), 999_999_999) // 1000
    return datetime.fromtimestamp(seconds, UTC).replace(microsecond=micro)


def same_time(value: datetime, seconds: int, nanos: int) -> bool:
    s, ns = to_ns(value)
    return s == seconds and ns // 1000 == nanos // 1000


def _item(node: Node) -> Item:
    return Item(
        id=node.id,
        parent_id=node.parent_id,
        name=node.name,
        is_dir=node.kind == "dir",
        size=int(node.size or 0),
        blob=node.blob_id,
        modified=utc(node.modified_at),
    )


class Fs:
    def __init__(self, settings: Settings, user_id: uuid.UUID) -> None:
        self.settings = settings
        self.user_id = user_id
        self.blobs = BlobStore(settings.blob_dir)
        self._maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)

    async def _user(self, session: AsyncSession) -> User:
        user = await session.get(User, self.user_id)
        if user is None or user.disabled_at is not None or user.root_id is None:
            raise FsError("denied", "Dit account kan niet meer")
        return user

    async def _live(self, session: AsyncSession, user: User, node_id: uuid.UUID) -> Node:
        try:
            found = await files.get_tree_access(session, user, node_id, "write")
        except HTTPException as e:
            raise FsError("gone" if e.status_code in (404, 422) else "denied") from None
        node = found.node
        if node.deleted_at is not None or await files.is_trashed(session, node):
            raise FsError("gone")
        return node

    # -- lezen --------------------------------------------------------------------------------

    async def tree(self, root_id: uuid.UUID) -> list[Item]:
        """De map en alles eronder (niet wat in de prullenbak ligt), ouders voor kinderen.
        FsError gone: de map zelf is weg of ligt in de prullenbak."""
        async with self._maker() as session:
            user = await self._user(session)
            await self._live(session, user, root_id)
            found = await files.subtree_rows(
                session, root_id, Node.id, Node.parent_id, Node.name, Node.kind, Node.size,
                Node.blob_id, Node.modified_at, live=True,
            )  # fmt: skip
        out = []
        for r in found:
            if r[3] not in ("dir", "file"):
                continue
            out.append(Item(r[0], r[1], r[2], r[3] == "dir", int(r[4] or 0), r[5], utc(r[6])))
        return out

    async def child(self, parent_id: uuid.UUID, name: str) -> Item | None:
        """Wat er in deze map zo heet (zonder op hoofdletters te letten, zoals overal)."""
        async with self._maker() as session:
            node = await files.sibling(session, parent_id, name)
            return _item(node) if node is not None else None

    async def item(self, node_id: uuid.UUID) -> Item | None:
        """Het bestand of de map, of None als het weg is of in de prullenbak ligt."""
        async with self._maker() as session:
            user = await self._user(session)
            try:
                return _item(await self._live(session, user, node_id))
            except FsError:
                return None

    async def children(self, dir_id: uuid.UUID) -> list[Item]:
        async with self._maker() as session:
            found = await session.scalars(
                select(Node).where(Node.parent_id == dir_id, Node.deleted_at.is_(None))
            )
            return [_item(n) for n in found if n.kind in ("dir", "file")]

    async def has_children(self, dir_id: uuid.UUID) -> bool:
        async with self._maker() as session:
            found = await session.scalar(
                select(Node.id).where(Node.parent_id == dir_id, Node.deleted_at.is_(None)).limit(1)
            )
            return found is not None

    def blob_path(self, sha: str | None) -> Path:
        if not sha:
            return Path(os.devnull)
        return self.blobs.path(sha)

    # -- schrijven ----------------------------------------------------------------------------

    async def mkdir(self, parent_id: uuid.UUID, name: str) -> Item:
        async with self._maker() as session:
            try:
                user = await self._user(session)
                await self._live(session, user, parent_id)
                files.clean_name(name)
                out = await files.new_folder(parent_id, files.NewFolder(name=name), user, session)
            except HTTPException as e:
                raise _from_http(e) from None
            node = await session.get(Node, out.id)
            assert node is not None
            return _item(node)

    async def trash(self, node_id: uuid.UUID) -> None:
        async with self._maker() as session:
            try:
                user = await self._user(session)
                await files.trash(node_id, user, session)
            except HTTPException as e:
                raise _from_http(e) from None

    async def set_mtime(self, node_id: uuid.UUID, mtime: datetime) -> None:
        async with self._maker() as session:
            await dav.set_mtime(session, node_id, mtime)

    def new_temp(self) -> Path:
        Path(self.blobs.tmp).mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self.blobs.tmp, prefix="sync-")
        os.close(fd)
        return Path(name)

    async def link_blob(self, sha: str) -> Path:
        """Een tijdelijk bestand met deze inhoud: een harde link naar de blob (meteen klaar), of
        een kopie als dat niet kan (een andere schijf)."""
        src = self.blob_path(sha)
        tmp = self.new_temp()

        def run() -> None:
            os.unlink(tmp)
            try:
                os.link(src, tmp)
            except OSError:
                shutil.copyfile(src, tmp)

        await anyio.to_thread.run_sync(run)
        return tmp

    async def put(
        self,
        parent_id: uuid.UUID,
        name: str,
        tmp: Path,
        sha: str,
        size: int,
        mtime: datetime,
        only: uuid.UUID | None,
    ) -> Item:
        """tmp (inhoud sha) als bestand name in parent_id. only: dit bestaande bestand vervangen
        (de oude inhoud wordt een versie); None: nieuw (bestaat het intussen: exists). tmp is
        daarna weg."""
        try:
            async with self._maker() as session:
                try:
                    user = await self._user(session)
                    parent = await self._live(session, user, parent_id)
                    owner = await session.get(User, parent.owner_id)
                    assert owner is not None
                    node = await files.place_file(
                        session, self.blobs, owner, parent, files.clean_name(name),
                        "replace" if only else "fail", sha, size, tmp, actor=user, only=only,
                        client_mtime=mtime, tz=self.settings.timezone,
                    )  # fmt: skip
                except files.NameTaken:
                    raise FsError("exists") from None
                except HTTPException as e:
                    raise _from_http(e) from None
                node = await dav.set_mtime(session, node.id, mtime)
                return _item(node)
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(READ):
            digest.update(chunk)
    return digest.hexdigest()
