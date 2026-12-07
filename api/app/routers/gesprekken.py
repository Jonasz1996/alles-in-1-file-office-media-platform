"""Gesprekken (plugin `gesprekken`, docs/gesprekken.md): chatten en bellen zoals met Nextcloud
Talk, WhatsApp of Messenger, tussen de gebruikers van het platform.

Gesprekken en berichten:
    GET    /api/v1/gesprekken                         → [gesprek] (nieuwste eerst)
    POST   /api/v1/gesprekken                         {user_ids, title?} → gesprek (1-op-1 met
                                                      één persoon zonder titel, anders een groep)
    GET    /api/v1/gesprekken/{id}                    → gesprek
    PATCH  /api/v1/gesprekken/{id}                    {title?, muted?}
    POST   /api/v1/gesprekken/{id}/leden              {user_ids} (groep, beheerder)
    DELETE /api/v1/gesprekken/{id}/leden/{user_id}    eruit zetten (beheerder) of zelf weggaan
    GET    /api/v1/gesprekken/{id}/berichten?voor=&limit=   → [bericht] (oud → nieuw)
    POST   /api/v1/gesprekken/{id}/berichten          {body?, node_id?, reply_to?} → bericht
    PATCH  /api/v1/gesprekken/{id}/berichten/{nr}     {body} (eigen tekst)
    DELETE /api/v1/gesprekken/{id}/berichten/{nr}     eigen bericht weghalen
    POST   /api/v1/gesprekken/{id}/gelezen            {id} gelezen tot (en ontvangen tot)
    POST   /api/v1/gesprekken/{id}/ontvangen          {id} een toestel kreeg het binnen
    POST   /api/v1/gesprekken/{id}/typen              → chat.typing naar de anderen
    GET    /api/v1/gesprekken/map                     → {id} de map Gesprekken in Bestanden
                                                      (voor een bestand van je toestel)
Bellen (WebRTC; het platform geeft alleen de signalen door):
    GET    /api/v1/gesprekken/ice                     → {ice_servers}
    GET    /api/v1/gesprekken/oproepen                → [oproep] waar ik bij hoor (na herladen)
    POST   /api/v1/gesprekken/{id}/oproep             {media} beginnen (of meedoen als er al één is)
    POST   /api/v1/gesprekken/{id}/oproep/opnemen     → {call, participants}: de nieuwe stuurt
                                                      een offer naar elke deelnemer
    POST   /api/v1/gesprekken/{id}/oproep/weigeren
    POST   /api/v1/gesprekken/{id}/oproep/signaal     {to, kind, data} offer/answer/ice/...
    POST   /api/v1/gesprekken/{id}/oproep/hartslag
    POST   /api/v1/gesprekken/{id}/oproep/ophangen

Live (app.events, alleen naar de leden): chat.message, chat.changed (bericht aangepast of weg),
chat.room (gesprek nieuw/gewijzigd/weg), chat.read, chat.typing, call.ring, call.joined,
call.left, call.declined, call.signal, call.ended.

Een bestand delen: een bestand of map van jezelf; elk ander lid krijgt een gewone deling om te
bekijken (zoals Nextcloud Talk), dus het staat ook bij Gedeeld met mij en opent in de gewone
viewer. Gasten kunnen niet chatten.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import access, errors, events, notify, plugins
from app import gesprekken as calls_mod
from app.db import Session
from app.models import ChatMember, ChatMessage, ChatRoom, Node, Share, User
from app.routers import files as files_router
from app.routers.files import clean_name
from app.routers.shares import announce, shareable
from app.security import CurrentUser, RateLimiter

router = APIRouter(prefix="/api/v1/gesprekken", tags=["gesprekken"])

MAX_BODY = 8000
MAX_MEMBERS = 50
PAGE = 50
FOLDER = "Gesprekken"
SIGNAL_KINDS = ("offer", "answer", "ice", "renegotiate", "media")

NOT_FOUND = {"message": "Dit gesprek bestaat niet (meer)", "code": "room_not_found"}
GUEST = {"message": "Gasten kunnen niet chatten", "code": "guest"}
NOT_ADMIN = {"message": "Alleen de beheerder van de groep kan dat", "code": "not_room_admin"}
NO_CALL = {"message": "Er is geen oproep bezig", "code": "no_call"}
NOT_IN_CALL = {"message": "Je zit niet in deze oproep", "code": "not_in_call"}

send_limiter = RateLimiter(
    120, 60, {"message": "Je stuurt te veel berichten; wacht even", "code": "rate_limited"}
)
signal_limiter = RateLimiter(
    2000, 60, {"message": "Te veel signalen; wacht even", "code": "rate_limited"}
)


# --- modellen -----------------------------------------------------------------------------


class Person(BaseModel):
    id: uuid.UUID
    display_name: str


class MemberOut(Person):
    role: str
    read_id: int
    delivered_id: int


class FileOut(BaseModel):
    node_id: uuid.UUID | None
    name: str
    kind: str
    mime: str | None = None
    size: int | None = None
    # Kan de vrager het (nog) openen? Weg, in de prullenbak of de deling ingetrokken: false
    available: bool


class MessageOut(BaseModel):
    id: int
    room_id: uuid.UUID
    user_id: uuid.UUID | None
    name: str
    at: datetime
    kind: str
    body: str
    meta: dict[str, Any]
    reply_to: int | None
    edited_at: datetime | None
    deleted: bool
    file: FileOut | None = None


class CallOut(BaseModel):
    id: str
    room_id: uuid.UUID
    media: str
    started_by: uuid.UUID
    started_at: datetime
    participants: list[uuid.UUID]


class RoomOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    members: list[MemberOut]
    last: MessageOut | None
    unread: int
    muted: bool
    role: str
    last_at: datetime
    call: CallOut | None


class NewRoom(BaseModel):
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_MEMBERS)
    title: str = Field("", max_length=120)


class RoomChange(BaseModel):
    title: str | None = Field(None, max_length=120)
    muted: bool | None = None


class NewMembers(BaseModel):
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_MEMBERS)


class NewMessage(BaseModel):
    body: str = Field("", max_length=MAX_BODY)
    node_id: uuid.UUID | None = None
    reply_to: int | None = None


class EditMessage(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_BODY)


class Upto(BaseModel):
    id: int = Field(ge=0)


class NewCall(BaseModel):
    media: Literal["audio", "video"] = "audio"


class Signal(BaseModel):
    to: uuid.UUID
    kind: Literal["offer", "answer", "ice", "renegotiate", "media"]
    data: dict[str, Any] = Field(default_factory=dict)


class Joined(BaseModel):
    call: CallOut
    participants: list[uuid.UUID]
    ice_servers: list[dict[str, Any]]


class Folder(BaseModel):
    id: uuid.UUID


class Ice(BaseModel):
    ice_servers: list[dict[str, Any]]


# --- hulp -----------------------------------------------------------------------------------


def no_guests(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, **GUEST)


async def membership(
    session: AsyncSession, user: User, room_id: uuid.UUID
) -> tuple[ChatRoom, ChatMember]:
    """Het gesprek en mijn plaats erin; 404 als het niet bestaat of ik er niet in zit."""
    no_guests(user)
    room = await session.get(ChatRoom, room_id)
    me = await session.get(ChatMember, (room_id, user.id)) if room is not None else None
    if room is None or me is None:
        raise errors.fail(404, **NOT_FOUND)
    return room, me


async def member_ids(session: AsyncSession, room_id: uuid.UUID) -> set[uuid.UUID]:
    rows = await session.scalars(select(ChatMember.user_id).where(ChatMember.room_id == room_id))
    return set(rows.all())


async def names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return dict(rows.all())


async def message_out(
    session: AsyncSession, viewer: uuid.UUID | None, messages: list[ChatMessage]
) -> list[MessageOut]:
    """MessageOut voor deze berichten. viewer: voor wie (of hij een gedeeld bestand kan openen);
    None = voor iedereen (live gebeurtenis): available zegt dan of het bestand nog bestaat."""
    who = await names(session, {m.user_id for m in messages if m.user_id})
    node_ids = {m.node_id for m in messages if m.node_id and m.deleted_at is None}
    nodes: dict[uuid.UUID, Node] = {}
    if node_ids:
        found = await session.scalars(select(Node).where(Node.id.in_(node_ids)))
        nodes = {n.id: n for n in found.all()}
    open_ids: set[uuid.UUID] = set()
    if viewer is not None and nodes:
        own = {i for i, n in nodes.items() if n.owner_id == viewer and n.deleted_at is None}
        granted = await access.resolve(session, viewer, set(nodes) - own)
        open_ids = own | set(granted)
    out = []
    for m in messages:
        file = None
        if m.kind == "file":
            node = nodes.get(m.node_id) if m.node_id else None
            meta = m.meta or {}
            file = FileOut(
                node_id=m.node_id if m.deleted_at is None else None,
                name=str(meta.get("name", "")),
                kind=str(meta.get("kind", "file")),
                mime=meta.get("mime"),
                size=meta.get("size"),
                available=node is not None
                and (m.node_id in open_ids if viewer is not None else node.deleted_at is None),
            )
        deleted = m.deleted_at is not None
        out.append(
            MessageOut(
                id=m.id,
                room_id=m.room_id,
                user_id=m.user_id,
                name=who.get(m.user_id, "") if m.user_id else "",
                at=m.at,
                kind=m.kind,
                body="" if deleted else m.body,
                meta={} if deleted and m.kind == "file" else (m.meta or {}),
                reply_to=m.reply_to,
                edited_at=m.edited_at,
                deleted=deleted,
                file=None if deleted else file,
            )
        )
    return out


def call_out(room_id: uuid.UUID) -> CallOut | None:
    call = calls_mod.calls.get(room_id)
    return CallOut.model_validate(call.out()) if call is not None else None


async def rooms_out(session: AsyncSession, user: User, rooms: list[ChatRoom]) -> list[RoomOut]:
    if not rooms:
        return []
    ids = [r.id for r in rooms]
    members = (
        await session.execute(
            select(ChatMember, User.display_name)
            .join(User, User.id == ChatMember.user_id)
            .where(ChatMember.room_id.in_(ids))
        )
    ).all()
    by_room: dict[uuid.UUID, list[MemberOut]] = {i: [] for i in ids}
    mine: dict[uuid.UUID, ChatMember] = {}
    for member, name in members:
        by_room[member.room_id].append(
            MemberOut(
                id=member.user_id,
                display_name=name,
                role=member.role,
                read_id=member.read_id,
                delivered_id=member.delivered_id,
            )
        )
        if member.user_id == user.id:
            mine[member.room_id] = member
    # Het laatste bericht per gesprek, en hoeveel ik nog niet las
    last_ids = (
        await session.execute(
            select(ChatMessage.room_id, func.max(ChatMessage.id))
            .where(ChatMessage.room_id.in_(ids))
            .group_by(ChatMessage.room_id)
        )
    ).all()
    lasts: dict[uuid.UUID, ChatMessage] = {}
    if last_ids:
        found = await session.scalars(
            select(ChatMessage).where(ChatMessage.id.in_([i for _, i in last_ids]))
        )
        lasts = {m.room_id: m for m in found.all()}
    last_out = {
        m.room_id: o
        for m, o in zip(
            lasts.values(), await message_out(session, user.id, list(lasts.values())), strict=True
        )
    }
    unread: dict[uuid.UUID, int] = dict.fromkeys(mine, 0)
    rows = (
        await session.execute(
            select(ChatMessage.room_id, func.count())
            .join(
                ChatMember,
                (ChatMember.room_id == ChatMessage.room_id) & (ChatMember.user_id == user.id),
            )
            .where(
                ChatMessage.room_id.in_(ids),
                ChatMessage.id > ChatMember.read_id,
                (ChatMessage.user_id != user.id) | ChatMessage.user_id.is_(None),
                ChatMessage.kind != "system",
                ChatMessage.deleted_at.is_(None),
            )
            .group_by(ChatMessage.room_id)
        )
    ).all()
    unread.update(dict(rows))
    out = []
    for room in rooms:
        people = sorted(by_room[room.id], key=lambda m: m.display_name.lower())
        title = room.title
        if room.kind == "direct":
            other = next((m for m in people if m.id != user.id), None)
            title = other.display_name if other else "?"
        me = mine.get(room.id)
        out.append(
            RoomOut(
                id=room.id,
                kind=room.kind,
                title=title,
                members=people,
                last=last_out.get(room.id),
                unread=unread.get(room.id, 0),
                muted=bool(me and me.muted),
                role=me.role if me else "member",
                last_at=room.last_at,
                call=call_out(room.id),
            )
        )
    return out


async def one_room(session: AsyncSession, user: User, room: ChatRoom) -> RoomOut:
    [out] = await rooms_out(session, user, [room])
    return out


async def add_message(
    session: AsyncSession,
    room: ChatRoom,
    user_id: uuid.UUID | None,
    kind: str,
    body: str = "",
    meta: dict[str, Any] | None = None,
    node_id: uuid.UUID | None = None,
    reply_to: int | None = None,
) -> ChatMessage:
    now = datetime.now(UTC)
    message = ChatMessage(
        room_id=room.id,
        user_id=user_id,
        at=now,
        kind=kind,
        body=body,
        meta=meta or {},
        node_id=node_id,
        reply_to=reply_to,
    )
    session.add(message)
    room.last_at = now
    await session.flush()
    if user_id is not None:
        await session.execute(
            update(ChatMember)
            .where(ChatMember.room_id == room.id, ChatMember.user_id == user_id)
            .values(read_id=message.id, delivered_id=message.id)
        )
    return message


async def publish_message(
    session: AsyncSession, message: ChatMessage, receivers: set[uuid.UUID]
) -> MessageOut:
    [out] = await message_out(session, None, [message])
    events.publish(
        receivers,
        "chat.message",
        {"room_id": str(message.room_id), "message": out.model_dump(mode="json")},
    )
    return out


def preview(message: ChatMessage) -> str:
    if message.kind == "file":
        return "📎 " + str((message.meta or {}).get("name", ""))
    body = " ".join(message.body.split())
    return body[:140] + ("…" if len(body) > 140 else "")


async def notify_offline(
    session: AsyncSession, room: ChatRoom, sender: User, message: ChatMessage
) -> None:
    """Een melding (belletje, en via de plugins ntfy/mail een pushmelding) voor wie het gesprek
    niet gedempt heeft en nu nergens live verbonden is: wie de web-app of app open heeft, ziet
    het bericht al."""
    rows = await session.execute(
        select(ChatMember.user_id).where(
            ChatMember.room_id == room.id,
            ChatMember.user_id != sender.id,
            ChatMember.muted.is_(False),
        )
    )
    away = [u for u in rows.scalars().all() if events.hub.listeners(u) == 0]
    if not away:
        return
    params = {
        "room": str(room.id),
        "from": sender.display_name,
        "group": room.title if room.kind == "group" else "",
        "text": preview(message),
    }
    await notify.add(session, away, "chat", params, f"/gesprekken/{room.id}")


async def system(
    session: AsyncSession, room: ChatRoom, user: User, event: str, **extra: Any
) -> None:
    message = await add_message(session, room, user.id, "system", meta={"event": event, **extra})
    await session.commit()
    await publish_message(session, message, await member_ids(session, room.id))


async def existing_users(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, User]:
    rows = await session.scalars(
        select(User).where(User.id.in_(ids), User.disabled_at.is_(None), User.role != "guest")
    )
    found = {u.id: u for u in rows.all()}
    if set(found) != ids:
        raise errors.fail(404, "user_not_found", "Gebruiker niet gevonden")
    return found


# --- gesprekken -----------------------------------------------------------------------------


@router.get("")
async def list_rooms(user: CurrentUser, session: Session) -> list[RoomOut]:
    no_guests(user)
    rooms = (
        await session.scalars(
            select(ChatRoom)
            .join(ChatMember, ChatMember.room_id == ChatRoom.id)
            .where(ChatMember.user_id == user.id)
            .order_by(ChatRoom.last_at.desc())
        )
    ).all()
    return await rooms_out(session, user, list(rooms))


@router.post("", status_code=201)
async def create_room(body: NewRoom, user: CurrentUser, session: Session) -> RoomOut:
    """Eén persoon zonder titel: het 1-op-1-gesprek met die persoon (bestaat het al, dan dat).
    Anders een groep met jou als beheerder."""
    no_guests(user)
    others = set(body.user_ids) - {user.id}
    if not others:
        raise errors.fail(422, "self", "Kies iemand anders dan jezelf")
    people = await existing_users(session, others)
    title = " ".join(body.title.split())
    if len(others) == 1 and not title:
        [other] = others
        key = ":".join(sorted([user.id.hex, other.hex]))
        room = await session.scalar(select(ChatRoom).where(ChatRoom.direct_key == key))
        if room is not None:
            return await one_room(session, user, room)
        room = ChatRoom(kind="direct", direct_key=key, created_by=user.id)
    else:
        if not title:
            title = ", ".join(
                sorted([user.display_name, *(p.display_name for p in people.values())])
            )[:120]
        room = ChatRoom(kind="group", title=title, created_by=user.id)
    session.add(room)
    await session.flush()
    session.add(ChatMember(room_id=room.id, user_id=user.id, role="admin"))
    for other in others:
        session.add(ChatMember(room_id=room.id, user_id=other, role="member"))
    await session.commit()
    events.publish({user.id, *others}, "chat.room", {"room_id": str(room.id)})
    return await one_room(session, user, room)


@router.get("/map")
async def chat_folder(user: CurrentUser, session: Session) -> Folder:
    """De map Gesprekken in je eigen Bestanden (hij komt er als hij er nog niet is): daar gaat
    een bestand van je toestel heen voor je het in een gesprek deelt."""
    no_guests(user)
    root = await session.get(Node, user.root_id) if user.root_id else None
    if root is None:
        raise errors.fail(409, "no_root", "Je hebt geen eigen bestanden")
    name = clean_name(FOLDER)
    found = await files_router.sibling(session, root.id, name)
    if found is not None and found.kind == "dir" and found.deleted_at is None:
        return Folder(id=found.id)
    candidate, i = name, 1
    while await files_router.sibling(session, root.id, candidate):
        i += 1
        candidate = files_router.numbered(name, i)
    folder = Node(parent_id=root.id, owner_id=user.id, name=candidate, kind="dir")
    session.add(folder)
    await session.commit()
    await files_router.notify(session, folder, "node.created")
    return Folder(id=folder.id)


@router.get("/ice")
async def ice(user: CurrentUser, session: Session) -> Ice:
    no_guests(user)
    options = plugins.options_of(await plugins.read(session), "gesprekken")
    return Ice(ice_servers=calls_mod.ice_servers(options, user.id))


@router.get("/oproepen")
async def my_calls(user: CurrentUser) -> list[CallOut]:
    """Lopende oproepen in mijn gesprekken (de web-app na herladen: gaat er nog iets over?)."""
    no_guests(user)
    return [
        CallOut.model_validate(c.out()) for c in calls_mod.calls.values() if user.id in c.members
    ]


@router.get("/{room_id}")
async def get_room(room_id: uuid.UUID, user: CurrentUser, session: Session) -> RoomOut:
    room, _ = await membership(session, user, room_id)
    return await one_room(session, user, room)


@router.patch("/{room_id}")
async def change_room(
    room_id: uuid.UUID, body: RoomChange, user: CurrentUser, session: Session
) -> RoomOut:
    room, me = await membership(session, user, room_id)
    if body.muted is not None:
        me.muted = body.muted
    renamed = False
    if body.title is not None:
        title = " ".join(body.title.split())
        if room.kind != "group" or not title:
            raise errors.fail(422, "no_title", "Alleen een groep heeft een naam")
        if me.role != "admin":
            raise errors.fail(403, **NOT_ADMIN)
        renamed = title != room.title
        room.title = title
    await session.commit()
    if renamed:
        await system(session, room, user, "renamed", title=room.title)
    events.publish(await member_ids(session, room.id), "chat.room", {"room_id": str(room.id)})
    return await one_room(session, user, room)


@router.post("/{room_id}/leden")
async def add_members(
    room_id: uuid.UUID, body: NewMembers, user: CurrentUser, session: Session
) -> RoomOut:
    room, me = await membership(session, user, room_id)
    if room.kind != "group":
        raise errors.fail(
            422, "direct", "In een 1-op-1-gesprek kun je niemand toevoegen; maak een groep"
        )
    if me.role != "admin":
        raise errors.fail(403, **NOT_ADMIN)
    present = await member_ids(session, room.id)
    new = set(body.user_ids) - present
    if len(present) + len(new) > MAX_MEMBERS:
        raise errors.fail(422, "too_many", f"Hoogstens {MAX_MEMBERS} mensen in een groep")
    people = await existing_users(session, new)
    for other in new:
        session.add(ChatMember(room_id=room.id, user_id=other, role="member"))
    await session.commit()
    if new:
        await system(
            session, room, user, "added", names=sorted(p.display_name for p in people.values())
        )
        events.publish(present | new, "chat.room", {"room_id": str(room.id)})
    return await one_room(session, user, room)


@router.delete("/{room_id}/leden/{user_id}", status_code=204)
async def remove_member(
    room_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, session: Session
) -> None:
    """Zelf uit een groep gaan, of iemand eruit zetten (beheerder). Een 1-op-1 verlaat je niet
    (dempen kan wel). Blijft er niemand over, dan gaat het gesprek weg."""
    room, me = await membership(session, user, room_id)
    if room.kind != "group":
        raise errors.fail(422, "direct", "Een 1-op-1-gesprek kun je niet verlaten; demp het")
    if user_id != user.id and me.role != "admin":
        raise errors.fail(403, **NOT_ADMIN)
    target = await session.get(ChatMember, (room.id, user_id))
    if target is None:
        raise errors.fail(404, "not_member", "Die persoon zit niet in deze groep")
    before = await member_ids(session, room.id)
    gone_name = (await names(session, {user_id})).get(user_id, "")
    await session.delete(target)
    await session.flush()
    rest = before - {user_id}
    if not rest:
        await session.delete(room)
        await session.commit()
        events.publish(before, "chat.room", {"room_id": str(room_id), "gone": True})
        return
    # Geen beheerder meer: de langst aanwezige wordt het
    if not await session.scalar(
        select(ChatMember.user_id).where(ChatMember.room_id == room.id, ChatMember.role == "admin")
    ):
        oldest = await session.scalar(
            select(ChatMember)
            .where(ChatMember.room_id == room.id)
            .order_by(ChatMember.joined_at)
            .limit(1)
        )
        if oldest is not None:
            oldest.role = "admin"
    await session.commit()
    event = "left" if user_id == user.id else "removed"
    await system(session, room, user, event, names=[gone_name])
    events.publish({user_id}, "chat.room", {"room_id": str(room.id), "gone": True})
    events.publish(rest, "chat.room", {"room_id": str(room.id)})
    call = calls_mod.calls.get(room.id)
    if call is not None:
        call.members.discard(user_id)
        await calls_mod.leave(session.bind, call, user_id)


# --- berichten ------------------------------------------------------------------------------


@router.get("/{room_id}/berichten")
async def list_messages(
    room_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    voor: Annotated[int | None, Query(ge=1)] = None,
    na: Annotated[int | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> list[MessageOut]:
    """De laatste `limit` berichten (voor: ouder dan dat nummer; na: nieuwer dan dat nummer,
    na wegvallen van de verbinding), van oud naar nieuw. Telt als ontvangen."""
    room, me = await membership(session, user, room_id)
    query = select(ChatMessage).where(ChatMessage.room_id == room.id)
    if na is not None:
        query = query.where(ChatMessage.id > na).order_by(ChatMessage.id).limit(limit)
        rows = list((await session.scalars(query)).all())
    else:
        if voor is not None:
            query = query.where(ChatMessage.id < voor)
        rows = list(
            (await session.scalars(query.order_by(ChatMessage.id.desc()).limit(limit))).all()
        )
        rows.reverse()
    if rows and rows[-1].id > me.delivered_id:
        await mark(session, room, user, delivered=rows[-1].id)
    return await message_out(session, user.id, rows)


@router.post("/{room_id}/berichten", status_code=201)
async def send(
    room_id: uuid.UUID, body: NewMessage, user: CurrentUser, session: Session
) -> MessageOut:
    room, _ = await membership(session, user, room_id)
    send_limiter.check(str(user.id))
    text = body.body.strip()
    if body.reply_to is not None:
        target = await session.get(ChatMessage, body.reply_to)
        if target is None or target.room_id != room.id:
            raise errors.fail(404, "message_not_found", "Bericht niet gevonden")
    members = await member_ids(session, room.id)
    shared_with: set[uuid.UUID] = set()
    if body.node_id is not None:
        node = await shareable(session, user, body.node_id)
        if node.kind == "album":
            raise errors.fail(422, "album", "Een album kun je hier niet delen")
        for other in members - {user.id}:
            taken = await session.scalar(
                select(Share.id).where(Share.node_id == node.id, Share.grantee_id == other)
            )
            if taken is None:
                share = Share(
                    node_id=node.id, owner_id=user.id, grantee_id=other, permission="read"
                )
                session.add(share)
                shared_with.add(other)
        meta = {"name": node.name, "kind": node.kind, "mime": node.mime, "size": node.size}
        message = await add_message(
            session, room, user.id, "file", text, meta, node.id, body.reply_to
        )
    else:
        if not text:
            raise errors.fail(422, "empty", "Een leeg bericht kun je niet sturen")
        message = await add_message(session, room, user.id, "text", text, None, None, body.reply_to)
    await session.commit()
    if shared_with:
        new_shares = await session.scalars(
            select(Share).where(Share.node_id == message.node_id, Share.grantee_id.in_(shared_with))
        )
        for share in new_shares.all():
            announce({share.grantee_id}, "share.created", share.id, share.node_id)  # type: ignore[arg-type]
    await publish_message(session, message, members)
    await notify_offline(session, room, user, message)
    [mine] = await message_out(session, user.id, [message])
    return mine


async def own_message(
    session: AsyncSession, room: ChatRoom, user: User, message_id: int
) -> ChatMessage:
    message = await session.get(ChatMessage, message_id)
    if message is None or message.room_id != room.id or message.deleted_at is not None:
        raise errors.fail(404, "message_not_found", "Bericht niet gevonden")
    if message.user_id != user.id or message.kind not in ("text", "file"):
        raise errors.fail(403, "not_yours", "Dat is niet jouw bericht")
    return message


async def publish_changed(session: AsyncSession, message: ChatMessage) -> MessageOut:
    [out] = await message_out(session, None, [message])
    events.publish(
        await member_ids(session, message.room_id),
        "chat.changed",
        {"room_id": str(message.room_id), "message": out.model_dump(mode="json")},
    )
    return out


@router.patch("/{room_id}/berichten/{message_id}")
async def edit(
    room_id: uuid.UUID, message_id: int, body: EditMessage, user: CurrentUser, session: Session
) -> MessageOut:
    room, _ = await membership(session, user, room_id)
    message = await own_message(session, room, user, message_id)
    if message.kind != "text":
        raise errors.fail(422, "not_text", "Alleen tekst kun je aanpassen")
    message.body = body.body.strip()
    message.edited_at = datetime.now(UTC)
    await session.commit()
    await publish_changed(session, message)
    [out] = await message_out(session, user.id, [message])
    return out


@router.delete("/{room_id}/berichten/{message_id}", status_code=204)
async def remove(room_id: uuid.UUID, message_id: int, user: CurrentUser, session: Session) -> None:
    """Het bericht blijft als "verwijderd" staan (de volgorde en de vinkjes kloppen dan). Een
    gedeeld bestand blijft gedeeld: dat trek je in bij Delen in Bestanden."""
    room, _ = await membership(session, user, room_id)
    message = await own_message(session, room, user, message_id)
    message.deleted_at = datetime.now(UTC)
    message.body = ""
    await session.commit()
    await publish_changed(session, message)


async def mark(
    session: AsyncSession,
    room: ChatRoom,
    user: User,
    *,
    read: int | None = None,
    delivered: int | None = None,
) -> None:
    """Gelezen tot / ontvangen tot: alleen vooruit, en nooit verder dan het laatste bericht."""
    top = (
        await session.scalar(select(func.max(ChatMessage.id)).where(ChatMessage.room_id == room.id))
        or 0
    )
    me = await session.get(ChatMember, (room.id, user.id), populate_existing=True)
    if me is None:
        return
    changed = False
    if read is not None and min(read, top) > me.read_id:
        me.read_id = min(read, top)
        changed = True
    upto = max(me.read_id, min(delivered, top) if delivered is not None else 0)
    if upto > me.delivered_id:
        me.delivered_id = upto
        changed = True
    if not changed:
        return
    await session.commit()
    events.publish(
        await member_ids(session, room.id),
        "chat.read",
        {
            "room_id": str(room.id),
            "user_id": str(user.id),
            "read_id": me.read_id,
            "delivered_id": me.delivered_id,
        },
    )


@router.post("/{room_id}/gelezen", status_code=204)
async def read(room_id: uuid.UUID, body: Upto, user: CurrentUser, session: Session) -> None:
    room, _ = await membership(session, user, room_id)
    await mark(session, room, user, read=body.id, delivered=body.id)


@router.post("/{room_id}/ontvangen", status_code=204)
async def delivered(room_id: uuid.UUID, body: Upto, user: CurrentUser, session: Session) -> None:
    room, _ = await membership(session, user, room_id)
    await mark(session, room, user, delivered=body.id)


_typing: dict[tuple[uuid.UUID, uuid.UUID], float] = {}


@router.post("/{room_id}/typen", status_code=204)
async def typing(room_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    """Hoogstens één keer per 3 s per gesprek doorgegeven; de web-app toont het 6 s."""
    room, _ = await membership(session, user, room_id)
    now = time.monotonic()
    if now - _typing.get((room.id, user.id), 0.0) < 3:
        return
    _typing[(room.id, user.id)] = now
    if len(_typing) > 10_000:
        _typing.clear()
    others = await member_ids(session, room.id) - {user.id}
    events.publish(
        others,
        "chat.typing",
        {"room_id": str(room.id), "user_id": str(user.id), "name": user.display_name},
    )


# --- bellen ---------------------------------------------------------------------------------


def _call(room_id: uuid.UUID) -> calls_mod.Call:
    call = calls_mod.calls.get(room_id)
    if call is None:
        raise errors.fail(404, **NO_CALL)
    return call


async def _ice(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    options = plugins.options_of(await plugins.read(session), "gesprekken")
    return calls_mod.ice_servers(options, user.id)


@router.post("/{room_id}/oproep", status_code=201)
async def start_call(
    room_id: uuid.UUID, body: NewCall, user: CurrentUser, session: Session
) -> Joined:
    """Bellen. Loopt er in dit gesprek al een oproep, dan doe je daaraan mee."""
    room, _ = await membership(session, user, room_id)
    existing = calls_mod.calls.get(room.id)
    if existing is not None:
        return await _join(session, user, existing)
    members = await member_ids(session, room.id)
    call = calls_mod.new_call(room.id, body.media, user.id, members)
    title = room.title if room.kind == "group" else user.display_name
    calls_mod.publish_call(
        call,
        "call.ring",
        {
            "media": call.media,
            "from": {"id": str(user.id), "display_name": user.display_name},
            "title": title,
            "group": room.kind == "group",
        },
    )
    muted = set(
        (
            await session.scalars(
                select(ChatMember.user_id).where(
                    ChatMember.room_id == room.id, ChatMember.muted.is_(True)
                )
            )
        ).all()
    )
    await notify.add(
        session,
        members - {user.id} - muted,
        "call",
        {
            "room": str(room.id),
            "from": user.display_name,
            "group": room.title if room.kind == "group" else "",
            "media": call.media,
            "missed": False,
        },
        f"/gesprekken/{room.id}",
    )
    return Joined(
        call=CallOut.model_validate(call.out()),
        participants=[],
        ice_servers=await _ice(session, user),
    )


async def _join(session: AsyncSession, user: User, call: calls_mod.Call) -> Joined:
    before = [u for u in call.joined if u != user.id]
    if user.id not in call.joined:
        call.joined[user.id] = time.monotonic()
        if user.id != call.started_by:
            call.answered.add(user.id)
            if call.answered_at is None:
                call.answered_at = time.time()
        call.declined.discard(user.id)
        calls_mod.publish_call(
            call, "call.joined", {"user_id": str(user.id), "display_name": user.display_name}
        )
    else:
        call.joined[user.id] = time.monotonic()
    return Joined(
        call=CallOut.model_validate(call.out()),
        participants=before,
        ice_servers=await _ice(session, user),
    )


@router.post("/{room_id}/oproep/opnemen")
async def answer(room_id: uuid.UUID, user: CurrentUser, session: Session) -> Joined:
    """Opnemen (of later meedoen): de nieuwe deelnemer stuurt daarna een offer naar elk van
    `participants`; wie er al zat, antwoordt alleen. Zo bellen er nooit twee tegelijk elkaar op."""
    await membership(session, user, room_id)
    call = _call(room_id)
    if user.id not in call.members:
        call.members.add(user.id)
    return await _join(session, user, call)


@router.post("/{room_id}/oproep/weigeren", status_code=204)
async def decline(room_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    await membership(session, user, room_id)
    call = _call(room_id)
    call.declined.add(user.id)
    calls_mod.publish_call(call, "call.declined", {"user_id": str(user.id)})
    # 1-op-1: de ander weigert, dus is de oproep voorbij
    others = call.members - {call.started_by}
    if not call.answered and others and others <= call.declined:
        await calls_mod.finish(session.bind, call, "declined")


@router.post("/{room_id}/oproep/signaal", status_code=204)
async def signal(room_id: uuid.UUID, body: Signal, user: CurrentUser, session: Session) -> None:
    """Een WebRTC-signaal naar één andere deelnemer (alleen in dezelfde oproep)."""
    signal_limiter.check(str(user.id))
    no_guests(user)
    call = _call(room_id)
    if user.id not in call.joined or body.to not in call.joined or body.to == user.id:
        raise errors.fail(409, **NOT_IN_CALL)
    call.joined[user.id] = time.monotonic()
    events.publish(
        {body.to},
        "call.signal",
        {
            "room_id": str(room_id),
            "call_id": call.id,
            "from": str(user.id),
            "kind": body.kind,
            "data": body.data,
        },
    )


@router.post("/{room_id}/oproep/hartslag", status_code=204)
async def heartbeat(room_id: uuid.UUID, user: CurrentUser) -> None:
    no_guests(user)
    call = _call(room_id)
    if user.id not in call.joined:
        raise errors.fail(409, **NOT_IN_CALL)
    call.joined[user.id] = time.monotonic()


@router.post("/{room_id}/oproep/ophangen", status_code=204)
async def hang_up(room_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    no_guests(user)
    call = calls_mod.calls.get(room_id)
    if call is None:
        return
    if call.started_by == user.id and not call.answered:
        # De beller hangt op voor iemand opnam: voor de anderen gemist
        await calls_mod.finish(session.bind, call, "cancelled")
        return
    await calls_mod.leave(session.bind, call, user.id)
