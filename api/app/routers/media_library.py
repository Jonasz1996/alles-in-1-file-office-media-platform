"""Bibliotheken en items (M2, Keuze 4–9). Alles met de toegang van Keuze 4 (library.get_seen):
een bibliotheek die je niet ziet, of een item daaruit, is 404. Media uit: 503 media_off.

GET    /api/v1/media/libraries                 → [Library]
POST   /api/v1/media/libraries                 LibraryIn → 201 Library | 403 media_not_owner
                                               | 409 media_library_nested | 422
                                               media_library_not_folder | 422 media_library_limit
PATCH  /api/v1/media/libraries/{id}            LibraryPatch → 200 Library
DELETE /api/v1/media/libraries/{id}            → 204 (de bestanden blijven)
POST   /api/v1/media/libraries/{id}/scan       → 202
GET    /api/v1/media/home                      → MediaHome
GET    /api/v1/media/libraries/{id}/items      ?type=&sort=&cursor=&limit=60 → CardPage
GET    /api/v1/media/items/{node_id}           → Item
GET    /api/v1/media/items/{node_id}/collection → Collection | null (fase 11)
GET    /api/v1/media/shows/{show_id}           → ShowDetail
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response

from app.config import Settings, get_settings
from app.db import Session
from app.media import (
    importer,  # noqa: F401 - registreert media.import (rij import)
    lookup,
    progress,
    runtime,
    scanner,
)
from app.media import items as media_items
from app.media import library as media_library
from app.media import viewer as media_viewer
from app.media.providers import secrets
from app.media.types import (
    ITEMS_PAGE,
    CardPage,
    Collection,
    Item,
    Library,
    LibraryIn,
    LibraryPatch,
    LibraryRow,
    MediaHome,
    ShowDetail,
)
from app.security import CurrentUser

log = logging.getLogger("platform.media")

router = APIRouter(
    prefix="/api/v1/media", tags=["media"], dependencies=[Depends(media_viewer.resolve)]
)

Config = Annotated[Settings, Depends(get_settings)]


async def _ready(session, settings: Settings) -> Callable[[str], bool]:
    """provider_ready per soort (Library.provider_ready): de sleutel van TMDB eerst uit de
    database (één rij), zodat elke node hetzelfde zegt."""
    try:
        await secrets.load(session, settings)
    except Exception:  # noqa: BLE001 - alleen ter informatie: dan wat in het geheugen staat
        log.warning("de sleutel van TMDB lezen mislukt", exc_info=True)
    return lookup.provider_ready


@router.get("/libraries", response_model=list[Library])
async def libraries(user: CurrentUser, request: Request, session: Session, settings: Config):
    runtime.require(request)
    found = await media_library.seen(session, user)
    counts = await media_library.counts(session, [s.library.id for s in found])
    ready = await _ready(session, settings)
    return [
        media_library.view(s, counts.get(s.library.id, 0), ready=ready(s.library.kind))
        for s in found
    ]


@router.post("/libraries", status_code=201, response_model=Library)
async def create_library(
    body: LibraryIn, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    found = await media_library.create(session, user, body)
    ready = await _ready(session, settings)
    return media_library.view(found, 0, ready=ready(found.library.kind))


@router.patch("/libraries/{library_id}", response_model=Library)
async def update_library(
    library_id: uuid.UUID,
    body: LibraryPatch,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
):
    runtime.require(request)
    found = await media_library.update(session, user, library_id, body)
    counts = await media_library.counts(session, [library_id])
    ready = await _ready(session, settings)
    return media_library.view(found, counts.get(library_id, 0), ready=ready(found.library.kind))


@router.delete("/libraries/{library_id}", status_code=204)
async def delete_library(
    library_id: uuid.UUID, user: CurrentUser, request: Request, session: Session
):
    runtime.require(request)
    await media_library.delete(session, user, library_id)
    return Response(status_code=204)


@router.post("/libraries/{library_id}/scan", status_code=202)
async def scan_library(
    library_id: uuid.UUID, user: CurrentUser, request: Request, session: Session
):
    """Opnieuw scannen (Keuze 5): een volledige ronde, die ook de namen opnieuw ontleedt. Wie
    mag schrijven."""
    runtime.require(request)
    found = await media_library.get_seen(session, user, library_id, "write")
    await scanner.queue_full(session, found.library.id)
    await session.commit()
    scanner.activate()
    return {"library_id": str(library_id)}


@router.get("/home", response_model=MediaHome)
async def home(user: CurrentUser, request: Request, session: Session, settings: Config):
    """De start: bibliotheken, en de drie rijen van M7 (Verder kijken, Volgende aflevering en Net
    toegevoegd; die laatste is items.recent van hier, met de stand uit het geheugen erover), en
    sinds fase 11 Onlangs verschenen en een rij per bibliotheek. Bij
    het samenvoegen van golf 4: de eigen terugval voor Net toegevoegd (uit de tijd van de stub
    van M7, die lege rijen gaf) is weg."""
    runtime.require(request)
    found = await media_library.seen(session, user)
    ids = [s.library.id for s in found]
    counts = await media_library.counts(session, ids)
    viewer = media_viewer.current()
    who = progress.Who(user.id, viewer.profile)
    rows = await progress.home_rows(session, who, ids, viewer.max_age)
    reader = media_items.Reader(session, settings, user)
    per_library = await media_items.library_rows(reader, [s.library for s in found])
    return MediaHome(
        libraries=[media_library.view(s, counts.get(s.library.id, 0)) for s in found],
        continue_=rows.get("continue") or [],
        next_up=rows.get("next_up") or [],
        recent=rows.get("recent") or [],
        released=await media_items.released(reader, ids),
        library_rows=[
            LibraryRow(library_id=lib.id, name=lib.name, kind=lib.kind, cards=cards)
            for lib, cards in per_library
        ],
    )


@router.get("/libraries/{library_id}/items", response_model=CardPage)
async def library_items(
    library_id: uuid.UUID,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    type: Literal["movie", "show", "video"] | None = None,
    sort: Literal["title", "added", "year"] = "title",
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = ITEMS_PAGE,
    q: Annotated[str | None, Query(max_length=100)] = None,
):
    runtime.require(request)
    found = await media_library.get_seen(session, user, library_id)
    reader = media_items.Reader(session, settings, user)
    text = (q or "").strip() or None
    return await media_items.page(reader, found.library, type, sort, cursor, limit, text)


@router.get("/items/{node_id}", response_model=Item)
async def item(
    node_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    return await media_items.detail(media_items.Reader(session, settings, user), node_id)


@router.get("/items/{node_id}/collection", response_model=Collection | None)
async def item_collection(
    node_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    """De andere delen van de filmreeks (fase 11, stap 7), of null."""
    runtime.require(request)
    return await media_items.collection(media_items.Reader(session, settings, user), node_id)


@router.get("/shows/{show_id}", response_model=ShowDetail)
async def show(
    show_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    return await media_items.show_detail(media_items.Reader(session, settings, user), show_id)
