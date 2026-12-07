"""Websites volgen (plugin `websites`, app/websites.py, docs/websites.md).

Eigen API, voor de ingelogde gebruiker (niet voor een gast):

    GET    /api/v1/websites                       → {items, tags}
    POST   /api/v1/websites                       {url, title?, tag?, interval_min?, filter?,
                                                   ignore?, notify?} → website (meteen opgehaald)
    PATCH  /api/v1/websites/{id}                  → website
    DELETE /api/v1/websites/{id}                  → 204 (met alle snapshots)
    POST   /api/v1/websites/{id}/check            → website (nu ophalen)
    POST   /api/v1/websites/{id}/seen             → 204
    GET    /api/v1/websites/{id}/snapshots        → {items: [{id, at, size}]} (nieuwste eerst)
    GET    /api/v1/websites/{id}/snapshots/{sid}  → {id, at, text}
    GET    /api/v1/websites/{id}/diff?from=&to=   → {from, to, added, removed, lines}
    POST   /api/v1/websites/test                  {url, filter?, ignore?} → {title, text}
    GET    /api/v1/websites/key                   → {key}; POST → nieuwe sleutel

Compatibel met de Chrome-extensie van changedetection.io (compat_router), met de kop
x-api-key en CORS (de extensie roept vanaf chrome-extension://… aan, zonder cookies):

    GET    /websites/api/v1/systeminfo            → {version, watch_count, processors}
    GET    /websites/api/v1/tags                  → {uuid: {uuid, title}}
    GET    /websites/api/v1/watch                 → {uuid: {url, title, last_checked, ...}}
    POST   /websites/api/v1/watch                 {url, tag?, processor?, include_filters?}
                                                   → 201 {uuid}
    OPTIONS /websites/api/v1/…                    → 204 (preflight)

De extensie koppelt zich op de pagina /websites/settings#api: ze leest daar de sleutel uit
<code id="api-key"> en neemt het adres zonder /settings als basis.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import websites as ws
from app import websites_text as wt
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import WebSnapshot, WebWatch
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/websites", tags=["websites"])
compat_router = APIRouter(prefix="/websites/api/v1", tags=["websites"])
Cfg = Annotated[Settings, Depends(get_settings)]

_STATUS = {
    "not_found": (404, "Niet gevonden"),
    "too_many": (409, "Je volgt al het maximum aantal websites"),
    "url": (422, "Geef een adres dat met http:// of https:// begint"),
    "filter": (422, "Dit filter begrijpen we niet (CSS-selector of eenvoudige XPath)"),
}


def _fail(e: ws.WatchError):
    status, text = _STATUS.get(e.code, (422, "Fout"))
    return fail(status, "not_found" if e.code == "not_found" else f"websites_{e.code}", text)


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


class WatchIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    title: str = Field("", max_length=300)
    tag: str = Field("", max_length=100)
    interval_min: int | None = Field(None, ge=1, le=ws.MAX_INTERVAL)
    filter: str = Field("", max_length=1000)
    ignore: str = Field("", max_length=5000)
    notify: bool = True


class WatchPatch(BaseModel):
    url: str | None = Field(None, min_length=8, max_length=2000)
    title: str | None = Field(None, max_length=300)
    tag: str | None = Field(None, max_length=100)
    interval_min: int | None = Field(None, ge=1, le=ws.MAX_INTERVAL)
    filter: str | None = Field(None, max_length=1000)
    ignore: str | None = Field(None, max_length=5000)
    notify: bool | None = None
    paused: bool | None = None


class TestIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    filter: str = Field("", max_length=1000)
    ignore: str = Field("", max_length=5000)


async def _counts(session, user_id: uuid.UUID) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(WebSnapshot.watch_id, func.count())
        .join(WebWatch, WebWatch.id == WebSnapshot.watch_id)
        .where(WebWatch.user_id == user_id)
        .group_by(WebSnapshot.watch_id)
    )
    return {wid: max(0, int(n) - 1) for wid, n in rows.all()}


@router.get("")
async def list_watches(user: Me, session: Session) -> dict[str, Any]:
    rows = (
        await session.scalars(
            select(WebWatch).where(WebWatch.user_id == user.id).order_by(WebWatch.created_at)
        )
    ).all()
    counts = await _counts(session, user.id)
    tags = sorted({w.tag for w in rows if w.tag}, key=str.lower)
    return {"items": [ws.public(w, counts.get(w.id, 0)) for w in rows], "tags": tags}


async def _own(session, user, watch_id: uuid.UUID) -> WebWatch:
    try:
        return await ws.own(session, user.id, watch_id)
    except ws.WatchError as e:
        raise _fail(e) from None


@router.post("", status_code=201)
async def add(body: WatchIn, user: Me, session: Session) -> dict[str, Any]:
    try:
        w = await ws.create(session, user.id, body.model_dump())
    except ws.WatchError as e:
        raise _fail(e) from None
    if await ws.claim(session, w):
        await ws.check(session, w, ws.internet_only())
    return ws.public(w, 0)


@router.post("/test")
async def test(body: TestIn, user: Me) -> dict[str, Any]:
    """Wat de server van de pagina maakt, zonder iets te bewaren (voorbeeld bij het filter)."""
    try:
        url = ws.clean_url(body.url)
        ws.check_filter(body.filter)
        content, ctype = await ws.fetch(url, ws.internet_only())
    except ws.WatchError as e:
        if e.code in _STATUS:
            raise _fail(e) from None
        return {"title": "", "text": "", "error": e.code}
    page = wt.to_text(content, ctype, body.filter)
    text = wt.drop_ignored(page.text, body.ignore)
    return {
        "title": page.title,
        "text": text[:20000],
        "error": None if page.matched else "filter_empty",
    }


@router.get("/key")
async def get_key(user: Me, session: Session, settings: Cfg) -> dict[str, str]:
    return {"key": await ws.api_key(session, settings, user.id)}


@router.post("/key")
async def new_key(user: Me, session: Session, settings: Cfg) -> dict[str, str]:
    return {"key": await ws.api_key(session, settings, user.id, renew=True)}


@router.patch("/{watch_id}")
async def edit(watch_id: uuid.UUID, body: WatchPatch, user: Me, session: Session) -> dict:
    w = await _own(session, user, watch_id)
    try:
        await ws.change(session, w, body.model_dump(exclude_none=True))
    except ws.WatchError as e:
        raise _fail(e) from None
    return ws.public(w, (await _counts(session, user.id)).get(w.id, 0))


@router.delete("/{watch_id}", status_code=204)
async def remove(watch_id: uuid.UUID, user: Me, session: Session) -> Response:
    w = await _own(session, user, watch_id)
    await session.delete(w)
    await session.commit()
    return Response(status_code=204)


@router.post("/{watch_id}/check")
async def check_now(watch_id: uuid.UUID, user: Me, session: Session) -> dict:
    w = await _own(session, user, watch_id)
    if await ws.claim(session, w):
        await ws.check(session, w, ws.internet_only())
    return ws.public(w, (await _counts(session, user.id)).get(w.id, 0))


@router.post("/{watch_id}/seen", status_code=204)
async def seen(watch_id: uuid.UUID, user: Me, session: Session) -> Response:
    w = await _own(session, user, watch_id)
    w.seen_at = ws.now()
    await session.commit()
    return Response(status_code=204)


@router.get("/{watch_id}/snapshots")
async def snapshots(watch_id: uuid.UUID, user: Me, session: Session) -> dict:
    await _own(session, user, watch_id)
    rows = await session.execute(
        select(WebSnapshot.id, WebSnapshot.at, func.length(WebSnapshot.text))
        .where(WebSnapshot.watch_id == watch_id)
        .order_by(WebSnapshot.at.desc())
    )
    return {
        "items": [
            {"id": str(i), "at": ws.aware(at).isoformat(), "size": int(n or 0)}
            for i, at, n in rows.all()
        ]
    }


async def _snap(session, watch_id: uuid.UUID, snap_id: uuid.UUID) -> WebSnapshot:
    s = await session.get(WebSnapshot, snap_id)
    if s is None or s.watch_id != watch_id:
        raise fail(404, "not_found", "Niet gevonden")
    return s


@router.get("/{watch_id}/snapshots/{snap_id}")
async def snapshot(watch_id: uuid.UUID, snap_id: uuid.UUID, user: Me, session: Session) -> dict:
    await _own(session, user, watch_id)
    s = await _snap(session, watch_id, snap_id)
    return {"id": str(s.id), "at": ws.aware(s.at).isoformat(), "text": s.text}


@router.get("/{watch_id}/diff")
async def diff(
    watch_id: uuid.UUID,
    user: Me,
    session: Session,
    from_: Annotated[uuid.UUID | None, Query(alias="from")] = None,
    to: uuid.UUID | None = None,
) -> dict:
    """Standaard: de laatste twee snapshots. to zonder from: die en de vorige."""
    await _own(session, user, watch_id)
    if to is not None:
        new = await _snap(session, watch_id, to)
    else:
        new = await ws.latest(session, watch_id)
    if new is None:
        return {"from": None, "to": None, "added": 0, "removed": 0, "lines": []}
    if from_ is not None:
        old = await _snap(session, watch_id, from_)
    else:
        old = await session.scalar(
            select(WebSnapshot)
            .where(WebSnapshot.watch_id == watch_id, WebSnapshot.at < new.at)
            .order_by(WebSnapshot.at.desc())
            .limit(1)
        )
    result = wt.diff(old.text if old else "", new.text)
    return {
        "from": {"id": str(old.id), "at": ws.aware(old.at).isoformat()} if old else None,
        "to": {"id": str(new.id), "at": ws.aware(new.at).isoformat()},
        **result,
    }


# --- compatibel met de Chrome-extensie van changedetection.io ---------------------------------

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "x-api-key, content-type",
    "Access-Control-Max-Age": "600",
}


def _deny(status: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=status, headers=CORS)


async def _key_user(session, key: str | None):
    return await ws.user_by_key(session, key or "")


@compat_router.options("/{rest:path}")
async def preflight(rest: str) -> Response:
    return Response(status_code=204, headers=CORS)


@compat_router.get("/systeminfo")
async def systeminfo(
    session: Session, x_api_key: Annotated[str | None, Header()] = None
) -> Response:
    user = await _key_user(session, x_api_key)
    if user is None:
        return _deny(403, "Ongeldige API-sleutel")
    count = len(
        (await session.scalars(select(WebWatch.id).where(WebWatch.user_id == user.id))).all()
    )
    return JSONResponse(
        {
            "version": "platform-websites-1",
            "watch_count": count,
            "queue_size": 0,
            "overdue_watches": [],
            "processors": [
                {"name": "text_json_diff", "description": "Tekst, HTML en JSON van een webpagina"}
            ],
        },
        headers=CORS,
    )


@compat_router.get("/tags")
async def compat_tags(
    session: Session, x_api_key: Annotated[str | None, Header()] = None
) -> Response:
    user = await _key_user(session, x_api_key)
    if user is None:
        return _deny(403, "Ongeldige API-sleutel")
    tags = (
        await session.scalars(
            select(WebWatch.tag).where(WebWatch.user_id == user.id, WebWatch.tag != "").distinct()
        )
    ).all()
    out = {ws.tag_id(user.id, t): {"uuid": ws.tag_id(user.id, t), "title": t} for t in tags}
    return JSONResponse(out, headers=CORS)


@compat_router.get("/watch")
async def compat_list(
    session: Session, x_api_key: Annotated[str | None, Header()] = None
) -> Response:
    user = await _key_user(session, x_api_key)
    if user is None:
        return _deny(403, "Ongeldige API-sleutel")
    rows = (await session.scalars(select(WebWatch).where(WebWatch.user_id == user.id))).all()

    def epoch(at) -> int:
        return int(ws.aware(at).timestamp()) if at else 0

    out = {
        str(w.id): {
            "url": w.url,
            "title": w.title,
            "tag": w.tag,
            "paused": w.paused,
            "last_checked": epoch(w.last_checked_at),
            "last_changed": epoch(w.last_changed_at),
            "last_error": w.last_error or False,
            "viewed": not ws.public(w)["unseen"],
        }
        for w in rows
    }
    return JSONResponse(out, headers=CORS)


@compat_router.post("/watch")
async def compat_add(
    request: Request, session: Session, x_api_key: Annotated[str | None, Header()] = None
) -> Response:
    user = await _key_user(session, x_api_key)
    if user is None:
        return _deny(403, "Ongeldige API-sleutel")
    try:
        body = await request.json()
    except ValueError:
        return _deny(400, "Geen JSON")
    if not isinstance(body, dict):
        return _deny(400, "Geen JSON")
    processor = body.get("processor") or "text_json_diff"
    if processor != "text_json_diff":
        return _deny(400, "Alleen tekstwijzigingen (text_json_diff) worden ondersteund")
    filters = body.get("include_filters") or []
    flt = filters[0] if isinstance(filters, list) and filters else ""
    minutes = None
    between = body.get("time_between_check")
    if isinstance(between, dict):
        minutes = (
            int(between.get("weeks") or 0) * 10080
            + int(between.get("days") or 0) * 1440
            + int(between.get("hours") or 0) * 60
            + int(between.get("minutes") or 0)
        ) or None
    data = {
        "url": str(body.get("url") or ""),
        "title": str(body.get("title") or ""),
        "tag": str(body.get("tag") or "")[:100],
        "filter": str(flt or ""),
        "interval_min": minutes,
        "notify": True,
    }
    try:
        w = await ws.create(session, user.id, data)
    except ws.WatchError as e:
        status, text = _STATUS.get(e.code, (400, "Fout"))
        return _deny(400 if status == 422 else status, text)
    return JSONResponse({"uuid": str(w.id)}, status_code=201, headers=CORS)
