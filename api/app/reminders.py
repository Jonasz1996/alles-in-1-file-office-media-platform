"""Herinneringen bij afspraken (BACKLOG punt 37): een melding in het belletje voor een afspraak
begint.

Wanneer: de vroegste VALARM met een TRIGGER voor het begin (bv. TRIGGER:-PT30M, of een vaste
tijd), anders `DEFAULT_LEAD` (een kwartier). Een afspraak voor de hele dag of een abonnement
geeft alleen een herinnering als er een VALARM in staat; een herhalende afspraak (RRULE) krijgt
er (nog) geen, want starts_at is alleen de eerste keer. Een VALARM verder dan `MAX_LEAD` vooruit
telt als `MAX_LEAD`.

Wie: de eigenaar van de agenda en iedereen met wie hij gedeeld is (zelf of via een groep,
lezen of bewerken).

Eén keer: dav_object.reminded_for houdt het begin bij waarvoor de herinnering al ging. Schuift
de afspraak op, dan komt er een nieuwe. Het zetten gebeurt met een voorwaardelijke UPDATE en
alleen wie die rij echt wijzigde, stuurt de melding: zo stuurt ook een cluster met drie nodes
er maar één. Wat al langer dan `GRACE` begonnen is (de server lag stil), krijgt er geen meer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import ical, notify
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


def remind_at(o: DavObject, subscription: bool) -> datetime | None:
    """Wanneer de herinnering voor o gaat, of None als hij er geen krijgt."""
    if o.starts_at is None or o.component != "VEVENT":
        return None
    starts = aware(o.starts_at)
    if "\nRRULE" in o.data or "\rRRULE" in o.data:
        return None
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


async def _run_once(settings: Settings, now: datetime) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    sent = 0
    async with maker() as session:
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
            params = {
                "title": o.summary or "",
                "at": aware(o.starts_at).astimezone(UTC).isoformat(),
                "calendar": c.name,
            }
            await notify.add(session, await recipients(session, c), "reminder", params, "/agenda")
            sent += 1
    return sent


async def loop(settings: Settings) -> None:
    while True:
        try:
            await run_once(settings)
        except Exception:  # noqa: BLE001
            log.exception("Herinneringen sturen mislukt")
        await asyncio.sleep(CHECK_EVERY_S)
