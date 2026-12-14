"""Rapporten van het budget (docs/budget.md, "Rapporten"), zoals in Actual: vermogen per maand
(bezittingen en schulden), cashflow (inkomsten en uitgaven per maand, zonder overschrijvingen
tussen eigen rekeningen en zonder beginsaldo) en uitgaven per categorie over een periode."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.budget import calc, store
from app.models import BudgetAccount, BudgetBook, BudgetTx


async def report(session: AsyncSession, b: BudgetBook, start: int, end: int) -> dict[str, Any]:
    accounts = {
        a.id: a
        for a in (
            await session.scalars(select(BudgetAccount).where(BudgetAccount.book_id == b.id))
        ).all()
    }
    start_cat = await store.start_category(session, b)
    # Per rekening per maand de som (bovenste regels: een gesplitste telt één keer)
    deltas: dict[uuid.UUID, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    flow_in: dict[int, int] = defaultdict(int)
    flow_out: dict[int, int] = defaultdict(int)
    rows = await session.execute(
        select(BudgetTx.account_id, BudgetTx.date, func.sum(BudgetTx.amount))
        .where(BudgetTx.book_id == b.id, BudgetTx.parent_id.is_(None))
        .group_by(BudgetTx.account_id, BudgetTx.date)
    )
    for aid, day, total in rows.all():
        deltas[aid][calc.key(day)] += int(total or 0)
    # Cashflow per transactie (een maandsom zou inkomsten en uitgaven tegen elkaar wegstrepen)
    tx_rows = await session.execute(
        select(BudgetTx.date, BudgetTx.amount, BudgetTx.category_id, BudgetTx.imported_id).where(
            BudgetTx.book_id == b.id,
            BudgetTx.parent_id.is_(None),
            BudgetTx.transfer_id.is_(None),
            BudgetTx.date >= calc.first_day(start),
            BudgetTx.date < calc.first_day(calc.add(end, 1)),
        )
    )
    for day, amount, cat, imported in tx_rows.all():
        if (start_cat is not None and cat == start_cat) or str(imported or "").startswith("start:"):
            continue
        m = calc.key(day)
        if amount >= 0:
            flow_in[m] += amount
        else:
            flow_out[m] += -amount
    months = []
    m = start
    while m <= end and len(months) < calc.MAX_MONTHS:
        months.append(m)
        m = calc.add(m, 1)
    # Vermogen: het saldo van elke rekening aan het eind van elke maand
    net = []
    running: dict[uuid.UUID, int] = defaultdict(int)
    for aid, per in deltas.items():
        running[aid] = sum(v for k, v in per.items() if k < start)
    for m in months:
        assets = debts = 0
        for aid in accounts:
            running[aid] += deltas.get(aid, {}).get(m, 0)
            v = running[aid]
            if v >= 0:
                assets += v
            else:
                debts += v
        net.append(
            {"month": calc.text(m), "assets": assets, "debts": debts, "total": assets + debts}
        )
    flow = [
        {"month": calc.text(m), "income": flow_in.get(m, 0), "expense": flow_out.get(m, 0)}
        for m in months
    ]
    # Uitgaven en inkomsten per categorie (de activiteit van de enveloppen)
    data = await calc.load(session, b)
    groups = {g.id: g.name for g in data.groups}
    spending = []
    income = []
    for c in data.cats.values():
        total = sum(v for k, v in data.activity.get(c.id, {}).items() if start <= k <= end)
        if not total:
            continue
        row = {
            "category_id": str(c.id),
            "name": c.name,
            "group": groups.get(c.group_id, ""),
            "amount": total,
        }
        (income if c.income else spending).append(row)
    spending.sort(key=lambda r: r["amount"])
    income.sort(key=lambda r: -r["amount"])
    return {
        "from": calc.text(start),
        "to": calc.text(end),
        "net_worth": net,
        "cash_flow": flow,
        "spending": spending,
        "income": income,
    }
