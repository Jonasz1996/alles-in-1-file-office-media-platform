"""Meldingscentrum (plugin `meldingen`, app/meldingen.py, docs/meldingen.md). Voor de beheerder;
met de optie "Ook voor gewone gebruikers" ook voor hen (nooit voor een gast).

    GET  /api/v1/meldingen                          → statusbord {kanalen, unread, server}
    GET  /api/v1/meldingen/problemen                → {items} (50 per keer)
         ?kanaal=media&prio=5,4&staat=open|dicht|alle&ongelezen=1&sort=tijd|prio
         &before=<last_at van de laatste> (bij sort=tijd) &after=<iso> (Android: wat nieuw is)
    GET  /api/v1/meldingen/problemen/{id}           → {probleem, berichten}
    POST /api/v1/meldingen/gelezen                  {ids, read} | {all, kanaal?} → 204
    POST /api/v1/meldingen/vernieuwen               → {new, errors}
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import meldingen as ml
from app.db import Session
from app.errors import fail
from app.models import MeldingBericht, MeldingProbleem
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/meldingen", tags=["meldingen"])
PAGE = 50


async def _viewer(user: CurrentUser):
    cfg = ml.current()
    if user.role == "admin" or (user.role == "user" and cfg.iedereen):
        return user
    raise fail(403, "forbidden", "Alleen voor de beheerder")


Viewer = Annotated[Any, Depends(_viewer)]


def _iso(at: datetime | None) -> str | None:
    return ml._aware(at).isoformat() if at else None


def _out(p: MeldingProbleem, unread: bool, names: dict[str, str]) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "kanaal": p.kanaal,
        "kanaal_naam": names.get(p.kanaal, p.kanaal),
        "sleutel": p.sleutel,
        "title": p.title,
        "message": p.message,
        "priority": p.priority,
        "tags": p.tags or [],
        "click": p.click,
        "first_at": _iso(p.first_at),
        "last_at": _iso(p.last_at),
        "count": p.count,
        "open": p.open,
        "closed_at": _iso(p.closed_at),
        "unread": unread,
    }


@router.get("")
async def board(user: Viewer, session: Session) -> dict[str, Any]:
    return await ml.overview(session, ml.current(), user.id)


def _prios(text: str | None) -> list[int]:
    if not text:
        return []
    out = []
    for part in text.split(","):
        part = part.strip()
        if part.isdigit() and 1 <= int(part) <= 5:
            out.append(int(part))
    return out


@router.get("/problemen")
async def problems(
    user: Viewer,
    session: Session,
    kanaal: str | None = Query(None, max_length=64),
    prio: str | None = Query(None, max_length=20),
    staat: Literal["open", "dicht", "alle"] = "alle",
    ongelezen: bool = False,
    sort: Literal["tijd", "prio"] = "tijd",
    before: datetime | None = None,
    after: datetime | None = None,
    offset: int = Query(0, ge=0, le=10000),
) -> dict[str, Any]:
    cfg = ml.current()
    topics = [k.topic for k in cfg.kanalen]
    q = select(MeldingProbleem).where(MeldingProbleem.kanaal.in_(topics))
    if kanaal:
        q = q.where(MeldingProbleem.kanaal == kanaal)
    if levels := _prios(prio):
        q = q.where(MeldingProbleem.priority.in_(levels))
    if staat == "open":
        q = q.where(MeldingProbleem.open.is_(True))
    elif staat == "dicht":
        q = q.where(MeldingProbleem.open.is_(False))
    if ongelezen:
        q = q.where(ml.unread_clause(user.id, await ml.watermark(session, user.id)))
    if after is not None:
        q = q.where(MeldingProbleem.last_at > after.astimezone(UTC))
    if sort == "prio":
        q = q.order_by(
            MeldingProbleem.open.desc(),
            MeldingProbleem.priority.desc(),
            MeldingProbleem.last_at.desc(),
        ).offset(offset)
    else:
        if before is not None:
            q = q.where(MeldingProbleem.last_at < before.astimezone(UTC))
        q = q.order_by(MeldingProbleem.last_at.desc())
    rows = list(await session.scalars(q.limit(PAGE)))
    unread = await ml.is_unread(session, user.id, [p.id for p in rows])
    names = {k.topic: k.name for k in cfg.kanalen}
    return {"items": [_out(p, p.id in unread, names) for p in rows]}


@router.get("/problemen/{probleem_id}")
async def problem(probleem_id: uuid.UUID, user: Viewer, session: Session) -> dict[str, Any]:
    cfg = ml.current()
    p = await session.get(MeldingProbleem, probleem_id)
    if p is None or p.kanaal not in {k.topic for k in cfg.kanalen}:
        raise fail(404, "not_found", "Niet gevonden")
    berichten = await session.scalars(
        select(MeldingBericht)
        .where(MeldingBericht.probleem_id == p.id)
        .order_by(MeldingBericht.at.desc())
    )
    unread = await ml.is_unread(session, user.id, [p.id])
    return {
        "probleem": _out(p, p.id in unread, {k.topic: k.name for k in cfg.kanalen}),
        "berichten": [
            {
                "id": str(b.id),
                "at": _iso(b.at),
                "title": b.title,
                "message": b.message,
                "priority": b.priority,
                "opgelost": b.opgelost,
            }
            for b in berichten
        ],
    }


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    read: bool = True
    all: bool = False
    kanaal: str | None = Field(None, max_length=64)


@router.post("/gelezen", status_code=204)
async def read(body: ReadIn, user: Viewer, session: Session) -> Response:
    if body.all:
        await ml.mark_all(session, user.id, body.kanaal)
    else:
        await ml.mark(session, user.id, body.ids, body.read)
    return Response(status_code=204)


@router.post("/vernieuwen")
async def refresh(user: Viewer, session: Session) -> dict[str, Any]:
    cfg = ml.current()
    if not cfg.on:
        return {"new": 0, "errors": {}}
    return await ml.refresh(session, cfg)
