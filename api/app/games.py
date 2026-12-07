"""Games (plugin games, 7-12, docs/games.md): een bibliotheek met spellen.

Een bibliotheek Games is een gewone MediaLibrary met kind "games": dezelfde map in Bestanden,
dezelfde delingen en dezelfde kopieën in het cluster (MediaLibrary.copies, app/blobsplit.py,
eigen map blobs-r<n>/ en dus een eigen replicatie in SeaweedFS). Er is geen scan: een spel is
gewoon een map (of een los bestand) direct in de bibliotheek. Deze module telt per spel de
grootte en de bestanden in één query, en zoekt een hoesje (cover.jpg, folder.png, …).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Blob, MediaLibrary, Node

COVER_STEMS = ("cover", "folder", "poster", "box", "boxart", "front", "icon")
COVER_EXT = (".jpg", ".jpeg", ".png", ".webp")
MAX_GAMES = 2000  # per bibliotheek


@dataclass
class Game:
    id: uuid.UUID
    name: str
    dir: bool
    size: int = 0
    files: int = 0
    modified_at: datetime | None = None
    cover: Blob | None = None


@dataclass
class Shelf:
    library: MediaLibrary
    games: list[Game] = field(default_factory=list)


def is_cover(name: str) -> bool:
    low = name.lower()
    stem, dot, ext = low.rpartition(".")
    return bool(dot) and f".{ext}" in COVER_EXT and stem in COVER_STEMS


async def games_of(session: AsyncSession, library: MediaLibrary) -> list[Game]:
    """De spellen in deze bibliotheek: wat direct in de map staat (niet in de prullenbak), met
    per map de grootte en het aantal bestanden eronder en een hoesje."""
    top = (
        await session.execute(
            select(Node.id, Node.name, Node.kind, Node.size, Node.modified_at)
            .where(Node.parent_id == library.root_id, Node.deleted_at.is_(None))
            .order_by(func.lower(Node.name))
            .limit(MAX_GAMES)
        )
    ).all()
    games = {
        row.id: Game(
            row.id,
            row.name,
            row.kind == "dir",
            size=(row.size or 0) if row.kind == "file" else 0,
            files=1 if row.kind == "file" else 0,
            modified_at=row.modified_at,
        )
        for row in top
    }
    dirs = [g.id for g in games.values() if g.dir]
    if dirs:
        # Alles onder elke map, met de map van het spel erbij (recursief, levend)
        start = select(Node.id.label("id"), Node.id.label("game")).where(Node.id.in_(dirs))
        tree = start.cte("game_tree", recursive=True)
        child = aliased(Node)
        tree = tree.union_all(
            select(child.id, tree.c.game).where(
                child.parent_id == tree.c.id, child.deleted_at.is_(None)
            )
        )
        rows = await session.execute(
            select(tree.c.game, func.coalesce(func.sum(Node.size), 0), func.count())
            .join(Node, Node.id == tree.c.id)
            .where(Node.kind == "file")
            .group_by(tree.c.game)
        )
        for game_id, size, files in rows:
            games[game_id].size = int(size or 0)
            games[game_id].files = int(files or 0)
        # Een hoesje: een afbeelding met een bekende naam direct in de map van het spel
        covers = await session.execute(
            select(Node.parent_id, Node.name, Blob)
            .join(Blob, Blob.sha256 == Node.blob_id)
            .where(
                Node.parent_id.in_(dirs),
                Node.kind == "file",
                Node.deleted_at.is_(None),
                or_(*(func.lower(Node.name).like(f"%{ext}") for ext in COVER_EXT)),
            )
        )
        for parent_id, name, blob in covers:
            if is_cover(name) and games[parent_id].cover is None:
                games[parent_id].cover = blob
    return list(games.values())
