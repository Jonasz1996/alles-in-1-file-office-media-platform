"""ntfy-client (plugin `ntfy-client`, docs/ntfy-client.md): de web-app als ntfy-app. Je voegt
ntfy-servers toe (meerdere: bv. http://192.168.105.172:8093 en later het relaycluster), abonneert
je op topics, en ziet de berichten in de web-app: lezen, als gelezen markeren, wissen, en zelf
een bericht sturen. Los van de plugin `ntfy`, die de meldingen van het platform naar ntfy stuurt.

- Servers en abonnementen per gebruiker in setting "ntfy_client" (geen tabel; klein). Een
  wachtwoord of token versleuteld zoals de TMDB-sleutel; het gaat nooit naar de browser.
- Berichten in de tabel ntfy_message (migratie 0045), uniek per abonnement op de id van de server:
  de ntfy-server bewaart ze maar een tijd (standaard 12 uur), hier blijven ze tot je ze wist.
- Ophalen: `poll=1&since=<laatste id>` per abonnement. Op de achtergrond elke POLL_S seconden
  (taak `loop`, alleen als de plugin aan staat), en meteen bij "Vernieuwen" in de web-app. In het
  cluster mag elke node dat doen: de unieke sleutel houdt dubbels weg.
- De ingebouwde server (plugin `ntfy`, Meldingen op je telefoon): wie dat aanzet, krijgt hier
  een server "builtin" met zijn onderwerp (bugfixronde 8/12 punt 16). Die wordt zonder HTTP
  gelezen (routers/ntfy.poll_local); sturen of wijzigen kan niet, weghalen wel.
- Minimumprioriteit per abonnement (punt 15, zoals in de ntfy-app): een bericht eronder komt
  binnen als gelezen (geen teller); de Android-app toont er geen melding voor.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events
from app.config import Settings
from app.db import get_engine
from app.media.providers.secrets import seal, unseal
from app.models import NtfyMessage, Setting

log = logging.getLogger("platform.ntfy_client")
KEY = "ntfy_client"
POLL_S = 60.0
TIMEOUT = 15.0
MAX_SERVERS = 10
MAX_SUBS = 50
KEEP_PER_SUB = 1000
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ClientError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- servers en abonnementen ------------------------------------------------------------------


async def _all(session: AsyncSession) -> tuple[Setting | None, dict[str, dict]]:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    # Een diepe kopie: een abonnement ter plekke wijzigen (dempen, minimumprioriteit, een nieuw
    # onderwerp) mag de geladen waarde niet raken, anders ziet SQLAlchemy geen verschil en
    # bewaart het niets (dempen bleef zo nooit bewaard)
    return row, {k: copy.deepcopy(v) for k, v in value.items() if isinstance(v, dict)}


async def _write(session: AsyncSession, row: Setting | None, everyone: dict) -> None:
    if row is None:
        session.add(Setting(key=KEY, value=everyone))
    else:
        row.value = everyone
    await session.commit()


async def mine(session: AsyncSession, user_id: uuid.UUID) -> dict[str, list[dict]]:
    _, everyone = await _all(session)
    me = everyone.get(str(user_id), {})
    return {"servers": list(me.get("servers") or []), "subs": list(me.get("subs") or [])}


def public_server(s: dict) -> dict:
    return {
        "id": s["id"],
        "name": s.get("name") or "",
        "url": s["url"],
        "username": s.get("username") or "",
        "auth": "token" if s.get("kind") == "token" else ("login" if s.get("secret") else "none"),
        "builtin": bool(s.get("builtin")),
    }


def min_priority(sub: dict) -> int:
    """De minimumprioriteit van een abonnement (1 = alles)."""
    try:
        value = int(sub.get("min_priority") or 1)
    except (TypeError, ValueError):
        return 1
    return value if 1 <= value <= 5 else 1


async def ensure_builtin(
    session: AsyncSession, user_id: uuid.UUID, origin: str, topic: str
) -> None:
    """De ingebouwde server met het onderwerp van deze gebruiker (Meldingen op je telefoon
    aanzetten of een nieuw geheim adres): bestaat hij al, dan krijgt zijn abonnement het nieuwe
    onderwerp (de berichten blijven)."""
    row, everyone = await _all(session)
    me = everyone.setdefault(str(user_id), {})
    servers = list(me.get("servers") or [])
    server = next((s for s in servers if s.get("builtin")), None)
    if server is None:
        server = {"id": uuid.uuid4().hex, "name": "Media", "username": "", "builtin": True}
        servers.insert(0, server)
    server["url"] = origin.rstrip("/")
    subs = list(me.get("subs") or [])
    mine = [s for s in subs if s["server_id"] == server["id"]]
    for sub in mine:
        sub["topic"] = topic
    if not mine:
        subs.insert(0, {"id": uuid.uuid4().hex, "server_id": server["id"], "topic": topic,
                        "name": "Platform"})  # fmt: skip
    me["servers"] = servers
    me["subs"] = subs
    await _write(session, row, everyone)


async def drop_builtin(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Meldingen op je telefoon uit: de ingebouwde server weg, met zijn berichten."""
    _, everyone = await _all(session)
    for server in (everyone.get(str(user_id)) or {}).get("servers") or []:
        if server.get("builtin"):
            await remove_server(session, user_id, server["id"])


