"""Games (plugin games, docs/games.md): de bibliotheken Games die je ziet, met hun spellen.

GET /api/v1/games → [Shelf]: per bibliotheek Games (eigen of gedeeld) de spellen, de grootte,
het aantal bestanden en een hoesje. Gasten zien wat met hen gedeeld is, net als bij media.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import games, previews
from app.config import Settings, get_settings
from app.db import Session
from app.media import library as media_library
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/games", tags=["games"])


class GameOut(BaseModel):
    id: uuid.UUID
    name: str
    dir: bool
    size: int
    files: int
    modified_at: datetime | None
    cover: str | None  # ondertekend adres van de thumbnail


class ShelfOut(BaseModel):
    id: uuid.UUID
    name: str
    root_id: uuid.UUID
    mine: bool
    can_edit: bool
    copies: int | None
    size: int
    games: list[GameOut]


@router.get("", response_model=list[ShelfOut])
async def list_games(
    user: CurrentUser, session: Session, settings: Annotated[Settings, Depends(get_settings)]
) -> list[ShelfOut]:
    secret = previews.url_key(settings)
    exp = previews.expiry(period=previews.url_period(settings))
    out: list[ShelfOut] = []
    for seen in await media_library.seen(session, user):
        lib = seen.library
        if lib.kind != "games":
            continue
        found = await games.games_of(session, lib)
        out.append(
            ShelfOut(
                id=lib.id,
                name=lib.name,
                root_id=lib.root_id,
                mine=seen.mine,
                can_edit=seen.can_edit,
                copies=lib.copies,
                size=sum(g.size for g in found),
                games=[
                    GameOut(
                        id=g.id,
                        name=g.name,
                        dir=g.dir,
                        size=g.size,
                        files=g.files,
                        modified_at=g.modified_at,
                        cover=previews.info(secret, g.cover, exp)["thumb"] if g.cover else None,
                    )
                    for g in found
                ],
            )
        )
    return out
