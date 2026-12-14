"""Voortgangsfoto's van Workouts: het bestand gaat naar Bestanden (Sport/Voortgangsfoto's) van de
gebruiker, met zijn quotum en previews zoals elke andere foto; workout_photo koppelt het aan een
dag. Ook voor de galerij die uit wger komt."""

from __future__ import annotations

import uuid

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import User

MAX_PHOTO = 40 * 1024 * 1024
FOLDER = ("Sport", "Voortgangsfoto's")


class PhotoError(Exception):
    """Een vaste reden voor de gebruiker."""


async def _subfolder(session: AsyncSession, user: User, parent: uuid.UUID, name: str) -> uuid.UUID:
    """De map name in parent: de bestaande, anders een nieuwe."""
    from app.routers import files

    for candidate in (name, f"{name} (Workouts)"):
        existing = await files.sibling(session, parent, candidate)
        if existing is None:
            made = await files.new_folder(parent, files.NewFolder(name=candidate), user, session)
            return made.id
        if existing.kind == "dir" and existing.deleted_at is None:
            return existing.id
    made = await files.new_folder(
        parent, files.NewFolder(name=f"{name} ({uuid.uuid4().hex[:6]})"), user, session
    )
    return made.id


async def store(
    session: AsyncSession, settings: Settings, user: User, name: str, data: bytes
) -> uuid.UUID:
    """Zet de foto in Bestanden en geeft het id van het bestand."""
    from fastapi import HTTPException

    from app.routers.files import place_file, room_left
    from app.routers.office_new import Gone, target_folder
    from app.storage import BlobStore, TooLarge

    if user.root_id is None:
        raise PhotoError("geen eigen Bestanden")
    folder = user.root_id
    for part in FOLDER:
        folder = await _subfolder(session, user, folder, part)
    await session.commit()
    try:
        target = await target_folder(session, user, folder)
    except (HTTPException, Gone) as exc:
        raise PhotoError("de map voor de foto's is er niet") from exc
    left = await room_left(session, target.owner)
    if left is not None and left < len(data):
        raise PhotoError("de foto past niet meer in je opslag")
    blobs = BlobStore(settings.blob_dir)

    async def chunks():
        yield data

    try:
        tmp, sha, size = await blobs.receive(chunks(), min(left or MAX_PHOTO, MAX_PHOTO))
    except TooLarge as exc:
        raise PhotoError("de foto is te groot") from exc
    try:
        node = await place_file(
            session, blobs, target.owner, target.parent, name, "rename", sha, size, tmp,
            actor=user, guard=target.guard, tz=settings.timezone,
        )  # fmt: skip
        await session.commit()
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    return node.id