async def save_server(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    data: dict[str, Any],
    server_id: str | None = None,
) -> dict:
    """Een server toevoegen of wijzigen. data: name, url, username, password, token. Een leeg
    wachtwoord en token bij wijzigen houdt het oude."""
    row, everyone = await _all(session)
    me = everyone.setdefault(str(user_id), {})
    servers = list(me.get("servers") or [])
    if server_id is None:
        if len(servers) >= MAX_SERVERS:
            raise ClientError("too_many")
        entry: dict[str, Any] = {"id": uuid.uuid4().hex}
        servers.append(entry)
    else:
        found = [s for s in servers if s["id"] == server_id]
        if not found:
            raise ClientError("not_found")
        if found[0].get("builtin"):
            raise ClientError("builtin")
        entry = found[0]
    entry["name"] = data.get("name") or ""
    entry["url"] = str(data["url"]).rstrip("/")
    entry["username"] = data.get("username") or ""
    if data.get("token"):
        entry["kind"] = "token"
        entry["secret"] = seal(settings, "ntfy:" + entry["id"], data["token"])
    elif data.get("password"):
        entry["kind"] = "login"
        entry["secret"] = seal(settings, "ntfy:" + entry["id"], data["password"])
    elif not entry["username"] and entry.get("kind") == "login":
        entry.pop("kind", None)
        entry.pop("secret", None)
    me["servers"] = servers
    await _write(session, row, everyone)
    return entry


async def remove_server(session: AsyncSession, user_id: uuid.UUID, server_id: str) -> None:
    row, everyone = await _all(session)
    me = everyone.get(str(user_id), {})
    servers = [s for s in me.get("servers") or [] if s["id"] != server_id]
    if row is None or len(servers) == len(me.get("servers") or []):
        raise ClientError("not_found")
    gone = [s["id"] for s in me.get("subs") or [] if s["server_id"] == server_id]
    me["servers"] = servers
    me["subs"] = [s for s in me.get("subs") or [] if s["server_id"] != server_id]
    await _write(session, row, everyone)
    await _forget(session, user_id, gone)


async def add_sub(
    session: AsyncSession,
    user_id: uuid.UUID,
    server_id: str,
    topic: str,
    name: str = "",
    min_prio: int = 1,
) -> dict:
    if not TOPIC.match(topic):
        raise ClientError("topic")
    row, everyone = await _all(session)
    me = everyone.setdefault(str(user_id), {})
    server = next((s for s in me.get("servers") or [] if s["id"] == server_id), None)
    if server is None:
        raise ClientError("not_found")
    if server.get("builtin"):
        raise ClientError("builtin")
    subs = list(me.get("subs") or [])
    if any(s["server_id"] == server_id and s["topic"] == topic for s in subs):
        raise ClientError("exists")
    if len(subs) >= MAX_SUBS:
        raise ClientError("too_many")
    entry: dict[str, Any] = {"id": uuid.uuid4().hex, "server_id": server_id, "topic": topic,
                             "name": name}  # fmt: skip
    if min_prio > 1:
        entry["min_priority"] = min_prio
    subs.append(entry)
    me["subs"] = subs
    await _write(session, row, everyone)
    return entry


