"""Opmerkingen bij mappen en bestanden (BACKLOG punt 33): een gesprekje onder een map of
bestand voor wie het mag zien, zoals in Nextcloud.

GET    /api/v1/files/{node_id}/comments   → CommentsOut: de oudste eerst (hooguit LIMIT, de
                                            nieuwste daarvan); leesrecht is genoeg
POST   /api/v1/files/{node_id}/comments   → 201 CommentOut; {text} van 1 tot MAX_TEXT tekens.
                                            Leesrecht is genoeg (meepraten mag wie kijkt). De
                                            eigenaar en wie het via een deling ziet, krijgen een
                                            melding (niet wie schreef). Hooguit PER_MINUTE per
                                            gebruiker per minuut, anders 429 rate_limited
DELETE /api/v1/comments/{comment_id}      → 204; wie schreef, of de eigenaar van de map of het
                                            bestand. Anders 403 not_yours (of 404 als je de node
                                            niet ziet)

Geen album (die staat buiten de boom): 422 album, zoals bij tags en versies.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import access, notify
from app.db import Session
from app.errors import fail
from app.models import Comment, User
from app.routers.files import get_access, get_tree_access
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1", tags=["bestanden"])
LIMIT = 500
MAX_TEXT = 2000
PER_MINUTE = 30


class NewComment(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class CommentOut(BaseModel):
    id: uuid.UUID
    at: datetime
    text: str
    author_id: uuid.UUID | None
    author_name: str | None
    mine: bool
    can_delete: bool


class CommentsOut(BaseModel):
    comments: list[CommentOut]
    more: bool


def _out(c: Comment, user: User, owner: bool, names: dict) -> CommentOut:
    return CommentOut(
        id=c.id,
        at=c.at,
        text=c.text,
        author_id=c.author_id,
        author_name=names.get(c.author_id) if c.author_id else None,
        mine=c.author_id == user.id,
        can_delete=owner or c.author_id == user.id,
    )


@router.get("/files/{node_id}/comments", response_model=CommentsOut)
async def comments(node_id: uuid.UUID, user: CurrentUser, session: Session) -> CommentsOut:
    found = await get_tree_access(session, user, node_id, "read")
    rows = list(
        (
            await session.scalars(
                select(Comment)
                .where(Comment.node_id == found.node.id)
                .order_by(Comment.at.desc(), Comment.id.desc())
                .limit(LIMIT + 1)
            )
        ).all()
    )
    more = len(rows) > LIMIT
    rows = rows[:LIMIT][::-1]
    authors = {c.author_id for c in rows if c.author_id}
    names = (
        dict(
            (
                await session.execute(
                    select(User.id, User.display_name).where(User.id.in_(authors))
                )
            ).all()
        )
        if authors
        else {}
    )
    owner = found.permission == "owner"
    return CommentsOut(comments=[_out(c, user, owner, names) for c in rows], more=more)


@router.post("/files/{node_id}/comments", status_code=201, response_model=CommentOut)
async def add_comment(
    node_id: uuid.UUID, body: NewComment, user: CurrentUser, session: Session
) -> CommentOut:
    text = body.text.strip()
    if not text:
        raise fail(422, "comment_empty", "Een opmerking kan niet leeg zijn")
    found = await get_tree_access(session, user, node_id, "read")
    node = found.node
    # Hooguit PER_MINUTE per gebruiker (BACKLOG punt 40): elke opmerking geeft meldingen. Geteld
    # in de database, zodat het ook over de nodes van een cluster heen klopt
    recent = await session.scalar(
        select(func.count())
        .select_from(Comment)
        .where(Comment.author_id == user.id, Comment.at > datetime.now(UTC) - timedelta(minutes=1))
    )
    if (recent or 0) >= PER_MINUTE:
        raise fail(
            429,
            "rate_limited",
            "Even rustig aan; probeer het zo opnieuw",
            headers={"Retry-After": "60"},
        )
    comment = Comment(node_id=node.id, author_id=user.id, text=text)
    session.add(comment)
    await session.commit()
    # Wie het ziet: de eigenaar en wie het via een deling ziet (niet wie schreef)
    seen = await access.watchers(session, [node.id])
    receivers = ({node.owner_id} | set(seen.get(node.id, {}))) - {user.id}
    folder = node.id if node.kind == "dir" else node.parent_id
    await notify.add(
        session,
        receivers,
        "comment",
        {"by": user.display_name, "name": node.name, "text": text[:120]},
        f"/map/{folder}" if folder else None,
    )
    return _out(comment, user, found.permission == "owner", {user.id: user.display_name})


@router.delete("/comments/{comment_id}", status_code=204)
async def delete_comment(comment_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    comment = await session.get(Comment, comment_id)
    if comment is None:
        raise fail(404, "not_found", "Niet gevonden")
    found = await get_access(session, user, comment.node_id, "read")
    if comment.author_id != user.id and found.permission != "owner":
        raise fail(403, "not_yours", "Alleen wie het schreef of de eigenaar kan dit weghalen")
    await session.delete(comment)
    await session.commit()
