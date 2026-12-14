"""Meldingen op je telefoon (plugin `ntfy`, app/ntfy.py, docs/ntfy.md).

Voor de web-app (ingelogd):

    GET    /api/v1/ntfy           → {"topic": "p…" | null}
    POST   /api/v1/ntfy           → {"topic": "p…"}  (aanzetten, of een nieuw onderwerp: renew)
    DELETE /api/v1/ntfy           → 204              (uitzetten: het onderwerp weg)
    POST   /api/v1/ntfy/test      → 204              (een testmelding, ook in het belletje)

Aanzetten zet de ingebouwde server ook in je ntfy-client (plugin ntfy-client, Pushmeldingen),
als die aan staat; uitzetten haalt hem daar weg.

Voor de ntfy-app (zonder login; het geheime onderwerp is de sleutel), zoals een ntfy-server:

    GET /ntfy/<topic>/json        → één JSON-bericht per regel (application/x-ndjson)
    GET /ntfy/<topic>/sse         → Server-Sent Events
    GET /ntfy/<topic>/raw         → alleen de tekst, één regel per melding
    ?poll=1                       → wat er is, en dan sluiten
    ?since=all|<unix-tijd>|<id>|10m|latest

Hetzelfde zonder /ntfy ervoor (GET /<topic>/json, alleen een onderwerp van het platform: "p" en
32 hextekens): een link ntfy://<host>/<topic> (de QR-code in Account) kan geen pad voor het
onderwerp hebben, en de ntfy-app weigert een standaardserver met een pad.

Eerst een "open", elke 45 s een "keepalive". Nieuwe meldingen komen meteen als ze op deze node
ontstaan (app.events), en anders binnen POLL seconden (in het cluster op een andere node): de
stroom kijkt dan zelf in de tabel `notification`, met een eigen korte sessie (geen open
databaseverbinding). WebSocket kan niet (alleen de office-tunnel mag): kies in de ntfy-app
"JSON-stream" als verbindingsprotocol.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.convertors import Convertor, register_url_convertor

from app import events, notify, ntfy, plugins
from app.config import Settings, get_settings
from app.db import Session, get_engine
from app.errors import fail
from app.models import Notification, User
from app.security import CurrentUser


class _Topic(Convertor[str]):
    """Alleen een onderwerp van het platform (ntfy.new_topic): zo raakt /<topic>/json aan de
    wortel geen enkel ander pad van de web-app."""

    regex = "p[0-9a-f]{32}"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("ntfytopic", _Topic())

router = APIRouter(prefix="/api/v1/ntfy", tags=["meldingen"])
stream_router = APIRouter(prefix="/ntfy", tags=["meldingen"], include_in_schema=False)
root_router = APIRouter(tags=["meldingen"], include_in_schema=False)

KEEPALIVE = 45.0
POLL = 5.0
CACHE = 50  # hoogstens zoveel oude meldingen bij since/poll
_DURATION = re.compile(r"^(\d+)([smhd])$")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


class TopicOut(BaseModel):
    topic: str | None
    # Een eigen ntfy-server (plugin-instelling): dan dat adres in de app, anders <origin>/ntfy
    server: str | None = None


class TopicIn(BaseModel):
    renew: bool = False
    # Het adres waarop de gebruiker de web-app opent (window.location.origin): voor de
    # ingebouwde server in de ntfy-client (de link in een bericht)
    origin: str | None = Field(None, max_length=300, pattern=r"^https?://[^/\s]+$")


@router.get("", response_model=TopicOut)
async def mine(user: CurrentUser, session: Session) -> TopicOut:
    _, topics = await ntfy._all(session)
    _, public = ntfy.server_of(await plugins.read(session))
    topic = next((t for t, u in topics.items() if u == str(user.id)), None)
    return TopicOut(topic=topic, server=public or None)


@router.post("", response_model=TopicOut)
async def turn_on(body: TopicIn, request: Request, user: CurrentUser, session: Session) -> TopicOut:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    state = await plugins.read(session)
    _, public = ntfy.server_of(state)
    topic = await ntfy.topic_of(session, user.id, renew=body.renew)
    if plugins.is_on(state, "ntfy-client"):
        # Ook in Pushmeldingen (bugfixronde 8/12 punt 16); een nieuw onderwerp vervangt het oude
        from app import ntfy_client

        origin = body.origin or str(request.base_url).rstrip("/")
        await ntfy_client.ensure_builtin(session, user.id, origin, topic)
    return TopicOut(topic=topic, server=public or None)


@router.delete("", status_code=204)
async def turn_off(user: CurrentUser, session: Session) -> Response:
    from app import ntfy_client

    await ntfy.forget(session, user.id)
    await ntfy_client.drop_builtin(session, user.id)
    return Response(status_code=204)


@router.post("/test", status_code=204)
async def test(user: CurrentUser, session: Session) -> Response:
    """Een testmelding: in het belletje, en dus ook als pushmelding (de ingebouwde server, een
    eigen ntfy-server, Pushmeldingen)."""
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    if not await ntfy.has_topic(session, user.id):
        raise fail(409, "ntfy_off", "Zet eerst Meldingen op je telefoon aan")
    await notify.add(session, [user.id], "test", {}, "/account")
    return Response(status_code=204)


async def _since(session, user_id: uuid.UUID, since: str | None, poll: bool) -> datetime | None:
    """Vanaf wanneer oude meldingen meegaan (None: geen enkele)."""
    if since is None:
        since = "all" if poll else ""
    if not since:
        return None
    if since == "all":
        return datetime(1970, 1, 1, tzinfo=UTC)
    if since == "latest":
        found = await session.scalar(
            select(Notification.at)
            .where(Notification.user_id == user_id)
            .order_by(Notification.at.desc())
            .limit(1)
        )
        return found - timedelta(microseconds=1) if found else None
    if m := _DURATION.match(since):
        return datetime.now(UTC) - timedelta(seconds=int(m[1]) * _UNITS[m[2]])
    if since.isdigit():
        return datetime.fromtimestamp(int(since), UTC)
    try:
        ref = uuid.UUID(hex=since)
    except ValueError:
        return None
    return await session.scalar(
        select(Notification.at).where(Notification.id == ref, Notification.user_id == user_id)
    )


async def _newer(settings: Settings, user_id: uuid.UUID, after: datetime) -> list[Notification]:
    async with async_sessionmaker(get_engine(settings), expire_on_commit=False)() as session:
        rows = await session.scalars(
            select(Notification)
            .where(Notification.user_id == user_id, Notification.at > after)
            .order_by(Notification.at.desc(), Notification.id.desc())
            .limit(CACHE)
        )
        return list(reversed(list(rows)))


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _line(fmt: str, event: dict[str, Any]) -> str:
    if fmt == "raw":
        return event["message"] + "\n" if event["event"] == "message" else "\n"
    data = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
    if fmt == "sse":
        head = "" if event["event"] == "message" else f"event: {event['event']}\n"
        return f"{head}data: {data}\n\n"
    return data + "\n"


def _control(kind: str, topic: str) -> dict[str, Any]:
    return {"id": uuid.uuid4().hex, "time": int(time.time()), "event": kind, "topic": topic}


async def _stream(
    settings: Settings,
    user_id: uuid.UUID,
    topic: str,
    lang: str,
    base: str,
    fmt: str,
    after: datetime | None,
    poll: bool,
) -> AsyncIterator[str]:
    def send(rows: list[Notification]) -> list[str]:
        return [
            _line(fmt, ntfy.message(n, topic, lang, base))
            for n in rows
            if not notify.quiet(n.kind, n.params)
        ]

    last = after
    if last is not None:
        rows = await _newer(settings, user_id, last)
        for line in send(rows):
            yield line
        if rows:
            last = _aware(rows[-1].at)
    if poll:
        return
    if last is None:
        last = datetime.now(UTC)
    if fmt != "raw":
        yield _line(fmt, _control("open", topic))
    with events.hub.subscribe(user_id) as sub:
        incoming = aiter(sub)
        pending: asyncio.Future | None = None
        keepalive = time.monotonic() + KEEPALIVE
        try:
            while True:
                pending = pending or asyncio.ensure_future(anext(incoming, None))
                done, _ = await asyncio.wait({pending}, timeout=POLL)
                if done:
                    event, pending = pending.result(), None
                    if event is None:
                        return  # de server stopt
                    if event.get("type") != "notification":
                        continue
                rows = await _newer(settings, user_id, last)
                if rows:
                    last = _aware(rows[-1].at)
                    for line in send(rows):
                        yield line
                    keepalive = time.monotonic() + KEEPALIVE
                elif time.monotonic() >= keepalive:
                    yield _line(fmt, _control("keepalive", topic))
                    keepalive = time.monotonic() + KEEPALIVE
        finally:
            if pending is not None:
                pending.cancel()


_TYPES = {"json": "application/x-ndjson", "sse": "text/event-stream", "raw": "text/plain"}


async def poll_local(settings: Settings, topic: str, since: str, base: str) -> list[dict]:
    """Wat GET /ntfy/<topic>/json?poll=1&since=… geeft, zonder HTTP: voor de ingebouwde server
    in de ntfy-client (app/ntfy_client.py). LookupError als het onderwerp niet (meer) bestaat."""
    async with async_sessionmaker(get_engine(settings), expire_on_commit=False)() as session:
        user_id = await ntfy.user_of(session, topic)
        user = await session.get(User, user_id) if user_id is not None else None
        if user is None or user.disabled_at is not None:
            raise LookupError(topic)
        after = await _since(session, user.id, since, True)
        lang = ntfy.lang_of(user.locale)
    if after is None:
        return []
    return [
        ntfy.message(n, topic, lang, base)
        for n in await _newer(settings, user.id, after)
        if not notify.quiet(n.kind, n.params)
    ]


@root_router.get("/{topic:ntfytopic}/{fmt}")
@stream_router.get("/{topic}/{fmt}")
async def subscribe(
    topic: str,
    fmt: str,
    request: Request,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    poll: str | None = None,
    since: str | None = None,
) -> StreamingResponse:
    if fmt not in _TYPES:
        raise fail(404, "not_found", "Niet gevonden")
    user_id = await ntfy.user_of(session, topic)
    if user_id is None:
        raise fail(404, "not_found", "Niet gevonden")
    user = await session.get(User, user_id)
    if user is None or user.disabled_at is not None:
        raise fail(404, "not_found", "Niet gevonden")
    is_poll = poll in ("1", "true", "yes")
    after = await _since(session, user_id, since, is_poll)
    lang = ntfy.lang_of(user.locale)
    await session.commit()  # de stroom kan lang openstaan: geen databaseverbinding vasthouden
    base = str(request.base_url).rstrip("/")
    return StreamingResponse(
        _stream(settings, user_id, topic, lang, base, fmt, after, is_poll),
        media_type=_TYPES[fmt] + ("; charset=utf-8" if fmt != "sse" else ""),
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