async def update_sub(
    session: AsyncSession, user_id: uuid.UUID, sub_id: str, changes: dict[str, Any]
) -> dict:
    row, everyone = await _all(session)
    me = everyone.get(str(user_id), {})
    for s in me.get("subs") or []:
        if s["id"] == sub_id:
            s.update({k: v for k, v in changes.items() if k in ("name", "muted", "min_priority")})
            await _write(session, row, everyone)
            return s
    raise ClientError("not_found")


async def remove_sub(session: AsyncSession, user_id: uuid.UUID, sub_id: str) -> None:
    row, everyone = await _all(session)
    me = everyone.get(str(user_id), {})
    subs = [s for s in me.get("subs") or [] if s["id"] != sub_id]
    if row is None or len(subs) == len(me.get("subs") or []):
        raise ClientError("not_found")
    me["subs"] = subs
    await _write(session, row, everyone)
    await _forget(session, user_id, [sub_id])


async def _forget(session: AsyncSession, user_id: uuid.UUID, sub_ids: list[str]) -> None:
    if sub_ids:
        await session.execute(
            NtfyMessage.__table__.delete().where(  # type: ignore[attr-defined]
                NtfyMessage.user_id == user_id, NtfyMessage.sub_id.in_(sub_ids)
            )
        )
        await session.commit()


# --- de ntfy-server -----------------------------------------------------------------------------


def _headers(settings: Settings, server: dict) -> dict[str, str]:
    secret = unseal(settings, "ntfy:" + server["id"], server.get("secret"))
    if not secret:
        return {}
    if server.get("kind") == "token":
        return {"Authorization": f"Bearer {secret}"}
    raw = f"{server.get('username') or ''}:{secret}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


def parse(line: str) -> dict[str, Any] | None:
    """Eén regel van /json: alleen een bericht (event "message"), anders None."""
    import json

    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("event") != "message" or not data.get("id"):
        return None
    return data


async def fetch(settings: Settings, server: dict, topic: str, since: str) -> list[dict]:
    """De berichten van een topic sinds `since` (een id van de server, of "all")."""
    if server.get("builtin"):
        from app.routers import ntfy as built_in

        try:
            return await built_in.poll_local(settings, topic, since, server["url"])
        except LookupError as e:  # Meldingen op je telefoon staat uit of kreeg een nieuw adres
            raise ClientError("not_found") from e
    url = f"{server['url']}/{topic}/json"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(
                url, params={"poll": "1", "since": since}, headers=_headers(settings, server)
            )
    except httpx.HTTPError as e:
        raise ClientError("unreachable") from e
    if r.status_code in (401, 403):
        raise ClientError("auth")
    if r.status_code >= 400:
        raise ClientError("server")
    return [m for line in r.text.splitlines() if (m := parse(line))]


async def check(server: dict) -> None:
    """Is de server bereikbaar? (/v1/health; de login test pas het eerste topic.)"""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(f"{server['url']}/v1/health")
    except httpx.HTTPError as e:
        raise ClientError("unreachable") from e
    if r.status_code >= 500:
        raise ClientError("server")


async def publish(settings: Settings, server: dict, topic: str, body: dict[str, Any]) -> None:
    if server.get("builtin"):
        raise ClientError("builtin")
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(
                server["url"], json={"topic": topic, **body}, headers=_headers(settings, server)
            )
    except httpx.HTTPError as e:
        raise ClientError("unreachable") from e
    if r.status_code in (401, 403):
        raise ClientError("auth")
    if r.status_code >= 400:
        raise ClientError("server")


async def _since(session: AsyncSession, user_id: uuid.UUID, sub_id: str) -> str:
    last = await session.scalar(
        select(NtfyMessage.server_id)
        .where(NtfyMessage.user_id == user_id, NtfyMessage.sub_id == sub_id)
        .order_by(NtfyMessage.at.desc())
        .limit(1)
    )
    return last or "all"


