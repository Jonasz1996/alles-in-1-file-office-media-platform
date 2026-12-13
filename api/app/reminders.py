"""Herinneringen bij afspraken (BACKLOG punt 37): een melding in het belletje voor een afspraak
begint.

Wanneer: de vroegste VALARM met een TRIGGER voor het begin (bv. TRIGGER:-PT30M, of een vaste
tijd), anders `DEFAULT_LEAD` (een kwartier). Een afspraak voor de hele dag of een abonnement
geeft alleen een herinnering als er een VALARM in staat. Een herhalende afspraak (RRULE) krijgt
er één voor elke keer (BACKLOG punt 47, app/recur.py). Een VALARM verder dan `MAX_LEAD` vooruit
telt als `MAX_LEAD`.

Wie: de eigenaar van de agenda en iedereen met wie hij gedeeld is (zelf of via een groep,
lezen of bewerken).

Eén keer: dav_object.reminded_for houdt het begin bij waarvoor de herinnering al ging. Schuift
de afspraak op, dan komt er een nieuwe. Bij een herhalende afspraak is dat het begin van de
laatste keer waarvoor ze ging; de volgende keer ligt later en krijgt er dus weer een. Het zetten
gebeurt met een voorwaardelijke UPDATE en alleen wie die rij echt wijzigde, stuurt de melding:
zo stuurt ook een cluster met drie nodes er maar één. Wat al langer dan `GRACE` begonnen is (de
server lag stil), krijgt er geen meer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import ical, notify, recur
from app.config import Settings
from app.db import get_engine
from app.models import DavCollection, DavObject, DavShare, GroupMember

log = logging.getLogger("platform.agenda")

DEFAULT_LEAD = timedelta(minutes=15)
MAX_LEAD = timedelta(days=1)
GRACE = timedelta(minutes=5)
CHECK_EVERY_S = 60.0
ALL_DAY = re.compile(r"^DTSTART(;[^:\r\n]*VALUE=DATE[;:]|[^:\r\n]*:\d{8}\s*$)", re.M)


def aware(at: datetime) -> datetime:
    """SQLite geeft een tijd zonder zone terug; hier is alles UTC."""
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def lead_of(data: str, starts_at: datetime) -> timedelta | None:
    """Hoe lang voor het begin de herinnering gaat: de vroegste VALARM van de VEVENT, of None
    als er geen bruikbare is."""
    leads: list[timedelta] = []
    in_alarm = False
    for line in ical.unfold(data):
        upper = line.upper()
        if upper.startswith("BEGIN:VALARM"):
            in_alarm = True
        elif upper.startswith("END:VALARM"):
            in_alarm = False
        elif in_alarm and upper.startswith("TRIGGER"):
            _, params, value = ical.split(line)
            if params.get("RELATED", "START").upper() == "END":
                continue
            if params.get("VALUE", "").upper() == "DATE-TIME":
                at = ical.when(value, params)
                if at is not None:
                    leads.append(starts_at - at)
                continue
            d = ical.duration(value)
            if d is not None:
                leads.append(-d)
    if not leads:
        return None
    return min(max(max(leads), timedelta(0)), MAX_LEAD)


def remind_at(o: DavObject, subscription: bool, starts: datetime | None = None) -> datetime | None:
    """Wanneer de herinnering voor o gaat (voor de keer die om `starts` begint, standaard de
    eerste), of None als hij er geen krijgt."""
    if o.starts_at is None or o.component != "VEVENT":
        return None
    if starts is None:
        if recur.repeats(o.data):
            return None
        starts = aware(o.starts_at)
    lead = lead_of(o.data, starts)
    if lead is None:
        if subscription or ALL_DAY.search(o.data):
            return None
        lead = DEFAULT_LEAD
    return starts - lead


async def recipients(session: AsyncSession, c: DavCollection) -> list[uuid.UUID]:
    """De eigenaar en iedereen met wie de agenda gedeeld is (zelf of via een groep)."""
    users = list(
        await session.scalars(
            select(DavShare.grantee_id).where(
                DavShare.collection_id == c.id, DavShare.grantee_id.is_not(None)
            )
        )
    )
    users += list(
        await session.scalars(
            select(GroupMember.user_id)
            .join(DavShare, DavShare.group_id == GroupMember.group_id)
            .where(DavShare.collection_id == c.id)
        )
    )
    return list(dict.fromkeys([c.owner_id, *(u for u in users if u is not None)]))


async def run_once(settings: Settings, now: datetime | None = None) -> int:
    """Eén ronde: stuurt de herinneringen die nu aan de beurt zijn. Geeft hoeveel. In het cluster
    op één node tegelijk (app.singleton, BACKLOG punt 45); reminded_for houdt het daarnaast
    bij één melding per afspraak."""
    from app import singleton

    async with singleton.once(settings, "agenda-herinneringen") as mine:
        if not mine:
            return 0
        return await _run_once(settings, now or datetime.now(UTC))


DEDUP = timedelta(hours=12)


async def _already(session: AsyncSession, users: list[uuid.UUID], params: dict) -> set[uuid.UUID]:
    """Wie dezelfde herinnering (titel + tijd) al kreeg. Testronde 13/12: de afvalkalender gaf
    twee identieke pushmeldingen om 18:00 (dezelfde ophaling in twee agenda's of abonnementen)."""
    from app.models import Notification

    rows = await session.execute(
        select(Notification.user_id, Notification.params).where(
            Notification.kind == "reminder",
            Notification.user_id.in_(users),
            Notification.at > datetime.now(UTC) - DEDUP,
        )
    )
    return {
        uid
        for uid, p in rows.all()
        if isinstance(p, dict)
        and p.get("title") == params["title"]
        and (p.get("day") or p.get("at")) == (params.get("day") or params["at"])
    }


async def _send(session: AsyncSession, o: DavObject, c: DavCollection, at: datetime) -> None:
    params: dict = {
        "title": o.summary or "",
        "at": aware(at).astimezone(UTC).isoformat(),
        "calendar": c.name,
    }
    if ALL_DAY.search(o.data or ""):
        # Een afspraak voor de hele dag (bv. een ophaling): alleen de dag, geen uur. Vroeger
        # stond er "10/12 00:00" in de push (UTC) en "10 dec 01:00" op het dashboard.
        params["day"] = aware(at).astimezone(UTC).date().isoformat()
    users = await recipients(session, c)
    done = await _already(session, users, params)
    users = [u for u in users if u not in done]
    if users:
        await notify.add(session, users, "reminder", params, "/agenda")


async def _repeating(session: AsyncSession, settings: Settings, now: datetime) -> int:
    """Herhalende afspraken: de keren die nu een herinnering moeten krijgen."""
    sent = 0
    rows = (
        await session.execute(
            select(DavObject, DavCollection)
            .join(DavCollection, DavCollection.id == DavObject.collection_id)
            .where(
                DavCollection.kind == "calendar",
                DavObject.component == "VEVENT",
                DavObject.deleted.is_(False),
                DavObject.starts_at <= now + MAX_LEAD,
                DavObject.data.contains("RRULE"),
            )
            .limit(5000)
        )
    ).all()
    for o, c in rows:
        if o.starts_at is None or not recur.repeats(o.data):
            continue
        first = aware(o.starts_at)
        last = aware(o.ends_at or o.starts_at)
        done = aware(o.reminded_for) if o.reminded_for is not None else None
        times = recur.occurrences(
            o.data, first, last, now - GRACE, now + MAX_LEAD, settings.timezone
        )
        due = [
            t.start
            for t in times
            if t.start > now - GRACE
            and (done is None or t.start > done)
            and (at := remind_at(o, c.source_url is not None, t.start)) is not None
            and at <= now
        ]
        if not due:
            continue
        start = due[-1]  # bij een achterstand alleen de laatste
        claimed = await session.execute(
            update(DavObject)
            .where(
                DavObject.id == o.id,
                or_(DavObject.reminded_for.is_(None), DavObject.reminded_for < start),
            )
            .values(reminded_for=start)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        if claimed.rowcount != 1:
            continue
        await _send(session, o, c, start)
        sent += 1
    return sent


async def _run_once(settings: Settings, now: datetime) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    sent = 0
    async with maker() as session:
        sent += await _repeating(session, settings, now)
        rows = (
            await session.execute(
                select(DavObject, DavCollection)
                .join(DavCollection, DavCollection.id == DavObject.collection_id)
                .where(
                    DavCollection.kind == "calendar",
                    DavObject.component == "VEVENT",
                    DavObject.deleted.is_(False),
                    DavObject.starts_at > now - GRACE,
                    DavObject.starts_at <= now + MAX_LEAD,
                    or_(
                        DavObject.reminded_for.is_(None),
                        DavObject.reminded_for != DavObject.starts_at,
                    ),
                )
                .order_by(DavObject.starts_at)
                .limit(1000)
            )
        ).all()
        for o, c in rows:
            at = remind_at(o, subscription=c.source_url is not None)
            if at is None or at > now:
                continue
            claimed = await session.execute(
                update(DavObject)
                .where(
                    DavObject.id == o.id,
                    DavObject.starts_at == o.starts_at,
                    or_(
                        DavObject.reminded_for.is_(None),
                        DavObject.reminded_for != o.starts_at,
                    ),
                )
                .values(reminded_for=o.starts_at)
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            if claimed.rowcount != 1:
                continue  # een andere node was eerst, of de afspraak veranderde net
            await _send(session, o, c, o.starts_at)
            sent += 1
    return sent


async def loop(settings: Settings) -> None:
    while True:
        try:
            await run_once(settings)
        except Exception:  # noqa: BLE001
            log.exception("Herinneringen sturen mislukt")
        await asyncio.sleep(CHECK_EVERY_S)
