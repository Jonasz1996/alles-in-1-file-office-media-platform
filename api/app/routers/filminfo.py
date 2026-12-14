"""Film- en serie-info (plugin filminfo, docs/filminfo.md).

GET /api/v1/filminfo/items/{node_id} → Info | null (een aflevering geeft de info van de serie)
GET /api/v1/filminfo/shows/{show_id} → Info | null
null: niet gekoppeld aan TMDB, bibliotheek offline, geen sleutel of TMDB onbereikbaar.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app import filminfo
from app.config import Settings, get_settings
from app.db import Session
from app.media import items as media_items
from app.media import runtime
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/filminfo", tags=["filminfo"])
Config = Annotated[Settings, Depends(get_settings)]


class Person(BaseModel):
    name: str
    role: str | None = None
    photo: str | None = None  # ondertekend adres (12 uur), nooit van TMDB zelf


class Info(BaseModel):
    kind: str
    tmdb: str
    tagline: str | None = None
    status: str | None = None
    genres: list[str] = []
    rating: float | None = None
    votes: int | None = None
    language: str | None = None
    countries: list[str] = []
    studios: list[str] = []
    directors: list[str] = []
    writers: list[str] = []
    creators: list[str] = []
    networks: list[str] = []
    cast: list[Person] = []
    trailer: str | None = None  # YouTube-sleutel
    imdb: str | None = None
    released: str | None = None
    ended: str | None = None
    runtime: int | None = None
    budget: int | None = None
    revenue: int | None = None
    seasons: int | None = None
    episodes: int | None = None


@router.get("/items/{node_id}", response_model=Info | None)
async def item_info(
    node_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await filminfo.for_item(reader, settings, node_id)


@router.get("/shows/{show_id}", response_model=Info | None)
async def show_info(
    show_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await filminfo.for_show(reader, settings, show_id)
