"""Activiteit (BACKLOG punt 32), zie app.activity.

GET /api/v1/activity                 → ActivityOut: alles wat je mag zien, de nieuwste eerst: je
                                       eigen boom en wat met je gedeeld is (alles daaronder)
GET /api/v1/activity?folder=<id>     → alleen in deze map en alles daaronder (leesrecht nodig,
                                       anders 404 zoals overal)
    &before=<tijd>                   → de volgende pagina: ouder dan dit (de `at` van de laatste)
    &limit=50                        → hooguit 200
    &who=others                      → alleen wat anderen deden (of een link, of het systeem);
                                       who=me: alleen wat jij deed (BACKLOG punt 39)
    &action=created&action=restored  → alleen deze soorten

Per regel: wat (action), de naam en de map erboven van toen, wie het deed (of null: een
openbare link of het systeem), en `open`: de map om te openen als het er nog is en je het
nog mag zien (bij een map die map zelf, bij een bestand de map erboven), anders null.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import or_, select

from app import access
from app.db import Session
from app.models import Activity, Node, User
from app.routers.files import get_dir
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/activity", tags=["bestanden"])
# Zoveel gedeelde mappen hooguit in de filter (een gezin heeft er een handvol)
MAX_ROOTS = 200


class ActivityItem(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    name: str
    kind: str
    node_id: uuid.UUID
    place: str | None
    detail: str | None
    actor_id: uuid.UUID | None
    actor_name: str | None
    mine: bool
    open: uuid.UUID | None


class ActivityOut(BaseModel):
    items: list[ActivityItem]
    more: bool


async def _prefixes(session, user_id: uuid.UUID) -> list[str]:
    """De mpath van elke map of elk bestand dat met deze gebruiker gedeeld is."""
    roots = (await access.shared_roots(session, user_id))[:MAX_ROOTS]
    if not roots:
        return []
    rows = await session.execute(
        select(Node.mpath).where(Node.id.in_([r.node_id for r in roots]), Node.kind != "album")
    )
    return [m for (m,) in rows if m]


def _under(prefixes: list[str]):
    return [Activity.mpath.startswith(p, autoescape=True) for p in prefixes]


ActionName = Literal[
    "created", "updated", "renamed", "moved", "deleted", "restored", "shared", "linked"
]


@router.get("", response_model=ActivityOut)
async def activity(
    user: CurrentUser,
    session: Session,
    folder: uuid.UUID | None = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    who: Literal["all", "others", "me"] = "all",
    action: Annotated[list[ActionName] | None, Query()] = None,
) -> ActivityOut:
    prefixes = await _prefixes(session, user.id)
    if folder is not None:
        node = (await get_dir(session, user, folder, "read")).node
        mpath = await session.scalar(select(Node.mpath).where(Node.id == node.id))
        where = [Activity.owner_id == node.owner_id, *_under([mpath or "\x00"])]
    else:
        where = [or_(Activity.owner_id == user.id, *_under(prefixes))]
    if before is not None:
        where.append(Activity.at < before)
    if who == "others":
        where.append(or_(Activity.actor_id.is_(None), Activity.actor_id != user.id))
    elif who == "me":
        where.append(Activity.actor_id == user.id)
    if action:
        where.append(Activity.action.in_(action))
    rows = list(
        (
            await session.scalars(
                select(Activity)
                .where(*where)
                .order_by(Activity.at.desc(), Activity.id.desc())
                .limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]

    actors = {r.actor_id for r in rows if r.actor_id is not None}
    names = (
        dict(
            (
                await session.execute(select(User.id, User.display_name).where(User.id.in_(actors)))
            ).all()
        )
        if actors
        else {}
    )
    # Wat er nog is en of je het nog ziet: de mpath van nu
    live = {
        node_id: (owner_id, kind, parent_id, mpath)
        for node_id, owner_id, kind, parent_id, mpath in (
            await session.execute(
                select(Node.id, Node.owner_id, Node.kind, Node.parent_id, Node.mpath).where(
                    Node.id.in_({r.node_id for r in rows}), Node.dead == 0
                )
            )
        ).all()
    }

    def open_of(node_id: uuid.UUID) -> uuid.UUID | None:
        found = live.get(node_id)
        if found is None:
            return None
        owner_id, kind, parent_id, mpath = found
        target = node_id if kind == "dir" else parent_id
        if owner_id == user.id and user.role != "guest":
            return target
        mine = [p for p in prefixes if (mpath or "").startswith(p)]
        # Een gedeeld bestand zelf (zonder map erboven die je ziet): geen map om te openen
        if not mine or (kind != "dir" and mpath == max(mine, key=len)):
            return None
        return target

    return ActivityOut(
        items=[
            ActivityItem(
                id=r.id,
                at=r.at,
                action=r.action,
                name=r.name,
                kind=r.kind,
                node_id=r.node_id,
                place=r.place,
                detail=r.detail,
                actor_id=r.actor_id,
                actor_name=names.get(r.actor_id) if r.actor_id else None,
                mine=r.actor_id == user.id,
                open=open_of(r.node_id),
            )
            for r in rows
        ],
        more=more,
    )
