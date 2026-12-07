"""Opslag van het budget (migratie 0050, docs/budget.md): boeken, rekeningen, categorieën,
begunstigden, transacties (gesplitst en overschrijvingen), regels.

Toegang: een boek is van zijn eigenaar en van de leden (members); wie er niet bij mag, krijgt 404
(het boek bestaat voor hem niet). Alles van een boek (rekening, categorie, transactie) wordt
altijd via het boek opgezocht.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BudgetAccount,
    BudgetBook,
    BudgetCategory,
    BudgetGroup,
    BudgetPayee,
    BudgetRule,
    BudgetTx,
    User,
)

MAX_BOOKS = 50
MAX_TX = 500_000
KINDS = ("checking", "savings", "credit", "cash", "investment", "mortgage", "debt", "other")
# Standaard voor een nieuw boek (de eerste groep is de inkomsten)
DEFAULT_GROUPS: tuple[tuple[str, bool, tuple[str, ...]], ...] = (
    ("Inkomsten", True, ("Loon", "Andere inkomsten", "Beginsaldo")),
    ("Vaste kosten", False, ("Huur of lening", "Energie en water", "Internet en telefoon",
                             "Verzekeringen", "Abonnementen")),
    ("Dagelijks", False, ("Boodschappen", "Eten buitenshuis", "Vervoer", "Gezondheid",
                          "Kleding", "Huishouden")),
    ("Vrije tijd", False, ("Uitstappen", "Hobby", "Cadeaus", "Vakantie")),
    ("Sparen", False, ("Buffer", "Grote aankopen")),
)  # fmt: skip
START = "Beginsaldo"


class NotFound(LookupError):
    pass


class Invalid(ValueError):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def cents(value: Any) -> int:
    """Een bedrag in centen uit een getal (in euro) of een tekst zoals "-1.234,56", "€ 12,5",
    "12.50-" of "(12,50)"; Invalid als het geen bedrag is."""
    if isinstance(value, bool):
        raise Invalid("Geen bedrag")
    if isinstance(value, int):
        return value * 100
    if isinstance(value, float):
        d = Decimal(str(value))
    else:
        s = str(value or "").strip().replace("−", "-").replace("\xa0", "").replace(" ", "")
        neg = False
        if s.startswith("(") and s.endswith(")"):
            neg, s = True, s[1:-1]
        if s.endswith("-"):
            neg, s = True, s[:-1]
        if s.startswith("+"):
            s = s[1:]
        if s.startswith("-"):
            neg, s = not neg, s[1:]
        s = re.sub(r"[^\d,.]", "", s)
        if not s or not re.search(r"\d", s):
            raise Invalid("Geen bedrag")
        if "," in s and "." in s:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "," in s:
            s = s.replace(",", "") if s.count(",") > 1 else s.replace(",", ".")
        elif s.count(".") > 1:
            s = s.replace(".", "")
        try:
            d = Decimal(s)
        except InvalidOperation:
            raise Invalid("Geen bedrag") from None
        if neg:
            d = -d
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# --- boeken ---------------------------------------------------------------------------------


def can(book: BudgetBook, user: User) -> bool:
    return book.owner_id == user.id or str(user.id) in [str(x) for x in (book.members or [])]


async def books(session: AsyncSession, user: User) -> list[BudgetBook]:
    rows = (await session.scalars(select(BudgetBook).order_by(BudgetBook.name))).all()
    return [b for b in rows if can(b, user)]


async def book(session: AsyncSession, user: User, book_id: uuid.UUID) -> BudgetBook:
    b = await session.get(BudgetBook, book_id)
    if b is None or not can(b, user):
        raise NotFound
    return b


async def create_book(
    session: AsyncSession, user: User, name: str, currency: str = "EUR", defaults: bool = True
) -> BudgetBook:
    n = await session.scalar(
        select(func.count()).select_from(BudgetBook).where(BudgetBook.owner_id == user.id)
    )
    if (n or 0) >= MAX_BOOKS:
        raise Invalid("Te veel budgetten")
    b = BudgetBook(
        owner_id=user.id,
        name=name.strip()[:200] or "Budget",
        currency=(currency or "EUR").upper()[:3],
        members=[],
        settings={},
        created_at=now(),
    )
    session.add(b)
    await session.flush()
    if defaults:
        for gi, (gname, income, cats) in enumerate(DEFAULT_GROUPS):
            g = BudgetGroup(book_id=b.id, name=gname, is_income=income, sort=gi)
            session.add(g)
            await session.flush()
            for ci, cname in enumerate(cats):
                session.add(BudgetCategory(book_id=b.id, group_id=g.id, name=cname, sort=ci))
    await session.commit()
    return b


# --- rekeningen -----------------------------------------------------------------------------


async def account(session: AsyncSession, b: BudgetBook, account_id: uuid.UUID) -> BudgetAccount:
    a = await session.get(BudgetAccount, account_id)
    if a is None or a.book_id != b.id:
        raise NotFound
    return a


async def balances(session: AsyncSession, b: BudgetBook) -> dict[uuid.UUID, dict[str, int]]:
    """Per rekening: total, cleared (afgepunt) en uncleared. Alleen bovenste regels (een
    gesplitste transactie telt via de ouder)."""
    rows = await session.execute(
        select(BudgetTx.account_id, BudgetTx.cleared, func.sum(BudgetTx.amount))
        .where(BudgetTx.book_id == b.id, BudgetTx.parent_id.is_(None))
        .group_by(BudgetTx.account_id, BudgetTx.cleared)
    )
    out: dict[uuid.UUID, dict[str, int]] = {}
    for aid, cleared, total in rows.all():
        d = out.setdefault(aid, {"total": 0, "cleared": 0, "uncleared": 0})
        d["total"] += int(total or 0)
        d["cleared" if cleared else "uncleared"] += int(total or 0)
    return out


async def start_category(session: AsyncSession, b: BudgetBook) -> uuid.UUID | None:
    """De categorie Beginsaldo in de inkomstengroep (de eerste met die naam), of None."""
    row = await session.scalar(
        select(BudgetCategory.id)
        .join(BudgetGroup, BudgetGroup.id == BudgetCategory.group_id)
        .where(
            BudgetCategory.book_id == b.id,
            BudgetGroup.is_income.is_(True),
            func.lower(BudgetCategory.name) == START.lower(),
        )
        .limit(1)
    )
    return row


async def create_account(
    session: AsyncSession,
    b: BudgetBook,
    name: str,
    kind: str = "checking",
    on_budget: bool = True,
    balance: int = 0,
    day: date | None = None,
) -> BudgetAccount:
    if kind not in KINDS:
        raise Invalid("Onbekende soort rekening")
    n = await session.scalar(
        select(func.count()).select_from(BudgetAccount).where(BudgetAccount.book_id == b.id)
    )
    a = BudgetAccount(
        book_id=b.id,
        name=name.strip()[:200] or "Rekening",
        kind=kind,
        on_budget=on_budget,
        sort=int(n or 0),
        created_at=now(),
    )
    session.add(a)
    await session.flush()
    if balance:
        cat = await start_category(session, b) if on_budget else None
        session.add(
            BudgetTx(
                book_id=b.id,
                account_id=a.id,
                date=day or date.today(),
                amount=balance,
                category_id=cat,
                notes="Beginsaldo",
                cleared=True,
                imported_id=f"start:{a.id}",
                created_at=now(),
            )
        )
    await session.commit()
    return a


# --- categorieën ----------------------------------------------------------------------------


async def category(session: AsyncSession, b: BudgetBook, cat_id: uuid.UUID) -> BudgetCategory:
    c = await session.get(BudgetCategory, cat_id)
    if c is None or c.book_id != b.id:
        raise NotFound
    return c


async def group(session: AsyncSession, b: BudgetBook, group_id: uuid.UUID) -> BudgetGroup:
    g = await session.get(BudgetGroup, group_id)
    if g is None or g.book_id != b.id:
        raise NotFound
    return g


async def check_category(
    session: AsyncSession, b: BudgetBook, cat_id: uuid.UUID | None
) -> uuid.UUID | None:
    if cat_id is None:
        return None
    await category(session, b, cat_id)
    return cat_id


# --- begunstigden ---------------------------------------------------------------------------


def clean_payee(name: str) -> str:
    return " ".join(str(name or "").split())[:300]


async def payee(
    session: AsyncSession, b: BudgetBook, name: str, cache: dict[str, BudgetPayee] | None = None
) -> BudgetPayee | None:
    """De begunstigde met deze naam (hoofdletters tellen niet), of een nieuwe; None bij leeg."""
    name = clean_payee(name)
    if not name:
        return None
    k = name.casefold()
    if cache is not None and k in cache:
        return cache[k]
    p = await session.scalar(
        select(BudgetPayee)
        .where(BudgetPayee.book_id == b.id, func.lower(BudgetPayee.name) == name.lower())
        .limit(1)
    )
    if p is None:
        p = BudgetPayee(book_id=b.id, name=name)
        session.add(p)
        await session.flush()
    if cache is not None:
        cache[k] = p
    return p


async def payee_cache(session: AsyncSession, b: BudgetBook) -> dict[str, BudgetPayee]:
    rows = (await session.scalars(select(BudgetPayee).where(BudgetPayee.book_id == b.id))).all()
    return {p.name.casefold(): p for p in rows}


# --- regels ---------------------------------------------------------------------------------

FIELDS = ("payee", "notes", "amount")
OPS = ("is", "contains", "starts", "gt", "lt")
ACTIONS = ("category", "payee", "notes")


def check_rule(conditions: list[dict[str, Any]], actions: list[dict[str, Any]]) -> None:
    if not conditions or not actions:
        raise Invalid("Een regel heeft minstens één voorwaarde en één actie")
    for c in conditions:
        if c.get("field") not in FIELDS or c.get("op") not in OPS:
            raise Invalid("Onbekende voorwaarde")
        if c.get("field") == "amount":
            try:
                int(c.get("value"))
            except (TypeError, ValueError):
                raise Invalid("Een bedrag in centen") from None
    for a in actions:
        if a.get("field") not in ACTIONS:
            raise Invalid("Onbekende actie")


def _match(c: dict[str, Any], payee_name: str, notes: str, amount: int) -> bool:
    f, op, v = c.get("field"), c.get("op"), c.get("value")
    if f == "amount":
        try:
            n = int(v)
        except (TypeError, ValueError):
            return False
        return {"is": amount == n, "gt": amount > n, "lt": amount < n}.get(str(op), False)
    have = (payee_name if f == "payee" else notes).casefold()
    want = str(v or "").casefold()
    if not want:
        return False
    return {
        "is": have == want,
        "contains": want in have,
        "starts": have.startswith(want),
    }.get(str(op), False)


async def rules(session: AsyncSession, b: BudgetBook) -> list[BudgetRule]:
    return list(
        (
            await session.scalars(
                select(BudgetRule).where(BudgetRule.book_id == b.id).order_by(BudgetRule.sort)
            )
        ).all()
    )


def apply_rules(rows: list[BudgetRule], payee_name: str, notes: str, amount: int) -> dict[str, str]:
    """Wat de regels zetten (de laatste die past, wint per veld): {category, payee, notes}."""
    out: dict[str, str] = {}
    for r in rows:
        if all(_match(c, payee_name, notes, amount) for c in r.conditions or []):
            for a in r.actions or []:
                if a.get("field") in ACTIONS and a.get("value") not in (None, ""):
                    out[str(a["field"])] = str(a["value"])
    return out


# --- transacties ----------------------------------------------------------------------------


async def tx(session: AsyncSession, b: BudgetBook, tx_id: uuid.UUID) -> BudgetTx:
    t = await session.get(BudgetTx, tx_id)
    if t is None or t.book_id != b.id:
        raise NotFound
    return t


async def learn(
    session: AsyncSession, payee_id: uuid.UUID | None, cat_id: uuid.UUID | None
) -> None:
    if payee_id is not None and cat_id is not None:
        await session.execute(
            update(BudgetPayee).where(BudgetPayee.id == payee_id).values(category_id=cat_id)
        )


async def count(session: AsyncSession, b: BudgetBook) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(BudgetTx).where(BudgetTx.book_id == b.id)
        )
        or 0
    )


async def add_tx(
    session: AsyncSession,
    b: BudgetBook,
    *,
    account_id: uuid.UUID,
    day: date,
    amount: int,
    payee_name: str = "",
    category_id: uuid.UUID | None = None,
    notes: str = "",
    cleared: bool = False,
    splits: list[dict[str, Any]] | None = None,
    transfer_account_id: uuid.UUID | None = None,
    imported_id: str | None = None,
    schedule_id: uuid.UUID | None = None,
    use_rules: list[BudgetRule] | None = None,
    payees: dict[str, BudgetPayee] | None = None,
) -> BudgetTx:
    """Een nieuwe transactie (met delen of als overschrijving). Zonder categorie: wat de regels
    zeggen, anders de categorie die de begunstigde de vorige keer kreeg."""
    a = await account(session, b, account_id)
    if a.closed:
        raise Invalid("Deze rekening is gesloten")
    notes = str(notes or "")[:5000]
    if transfer_account_id is not None:
        if splits:
            raise Invalid("Een overschrijving kan niet gesplitst worden")
        other = await account(session, b, transfer_account_id)
        if other.id == a.id:
            raise Invalid("Kies een andere rekening")
        # Tussen twee rekeningen die meetellen: geen categorie (het geld blijft in het budget)
        cat = None if (a.on_budget and other.on_budget) else category_id
        if cat is not None:
            await check_category(session, b, cat)
        one = BudgetTx(
            book_id=b.id, account_id=a.id, date=day, amount=amount,
            category_id=cat if a.on_budget else None, notes=notes, cleared=cleared,
            imported_id=imported_id, schedule_id=schedule_id, created_at=now(),
        )  # fmt: skip
        two = BudgetTx(
            book_id=b.id, account_id=other.id, date=day, amount=-amount,
            category_id=cat if other.on_budget else None, notes=notes, cleared=False,
            created_at=now(),
        )  # fmt: skip
        session.add_all([one, two])
        await session.flush()
        one.transfer_id, two.transfer_id = two.id, one.id
        await session.flush()
        return one
    rule_rows = use_rules if use_rules is not None else []
    set_ = apply_rules(rule_rows, clean_payee(payee_name), notes, amount) if rule_rows else {}
    if set_.get("payee"):
        payee_name = set_["payee"]
    if set_.get("notes"):
        notes = set_["notes"]
    p = await payee(session, b, payee_name, payees)
    if splits:
        total = 0
        parts = []
        for s in splits:
            part_amount = int(s.get("amount") or 0)
            cid = s.get("category_id")
            cid = await check_category(session, b, uuid.UUID(str(cid)) if cid else None)
            total += part_amount
            parts.append((part_amount, cid, str(s.get("notes") or "")[:2000]))
        if total != amount:
            raise Invalid("De delen tellen niet op tot het bedrag")
        parent = BudgetTx(
            book_id=b.id, account_id=a.id, date=day, amount=amount,
            payee_id=p.id if p else None, notes=notes, cleared=cleared, is_parent=True,
            imported_id=imported_id, schedule_id=schedule_id, created_at=now(),
        )  # fmt: skip
        session.add(parent)
        await session.flush()
        for part_amount, cid, part_notes in parts:
            session.add(
                BudgetTx(
                    book_id=b.id,
                    account_id=a.id,
                    date=day,
                    amount=part_amount,
                    payee_id=parent.payee_id,
                    category_id=cid,
                    notes=part_notes,
                    cleared=cleared,
                    parent_id=parent.id,
                    created_at=now(),
                )  # fmt: skip
            )
        await session.flush()
        return parent
    if category_id is None and set_.get("category"):
        try:
            category_id = uuid.UUID(set_["category"])
        except ValueError:
            category_id = None
    if category_id is None and p is not None and p.category_id is not None:
        category_id = p.category_id
    if not a.on_budget:
        category_id = None
    if category_id is not None:
        try:
            await check_category(session, b, category_id)
        except NotFound:
            category_id = None
    t = BudgetTx(
        book_id=b.id, account_id=a.id, date=day, amount=amount,
        payee_id=p.id if p else None, category_id=category_id, notes=notes, cleared=cleared,
        imported_id=imported_id, schedule_id=schedule_id, created_at=now(),
    )  # fmt: skip
    session.add(t)
    await session.flush()
    await learn(session, t.payee_id, category_id)
    return t


async def change_tx(
    session: AsyncSession, b: BudgetBook, t: BudgetTx, ch: dict[str, Any]
) -> BudgetTx:
    """Een transactie wijzigen. Bij een overschrijving gaan datum, bedrag (gespiegeld), notities
    mee naar de andere helft; bij een deel van een gesplitste transactie alleen categorie,
    bedrag en notities (het totaal van de ouder volgt)."""
    if t.reconciled and ch.get("amount") is not None and int(ch["amount"]) != t.amount:
        raise Invalid("Een afgestemde transactie kan geen ander bedrag krijgen")
    if "account_id" in ch and ch["account_id"] is not None and t.parent_id is None:
        a = await account(session, b, uuid.UUID(str(ch["account_id"])))
        if t.transfer_id is not None and a.id != t.account_id:
            raise Invalid("Verplaats een overschrijving niet naar een andere rekening")
        t.account_id = a.id
        await session.execute(
            update(BudgetTx).where(BudgetTx.parent_id == t.id).values(account_id=a.id)
        )
    if ch.get("date") is not None:
        t.date = ch["date"]
        await session.execute(
            update(BudgetTx).where(BudgetTx.parent_id == t.id).values(date=t.date)
        )
    if ch.get("amount") is not None:
        if t.is_parent:
            raise Invalid("Wijzig de delen van een gesplitste transactie")
        t.amount = int(ch["amount"])
    if ch.get("notes") is not None:
        t.notes = str(ch["notes"])[:5000]
    if ch.get("cleared") is not None:
        t.cleared = bool(ch["cleared"])
        await session.execute(
            update(BudgetTx).where(BudgetTx.parent_id == t.id).values(cleared=t.cleared)
        )
    if "payee" in ch and ch["payee"] is not None and t.transfer_id is None:
        p = await payee(session, b, ch["payee"])
        t.payee_id = p.id if p else None
        await session.execute(
            update(BudgetTx).where(BudgetTx.parent_id == t.id).values(payee_id=t.payee_id)
        )
    if "category_id" in ch:
        cid = ch["category_id"]
        cid = uuid.UUID(str(cid)) if cid else None
        a = await account(session, b, t.account_id)
        if t.is_parent and cid is not None:
            raise Invalid("Een gesplitste transactie heeft categorieën per deel")
        t.category_id = await check_category(session, b, cid) if a.on_budget else None
        await learn(session, t.payee_id, t.category_id)
    if t.transfer_id is not None:
        other = await session.get(BudgetTx, t.transfer_id)
        if other is not None:
            other.date, other.amount, other.notes = t.date, -t.amount, t.notes
    if t.parent_id is not None:
        parent = await session.get(BudgetTx, t.parent_id)
        if parent is not None:
            await session.flush()
            parent.amount = int(
                await session.scalar(
                    select(func.coalesce(func.sum(BudgetTx.amount), 0)).where(
                        BudgetTx.parent_id == parent.id
                    )
                )
                or 0
            )
    await session.flush()
    return t


async def set_splits(
    session: AsyncSession, b: BudgetBook, t: BudgetTx, splits: list[dict[str, Any]]
) -> BudgetTx:
    """De delen van een transactie vervangen (leeg = niet meer gesplitst). Het totaal blijft."""
    if t.transfer_id is not None or t.parent_id is not None:
        raise Invalid("Deze transactie kan niet gesplitst worden")
    await session.execute(delete(BudgetTx).where(BudgetTx.parent_id == t.id))
    if not splits:
        t.is_parent = False
        await session.flush()
        return t
    total = 0
    for s in splits:
        cid = s.get("category_id")
        cid = await check_category(session, b, uuid.UUID(str(cid)) if cid else None)
        amount = int(s.get("amount") or 0)
        total += amount
        session.add(
            BudgetTx(
                book_id=b.id,
                account_id=t.account_id,
                date=t.date,
                amount=amount,
                payee_id=t.payee_id,
                category_id=cid,
                notes=str(s.get("notes") or "")[:2000],
                cleared=t.cleared,
                parent_id=t.id,
                created_at=now(),
            )  # fmt: skip
        )
    if total != t.amount:
        raise Invalid("De delen tellen niet op tot het bedrag")
    t.is_parent, t.category_id = True, None
    await session.flush()
    return t


async def remove_tx(session: AsyncSession, t: BudgetTx) -> None:
    ids = [t.id] + ([t.transfer_id] if t.transfer_id else [])
    if t.parent_id is not None:
        parent = await session.get(BudgetTx, t.parent_id)
        await session.delete(t)
        await session.flush()
        if parent is not None:
            left = (
                await session.scalars(select(BudgetTx).where(BudgetTx.parent_id == parent.id))
            ).all()
            parent.amount = sum(x.amount for x in left)
            parent.is_parent = bool(left)
        await session.flush()
        return
    await session.execute(delete(BudgetTx).where(BudgetTx.parent_id.in_(ids)))
    await session.execute(delete(BudgetTx).where(BudgetTx.id.in_(ids)))
    await session.flush()


async def reconcile(
    session: AsyncSession, b: BudgetBook, a: BudgetAccount, balance: int
) -> dict[str, int]:
    """Afstemmen met het saldo van de bank: wat afgepunt is, wordt afgestemd; scheelt het, dan
    eerst een correctie voor het verschil."""
    bal = (await balances(session, b)).get(a.id, {"cleared": 0})
    diff_ = balance - bal["cleared"]
    if diff_:
        p = await payee(session, b, "Afstemming")
        session.add(
            BudgetTx(
                book_id=b.id,
                account_id=a.id,
                date=date.today(),
                amount=diff_,
                payee_id=p.id if p else None,
                notes="Correctie bij afstemmen",
                cleared=True,
                created_at=now(),
            )  # fmt: skip
        )
        await session.flush()
    open_ = (
        BudgetTx.account_id == a.id,
        BudgetTx.cleared.is_(True),
        BudgetTx.reconciled.is_(False),
    )
    n = await session.scalar(
        select(func.count()).select_from(BudgetTx).where(*open_, BudgetTx.parent_id.is_(None))
    )
    await session.execute(update(BudgetTx).where(*open_).values(reconciled=True))
    await session.commit()
    return {"adjustment": diff_, "reconciled": int(n or 0)}


def tx_out(
    t: BudgetTx, payees: dict[uuid.UUID, str], others: dict[uuid.UUID, uuid.UUID]
) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "account_id": str(t.account_id),
        "date": t.date.isoformat(),
        "amount": t.amount,
        "payee": payees.get(t.payee_id) if t.payee_id else None,
        "category_id": str(t.category_id) if t.category_id else None,
        "notes": t.notes,
        "cleared": t.cleared,
        "reconciled": t.reconciled,
        "is_parent": t.is_parent,
        "parent_id": str(t.parent_id) if t.parent_id else None,
        "transfer_account_id": str(others[t.transfer_id]) if t.transfer_id in others else None,
        "schedule_id": str(t.schedule_id) if t.schedule_id else None,
    }


async def list_tx(
    session: AsyncSession,
    b: BudgetBook,
    *,
    account_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    q: str = "",
    start: date | None = None,
    end: date | None = None,
    uncategorized: bool = False,
    limit: int = 200,
    offset: int = 0,
    only: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Transacties, nieuwste eerst, met hun delen; bij één rekening ook het lopende saldo."""
    where = [BudgetTx.book_id == b.id, BudgetTx.parent_id.is_(None)]
    if only is not None:
        where.append(BudgetTx.id == only)
    if account_id is not None:
        where.append(BudgetTx.account_id == account_id)
    if start is not None:
        where.append(BudgetTx.date >= start)
    if end is not None:
        where.append(BudgetTx.date <= end)
    if category_id is not None:
        sub = select(BudgetTx.parent_id).where(BudgetTx.category_id == category_id)
        where.append(or_(BudgetTx.category_id == category_id, BudgetTx.id.in_(sub)))
    if uncategorized:
        on = select(BudgetAccount.id).where(
            BudgetAccount.book_id == b.id, BudgetAccount.on_budget.is_(True)
        )
        where += [
            BudgetTx.category_id.is_(None),
            BudgetTx.is_parent.is_(False),
            BudgetTx.transfer_id.is_(None),
            BudgetTx.account_id.in_(on),
        ]
    if q.strip():
        like = f"%{q.strip().lower()}%"
        pids = select(BudgetPayee.id).where(
            BudgetPayee.book_id == b.id, func.lower(BudgetPayee.name).like(like)
        )
        where.append(or_(func.lower(BudgetTx.notes).like(like), BudgetTx.payee_id.in_(pids)))
    total = int(await session.scalar(select(func.count()).select_from(BudgetTx).where(*where)) or 0)
    rows = list(
        (
            await session.scalars(
                select(BudgetTx)
                .where(*where)
                .order_by(BudgetTx.date.desc(), BudgetTx.created_at.desc(), BudgetTx.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    kids = (
        list(
            (
                await session.scalars(
                    select(BudgetTx)
                    .where(BudgetTx.parent_id.in_([t.id for t in rows if t.is_parent]))
                    .order_by(BudgetTx.created_at, BudgetTx.id)
                )
            ).all()
        )
        if any(t.is_parent for t in rows)
        else []
    )
    pids_ = {t.payee_id for t in rows + kids if t.payee_id}
    payees = (
        dict(
            (
                await session.execute(
                    select(BudgetPayee.id, BudgetPayee.name).where(BudgetPayee.id.in_(pids_))
                )
            ).all()
        )
        if pids_
        else {}
    )
    tids = [t.transfer_id for t in rows if t.transfer_id]
    others = (
        dict(
            (
                await session.execute(
                    select(BudgetTx.id, BudgetTx.account_id).where(BudgetTx.id.in_(tids))
                )
            ).all()
        )
        if tids
        else {}
    )
    by_parent: dict[uuid.UUID, list[BudgetTx]] = {}
    for k in kids:
        by_parent.setdefault(k.parent_id, []).append(k)  # type: ignore[arg-type]
    items = []
    running = None
    if account_id is not None:
        # Het saldo na de nieuwste getoonde: alles tot en met die regel
        if rows:
            newest = rows[0]
            running = int(
                await session.scalar(
                    select(func.coalesce(func.sum(BudgetTx.amount), 0)).where(
                        BudgetTx.account_id == account_id,
                        BudgetTx.parent_id.is_(None),
                        or_(
                            BudgetTx.date < newest.date,
                            (BudgetTx.date == newest.date)
                            & (BudgetTx.created_at <= newest.created_at),
                        ),
                    )
                )
                or 0
            )
            # Wat op dezelfde dag later gemaakt is maar door de sortering na newest komt: geen
            # (de sortering is date desc, created_at desc), dus running klopt voor rows[0]
    for t in rows:
        out = tx_out(t, payees, others)
        out["splits"] = [tx_out(k, payees, others) for k in by_parent.get(t.id, [])]
        if running is not None and not (
            start or end or q.strip() or category_id or uncategorized or only
        ):
            out["balance"] = running
            running -= t.amount
        items.append(out)
    return {"items": items, "total": total}
