"""Mappen en apparaten van Synchroniseren aanmaken en wijzigen (voor de web-app en de motor).

Een nieuwe map zonder gekozen map in Bestanden komt in "Synchroniseren/<naam>" in de eigen
hoofdmap. Een map-ID is uniek op het hele platform: het platform is voor de andere apparaten
één apparaat, en twee mappen met hetzelfde ID kunnen daar niet naast elkaar bestaan.
"""

from __future__ import annotations

import secrets
import string
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import Node, SyncFolder, User
from app.routers import files
from app.sync import store

DEFAULT_PARENT = "Synchroniseren"
TYPES = ("sendreceive", "sendonly", "receiveonly")
ORDERS = ("random", "alphabetic", "smallestFirst", "largestFirst", "oldestFirst", "newestFirst")


class ManageError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def new_folder_id() -> str:
    """Zoals Syncthing: "abcde-fghij"."""
    alphabet = string.ascii_lowercase + string.digits
    part = lambda: "".join(secrets.choice(alphabet) for _ in range(5))  # noqa: E731
    return f"{part()}-{part()}"


def new_index_id() -> int:
    return store.i64(secrets.randbits(63) | 1)


def clean_folder_id(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 64 or any(c in value for c in "\x00\r\n\t"):
        raise ManageError("sync_bad_folder_id", "Ongeldig map-ID", 422)
    return value


async def own_dir(session: AsyncSession, user: User, node_id: uuid.UUID) -> Node:
    """Een eigen map in Bestanden (niet in de prullenbak)."""
    node = await session.get(Node, node_id)
    if (
        node is None
        or node.owner_id != user.id
        or node.kind != "dir"
        or node.deleted_at is not None
        or await files.is_trashed(session, node)
    ):
        raise ManageError("sync_bad_folder", "Kies een eigen map in Bestanden", 422)
    return node


async def default_dir(session: AsyncSession, user: User, label: str) -> uuid.UUID:
    """Synchroniseren/<label> in de hoofdmap (een vrije naam als die al bestaat)."""
    assert user.root_id is not None
    parent = await files.sibling(session, user.root_id, DEFAULT_PARENT)
    if parent is None or parent.kind != "dir":
        out = await files.new_folder(
            user.root_id, files.NewFolder(name=DEFAULT_PARENT), user, session
        )
        parent_id = out.id
    else:
        parent_id = parent.id
    try:
        name = files.clean_name(label.replace("/", "-")[:120] or "Map")
    except HTTPException:
        name = "Map"
    name = await files.free_name(session, parent_id, name)
    out = await files.new_folder(parent_id, files.NewFolder(name=name), user, session)
    return out.id


async def create_folder(
    session: AsyncSession,
    user: User,
    *,
    folder_id: str,
    label: str,
    node_id: uuid.UUID | None,
    devices: list[str],
    type: str = "sendreceive",
    **extra,
) -> SyncFolder:
    folder_id = clean_folder_id(folder_id)
    if type not in TYPES:
        raise ManageError("sync_bad_type", "Onbekend soort map", 422)
    taken = await session.scalar(select(SyncFolder).where(SyncFolder.folder_id == folder_id))
    if taken is not None:
        raise ManageError("sync_folder_taken", "Dit map-ID is al in gebruik op het platform")
    if node_id is None:
        node_id = await default_dir(session, user, label or folder_id)
    else:
        node = await own_dir(session, user, node_id)
        used = await session.scalar(select(SyncFolder).where(SyncFolder.node_id == node.id))
        if used is not None:
            raise ManageError("sync_folder_used", "Deze map synchroniseert al")
    row = SyncFolder(
        user_id=user.id,
        folder_id=folder_id,
        label=(label or folder_id)[:200],
        node_id=node_id,
        type=type,
        devices=sorted(set(devices)),
        index_id=new_index_id(),
        **extra,
    )
    session.add(row)
    await session.commit()
    return row


async def accept_folder(
    settings: Settings,
    user_id: uuid.UUID,
    device_id: str,
    folder_id: str,
    label: str,
    node_id: uuid.UUID | None = None,
    type: str = "sendreceive",
) -> SyncFolder:
    """Een map die een apparaat aanbiedt aannemen: bestaat hij al bij deze gebruiker, dan wordt
    hij ook met dat apparaat gedeeld; anders een nieuwe map."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.get(User, user_id)
        if user is None or user.root_id is None:
            raise ManageError("sync_no_user", "Gebruiker niet gevonden", 404)
        existing = await session.scalar(select(SyncFolder).where(SyncFolder.folder_id == folder_id))
        if existing is not None:
            if existing.user_id != user.id:
                raise ManageError(
                    "sync_folder_taken", "Dit map-ID is al in gebruik op het platform"
                )
            existing.devices = sorted({*(existing.devices or []), device_id})
            await session.commit()
            return existing
        return await create_folder(
            session, user, folder_id=folder_id, label=label, node_id=node_id,
            devices=[device_id], type=type,
        )  # fmt: skip
