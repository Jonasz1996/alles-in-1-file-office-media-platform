"""De achtergrondtaak van de plugin `overdracht` (docs/overdracht.md, routers/overdracht.py):
elke minuut de overdrachten die verlopen of op zijn dichtzetten. Dicht = ended_at gezet, de
uploadlink van een ontvangstlink verloopt meteen, en met "bestanden weg na afloop" gaat de map
naar de prullenbak (daar blijft hij tot de prullenbak geleegd wordt). Het log blijft bij de
overdracht tot de eigenaar hem verwijdert."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify
from app.config import Settings
from app.db import get_engine
from app.models import Node, Share, Transfer
from app.routers import files as files_router

log = logging.getLogger("platform.overdracht")
EVERY_S = 60
REMIND_BEFORE = timedelta(days=1)


async def close_ended(session: AsyncSession, now: datetime | None = None) -> int:
    """Zet wat verlopen of op is dicht; geeft het aantal terug."""
    now = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(Transfer).where(
                Transfer.ended_at.is_(None),
                or_(
                    Transfer.expires_at <= now,
                    (Transfer.kind == "send")
                    & Transfer.max_downloads.is_not(None)
                    & (Transfer.downloads >= Transfer.max_downloads),
                ),
            )
        )
    ).all()
    trashed: list[Node] = []
    for t in rows:
        t.ended_at = now
        if t.share_id is not None:
            share = await session.get(Share, t.share_id)
            if share is not None:
                share.expires_at = now
        if t.delete_files and t.folder_id is not None:
            folder = await session.get(Node, t.folder_id)
            if folder is not None and folder.deleted_at is None and folder.parent_id is not None:
                folder.deleted_at = now
                trashed.append(folder)
    await session.commit()
    for folder in trashed:
        await files_router.notify(session, folder, "node.deleted")
    for t in rows:
        events.publish([t.owner_id], "overdracht", {"id": str(t.id)})
        if t.notify:
            await _notify(session, t, "ended")
    return len(rows)


async def _notify(session: AsyncSession, t: Transfer, event: str) -> None:
    await notify.add(
        session,
        [t.owner_id],
        "transfer",
        {"title": t.title, "event": event, "name": ""},
        link=f"/overdracht/{t.id}",
    )


async def remind(session: AsyncSession, now: datetime | None = None) -> int:
    """Een melding aan de eigenaar als een open overdracht binnen een dag verloopt (eenmalig, en
    alleen als hij langer dan twee dagen liep: een link van één dag hoeft dat niet)."""
    now = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(Transfer).where(
                Transfer.ended_at.is_(None),
                Transfer.reminded_at.is_(None),
                Transfer.expires_at.is_not(None),
                Transfer.expires_at > now,
                Transfer.expires_at <= now + REMIND_BEFORE,
            )
        )
    ).all()
    told = 0
    for t in rows:
        t.reminded_at = now
        created = t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=UTC)
        expires = t.expires_at if t.expires_at.tzinfo else t.expires_at.replace(tzinfo=UTC)  # type: ignore[union-attr]
        if expires - created > 2 * REMIND_BEFORE:
            await _notify(session, t, "expiring")
            told += 1
    await session.commit()
    return told


async def loop(settings: Settings) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    await asyncio.sleep(5)
    while True:
        try:
            async with maker() as session:
                closed = await close_ended(session)
                await remind(session)
                if closed:
                    log.info("overdracht: %d dichtgezet", closed)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("overdracht: opruimen mislukt")
        await asyncio.sleep(EVERY_S)
