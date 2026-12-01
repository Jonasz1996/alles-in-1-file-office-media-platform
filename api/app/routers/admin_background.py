"""Achtergrondwerk voor de beheerder (BACKLOG punt 55): per ronde die op één node tegelijk loopt
(app.singleton) welke node hem het laatst draaide, wanneer, hoe lang en of het lukte.

GET /api/v1/admin/background → {rounds: [BackgroundRound], node: de node die antwoordt}

Zo zie je in het cluster dat het slot werkt: elke ronde draait, maar op één node tegelijk, en
na een uitval neemt een andere het over. ClusterForge kan dezelfde lijst lezen.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db import Session
from app.models import Setting
from app.security import AdminUser
from app.singleton import PREFIX

router = APIRouter(prefix="/api/v1/admin/background", tags=["beheer"])


class BackgroundRound(BaseModel):
    name: str
    node: str
    started_at: datetime
    seconds: float
    error: str | None = None


class Background(BaseModel):
    rounds: list[BackgroundRound]
    node: str


@router.get("", response_model=Background)
async def background(
    _: AdminUser, session: Session, settings: Annotated[Settings, Depends(get_settings)]
) -> Background:
    rows = await session.scalars(select(Setting).where(Setting.key.startswith(PREFIX)))
    rounds = []
    for row in rows:
        v = row.value if isinstance(row.value, dict) else {}
        try:
            rounds.append(BackgroundRound(name=row.key[len(PREFIX) :], **v))
        except (TypeError, ValueError):
            continue  # een oude of kapotte waarde: overslaan
    rounds.sort(key=lambda r: r.name)
    return Background(rounds=rounds, node=settings.node_name)
