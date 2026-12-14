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

Je eigen overzicht (Bestanden, `own`; Jonas 8-12: "elke bibliotheek ook mogelijkheid om open en
dicht te klappen ... en verschuiven van volgorde") telt ook je hele boom (het totaal, en wat
buiten je bibliotheken valt, ook ontdubbeld), wat er nog vrij is, en per blok de mappen erin
(MAX_FOLDERS, de rest als aantal). Volgorde en dichtgeklapte blokken bewaart de web-app per
gebruiker in de tabel setting (`blobinfo_layout:<id>`, routers/blobinfo.py).
"""

from __future__ import annotations

import asyncio
import shutil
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
MAX_FOLDERS = 500  # mappen per blok in Bestanden; de rest als aantal (de lijst heeft ze allemaal)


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
    whole: Counted | None = None
    async with _lock:
        for lib, owner in libs:
            counted = await _counted(session, lib.id, lib.root_id, fresh)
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
        if owner_id is not None and rows:
            # Je hele boom (zonder de prullenbak), zoals de bibliotheken geteld: het totaal, en
            # wat erbuiten valt, ook ontdubbeld
            top = await session.scalar(select(User.root_id).where(User.id == owner_id))
            if top is not None:
                whole = await _counted(session, top, top, fresh)
    if whole is not None:
        total_files, total_bytes = whole.files, whole.logical
    else:
        per_user = await usage.user_usage(session, [owner_id] if owner_id is not None else None)
        total_files = sum(u.file_count for u in per_user.values())
        total_bytes = sum(u.files_bytes for u in per_user.values())
    await session.commit()  # de leestransactie dicht (PostgreSQL)
    times = [r["counted_at"] for r in rows] + ([whole.at] if whole is not None else [])
    oldest = min(times, default=datetime.now(UTC))
    out: dict[str, Any] = {
        "libraries": rows,
        "outside_files": max(0, total_files - sum(r["files"] for r in rows)),
        "outside_bytes": max(0, total_bytes - sum(r["logical"] for r in rows)),
        "split": settings.blob_split,
        "default_copies": settings.blob_default_copies if settings.blob_split else None,
        "counted_at": oldest,
    }
    if whole is not None:
        out["total_files"], out["total_bytes"] = total_files, total_bytes
        out["outside_unique"] = max(0, whole.unique - sum(r["unique"] for r in rows))
    return out


async def _counted(
    session: AsyncSession, key: uuid.UUID, root_id: uuid.UUID, fresh: bool
) -> Counted:
    """count() met de cache (onder _lock): key is de bibliotheek, of de hoofdmap zelf."""
    hit = _cache.get(key)
    if hit is not None and not fresh and time.monotonic() - hit[0] < TTL_S:
        return hit[1]
    counted = await count(session, root_id)
    _cache[key] = (time.monotonic(), counted)
    return counted


async def contents(
    session: AsyncSession, parents: list[uuid.UUID], skip: set[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Per map: de mappen erin (id en naam, hoogstens MAX_FOLDERS; niet die in skip, de
    hoofdmappen van je bibliotheken), hoeveel er nog meer zijn en hoeveel losse bestanden."""
    out: dict[uuid.UUID, dict[str, Any]] = {
        p: {"folders": [], "more_folders": 0, "loose_files": 0} for p in parents
    }
    if not parents:
        return out
    rows = await session.execute(
        select(Node.parent_id, Node.id, Node.name)
        .where(Node.parent_id.in_(parents), Node.kind == "dir", Node.deleted_at.is_(None))
        .order_by(Node.parent_id, Node.name)
    )
    for parent, node_id, name in rows:
        if node_id in skip or parent not in out:
            continue
        block = out[parent]
        if len(block["folders"]) < MAX_FOLDERS:
            block["folders"].append({"id": node_id, "name": name})
        else:
            block["more_folders"] += 1
    loose = await session.execute(
        select(Node.parent_id, func.count())
        .where(Node.parent_id.in_(parents), Node.kind == "file", Node.deleted_at.is_(None))
        .group_by(Node.parent_id)
    )
    for parent, n in loose:
        if parent in out:
            out[parent]["loose_files"] = int(n or 0)
    return out


def free_space(settings: Settings, user: User, used: int) -> int | None:
    """Wat er nog bij kan: het quotum min wat je gebruikt (als de beheerder een quotum zette),
    hoogstens wat de opslag nog vrij heeft. Draai dit in een thread (de schijf)."""
    try:
        disk: int | None = shutil.disk_usage(settings.blob_dir).free
    except OSError:
        try:
            disk = shutil.disk_usage(settings.data_dir).free
        except OSError:
            disk = None
    if user.quota_bytes:
        left = max(0, user.quota_bytes - used)
        return left if disk is None else min(left, disk)
    return disk