async def refresh_user(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID
) -> dict[str, Any]:
    """Alle abonnementen van een gebruiker ophalen. {new, errors: {sub_id: code}}."""
    state = await mine(session, user_id)
    servers = {s["id"]: s for s in state["servers"]}
    new = 0
    errors: dict[str, str] = {}
    for sub in state["subs"]:
        server = servers.get(sub["server_id"])
        if server is None:
            continue
        since = await _since(session, user_id, sub["id"])
        await session.commit()
        try:
            found = await fetch(settings, server, sub["topic"], since)
        except ClientError as e:
            errors[sub["id"]] = e.code
            continue
        new += await _store(session, user_id, sub, found)
    if new:
        events.publish([user_id], "ntfy-client", {"new": new})
    return {"new": new, "errors": errors}


async def _store(session: AsyncSession, user_id: uuid.UUID, sub: dict, found: list[dict]) -> int:
    new = 0
    for m in found:
        exists = await session.scalar(
            select(NtfyMessage.id).where(
                NtfyMessage.user_id == user_id,
                NtfyMessage.sub_id == sub["id"],
                NtfyMessage.server_id == str(m["id"])[:64],
            )
        )
        if exists is not None:
            continue
        tags = m.get("tags") if isinstance(m.get("tags"), list) else []
        session.add(
            NtfyMessage(
                user_id=user_id,
                sub_id=sub["id"],
                server_id=str(m["id"])[:64],
                topic=sub["topic"],
                at=datetime.fromtimestamp(int(m.get("time") or 0), UTC),
                title=(str(m["title"])[:500] if m.get("title") else None),
                message=str(m.get("message") or ""),
                priority=int(m.get("priority") or 3),
                tags=[str(t)[:64] for t in tags[:20]],
                click=(str(m["click"])[:1000] if m.get("click") else None),
                # Gedempt of onder de minimumprioriteit: binnen als gelezen (geen teller)
                read_at=(
                    datetime.now(UTC)
                    if sub.get("muted") or int(m.get("priority") or 3) < min_priority(sub)
                    else None
                ),
            )
        )
        try:
            await session.commit()
            new += 1
        except IntegrityError:  # een andere node was net eerder
            await session.rollback()
    if new:
        await _trim(session, user_id, sub["id"])
    return new


async def _trim(session: AsyncSession, user_id: uuid.UUID, sub_id: str) -> None:
    cutoff = await session.scalar(
        select(NtfyMessage.at)
        .where(NtfyMessage.user_id == user_id, NtfyMessage.sub_id == sub_id)
        .order_by(NtfyMessage.at.desc())
        .offset(KEEP_PER_SUB)
        .limit(1)
    )
    if cutoff is not None:
        await session.execute(
            NtfyMessage.__table__.delete().where(  # type: ignore[attr-defined]
                NtfyMessage.user_id == user_id,
                NtfyMessage.sub_id == sub_id,
                NtfyMessage.at <= cutoff,
            )
        )
        await session.commit()


async def unread(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    rows = await session.execute(
        select(NtfyMessage.sub_id, func.count())
        .where(NtfyMessage.user_id == user_id, NtfyMessage.read_at.is_(None))
        .group_by(NtfyMessage.sub_id)
    )
    return {sub_id: int(n) for sub_id, n in rows.all()}


# --- op de achtergrond -------------------------------------------------------------------------


async def loop(settings: Settings) -> None:
    """De taak van de plugin: elke POLL_S seconden alle abonnementen van iedereen ophalen."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    await asyncio.sleep(10)  # niet meteen bij de start (of het aanzetten) van de plugin
    while True:
        try:
            async with maker() as session:
                _, everyone = await _all(session)
                await session.commit()
                for user_id, me in everyone.items():
                    if me.get("subs"):
                        await refresh_user(session, settings, uuid.UUID(user_id))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("ntfy-client: ophalen mislukt")
        await asyncio.sleep(POLL_S)
