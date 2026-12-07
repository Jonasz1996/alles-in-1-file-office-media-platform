"""Herinneringen bij taken (plugin taken): een melding (bel, en via de plugins ntfy en mail op
de telefoon of in de mail) als een herinnering (VALARM) van een open taak aan de beurt is.

Wat telt: elke VALARM van de VTODO, met een vaste tijd of tegenover de vervaldag of het begin
(app/taken/vtodo.alarm_times); een dag zonder tijd telt vanaf 9 uur. Zo gaan ook de
herinneringen die Tasks.org of Thunderbird zette.

Wie: wie de taak toegewezen kreeg; anders de eigenaar van de lijst en iedereen met wie ze
gedeeld is (zoals bij afspraken, app/reminders.recipients).

Eén keer: dav_object.reminded_for houdt de tijd van de laatste herinnering bij die ging (bij een
afspraak doet app/reminders dat voor VEVENT; dit is alleen VTODO). Een voorwaardelijke UPDATE
zorgt dat ook een cluster met drie nodes er maar één stuurt. Wat al langer dan `GRACE` voorbij
is (de server lag stil), gaat niet meer.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import not_, or_, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import notify, reminders
from app.config import Settings
from app.db import get_engine
from app.models import DavCollection, DavObject
from app.taken import store, vtodo

log = logging.getLogger("platform.taken")

CHECK_EVERY_S = 60.0
GRACE = timedelta(minutes=10)
MAX_ROWS = 5000


async def run_once(settings: Settings, now: datetime | None = None) -> int:
    """Eén ronde: stuurt de herinneringen die nu aan de beurt zijn. Geeft hoeveel."""
    from app import singleton

    async with singleton.once(settings, "taken-herinneringen") as mine:
        if not mine:
            return 0
        return await _run(settings, now or datetime.now(UTC))


async def _run(settings: Settings, now: datetime) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    sent = 0
    async with maker() as session:
        rows = (
            await session.execute(
                select(DavObject, DavCollection)
                .join(DavCollection, DavCollection.id == DavObject.collection_id)
                .where(
                    DavCollection.kind == "calendar",
                    DavObject.component == "VTODO",
                    DavObject.deleted.is_(False),
                    DavObject.data.contains("VALARM"),
                    not_(DavObject.data.contains("STATUS:COMPLETED")),
                )
                .limit(MAX_ROWS)
            )
        ).all()
        for o, c in rows:
            todo = store.parsed(o, settings.timezone)
            if todo is None or todo.done:
                continue
            done_for = reminders.aware(o.reminded_for) if o.reminded_for is not None else None
            due = [
                t.replace(microsecond=0)
                for t in vtodo.alarm_times(todo, settings.timezone)
                if now - GRACE < t <= now
            ]
            if not due or due[-1] == done_for:
                continue
            at = due[-1]
            claimed = await session.execute(
                update(DavObject)
                .where(
                    DavObject.id == o.id,
                    or_(DavObject.reminded_for.is_(None), DavObject.reminded_for != at),
                )
                .values(reminded_for=at)
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            if claimed.rowcount != 1:
                continue  # een andere node was eerst
            users: list[uuid.UUID] = []
            if todo.assignee:
                try:
                    users = [uuid.UUID(todo.assignee)]
                except ValueError:
                    users = []
            if not users:
                users = await reminders.recipients(session, c)
            # De tijd in de zone van het platform: zo toont ook de pushmelding de klok van hier
            local = at.astimezone(store.zone(settings)).isoformat()
            params = {"title": todo.title, "at": local, "calendar": c.name}
            await notify.add(session, users, "reminder", params, f"/taken/{c.id}/{o.id}")
            sent += 1
    return sent


async def loop(settings: Settings) -> None:
    await asyncio.sleep(15)
    while True:
        try:
            await run_once(settings)
        except Exception:  # noqa: BLE001
            log.exception("Herinneringen bij taken sturen mislukt")
        await asyncio.sleep(CHECK_EVERY_S)
