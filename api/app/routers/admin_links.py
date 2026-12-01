"""Alle openbare links voor de beheerder (BACKLOG punt 22): wie deelt wat met de buitenwereld, en
een link intrekken (bijvoorbeeld van een account dat niet meer gebruikt wordt).

GET    /api/v1/admin/links          → LinksOut (nieuwste eerst, hoogstens LIMIT)
DELETE /api/v1/admin/links/{id}     → 204; in het beveiligingslog als link_removed van de eigenaar,
                                      met de beheerder als wie het deed

Het adres (de token) staat er bewust niet bij: de beheerder ziet dat er een link is, niet wat
erachter zit. Links op iets in de prullenbak tellen niet mee (ze werken niet).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app import securitylog
from app.db import Session
from app.errors import fail
from app.models import Node, Share, User
from app.routers.files import Utc, to_utc
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/links", tags=["beheer"])
LIMIT = 1000


class LinkOut(BaseModel):
    id: uuid.UUID
    node_id: uuid.UUID
    node_name: str
    node_kind: str
    owner_id: uuid.UUID
    owner_name: str
    owner_email: str
    # read (bekijken) of upload (alleen uploaden)
    permission: str
    label: str | None
    has_password: bool
    created_at: Utc
    expires_at: Utc | None
    expired: bool


class LinksOut(BaseModel):
    links: list[LinkOut]
    # Meer dan LIMIT links: de oudste staan er niet bij
    more: bool


@router.get("", response_model=LinksOut)
async def links(admin: AdminUser, session: Session) -> LinksOut:
    rows = (
        await session.execute(
            select(Share, Node, User)
            .join(Node, Node.id == Share.node_id)
            .join(User, User.id == Share.owner_id)
            .where(Share.token.is_not(None), Node.dead == 0)
            .order_by(Share.created_at.desc(), Share.id)
            .limit(LIMIT + 1)
        )
    ).all()
    now = datetime.now(UTC)
    out = []
    for share, node, owner in rows[:LIMIT]:
        expires = to_utc(share.expires_at) if share.expires_at else None
        out.append(
            LinkOut(
                id=share.id,
                node_id=node.id,
                node_name=node.name,
                node_kind=node.kind,
                owner_id=owner.id,
                owner_name=owner.display_name,
                owner_email=owner.email,
                permission=share.permission,
                label=share.label,
                has_password=share.password_hash is not None,
                created_at=share.created_at,
                expires_at=expires,
                expired=expires is not None and expires <= now,
            )
        )
    return LinksOut(links=out, more=len(rows) > LIMIT)


@router.delete("/{link_id}", status_code=204)
async def revoke(link_id: uuid.UUID, admin: AdminUser, session: Session) -> None:
    share = await session.get(Share, link_id, populate_existing=True)
    if share is None or share.token is None:
        raise fail(404, "share_not_found", "Link niet gevonden")
    node_id, owner_id = share.node_id, share.owner_id
    await session.delete(share)
    await session.commit()
    await securitylog.record(
        session, "link_removed", user_id=owner_id, actor_id=admin.id, detail=str(node_id)
    )
