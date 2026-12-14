"""Gesprekken (plugin `gesprekken`, docs/gesprekken.md): de oproepen en de achtergrondtaak.

Berichten staan in de database (chat_room, chat_member, chat_message); een oproep (spraak of
video) leeft alleen in het geheugen van dit proces, zoals de live stroom (app.events): het
platform draait als één actief proces (single, of in het cluster op de VIP-node). Valt het
proces weg, dan is de oproep voorbij; de browsers merken dat aan de hartslag.

Bellen is WebRTC tussen de browsers (in een groep: iedereen met iedereen, een "mesh"). Het
platform geeft alleen de signalen door (offer, answer, ICE-kandidaten) via de live stroom
(event call.signal); beeld en geluid gaan rechtstreeks tussen de toestellen, of via een
TURN-server als dat niet kan (buiten het eigen netwerk). Die TURN-server is van ons:
infra/turn (docs/gesprekken.md, "TURN").

De taak `loop` ruimt elke paar seconden op: wie zonder hartslag uit een oproep viel, en een
oproep waar na RING_S niemand opnam (gemist).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import events, notify
from app.config import Settings
from app.db import get_engine
from app.models import ChatMember, ChatMessage, ChatRoom

log = logging.getLogger("platform.gesprekken")

RING_S = 45.0  # zo lang gaat de telefoon over; daarna "gemist"
HEARTBEAT_S = 10.0  # de browser van een deelnemer laat elke zoveel seconden van zich horen
GONE_S = 35.0  # zonder hartslag: uit de oproep
EVERY_S = 3.0
TURN_TTL_S = 12 * 3600  # zo lang gelden de TURN-gegevens van één oproep


@dataclass
class Call:
    id: str
    room_id: uuid.UUID
    media: str  # "audio" of "video"
    started_by: uuid.UUID
    # Wie in het gesprek zat toen de oproep begon: zij gaan over en krijgen de signalen
    members: set[uuid.UUID]
    started_at: float = field(default_factory=time.time)
    # deelnemer -> laatste hartslag (time.monotonic)
    joined: dict[uuid.UUID, float] = field(default_factory=dict)
    # wie ooit opnam (de beller niet meegerekend), en wanneer de eerste opnam
    answered: set[uuid.UUID] = field(default_factory=set)
    answered_at: float | None = None
    declined: set[uuid.UUID] = field(default_factory=set)
    ring_until: float = field(default_factory=lambda: time.monotonic() + RING_S)

    def out(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "room_id": str(self.room_id),
            "media": self.media,
            "started_by": str(self.started_by),
            "started_at": datetime.fromtimestamp(self.started_at, UTC).isoformat(),
            "participants": [str(u) for u in self.joined],
        }


calls: dict[uuid.UUID, Call] = {}


def new_call(room_id: uuid.UUID, media: str, by: uuid.UUID, members: set[uuid.UUID]) -> Call:
    call = Call(
        id=secrets.token_urlsafe(12), room_id=room_id, media=media, started_by=by, members=members
    )
    call.joined[by] = time.monotonic()
    calls[room_id] = call
    return call


def publish_call(call: Call, type: str, data: dict[str, Any] | None = None) -> None:
    events.publish(
        call.members, type, {"room_id": str(call.room_id), "call_id": call.id, **(data or {})}
    )


async def finish(engine: AsyncEngine, call: Call, reason: str = "hangup") -> None:
    """De oproep is voorbij: een regel in het gesprek (duur, of gemist), call.ended naar
    iedereen, en een melding "gemist" voor wie niet opnam. Twee keer aanroepen kan geen kwaad."""
    if calls.get(call.room_id) is not call:
        return
    del calls[call.room_id]
    missed = not call.answered
    duration = int(time.time() - call.answered_at) if call.answered_at else 0
    publish_call(call, "call.ended", {"reason": reason})
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            room = await session.get(ChatRoom, call.room_id)
            if room is None:
                return
            now = datetime.now(UTC)
            message = ChatMessage(
                room_id=room.id,
                user_id=call.started_by,
                at=now,
                kind="call",
                meta={"media": call.media, "duration": duration, "missed": missed},
            )
            session.add(message)
            room.last_at = now
            await session.flush()
            # De beller las zijn eigen regel al
            await session.execute(
                update(ChatMember)
                .where(ChatMember.room_id == room.id, ChatMember.user_id == call.started_by)
                .values(read_id=message.id, delivered_id=message.id)
            )
            await session.commit()
            members = set(
                (
                    await session.scalars(
                        select(ChatMember.user_id).where(ChatMember.room_id == room.id)
                    )
                ).all()
            )
            from app.routers.gesprekken import message_out  # noqa: PLC0415 - geen kringimport

            out = await message_out(session, None, [message])
            data = {"room_id": str(room.id), "message": out[0].model_dump(mode="json")}
            events.publish(members, "chat.message", data)
            if missed:
                who = await caller_name(session, call.started_by)
                rest = members - {call.started_by} - call.declined
                await notify.add(
                    session,
                    rest,
                    "call",
                    {"room": str(room.id), "from": who, "media": call.media, "missed": True},
                    f"/gesprekken/{room.id}",
                )
    except Exception:  # noqa: BLE001 - een oproep afsluiten mag niets breken
        log.exception("oproep %s niet afgesloten in de database", call.id)


async def caller_name(session: AsyncSession, user_id: uuid.UUID) -> str:
    from app.models import User  # noqa: PLC0415

    user = await session.get(User, user_id)
    return user.display_name if user is not None else "?"


async def leave(
    engine: AsyncEngine, call: Call, user_id: uuid.UUID, reason: str = "hangup"
) -> None:
    """user_id verlaat de oproep. Blijft er niemand (of in een 1-op-1 nog maar één) over, dan
    is ze voorbij."""
    if user_id not in call.joined:
        return
    del call.joined[user_id]
    publish_call(call, "call.left", {"user_id": str(user_id)})
    if len(call.joined) == 0 or (len(call.joined) == 1 and call.answered_at is not None):
        await finish(engine, call, reason)


async def sweep(engine: AsyncEngine) -> None:
    """Wie zonder hartslag is weggevallen eruit; een oproep waar niemand opnam: gemist."""
    now = time.monotonic()
    for call in list(calls.values()):
        for user_id, beat in list(call.joined.items()):
            if now - beat > GONE_S:
                await leave(engine, call, user_id, "gone")
        if call.room_id in calls and not call.answered and now > call.ring_until:
            await finish(engine, call, "missed")


async def loop(settings: Settings) -> None:
    engine = get_engine(settings)
    try:
        while True:
            await asyncio.sleep(EVERY_S)
            try:
                await sweep(engine)
            except Exception:  # noqa: BLE001
                log.exception("opruimen van de oproepen mislukt")
    finally:
        # Plugin uit of server stopt: lopende oproepen eindigen
        for call in list(calls.values()):
            await finish(engine, call, "stopped")


def ice_servers(options: dict[str, Any], user_id: uuid.UUID) -> list[dict[str, Any]]:
    """De STUN- en TURN-servers voor de browser (RTCPeerConnection.iceServers). TURN met tijdelijke
    gegevens volgens de "TURN REST API": gebruikersnaam "<verloopt>:<id>", wachtwoord
    base64(HMAC-SHA1(geheim, gebruikersnaam)); infra/turn kent hetzelfde geheim."""
    servers: list[dict[str, Any]] = []
    stun = [u.strip() for u in str(options.get("stun") or "").split(",") if u.strip()]
    if stun:
        servers.append({"urls": stun})
    turn = [u.strip() for u in str(options.get("turn") or "").split(",") if u.strip()]
    secret = str(options.get("turn_secret") or "")
    if turn and secret:
        username = f"{int(time.time()) + TURN_TTL_S}:{user_id.hex[:16]}"
        digest = hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()
        servers.append(
            {"urls": turn, "username": username, "credential": base64.b64encode(digest).decode()}
        )
    return servers
