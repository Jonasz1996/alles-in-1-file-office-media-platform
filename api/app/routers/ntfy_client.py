"""ntfy-client (plugin `ntfy-client`, app/ntfy_client.py, docs/ntfy-client.md). Voor de
ingelogde gebruiker, niet voor een gast.

    GET    /api/v1/ntfy-client                         → {servers, subs, unread: {sub_id: n}}
    POST   /api/v1/ntfy-client/servers                 → server (eerst testen)
    PUT    /api/v1/ntfy-client/servers/{id}            → server
    DELETE /api/v1/ntfy-client/servers/{id}            → 204 (met zijn abonnementen en berichten)
    POST   /api/v1/ntfy-client/subs                    {server_id, topic, name} → sub
    PATCH  /api/v1/ntfy-client/subs/{id}               {name?, muted?, min_priority?} → sub
    DELETE /api/v1/ntfy-client/subs/{id}               → 204 (met zijn berichten)
    POST   /api/v1/ntfy-client/refresh                 → {new, errors}
    GET    /api/v1/ntfy-client/messages?sub=&before=   → {items} (nieuwste eerst, 50 per keer)
    POST   /api/v1/ntfy-client/read                    {ids} | {sub} | {all} → 204
    DELETE /api/v1/ntfy-client/messages/{id}           → 204
    DELETE /api/v1/ntfy-client/messages?sub=           → 204 (alles van dat abonnement, of alles)
    POST   /api/v1/ntfy-client/subs/{id}/send          {message, title?, priority?} → 204
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from app import ntfy_client as nc
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import NtfyMessage
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/ntfy-client", tags=["ntfy-client"])
Cfg = Annotated[Settings, Depends(get_settings)]
PAGE = 50

_STATUS = {
    "not_found": (404, "Niet gevonden"),
    "too_many": (409, "Te veel"),
    "exists": (409, "Dat topic volg je al"),
    "topic": (422, "Een topic: letters, cijfers, - en _ (hoogstens 64)"),
    "auth": (422, "De ntfy-server weigert de login"),
    "unreachable": (502, "De ntfy-server is niet bereikbaar"),
    "server": (502, "De ntfy-server gaf een fout"),
    "builtin": (409, "De ingebouwde meldingen van het platform kun je hier alleen lezen"),
}


def _fail(e: nc.ClientError):
    status, text = _STATUS.get(e.code, (502, "Fout"))
    return fail(status, "not_found" if e.code == "not_found" else f"ntfy_{e.code}", text)


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


class ServerIn(BaseModel):
    name: str = Field("", max_length=100)
    url: str = Field(min_length=8, max_length=500, pattern=r"^https?://[^\s/]+(/[^\s]*)?$")
    username: str = Field("", max_length=100)
    password: str = Field("", max_length=500)
    token: str = Field("", max_length=500)


class SubIn(BaseModel):
    server_id: str = Field(min_length=1, max_length=32)
    topic: str = Field(min_length=1, max_length=64)
    name: str = Field("", max_length=100)
    min_priority: int = Field(1, ge=1, le=5)


class SubPatch(BaseModel):
    name: str | None = Field(None, max_length=100)
    muted: bool | None = None
    # Zoals in de ntfy-app: eronder komt een bericht binnen als gelezen, zonder melding
    min_priority: int | None = Field(None, ge=1, le=5)


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    sub: str | None = None
    all: bool = False


class SendIn(BaseModel):
    message: str = Field(min_length=1, max_length=4096)
    title: str = Field("", max_length=250)
    priority: int = Field(3, ge=1, le=5)


def _msg(m: NtfyMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "sub_id": m.sub_id,
        "topic": m.topic,
        "at": m.at,
        "title": m.title,
        "message": m.message,
        "priority": m.priority,
        "tags": m.tags or [],
        "click": m.click,
        "read": m.read_at is not None,
    }


@router.get("")
async def state(user: Me, session: Session) -> dict[str, Any]:
    me = await nc.mine(session, user.id)
    return {
        "servers": [nc.public_server(s) for s in me["servers"]],
        "subs": me["subs"],
        "unread": await nc.unread(session, user.id),
    }


async def _test(server: dict) -> None:
    try:
        await nc.check(server)
    except nc.ClientError as e:
        raise _fail(e) from None


@router.post("/servers", status_code=201)
async def add_server(body: ServerIn, user: Me, session: Session, settings: Cfg) -> dict:
    try:
        entry = await nc.save_server(session, settings, user.id, body.model_dump())
    except nc.ClientError as e:
        raise _fail(e) from None
    try:
        await _test(entry)
    except Exception:
        await nc.remove_server(
            session, user.id, entry["id"]
        )  # wie niet kan verbinden, bewaart niets
        raise
    return nc.public_server(entry)


@router.put("/servers/{server_id}")
async def edit_server(
    server_id: str, body: ServerIn, user: Me, session: Session, settings: Cfg
) -> dict:
    try:
        entry = await nc.save_server(session, settings, user.id, body.model_dump(), server_id)
    except nc.ClientError as e:
        raise _fail(e) from None
    return nc.public_server(entry)


@router.delete("/servers/{server_id}", status_code=204)
async def delete_server(server_id: str, user: Me, session: Session) -> Response:
    try:
        await nc.remove_server(session, user.id, server_id)
    except nc.ClientError as e:
        raise _fail(e) from None
    return Response(status_code=204)


@router.post("/subs", status_code=201)
async def add_sub(body: SubIn, user: Me, session: Session, settings: Cfg) -> dict:
    try:
        sub = await nc.add_sub(
            session, user.id, body.server_id, body.topic, body.name, body.min_priority
        )
    except nc.ClientError as e:
        raise _fail(e) from None
    await nc.refresh_user(session, settings, user.id)  # meteen wat de server nog bewaart
    return sub


@router.patch("/subs/{sub_id}")
async def edit_sub(sub_id: str, body: SubPatch, user: Me, session: Session) -> dict:
    try:
        return await nc.update_sub(session, user.id, sub_id, body.model_dump(exclude_none=True))
    except nc.ClientError as e:
        raise _fail(e) from None


@router.delete("/subs/{sub_id}", status_code=204)
async def delete_sub(sub_id: str, user: Me, session: Session) -> Response:
    try:
        await nc.remove_sub(session, user.id, sub_id)
    except nc.ClientError as e:
        raise _fail(e) from None
    return Response(status_code=204)


@router.post("/refresh")
async def refresh(user: Me, session: Session, settings: Cfg) -> dict:
    return await nc.refresh_user(session, settings, user.id)


@router.get("/messages")
async def messages(
    user: Me,
    session: Session,
    sub: Annotated[str | None, Query(max_length=32)] = None,
    before: datetime | None = None,
    unread: bool = False,
) -> dict:
    q = select(NtfyMessage).where(NtfyMessage.user_id == user.id)
    if sub:
        q = q.where(NtfyMessage.sub_id == sub)
    if before:
        q = q.where(NtfyMessage.at < before)
    if unread:
        q = q.where(NtfyMessage.read_at.is_(None))
    rows = await session.scalars(q.order_by(NtfyMessage.at.desc()).limit(PAGE))
    return {"items": [_msg(m) for m in rows]}


@router.post("/read", status_code=204)
async def mark_read(body: ReadIn, user: Me, session: Session) -> Response:
    q = (
        update(NtfyMessage)
        .where(NtfyMessage.user_id == user.id, NtfyMessage.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    if body.ids:
        q = q.where(NtfyMessage.id.in_(body.ids))
    elif body.sub:
        q = q.where(NtfyMessage.sub_id == body.sub)
    elif not body.all:
        raise fail(422, "invalid_input", "Geef ids, sub of all", field="ids")
    await session.execute(q)
    await session.commit()
    return Response(status_code=204)


@router.delete("/messages/{message_id}", status_code=204)
async def delete_message(message_id: uuid.UUID, user: Me, session: Session) -> Response:
    result = await session.execute(
        delete(NtfyMessage).where(NtfyMessage.id == message_id, NtfyMessage.user_id == user.id)
    )
    if not result.rowcount:
        raise fail(404, "not_found", "Niet gevonden")
    await session.commit()
    return Response(status_code=204)


@router.delete("/messages", status_code=204)
async def clear(
    user: Me, session: Session, sub: Annotated[str | None, Query(max_length=32)] = None
) -> Response:
    q = delete(NtfyMessage).where(NtfyMessage.user_id == user.id)
    if sub:
        q = q.where(NtfyMessage.sub_id == sub)
    await session.execute(q)
    await session.commit()
    return Response(status_code=204)


@router.post("/subs/{sub_id}/send", status_code=204)
async def send(sub_id: str, body: SendIn, user: Me, session: Session, settings: Cfg) -> Response:
    me = await nc.mine(session, user.id)
    sub = next((s for s in me["subs"] if s["id"] == sub_id), None)
    server = sub and next((s for s in me["servers"] if s["id"] == sub["server_id"]), None)
    if not sub or not server:
        raise fail(404, "not_found", "Niet gevonden")
    await session.commit()
    payload: dict[str, Any] = {"message": body.message, "priority": body.priority}
    if body.title:
        payload["title"] = body.title
    try:
        await nc.publish(settings, server, sub["topic"], payload)
    except nc.ClientError as e:
        raise _fail(e) from None
    return Response(status_code=204)
