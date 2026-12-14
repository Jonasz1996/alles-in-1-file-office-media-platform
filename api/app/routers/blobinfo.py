"""Opslag per bestand (plugin `blobinfo`; uit = deze router bestaat niet). Zie app/blobinfo.py.

GET /api/v1/blobinfo/{node_id}   (wie het mag lezen)
    Bestand: de blob van nu en die van elke eerdere versie.
    Map: de blobs van alle bestanden eronder (elke inhoud één keer, de grootste eerst, hooguit
    FOLDER_MAX), met hoeveel bestanden er in die map naar wijzen.
    {kind, split, default_copies, blobs: [{sha256, size, role, created_at, files, refs,
     place, copies, nas, target}], totals: {files, logical, unique, stored}, more}

GET /api/v1/blobinfo/libraries   (bugfixronde 1 van 8/12, punt 4)
    Je eigen bibliotheken, elk met bestanden, grootte, ontdubbelde grootte, kopieën en wat dat
    op de schijven inneemt; en wat er buiten je bibliotheken valt (app/libstorage.py).
    {libraries: [{id, name, kind, root_id, files, logical, unique, copies, source, nas, stored,
     counted_at, folders: [{id, name}], more_folders, loose_files}], outside_files,
     outside_bytes, split, default_copies, counted_at, total_files, total_bytes, free_bytes,
     quota_bytes, outside: {unique, copies, source, stored, root_id, folders, more_folders,
     loose_files}, layout: {order, closed}}
    Jonas 8-12: bovenaan een totaalregel, dan elke bibliotheek (ook Bestanden, wat erbuiten
    valt) als blok met haar mappen; elk blok in- en uitklapbaar en te verslepen. outside en de
    mappen zijn er alleen met bibliotheken (zonder toont de web-app niets).

GET /api/v1/blobinfo/sections   (Jonas 8-12, de lijst per bibliotheek)
    Snel, zonder te tellen: je bibliotheken met hun hoofdmap en je volgorde. Mijn bestanden
    toont daarmee meteen elke bibliotheek als eigen sectie (dezelfde lijst als altijd, met een
    kopregel) en haalt hun hoofdmappen uit de sectie Bestanden; de cijfers voor de kopregels
    komen daarna uit /libraries (die telt, met een cache van 5 minuten).
    {root_id, sections: [{id, name, kind, root_id}], layout: {order, closed}}

PUT /api/v1/blobinfo/layout   {order: [sectie], closed: [sectie]}
    De volgorde van de secties en welke dicht staan, per gebruiker (tabel setting, sleutel
    blobinfo_layout:<id>; weg met de gebruiker). Een sectie is een bibliotheek-id of "outside"
    (Bestanden: wat buiten je bibliotheken valt).

Fouten: 404 not_found, 422 bij een fout blok.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from app import blobinfo, blobsplit, libstorage
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, MediaLibrary, Node, Setting, Version
from app.routers.auth import used_bytes
from app.routers.files import get_access, subtree_rows
from app.security import CurrentUser
from app.storage import BlobStore
from app.text import fold

router = APIRouter(prefix="/api/v1/blobinfo", tags=["blobinfo"])
Config = Annotated[Settings, Depends(get_settings)]


class BlobOut(BaseModel):
    sha256: str
    size: int
    role: str  # current (de inhoud van nu), version (een eerdere versie), file (in een map)
    created_at: datetime | None = None
    files: int = 1  # hoeveel bestanden in deze map (of dit bestand) ernaar wijzen
    refs: int | None = None  # verwijzingen in het hele platform (alleen voor beheerders)
    place: str  # blobs, blobs-r2, ... of "" (niet gevonden op de schijf)
    copies: int | None  # None: onbekend (PLATFORM_BLOB_SPLIT uit)
    nas: bool = False
    target: int | None = None  # waar blobsplit hem naartoe brengt (alleen met split)


class Totals(BaseModel):
    files: int  # bestanden (of versies) samen
    logical: int  # som van hun groottes
    unique: int  # elke inhoud één keer
    stored: int | None  # unique x kopieën (None als het aantal onbekend is)


class InfoOut(BaseModel):
    kind: str
    split: bool
    default_copies: int | None
    blobs: list[BlobOut]
    totals: Totals
    more: bool = False


class FolderOut(BaseModel):
    id: uuid.UUID
    name: str


class LibraryOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    root_id: uuid.UUID
    files: int
    logical: int
    unique: int
    copies: int | None
    source: str
    nas: bool
    stored: int | None
    counted_at: datetime
    # De mappen in de hoofdmap van de bibliotheek (hooguit libstorage.MAX_FOLDERS)
    folders: list[FolderOut] = []
    more_folders: int = 0
    loose_files: int = 0


class OutsideOut(BaseModel):
    """Bestanden: wat buiten je bibliotheken valt, als blok zoals een bibliotheek."""

    unique: int
    copies: int | None
    source: str
    stored: int | None
    root_id: uuid.UUID
    folders: list[FolderOut]
    more_folders: int
    loose_files: int


Block = Annotated[str, StringConstraints(pattern=r"^(outside|[0-9a-f-]{36})$")]


class Layout(BaseModel):
    order: list[Block] = Field(default_factory=list, max_length=200)
    closed: list[Block] = Field(default_factory=list, max_length=200)


class LibrariesOut(BaseModel):
    libraries: list[LibraryOut]
    outside_files: int
    outside_bytes: int
    split: bool
    default_copies: int | None
    counted_at: datetime
    # Jonas 8-12: de totaalregel en de blokken (alleen met bibliotheken)
    total_files: int | None = None
    total_bytes: int | None = None
    free_bytes: int | None = None
    quota_bytes: int | None = None
    outside: OutsideOut | None = None
    layout: Layout = Field(default_factory=Layout)


LAYOUT = "blobinfo_layout:"


def _layout_key(user_id: uuid.UUID) -> str:
    return f"{LAYOUT}{user_id}"


async def _layout(session, user_id: uuid.UUID) -> Layout:
    row = await session.get(Setting, _layout_key(user_id))
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    try:
        return Layout.model_validate(value)
    except ValueError:
        return Layout()


class SectionOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    root_id: uuid.UUID


class SectionsOut(BaseModel):
    root_id: uuid.UUID | None
    sections: list[SectionOut]
    layout: Layout = Field(default_factory=Layout)


# Vóór /{node_id}: anders leest FastAPI "sections" en "libraries" als een (foute) uuid
@router.get("/sections")
async def sections(user: CurrentUser, session: Session) -> SectionsOut:
    """Je bibliotheken met hun hoofdmap, zonder iets te tellen (de lijst wacht hierop)."""
    rows = (
        await session.execute(
            select(MediaLibrary.id, MediaLibrary.name, MediaLibrary.kind, MediaLibrary.root_id)
            .join(Node, Node.id == MediaLibrary.root_id)
            .where(MediaLibrary.owner_id == user.id, Node.deleted_at.is_(None))
        )
    ).all()
    # Op naam zoals een mens leest: "boeken" vóór "Games" (de database zet hoofdletters eerst)
    rows = sorted(rows, key=lambda r: (fold(r.name), str(r.id)))
    layout = await _layout(session, user.id)
    await session.commit()  # de leestransactie dicht (PostgreSQL)
    return SectionsOut(
        root_id=user.root_id,
        sections=[SectionOut(id=r.id, name=r.name, kind=r.kind, root_id=r.root_id) for r in rows],
        layout=layout,
    )


@router.get("/libraries")
async def libraries(user: CurrentUser, session: Session, settings: Config) -> LibrariesOut:
    found = await libstorage.overview(session, settings, user.id)
    rows = found["libraries"]
    out = LibrariesOut(
        libraries=[LibraryOut(**row) for row in rows],
        outside_files=found["outside_files"],
        outside_bytes=found["outside_bytes"],
        split=found["split"],
        default_copies=found["default_copies"],
        counted_at=found["counted_at"],
    )
    if not rows or user.root_id is None:
        return out
    # De mappen per blok: in de hoofdmap van elke bibliotheek, en in je eigen hoofdmap (zonder
    # de hoofdmappen van je bibliotheken: die hebben hun eigen blok)
    roots = [row["root_id"] for row in rows]
    inside = await libstorage.contents(session, [user.root_id, *roots], set(roots))
    for lib in out.libraries:
        lib.folders = [FolderOut(**f) for f in inside[lib.root_id]["folders"]]
        lib.more_folders = inside[lib.root_id]["more_folders"]
        lib.loose_files = inside[lib.root_id]["loose_files"]
    copies, source = libstorage.copies_of(settings, None, False)
    unique = int(found.get("outside_unique") or 0)
    mine = inside[user.root_id]
    out.outside = OutsideOut(
        unique=unique,
        copies=copies,
        source=source,
        stored=unique * copies if copies is not None else None,
        root_id=user.root_id,
        folders=[FolderOut(**f) for f in mine["folders"]],
        more_folders=mine["more_folders"],
        loose_files=mine["loose_files"],
    )
    out.total_files = found.get("total_files")
    out.total_bytes = found.get("total_bytes")
    out.quota_bytes = user.quota_bytes or None
    used = await used_bytes(session, user.id)
    out.layout = await _layout(session, user.id)
    await session.commit()  # de leestransactie dicht (PostgreSQL)
    out.free_bytes = await anyio.to_thread.run_sync(libstorage.free_space, settings, user, used)
    return out


@router.put("/layout")
async def put_layout(body: Layout, user: CurrentUser, session: Session) -> Layout:
    """Volgorde en dichtgeklapte blokken in Bestanden (Jonas 8-12), per gebruiker."""
    clean = Layout(order=list(dict.fromkeys(body.order)), closed=list(dict.fromkeys(body.closed)))
    row = await session.get(Setting, _layout_key(user.id))
    if row is None:
        session.add(Setting(key=_layout_key(user.id), value=clean.model_dump()))
    else:
        row.value = clean.model_dump()
    await session.commit()
    return clean


@router.get("/{node_id}")
async def blob_info(
    node_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> InfoOut:
    node = (await get_access(session, user, node_id, "read")).node
    admin = user.role == "admin"
    # (sha, rol, aangemaakt, aantal bestanden, logische grootte)
    picked: list[tuple[str, str, datetime | None, int]] = []
    logical, count, more = 0, 0, False
    if node.kind == "file":
        if node.blob_id:
            picked.append((node.blob_id, "current", node.modified_at, 1))
            logical += node.size or 0
            count += 1
        rows = await session.execute(
            select(Version.blob_id, Version.created_at, Version.size)
            .where(Version.node_id == node.id)
            .order_by(Version.created_at.desc())
        )
        for sha, created, size in rows:
            picked.append((sha, "version", created, 1))
            logical += size or 0
            count += 1
    else:
        rows = await subtree_rows(session, node.id, Node.kind, Node.blob_id, Node.size, live=True)
        per: dict[str, int] = {}
        for kind, sha, size in rows:
            if kind != "file" or not sha:
                continue
            per[sha] = per.get(sha, 0) + 1
            logical += size or 0
            count += 1
        picked = [(sha, "file", None, n) for sha, n in per.items()]
    shas = list(dict.fromkeys(p[0] for p in picked))
    meta: dict[str, tuple[int, int, datetime | None]] = {}
    for part in range(0, len(shas), 500):
        chunk = shas[part : part + 500]
        for sha, size, refs, created in await session.execute(
            select(Blob.sha256, Blob.size, Blob.ref_count, Blob.created_at).where(
                Blob.sha256.in_(chunk)
            )
        ):
            meta[sha] = (size, refs, created)
    unique = sum(meta[s][0] for s in shas if s in meta)
    if node.kind != "file":
        picked.sort(key=lambda p: meta.get(p[0], (0, 0, None))[0], reverse=True)
        if len(picked) > blobinfo.FOLDER_MAX:
            picked, more = picked[: blobinfo.FOLDER_MAX], True
    targets: dict[str, int] = {}
    if settings.blob_split and node.kind == "file":
        for sha in dict.fromkeys(p[0] for p in picked):
            targets[sha] = await blobsplit.target_of(session, sha, settings.blob_default_copies)
    await session.close()  # klaar met de database vóór de blikken op de schijf

    store = BlobStore(settings.blob_dir)
    places: dict[str, dict[str, Any]] = {}

    def look() -> None:
        for sha, *_ in picked:
            if sha not in places:
                places[sha] = blobinfo.describe(settings, store, sha)

    await anyio.to_thread.run_sync(look)
    out: list[BlobOut] = []
    for sha, role, created, files in picked:
        size, refs, blob_created = meta.get(sha, (0, 0, None))
        out.append(
            BlobOut(
                sha256=sha,
                size=size,
                role=role,
                created_at=created or blob_created,
                files=files,
                refs=refs if admin else None,
                target=targets.get(sha),
                **places[sha],
            )
        )
    # Opgeslagen: elke inhoud één keer, maal haar kopieën (alleen als die overal bekend zijn)
    seen: dict[str, BlobOut] = {b.sha256: b for b in out}
    stored: int | None = None
    if not more and all(b.copies is not None for b in seen.values()):
        stored = sum(b.size * (b.copies or 0) for b in seen.values())
    return InfoOut(
        kind=node.kind,
        split=settings.blob_split,
        default_copies=settings.blob_default_copies if settings.blob_split else None,
        blobs=out,
        totals=Totals(files=count, logical=logical, unique=unique, stored=stored),
        more=more,
    )
