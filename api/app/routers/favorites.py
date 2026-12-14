"""Favorieten (BACKLOG punt 25): een ster bij eigen mappen en bestanden, zoals in Nextcloud.

GET    /api/v1/favorites            → FavoritesOut: mappen eerst, dan op naam; alleen wat leeft
                                      (niet in of onder de prullenbak). Met het pad, als Hit.
GET    /api/v1/favorites/ids        → de ids (voor het menu in Bestanden), ook wat in de
                                      prullenbak ligt (dat komt terug als je het terugzet)
PUT    /api/v1/favorites/{node_id}  → 204; ook als hij het al was
DELETE /api/v1/favorites/{node_id}  → 204; ook als hij het niet was

Alleen eigen mappen en bestanden (geen album): iets van een ander geeft 404 not_found,
zoals overal waar je het niet mag zien.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.db import Session
from app.errors import fail
from app.models import Favorite, Node
from app.routers.files import describe
from app.search.like import paths
from app.search.types import Hit
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/favorites", tags=["bestanden"])
LIMIT = 500


class FavoritesOut(BaseModel):
    results: list[Hit]
    more: bool


@router.get("", response_model=FavoritesOut)
async def favorites(user: CurrentUser, session: Session) -> FavoritesOut:
    rows = list(
        (
            await session.scalars(
                select(Node)
                .join(Favorite, Favorite.node_id == Node.id)
                .where(Favorite.user_id == user.id, Node.owner_id == user.id, Node.dead == 0)
                .order_by(Node.kind, Node.search_name, Node.id)
                .limit(LIMIT + 1)
            )
        ).all()
    )
    more, rows = len(rows) > LIMIT, rows[:LIMIT]
    where = await paths(session, rows)
    described = await describe(session, user, rows, "owner")
    return FavoritesOut(
        results=[Hit(node=out, path=where.get(out.id, [])) for out in described], more=more
    )


@router.get("/ids", response_model=list[uuid.UUID])
async def favorite_ids(user: CurrentUser, session: Session) -> list[uuid.UUID]:
    return list(
        (await session.scalars(select(Favorite.node_id).where(Favorite.user_id == user.id))).all()
    )


async def _own(session, user, node_id: uuid.UUID) -> Node:
    node = await session.get(Node, node_id)
    if node is None or node.owner_id != user.id or node.kind not in ("dir", "file"):
        raise fail(404, "not_found", "Niet gevonden")
    return node


@router.put("/{node_id}", status_code=204)
async def add(node_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    await _own(session, user, node_id)
    if await session.get(Favorite, (user.id, node_id)) is not None:
        return
    session.add(Favorite(user_id=user.id, node_id=node_id))
    try:
        await session.commit()
    except IntegrityError:  # tegelijk twee keer: hij is het al
        await session.rollback()


@router.delete("/{node_id}", status_code=204)
async def remove(node_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    await session.execute(
        delete(Favorite).where(Favorite.user_id == user.id, Favorite.node_id == node_id)
    )
    await session.commit()
