"""Vaste transacties (docs/budget.md, "Vaste transacties") en de taak die ze boekt.

Een vaste transactie heeft een volgende datum en een herhaling (elke N dagen, weken, maanden of
jaren). Met "auto" boekt de taak `loop` ze zelf op die dag (ook wat er gemist werd terwijl de
server uit stond, hoogstens MAX_CATCH_UP keer); anders staat ze bij "Binnenkort" om te
bevestigen of over te slaan. Het boeken neemt de vaste transactie eerst in met een
voorwaardelijke UPDATE van next_date: in een cluster boekt zo maar één node.

Vaste kosten uit Thuis (plugin thuis-kosten) kunnen in één keer vaste transacties worden.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.budget import store
from app.config import Settings
from app.db import get_engine
from app.models import BudgetBook, BudgetPayee, BudgetSchedule, HomeItem, User
from app.thuis.kinds import add_period

log = logging.getLogger("platform.budget")

UNITS = ("day", "week", "month", "year")
CHECK_EVERY_S = 900.0
MAX_CATCH_UP = 24
# Periode van een vaste kost in Thuis → (elke, eenheid)
COST_PERIODS = {
    "week": (1, "week"),
    "maand": (1, "month"),
    "kwartaal": (3, "month"),
    "halfjaar": (6, "month"),
    "jaar": (1, "year"),
}


def advance(s: BudgetSchedule) -> date:
    return add_period(s.next_date, max(1, s.every), s.unit if s.unit in UNITS else "month")


async def schedule(session: AsyncSession, b: BudgetBook, sid: uuid.UUID) -> BudgetSchedule:
    s = await session.get(BudgetSchedule, sid)
    if s is None or s.book_id != b.id:
        raise store.NotFound
    return s


async def _payee_name(session: AsyncSession, s: BudgetSchedule) -> str:
    if s.payee_id is None:
        return s.name
    p = await session.get(BudgetPayee, s.payee_id)
    return p.name if p is not None else s.name


async def post(session: AsyncSession, b: BudgetBook, s: BudgetSchedule) -> bool:
    """Boek de volgende keer en schuif op; False als iemand anders hem net boekte."""
    old = s.next_date
    new = advance(s)
    r = await session.execute(
        update(BudgetSchedule)
        .where(BudgetSchedule.id == s.id, BudgetSchedule.next_date == old)
        .values(next_date=new)
    )
    if not r.rowcount:
        await session.rollback()
        return False
    await store.add_tx(
        session,
        b,
        account_id=s.account_id,
        day=old,
        amount=s.amount,
        payee_name=await _payee_name(session, s),
        category_id=s.category_id,
        notes=s.notes,
        schedule_id=s.id,
    )
    await session.commit()
    await session.refresh(s)
    return True


async def skip(session: AsyncSession, s: BudgetSchedule) -> None:
    s.next_date = advance(s)
    await session.commit()


def upcoming(rows: list[BudgetSchedule], until: date) -> list[dict[str, Any]]:
    """De keren tot en met `until` (voor "Binnenkort" en de maandplanning)."""
    out = []
    for s in rows:
        if not s.active:
            continue
        d = s.next_date
        for _ in range(60):
            if d > until:
                break
            out.append(
                {
                    "schedule_id": str(s.id),
                    "name": s.name,
                    "date": d.isoformat(),
                    "amount": s.amount,
                }
            )
            d = add_period(d, max(1, s.every), s.unit if s.unit in UNITS else "month")
    out.sort(key=lambda x: x["date"])
    return out


async def run_once(settings: Settings, today: date | None = None) -> int:
    """Boek alle automatische vaste transacties die vandaag (of eerder) vallen."""
    today = today or date.today()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    posted = 0
    async with maker() as session:
        due = (
            await session.scalars(
                select(BudgetSchedule).where(
                    BudgetSchedule.active.is_(True),
                    BudgetSchedule.auto.is_(True),
                    BudgetSchedule.next_date <= today,
                )
            )
        ).all()
        for s in due:
            b = await session.get(BudgetBook, s.book_id)
            if b is None:
                continue
            for _ in range(MAX_CATCH_UP):
                if s.next_date > today:
                    break
                try:
                    if not await post(session, b, s):
                        break
                except store.Invalid as e:  # bv. een gesloten rekening
                    log.info("vaste transactie %s niet geboekt: %s", s.id, e)
                    await session.rollback()
                    break
                posted += 1
    return posted


async def loop(settings: Settings) -> None:
    while True:
        try:
            n = await run_once(settings)
            if n:
                log.info("budget: %d vaste transacties geboekt", n)
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("budget: vaste transacties boeken mislukt")
        await asyncio.sleep(CHECK_EVERY_S)


async def from_costs(
    session: AsyncSession, b: BudgetBook, user: User, account_id: uuid.UUID
) -> dict[str, int]:
    """Elke actieve vaste kost uit Thuis wordt een vaste transactie (uitgave) op deze rekening;
    opnieuw doen zet niets dubbel (source thuis:<id>)."""
    a = await store.account(session, b, account_id)
    have = set(
        (
            await session.scalars(
                select(BudgetSchedule.source).where(
                    BudgetSchedule.book_id == b.id, BudgetSchedule.source.like("thuis:%")
                )
            )
        ).all()
    )
    costs = (
        await session.scalars(
            select(HomeItem).where(
                HomeItem.user_id == user.id,
                HomeItem.kind == "cost",
                HomeItem.archived.is_(False),
            )
        )
    ).all()
    stats = {"added": 0, "skipped": 0}
    for c in costs:
        d = c.data or {}
        source = f"thuis:{c.id}"
        if source in have or d.get("actief") is False or not d.get("bedrag"):
            stats["skipped"] += 1
            continue
        every, unit = COST_PERIODS.get(str(d.get("periode") or "maand"), (1, "month"))
        try:
            nd = date.fromisoformat(str(d.get("volgende_betaling")))
        except ValueError:
            nd = date.today()
        try:
            amount = -abs(store.cents(d["bedrag"]))
        except store.Invalid:
            stats["skipped"] += 1
            continue
        p = await store.payee(session, b, str(d.get("aanbieder") or c.title))
        session.add(
            BudgetSchedule(
                book_id=b.id,
                name=c.title[:200],
                account_id=a.id,
                payee_id=p.id if p else None,
                category_id=p.category_id if p else None,
                amount=amount,
                next_date=nd,
                every=every,
                unit=unit,
                auto=False,
                active=True,
                source=source,
            )  # fmt: skip
        )
        stats["added"] += 1
    await session.commit()
    return stats


def schedule_out(s: BudgetSchedule) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "name": s.name,
        "account_id": str(s.account_id),
        "payee_id": str(s.payee_id) if s.payee_id else None,
        "category_id": str(s.category_id) if s.category_id else None,
        "amount": s.amount,
        "next_date": s.next_date.isoformat(),
        "every": s.every,
        "unit": s.unit,
        "auto": s.auto,
        "active": s.active,
        "notes": s.notes,
    }
