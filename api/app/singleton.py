"""Achtergrondwerk op één node (BACKLOG punt 45): een ronde die maar op één plek tegelijk mag
lopen, zoals het verversen van agenda-abonnementen of de herinneringen.

In het cluster draait de app op elke node en heeft elke node dezelfde lussen. Voor werk met een
job-rij regelt de rij dat (één node neemt de rij). Voor lussen zonder rij doet `once` het: op
PostgreSQL een advisory lock (pg_try_advisory_lock) op een eigen verbinding, zolang de ronde
duurt. Wie hem niet krijgt, slaat de ronde over; de volgende ronde probeert hij opnieuw. Valt de
node met het slot weg, dan sluit PostgreSQL de verbinding en is het slot vrij. Op SQLite (één
node, één proces) is elke ronde van jezelf.

    async with singleton.once(settings, "agenda-abonnementen") as mine:
        if not mine:
            return 0
        ...

Wie het laatst draaide (BACKLOG punt 55): na elke ronde die van jou was, schrijft `once` in de
tabel setting (sleutel `achtergrond:<naam>`) welke node, wanneer, hoe lang en of het lukte.
GET /api/v1/admin/background toont dat op /beheer, zodat je ziet dat het slot werkt: één
node per ronde, en na een uitval neemt een andere het over.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import get_engine
from app.models import Setting

PREFIX = "achtergrond:"

log = logging.getLogger("platform.singleton")


def key_of(name: str) -> int:
    """Een vaste 64-bits sleutel voor de naam (bigint van PostgreSQL)."""
    return int.from_bytes(
        hashlib.sha256(f"platform:{name}".encode()).digest()[:8], "big", signed=True
    )


@asynccontextmanager
async def once(settings: Settings, name: str) -> AsyncIterator[bool]:
    """True: deze ronde is van jou (houd hem binnen het blok); False: een andere node is bezig."""
    async with _lock(settings, name) as mine:
        if not mine:
            yield False
            return
        started, t0 = datetime.now(UTC), time.monotonic()
        error: str | None = None
        try:
            yield True
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            await _record(settings, name, started, time.monotonic() - t0, error)


async def _record(
    settings: Settings, name: str, started: datetime, seconds: float, error: str | None
) -> None:
    """Wie de ronde draaide; een fout hier breekt de ronde nooit."""
    try:
        value = {
            "node": settings.node_name,
            "started_at": started.isoformat(),
            "seconds": round(seconds, 3),
            "error": error,
        }
        async with AsyncSession(get_engine(settings)) as session:
            row = await session.get(Setting, (PREFIX + name)[:64])
            if row is None:
                session.add(Setting(key=(PREFIX + name)[:64], value=value))
            else:
                row.value = value
            await session.commit()
    except Exception:  # noqa: BLE001
        log.warning("%s: niet bijgehouden wie de ronde draaide", name, exc_info=True)


@asynccontextmanager
async def _lock(settings: Settings, name: str) -> AsyncIterator[bool]:
    engine = get_engine(settings)
    if engine.dialect.name != "postgresql":
        yield True
        return
    key = key_of(name)
    async with engine.connect() as conn:
        got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}))
        await conn.commit()
        if not got:
            log.debug("%s: een andere node is bezig", name)
        try:
            yield got
        finally:
            if got:
                try:
                    await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                    await conn.commit()
                except Exception:  # noqa: BLE001 - de verbinding sluit, en dan is het slot ook vrij
                    log.warning("%s: slot niet netjes vrijgegeven", name)
