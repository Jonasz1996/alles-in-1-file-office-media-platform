"""Het rekenwerk van het envelopbudget (zoals Actual Budget, "envelope budgeting").

Per maand m en per envelop (een categorie buiten de inkomstengroep):

    saldo[m] = mee[m] + gebudgetteerd[m] + activiteit[m]
    mee[m]   = saldo[m-1] als dat positief is (wat over is, blijft in de envelop), of ook als
               het negatief is wanneer de envelop "rollover" heeft (het tekort schuift mee);
               anders 0: het tekort gaat af van "Te budgetteren" van maand m

en voor het geheel:

    Te budgetteren[m] = Te budgetteren[m-1] + opzij[m-1] + inkomsten[m]
                        - tekort zonder rollover uit m-1 - gebudgetteerd[m] - opzij[m]

Activiteit = de som van de transacties op rekeningen die meetellen (on_budget) met die
categorie in die maand; een gesplitste transactie telt via haar delen. Inkomsten = de activiteit
van de categorieën in een inkomstengroep. Een transactie zonder categorie telt nergens mee (de
web-app toont ze als "zonder categorie"); een overschrijving tussen twee eigen rekeningen die
allebei meetellen, heeft geen categorie. "opzij" (hold) staat per maand in book.settings.

Alles in centen (int). De berekening loopt van de eerste maand met gegevens tot de gevraagde:
voor een huishouden (enkele jaren, honderd enveloppen) enkele duizenden cellen.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BudgetAccount,
    BudgetBook,
    BudgetCategory,
    BudgetGroup,
    BudgetMonth,
    BudgetTx,
)

MAX_MONTHS = 12 * 60


def key(d: date) -> int:
    return d.year * 100 + d.month


def parse_month(s: str) -> int:
    """ "2026-12" of "202612" → 202612; ValueError als het geen maand is."""
    s = s.strip().replace("-", "")
    if len(s) != 6 or not s.isdigit():
        raise ValueError("Geef een maand als JJJJ-MM")
    m = int(s)
    if not 1 <= m % 100 <= 12 or not 1900 <= m // 100 <= 2999:
        raise ValueError("Geef een maand als JJJJ-MM")
    return m


def add(m: int, n: int) -> int:
    y, mo = divmod(m // 100 * 12 + m % 100 - 1 + n, 12)
    return y * 100 + mo + 1


def diff(a: int, b: int) -> int:
    """Het aantal maanden van b tot a."""
    return (a // 100 * 12 + a % 100) - (b // 100 * 12 + b % 100)


def text(m: int) -> str:
    return f"{m // 100:04d}-{m % 100:02d}"


def first_day(m: int) -> date:
    return date(m // 100, m % 100, 1)


def holds(book: BudgetBook) -> dict[int, int]:
    raw = (book.settings or {}).get("hold") or {}
    out: dict[int, int] = {}
    for k, v in raw.items():
        try:
            out[int(k)] = int(v)
        except (TypeError, ValueError):
            continue
    return out


@dataclass
class Cat:
    id: uuid.UUID
    group_id: uuid.UUID
    name: str
    income: bool
    rollover: bool
    hidden: bool
    goal: dict[str, Any] | None
    sort: int


@dataclass
class Data:
    groups: list[BudgetGroup]
    cats: dict[uuid.UUID, Cat]
    activity: dict[uuid.UUID, dict[int, int]] = field(default_factory=dict)
    budgeted: dict[uuid.UUID, dict[int, int]] = field(default_factory=dict)
    uncategorized: dict[int, tuple[int, int]] = field(default_factory=dict)
    first: int | None = None


async def load(session: AsyncSession, book: BudgetBook) -> Data:
    groups = list(
        (
            await session.scalars(
                select(BudgetGroup)
                .where(BudgetGroup.book_id == book.id)
                .order_by(BudgetGroup.is_income, BudgetGroup.sort, BudgetGroup.name)
            )
        ).all()
    )
    income = {g.id for g in groups if g.is_income}
    cats = {
        c.id: Cat(
            c.id, c.group_id, c.name, c.group_id in income, c.rollover, c.hidden, c.goal, c.sort
        )
        for c in (
            await session.scalars(select(BudgetCategory).where(BudgetCategory.book_id == book.id))
        ).all()
    }
    data = Data(groups, cats)
    on = select(BudgetAccount.id).where(
        BudgetAccount.book_id == book.id, BudgetAccount.on_budget.is_(True)
    )
    rows = await session.execute(
        select(BudgetTx.category_id, BudgetTx.date, func.sum(BudgetTx.amount), func.count())
        .where(
            BudgetTx.book_id == book.id,
            BudgetTx.is_parent.is_(False),
            BudgetTx.account_id.in_(on),
        )
        .group_by(BudgetTx.category_id, BudgetTx.date)
    )
    firsts: list[int] = []
    activity: dict[uuid.UUID, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for cat_id, day, total, n in rows.all():
        m = key(day)
        firsts.append(m)
        if cat_id is None or cat_id not in cats:
            amount, count = data.uncategorized.get(m, (0, 0))
            data.uncategorized[m] = (amount + int(total or 0), count + int(n or 0))
            continue
        activity[cat_id][m] += int(total or 0)
    budgeted: dict[uuid.UUID, dict[int, int]] = defaultdict(dict)
    for cat_id, m, amount in (
        await session.execute(
            select(BudgetMonth.category_id, BudgetMonth.month, BudgetMonth.amount).where(
                BudgetMonth.book_id == book.id
            )
        )
    ).all():
        budgeted[cat_id][int(m)] = int(amount or 0)
        firsts.append(int(m))
    data.activity, data.budgeted = activity, budgeted
    data.first = min(firsts) if firsts else None
    return data


@dataclass
class Month:
    month: int
    to_budget: int
    income: int
    budgeted: int
    activity: int
    overspent_prev: int
    hold: int
    # per categorie: (gebudgetteerd, activiteit, saldo, mee)
    cells: dict[uuid.UUID, tuple[int, int, int, int]]
    uncategorized: tuple[int, int]


def run(data: Data, book: BudgetBook, upto: int) -> dict[int, Month]:
    """Alle maanden van de eerste met gegevens tot `upto` (begrensd op MAX_MONTHS)."""
    hold = holds(book)
    first = min(data.first or upto, upto)
    if diff(upto, first) > MAX_MONTHS:
        first = add(upto, -MAX_MONTHS)
    expense = [c for c in data.cats.values() if not c.income]
    incomes = [c for c in data.cats.values() if c.income]
    prev: dict[uuid.UUID, int] = {c.id: 0 for c in expense}
    to_budget = 0
    prev_hold = 0
    out: dict[int, Month] = {}
    m = first
    while m <= upto:
        overspent = sum(v for cid, v in prev.items() if v < 0 and not data.cats[cid].rollover)
        cells: dict[uuid.UUID, tuple[int, int, int, int]] = {}
        total_b = total_a = 0
        for c in expense:
            p = prev[c.id]
            carry = p if (p > 0 or c.rollover) else 0
            b = data.budgeted.get(c.id, {}).get(m, 0)
            a = data.activity.get(c.id, {}).get(m, 0)
            bal = carry + b + a
            cells[c.id] = (b, a, bal, carry)
            prev[c.id] = bal
            total_b += b
            total_a += a
        income = 0
        for c in incomes:
            a = data.activity.get(c.id, {}).get(m, 0)
            cells[c.id] = (0, a, a, 0)
            income += a
        h = hold.get(m, 0)
        to_budget = to_budget + prev_hold + income + overspent - total_b - h
        prev_hold = h
        out[m] = Month(
            m,
            to_budget,
            income,
            total_b,
            total_a,
            overspent,
            h,
            cells,
            data.uncategorized.get(m, (0, 0)),
        )
        m = add(m, 1)
    return out


def goal_need(c: Cat, m: int, cell: tuple[int, int, int, int]) -> int | None:
    """Hoeveel er deze maand in moet om het doel te halen (in totaal, dus inclusief wat al
    gebudgetteerd is); None zonder doel."""
    g = c.goal or {}
    try:
        amount = int(g.get("amount") or 0)
    except (TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    if g.get("type") == "monthly":
        return amount
    if g.get("type") == "target":
        try:
            by = parse_month(str(g.get("by") or ""))
        except ValueError:
            return None
        carry = cell[3]
        left = diff(by, m) + 1
        if left <= 0:
            return max(0, amount - carry)
        return max(0, math.ceil((amount - carry) / left))
    return None


def month_out(data: Data, month: Month) -> dict[str, Any]:
    groups = []
    for g in data.groups:
        cats = sorted(
            (c for c in data.cats.values() if c.group_id == g.id),
            key=lambda c: (c.sort, c.name.casefold()),
        )
        rows = []
        for c in cats:
            b, a, bal, carry = month.cells.get(c.id, (0, 0, 0, 0))
            rows.append(
                {
                    "id": str(c.id),
                    "name": c.name,
                    "hidden": c.hidden,
                    "rollover": c.rollover,
                    "goal": c.goal,
                    "budgeted": b,
                    "activity": a,
                    "balance": bal,
                    "carry": carry,
                    "goal_need": None
                    if c.income
                    else goal_need(c, month.month, (b, a, bal, carry)),
                }
            )
        groups.append(
            {
                "id": str(g.id),
                "name": g.name,
                "is_income": g.is_income,
                "hidden": g.hidden,
                "budgeted": sum(r["budgeted"] for r in rows),
                "activity": sum(r["activity"] for r in rows),
                "balance": sum(r["balance"] for r in rows),
                "categories": rows,
            }
        )
    return {
        "month": text(month.month),
        "to_budget": month.to_budget,
        "income": month.income,
        "budgeted": month.budgeted,
        "activity": month.activity,
        "overspent_prev": month.overspent_prev,
        "hold": month.hold,
        "uncategorized": {"amount": month.uncategorized[0], "count": month.uncategorized[1]},
        "groups": groups,
    }


def fill_amounts(data: Data, months: dict[int, Month], m: int, how: str) -> dict[uuid.UUID, int]:
    """Wat er volgens `how` in elke envelop moet in maand m: "vorige" (zoals vorige maand),
    "uitgaven" (wat er vorige maand uitging), "gemiddeld3" (gemiddelde uitgave van de 3 maanden
    ervoor), "doelen" (volgens het doel; zonder doel blijft het), "leeg" (0)."""
    out: dict[uuid.UUID, int] = {}
    cur = months[m]
    for c in data.cats.values():
        if c.income:
            continue
        if how == "leeg":
            out[c.id] = 0
        elif how == "vorige":
            out[c.id] = data.budgeted.get(c.id, {}).get(add(m, -1), 0)
        elif how == "uitgaven":
            out[c.id] = max(0, -data.activity.get(c.id, {}).get(add(m, -1), 0))
        elif how == "gemiddeld3":
            spent = [-data.activity.get(c.id, {}).get(add(m, -k), 0) for k in (1, 2, 3)]
            out[c.id] = max(0, round(sum(spent) / 3))
        elif how == "doelen":
            need = goal_need(c, m, cur.cells.get(c.id, (0, 0, 0, 0)))
            if need is not None:
                out[c.id] = need
    return out
