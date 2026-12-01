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
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text

from app.config import Settings
from app.db import get_engine

log = logging.getLogger("platform.singleton")


def key_of(name: str) -> int:
    """Een vaste 64-bits sleutel voor de naam (bigint van PostgreSQL)."""
    return int.from_bytes(
        hashlib.sha256(f"platform:{name}".encode()).digest()[:8], "big", signed=True
    )


@asynccontextmanager
async def once(settings: Settings, name: str) -> AsyncIterator[bool]:
    """True: deze ronde is van jou (houd hem binnen het blok); False: een andere node is bezig."""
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
