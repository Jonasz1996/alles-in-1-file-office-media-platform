"""Recent (BACKLOG punt 13): je laatst gewijzigde en geüploade bestanden, over alle mappen heen,
nieuwste bovenaan. Zoals "Recent" in Nextcloud.

GET /api/v1/recent?limit=50: alleen je eigen bestanden die leven (niet in de prullenbak, ook niet
onder een map in de prullenbak: node.dead), op modified_at. Elk met het pad naar zijn map, in de
vorm van een zoekresultaat (Hit), zodat de web-app de rij net zo toont als op /zoeken. Wat met je
gedeeld is staat er niet bij: dat is van een ander en staat op /gedeeld.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.db import Session
from app.models import Node
from app.routers.files import describe
from app.search.like import paths
from app.search.types import Hit
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/recent", tags=["bestanden"])


class RecentOut(BaseModel):
    results: list[Hit]
    more: bool


@router.get("", response_model=RecentOut)
async def recent(
    user: CurrentUser, session: Session, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> RecentOut:
    rows = list(
        (
            await session.scalars(
                select(Node)
                .where(Node.owner_id == user.id, Node.kind == "file", Node.dead == 0)
                .order_by(Node.modified_at.desc(), Node.id.desc())
                .limit(limit + 1)
            )
        ).all()
    )
    more, rows = len(rows) > limit, rows[:limit]
    where = await paths(session, rows)
    described = await describe(session, user, rows, "owner")
    return RecentOut(
        results=[Hit(node=out, path=where.get(out.id, [])) for out in described], more=more
    )
