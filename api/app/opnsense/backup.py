"""Versies van de config van OPNsense nemen en bewaren (plugin opnsense, docs/opnsense.md).

- `take`: de config ophalen (client.download), nakijken (config.info) en bewaren. Dezelfde XML als
  een versie die er al is (zelfde sha256) = geen nieuwe versie: OPNsense zet bij elke wijziging een
  nieuwe <revision><time>, dus een andere sha256 is echt een andere config.
- `keep`: per keer opruimen tot de nieuwste `keep` versies (instelling); vastgezette versies
  tellen niet mee en blijven altijd.
- De taak (`loop`): om de `interval_hours` uur (instelling; 0 = alleen met de hand), na een fout
  na RETRY opnieuw. Eén node tegelijk (singleton). De stand staat in setting "opnsense_state"
  (laatste poging, laatste gelukte, fout); bij de eerste fout van een reeks krijgen de
  beheerders een melding "backup" (failed) met een link naar /opnsense.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import OpnsenseBackup, Setting, User
from app.opnsense import client, config

log = logging.getLogger("platform.opnsense")

PLUGIN = "opnsense"
STATE = "opnsense_state"
ROUND_S = 300.0
RETRY = timedelta(hours=1)
KEEP_MIN, KEEP_MAX = 1, 1000
SOURCES = ("auto", "manual", "import")


def options(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return plugins.options_of(state, PLUGIN)


def keep_of(opts: dict[str, Any]) -> int:
    try:
        return max(KEEP_MIN, min(KEEP_MAX, int(opts.get("keep") or 60)))
    except (TypeError, ValueError):
        return 60


def hours_of(opts: dict[str, Any]) -> int:
    try:
        return max(0, min(24 * 31, int(opts.get("interval_hours") or 0)))
    except (TypeError, ValueError):
        return 0


def aware(at: datetime | None) -> datetime | None:
    if at is None:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def iso(at: datetime | None) -> str | None:
    at = aware(at)
    return at.isoformat() if at else None


# --- de stand ---------------------------------------------------------------------------------


async def read_state(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, STATE, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def write_state(session: AsyncSession, **changes: Any) -> dict[str, Any]:
    row = await session.get(Setting, STATE, populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    value.update(changes)
    if row is None:
        session.add(Setting(key=STATE, value=value))
    else:
        row.value = value
    await session.commit()
    return value


def due(state: dict[str, Any], hours: int, now: datetime) -> bool:
    if hours <= 0:
        return False
    last = state.get("last_run_at")
    if not last:
        return True
    try:
        at = aware(datetime.fromisoformat(str(last)))
    except ValueError:
        return True
    wait = RETRY if state.get("failures") else timedelta(hours=hours)
    return at is None or now - at >= min(wait, timedelta(hours=hours))


# --- bewaren ----------------------------------------------------------------------------------


async def store(
    session: AsyncSession,
    settings: Settings,
    data: bytes,
    info: config.Info,
    source: str,
    *,
    user_id: uuid.UUID | None = None,
    note: str = "",
    keep: int = 60,
) -> tuple[OpnsenseBackup, bool]:
    """Bewaart een (nagekeken) config. Geeft (versie, nieuw?)."""
    sha = hashlib.sha256(data).hexdigest()
    same = await session.scalar(select(OpnsenseBackup).where(OpnsenseBackup.sha256 == sha))
    if same is not None:
        return same, False
    row = OpnsenseBackup(
        id=uuid.uuid4(),
        created_at=datetime.now(UTC),
        created_by=user_id,
        source=source if source in SOURCES else "manual",
        hostname=info.hostname[:255],
        revision_time=info.revision_time,
        revision_at=info.revision_at,
        revision_user=info.revision_user,
        revision_desc=info.revision_desc,
        size=len(data),
        sha256=sha,
        note=note[:300],
        pinned=False,
    )
    row.content = config.seal(settings, row.id, data)
    session.add(row)
    await session.flush()
    await prune(session, keep)
    await session.commit()
    return row, True


async def prune(session: AsyncSession, keep: int) -> int:
    """Alles behalve de nieuwste `keep` niet-vastgezette versies weg."""
    old = list(
        await session.scalars(
            select(OpnsenseBackup.id)
            .where(OpnsenseBackup.pinned.is_(False))
            .order_by(OpnsenseBackup.created_at.desc(), OpnsenseBackup.id.desc())
            .offset(max(KEEP_MIN, keep))
        )
    )
    if old:
        await session.execute(delete(OpnsenseBackup).where(OpnsenseBackup.id.in_(old)))
    return len(old)


async def content(session: AsyncSession, settings: Settings, row: OpnsenseBackup) -> bytes:
    blob = await session.scalar(select(OpnsenseBackup.content).where(OpnsenseBackup.id == row.id))
    return config.unseal(settings, row.id, blob or b"")


async def count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(OpnsenseBackup)) or 0)


# --- een versie nemen -------------------------------------------------------------------------


async def take(
    session: AsyncSession,
    settings: Settings,
    opts: dict[str, Any],
    source: str,
    user_id: uuid.UUID | None = None,
) -> tuple[OpnsenseBackup, bool]:
    """Haalt de config op en bewaart ze; houdt de stand bij (ook bij een fout)."""
    now = datetime.now(UTC)
    try:
        data = await client.download(client.target(opts))
        try:
            info = await asyncio.to_thread(config.info, data)
        except config.ConfigError:
            raise client.OpnError(
                "opnsense_bad_response", "OPNsense gaf geen geldige config terug"
            ) from None
        row, new = await store(
            session, settings, data, info, source, user_id=user_id, keep=keep_of(opts)
        )
    except client.OpnError as e:
        await session.rollback()
        state = await read_state(session)
        failures = int(state.get("failures") or 0) + 1
        await write_state(
            session,
            last_run_at=now.isoformat(),
            last_error=e.message,
            last_error_code=e.code,
            failures=failures,
        )
        if source == "auto" and failures == 1:
            await _tell_failed(session, e.message)
        raise
    await write_state(
        session,
        last_run_at=now.isoformat(),
        last_ok_at=now.isoformat(),
        last_error=None,
        last_error_code=None,
        failures=0,
    )
    return row, new


async def _tell_failed(session: AsyncSession, reason: str) -> None:
    from app import notify

    admins = list(await session.scalars(select(User.id).where(User.role == "admin")))
    params = {"state": "failed", "where": "OPNsense", "reason": f"OPNsense: {reason}"[:200]}
    await notify.add(session, admins, "backup", params, "/opnsense")


# --- de geplande taak -------------------------------------------------------------------------


async def run_due(settings: Settings) -> bool:
    """Eén ronde: een versie nemen als het tijd is. True als er een poging was."""
    engine = get_engine(settings)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        state = await plugins.read(session, fresh=True)
        if not plugins.is_on(state, PLUGIN):
            return False
        opts = options(state)
        hours = hours_of(opts)
        if hours <= 0 or not client.target(opts).ready:
            return False
        if not due(await read_state(session), hours, datetime.now(UTC)):
            return False
    async with singleton.once(settings, "opnsense-backup") as mine:
        if not mine:
            return False
        async with AsyncSession(engine, expire_on_commit=False) as session:
            # Opnieuw kijken: een andere node kan net klaar zijn
            if not due(await read_state(session), hours, datetime.now(UTC)):
                return False
            try:
                await take(session, settings, opts, "auto")
            except client.OpnError as e:
                log.warning("opnsense: back-up mislukt (%s)", e.code)
    return True


async def loop(settings: Settings) -> None:
    """De taak van de plugin."""
    await asyncio.sleep(30)
    while True:
        try:
            await run_due(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("opnsense: ronde mislukt")
        await asyncio.sleep(ROUND_S)
