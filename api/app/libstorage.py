"""Opslag per bibliotheek (bugfixronde 1 van 8/12, punt 4. Jonas: "bij bestanden iedere aparte
bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"): per bibliotheek hoeveel
bestanden, hoe groot, na ontdubbelen, met hoeveel kopieën en wat dat op de schijven inneemt; en
wat er buiten de bibliotheken valt. Voor /beheer → Opslag (alle bibliotheken,
routers/admin.py) en Bestanden (je eigen, plugin blobinfo, routers/blobinfo.py).

Kopieën per bibliotheek, met dezelfde regels als app/blobsplit.py en app/blobinfo.py:

- op de NAS (een rij in nas_map die aan staat): 1, op de NAS (`nas`);
- met PLATFORM_BLOB_SPLIT: de eigen keuze (MediaLibrary.copies, `library`) of de standaard van
  het cluster (`default`). Staat dezelfde inhoud ook ergens met meer kopieën, dan krijgt ze er
  meer; dat telt hier niet mee;
- één server (standalone): 1 (`single`);
- anders (cluster zonder split): de opslag beslist (`storage`, aantal onbekend).

Tellen loopt over de boom van elke bibliotheek (zonder de prullenbak): twee query's per
bibliotheek. De uitkomst blijft TTL_S in het geheugen; één telling tegelijk.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import blobsplit, usage
from app.config import Settings
from app.models import Blob, MediaLibrary, NasMap, Node, User
from app.storage import COPIES

TTL_S = 300.0


@dataclass(frozen=True)
class Counted:
    files: int  # bestanden (zonder de prullenbak)
    logical: int  # hun groottes samen
    unique: int  # elke inhoud één keer
    at: datetime


_cache: dict[uuid.UUID, tuple[float, Counted]] = {}
_lock = asyncio.Lock()


def forget() -> None:
    _cache.clear()


def copies_of(settings: Settings, own: int | None, nas: bool) -> tuple[int | None, str]:
    """(aantal kopieën, waar het vandaan komt) van een bibliotheek; zie de docstring."""
    if nas:
        return 1, "nas"
    if settings.blob_split:
        mine = own in COPIES
        return blobsplit.effective(own, settings.blob_default_copies), (
            "library" if mine else "default"
        )
    if settings.mode == "standalone":
        return 1, "single"
    return None, "storage"


async def count(session: AsyncSession, root_id: uuid.UUID) -> Counted:
    """Bestanden, grootte en ontdubbelde grootte van alles onder deze map (niet in de
    prullenbak)."""
    from app.routers.files import tree

    found = tree(root_id, live=True)
    files = (
        select(Node.blob_id.label("b"), Node.size.label("s"))
        .join(found, Node.id == found.c.id)
        .where(Node.kind == "file")
        .subquery("f")
    )
    n, logical = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(files.c.s), 0)).select_from(files)
        )
    ).one()
    found = tree(root_id, live=True)
    shas = (
        select(Node.blob_id)
        .join(found, Node.id == found.c.id)
        .where(Node.kind == "file", Node.blob_id.is_not(None))
    )
    unique = await session.scalar(
        select(func.coalesce(func.sum(Blob.size), 0)).where(Blob.sha256.in_(shas))
    )
    return Counted(int(n or 0), int(logical or 0), int(unique or 0), datetime.now(UTC))


async def overview(
    session: AsyncSession,
    settings: Settings,
    owner_id: uuid.UUID | None = None,
    *,
    fresh: bool = False,
) -> dict[str, Any]:
    """De bibliotheken (van owner_id, of van iedereen) met hun opslag, en wat erbuiten valt."""
    query = select(MediaLibrary, User.display_name).join(User, User.id == MediaLibrary.owner_id)
    if owner_id is not None:
        query = query.where(MediaLibrary.owner_id == owner_id)
    libs = list(await session.execute(query.order_by(User.display_name, MediaLibrary.name)))
    nas = set(await session.scalars(select(NasMap.library_id).where(NasMap.enabled.is_(True))))
    rows: list[dict[str, Any]] = []
    async with _lock:
        for lib, owner in libs:
            hit = _cache.get(lib.id)
            if hit is not None and not fresh and time.monotonic() - hit[0] < TTL_S:
                counted = hit[1]
            else:
                counted = await count(session, lib.root_id)
                _cache[lib.id] = (time.monotonic(), counted)
            copies, source = copies_of(settings, lib.copies, lib.id in nas)
            rows.append(
                {
                    "id": lib.id,
                    "name": lib.name,
                    "kind": lib.kind,
                    "owner_id": lib.owner_id,
                    "owner": owner,
                    "root_id": lib.root_id,
                    "files": counted.files,
                    "logical": counted.logical,
                    "unique": counted.unique,
                    "copies": copies,
                    "source": source,
                    "nas": source == "nas",
                    "stored": counted.unique * copies if copies is not None else None,
                    "counted_at": counted.at,
                }
            )
    per_user = await usage.user_usage(session, [owner_id] if owner_id is not None else None)
    await session.commit()  # de leestransactie dicht (PostgreSQL)
    total_files = sum(u.file_count for u in per_user.values())
    total_bytes = sum(u.files_bytes for u in per_user.values())
    oldest = min((r["counted_at"] for r in rows), default=datetime.now(UTC))
    return {
        "libraries": rows,
        "outside_files": max(0, total_files - sum(r["files"] for r in rows)),
        "outside_bytes": max(0, total_bytes - sum(r["logical"] for r in rows)),
        "split": settings.blob_split,
        "default_copies": settings.blob_default_copies if settings.blob_split else None,
        "counted_at": oldest,
    }
