"""Toestellen, hun plekken en opdrachten (plugin toestel-zoeken, docs/toestel-zoeken.md).

- Aanmelden (`register`): de app meldt zich aan met de login van de gebruiker en krijgt een eigen
  sleutel voor dit toestel. Alleen de sha256 ervan staat in de database. Dezelfde installatie
  opnieuw aanmelden geeft een nieuwe sleutel; de oude werkt dan niet meer.
- Met die sleutel meldt het toestel zijn plek (`report`) en haalt het zijn opdrachten op
  (`take_pending`): wat het zo krijgt, staat daarna op "delivered". De sleutel blijft werken als
  de login van de app verloopt, zodat een toestel dat lang niet geopend werd te vinden blijft.
- Een nieuwe opdracht gaat ook meteen naar een open stroom van het toestel ("direct bereikbaar"
  in de app): `events.hub` met de id van het toestel als sleutel. Zo telt die stroom niet als een
  live verbinding van de gebruiker (gesprekken stuurt een push naar wie niet live is).
- Te laat: een opdracht die het toestel niet ophaalde, vervalt (expired). Laten rinkelen na een
  uur is niet meer wat je wou; nu zoeken mag een dag wachten.
- Opruimen (`loop`): plekken ouder dan `keep_days` (de nieuwste per toestel blijft altijd).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import events, plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import FindCommand, FindDevice, FindLocation, User

log = logging.getLogger("platform.toestel")

PLUGIN = "toestel-zoeken"
TOKEN_PREFIX = "tz_"
KINDS = ("ring", "stop", "locate")
REASONS = ("schedule", "locate", "app")
# Wat een toestel over een opdracht mag melden
DEVICE_STATUSES = ("busy", "done", "failed")
OPEN = ("pending", "delivered", "busy")
EXPIRE = {"ring": timedelta(hours=1), "stop": timedelta(hours=1), "locate": timedelta(hours=24)}
KEEP_DAYS_DEFAULT = 30
KEEP_DAYS_MAX = 3650
# Hoeveel plekken de kaart hooguit krijgt (een route van een dag om de 15 minuten is er 96)
MAX_POINTS = 2000
ROUND_S = 3600.0
# Een tijd van het toestel die zoveel in de toekomst ligt, is een verkeerde klok
CLOCK_SLACK = timedelta(minutes=5)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def bearer(header: str | None) -> str | None:
    """De sleutel uit "Authorization: Bearer tz_...", of None."""
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value.startswith(TOKEN_PREFIX) or len(value) > 200:
        return None
    return value


async def device_for(session: AsyncSession, token: str | None) -> FindDevice | None:
    """Het toestel van deze sleutel, als het aan staat en zijn gebruiker niet geblokkeerd is."""
    if not token:
        return None
    return await session.scalar(
        select(FindDevice)
        .join(User, User.id == FindDevice.user_id)
        .where(FindDevice.token_hash == hash_token(token), User.disabled_at.is_(None))
    )


def clean_name(text: str | None, fallback: str = "") -> str:
    name = " ".join((text or "").split())[:80]
    return name or fallback


async def register(
    session: AsyncSession,
    user_id: uuid.UUID,
    install_id: str,
    *,
    name: str,
    model: str = "",
    os: str = "",
    app_version: str = "",
) -> tuple[FindDevice, str, bool]:
    """(toestel, sleutel, nieuw). Een bestaande installatie houdt haar naam (die kan op het web
    gewijzigd zijn) en krijgt een nieuwe sleutel. De aanroeper commit."""
    token = new_token()
    device = await session.scalar(
        select(FindDevice).where(FindDevice.user_id == user_id, FindDevice.install_id == install_id)
    )
    created = device is None
    if device is None:
        device = FindDevice(
            user_id=user_id,
            install_id=install_id,
            name=clean_name(name, "Toestel"),
        )
        session.add(device)
    device.model = model[:120]
    device.os = os[:40]
    device.app_version = app_version[:20]
    device.token_hash = hash_token(token)
    device.problem = ""
    device.last_seen_at = datetime.now(UTC)
    await session.flush()
    return device, token, created


def _clamp_at(at: datetime | None, now: datetime) -> datetime:
    if at is None:
        return now
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return now if at > now + CLOCK_SLACK else at


async def report(
    session: AsyncSession, device: FindDevice, data: dict[str, Any], now: datetime | None = None
) -> FindLocation | None:
    """Een melding van het toestel: de stand (batterij, netwerk, ...) en, als die erbij is, een
    plek. De aanroeper commit."""
    now = now or datetime.now(UTC)
    device.last_seen_at = now
    for key in ("battery", "charging", "interval_min"):
        if data.get(key) is not None:
            setattr(device, key, data[key])
    if data.get("direct") is not None:
        device.direct = bool(data["direct"])
    if data.get("network") is not None:
        device.network = str(data["network"])[:20]
    if data.get("app_version"):
        device.app_version = str(data["app_version"])[:20]
    device.problem = str(data.get("problem") or "")[:40]
    if data.get("lat") is None or data.get("lon") is None:
        return None
    reason = data.get("reason") or "schedule"
    location = FindLocation(
        device_id=device.id,
        at=_clamp_at(data.get("at"), now),
        received_at=now,
        lat=float(data["lat"]),
        lon=float(data["lon"]),
        accuracy=data.get("accuracy"),
        altitude=data.get("altitude"),
        speed=data.get("speed"),
        bearing=data.get("bearing"),
        provider=str(data.get("provider") or "")[:20],
        battery=data.get("battery"),
        reason=reason if reason in REASONS else "schedule",
    )
    session.add(location)
    return location


def stale(command: FindCommand, now: datetime) -> bool:
    created = command.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    return now - created > EXPIRE.get(command.kind, timedelta(hours=1))


async def take_pending(
    session: AsyncSession, device_id: uuid.UUID, now: datetime | None = None
) -> list[FindCommand]:
    """De opdrachten die het toestel nog niet kreeg, oudste eerst; ze staan daarna op
    "delivered". Te late vervallen. De aanroeper commit."""
    now = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(FindCommand)
            .where(FindCommand.device_id == device_id, FindCommand.status == "pending")
            .order_by(FindCommand.created_at)
        )
    ).all()
    out: list[FindCommand] = []
    for command in rows:
        if stale(command, now):
            command.status = "expired"
            command.done_at = now
            continue
        command.status = "delivered"
        command.delivered_at = now
        out.append(command)
    return out


async def create_command(
    session: AsyncSession,
    device: FindDevice,
    kind: str,
    *,
    message: str = "",
    user_id: uuid.UUID | None = None,
) -> FindCommand:
    """Een nieuwe opdracht. Stoppen laat een rinkelopdracht die nog niet opgehaald werd
    vervallen (dan hoeft ze niet eerst te rinkelen). De aanroeper commit en roept daarna
    `wake` aan."""
    now = datetime.now(UTC)
    if kind == "stop":
        await session.execute(
            update(FindCommand)
            .where(
                FindCommand.device_id == device.id,
                FindCommand.kind == "ring",
                FindCommand.status == "pending",
            )
            .values(status="expired", done_at=now)
        )
    command = FindCommand(
        device_id=device.id,
        kind=kind,
        message=" ".join(message.split())[:300] if kind == "ring" else "",
        created_by=user_id,
        created_at=now,
        status="pending",
    )
    session.add(command)
    await session.flush()
    return command


def wake(device_id: uuid.UUID) -> None:
    """Een open stroom van het toestel laten weten dat er iets klaarstaat (na de commit)."""
    events.hub.publish([device_id], "opdracht", {})


def disconnect(device_id: uuid.UUID) -> None:
    """Een open stroom laten stoppen: het toestel is verwijderd of uitgezet."""
    events.hub.publish([device_id], "uit", {})


def online(device_id: uuid.UUID) -> bool:
    """Heeft het toestel nu een open stroom (in dit proces)?"""
    return events.hub.listeners(device_id) > 0


def changed(user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    """De pagina Toestel zoeken van de gebruiker opnieuw laten laden (na de commit)."""
    events.publish([user_id], "toestel", {"device_id": str(device_id)})


def command_out(command: FindCommand) -> dict[str, Any]:
    """Zoals het toestel een opdracht krijgt."""
    return {
        "id": str(command.id),
        "kind": command.kind,
        "message": command.message,
        "created_at": command.created_at.isoformat(),
    }


def keep_days(options: dict[str, Any]) -> int:
    try:
        days = int(options.get("keep_days", KEEP_DAYS_DEFAULT))
    except (TypeError, ValueError):
        return KEEP_DAYS_DEFAULT
    return max(0, min(days, KEEP_DAYS_MAX))


async def prune(session: AsyncSession, days: int, now: datetime | None = None) -> int:
    """Plekken ouder dan `days` dagen weg (0 = alles houden), behalve de nieuwste per toestel;
    open opdrachten die te laat zijn → expired. Het aantal weggehaalde plekken."""
    now = now or datetime.now(UTC)
    removed = 0
    if days > 0:
        cutoff = now - timedelta(days=days)
        ids: Iterable[uuid.UUID] = (await session.scalars(select(FindDevice.id))).all()
        for device_id in ids:
            newest = await session.scalar(
                select(FindLocation.id)
                .where(FindLocation.device_id == device_id)
                .order_by(FindLocation.at.desc())
                .limit(1)
            )
            if newest is None:
                continue
            result = await session.execute(
                delete(FindLocation).where(
                    FindLocation.device_id == device_id,
                    FindLocation.received_at < cutoff,
                    FindLocation.id != newest,
                )
            )
            removed += result.rowcount or 0
    rows = (await session.scalars(select(FindCommand).where(FindCommand.status == "pending"))).all()
    for command in rows:
        if stale(command, now):
            command.status = "expired"
            command.done_at = now
    # Een toestel dat na een dag nog niets van een opdracht zei (crash, geen netwerk meer)
    await session.execute(
        update(FindCommand)
        .where(
            FindCommand.status.in_(("delivered", "busy")),
            FindCommand.delivered_at < now - timedelta(days=1),
        )
        .values(status="expired", done_at=now)
    )
    return removed


async def run_once(settings: Settings) -> bool:
    engine = get_engine(settings)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        state = await plugins.read(session, fresh=True)
        if not plugins.is_on(state, PLUGIN):
            return False
        days = keep_days(plugins.options_of(state, PLUGIN))
    async with singleton.once(settings, "toestel-opruimen") as mine:
        if not mine:
            return False
        async with AsyncSession(engine, expire_on_commit=False) as session:
            removed = await prune(session, days)
            await session.commit()
        if removed:
            log.info("toestel zoeken: %d oude plekken opgeruimd", removed)
    return True


async def loop(settings: Settings) -> None:
    """De taak van de plugin: elk uur opruimen."""
    await asyncio.sleep(60)
    while True:
        try:
            await run_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("toestel zoeken: opruimen mislukt")
        await asyncio.sleep(ROUND_S)
