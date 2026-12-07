"""Budget (plugin budget, docs/budget.md): een envelopbudget zoals Actual Budget.

Onder /api/v1/budget (b = boek, a = rekening, c = categorie, t = transactie, m = JJJJ-MM):

    GET/POST /books; PATCH/DELETE /books/{b} (verwijderen: alleen de eigenaar)
    PUT    /books/{b}/members        {emails} (alleen de eigenaar)
    PUT    /import/actual?name=      zip uit Actual (ruwe body) → {book, stats}

    GET/POST /books/{b}/accounts; PATCH/DELETE /books/{b}/accounts/{a}
    POST   .../accounts/{a}/reconcile  {balance} → {adjustment, reconciled}
    POST   .../accounts/{a}/import     {text, format?, mapping?, order?} → {added, skipped}
    POST   /books/{b}/import/preview   {text} → kolommen, voorbeeld, gok

    GET    /books/{b}/categories; POST /groups, /categories; PATCH/DELETE /groups/{g},
           /categories/{c} (DELETE ?to= verhuist transacties en budget)
    GET    /books/{b}/payees; PATCH /payees/{p} {name?, category_id?, merge_into?}

    GET    /books/{b}/transactions?account=&category=&q=&from=&to=&uncategorized=
    POST   /books/{b}/transactions     {account_id, date, amount, payee?, category_id?, notes?,
                                        cleared?, splits?, transfer_account_id?}
    PATCH/DELETE /books/{b}/transactions/{t}; POST /transactions/bulk
    GET    /books/{b}/export.csv

    GET    /books/{b}/months/{m}       het budget van die maand
    PUT    .../months/{m}/categories/{c}  {amount}
    POST   .../months/{m}/fill         {how: vorige, uitgaven, gemiddeld3, doelen of leeg}
    POST   .../months/{m}/move         {from_id?, to_id?, amount} (leeg = Te budgetteren)
    PUT    .../months/{m}/hold         {amount}

    GET    /books/{b}/reports?from=&to=
    GET/POST /books/{b}/rules; PATCH/DELETE /rules/{r}; POST /rules/apply
    GET/POST /books/{b}/schedules; PATCH/DELETE /schedules/{s}; POST /schedules/{s}/post|skip
    POST   /books/{b}/schedules/from-thuis  {account_id} (vaste kosten uit Thuis)

Bedragen altijd in centen (uitgaven negatief). Niet voor gasten.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from app.budget import actual, calc, imports, reports, schedules, store
from app.db import Session
from app.errors import fail
from app.models import (
    BudgetAccount,
    BudgetBook,
    BudgetCategory,
    BudgetGroup,
    BudgetMonth,
    BudgetPayee,
    BudgetRule,
    BudgetSchedule,
    BudgetTx,
    User,
)
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/budget", tags=["budget"])
MAX_ACTUAL = 300 * 1024 * 1024


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


def not_found():
    return fail(404, "not_found", "Niet gevonden")


def invalid(e: Exception):
    return fail(422, "budget_invalid", str(e) or "Ongeldige invoer")


async def _book(session, user, book_id: uuid.UUID) -> BudgetBook:
    try:
        return await store.book(session, user, book_id)
    except store.NotFound:
        raise not_found() from None


def _month(m: str) -> int:
    try:
        return calc.parse_month(m)
    except ValueError as e:
        raise invalid(e) from None


# --- boeken ---------------------------------------------------------------------------------


class BookIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    currency: str = Field("EUR", min_length=3, max_length=3)


class BookPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    currency: str | None = Field(None, min_length=3, max_length=3)


class MembersIn(BaseModel):
    emails: list[str] = Field(default_factory=list, max_length=50)


async def _book_out(session, b: BudgetBook, user) -> dict[str, Any]:
    members = []
    if b.members:
        ids = [uuid.UUID(str(x)) for x in b.members]
        members = [
            {"id": str(u.id), "email": u.email, "name": u.display_name}
            for u in (await session.scalars(select(User).where(User.id.in_(ids)))).all()
        ]
    return {
        "id": str(b.id),
        "name": b.name,
        "currency": b.currency,
        "owner": b.owner_id == user.id,
        "members": members,
        "source": (b.settings or {}).get("source"),
    }


@router.get("/books")
async def list_books(user: Me, session: Session) -> dict[str, Any]:
    return {"items": [await _book_out(session, b, user) for b in await store.books(session, user)]}


@router.post("/books", status_code=201)
async def add_book(body: BookIn, user: Me, session: Session) -> dict[str, Any]:
    try:
        b = await store.create_book(session, user, body.name, body.currency)
    except store.Invalid as e:
        raise invalid(e) from None
    return await _book_out(session, b, user)


@router.patch("/books/{book_id}")
async def change_book(
    book_id: uuid.UUID, body: BookPatch, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    if body.name:
        b.name = body.name.strip()[:200]
    if body.currency:
        b.currency = body.currency.upper()
    await session.commit()
    return await _book_out(session, b, user)


@router.delete("/books/{book_id}", status_code=204)
async def remove_book(book_id: uuid.UUID, user: Me, session: Session) -> Response:
    b = await _book(session, user, book_id)
    if b.owner_id != user.id:
        raise fail(403, "budget_owner", "Alleen de eigenaar kan een budget verwijderen")
    await session.delete(b)
    await session.commit()
    return Response(status_code=204)


@router.put("/books/{book_id}/members")
async def set_members(
    book_id: uuid.UUID, body: MembersIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    if b.owner_id != user.id:
        raise fail(403, "budget_owner", "Alleen de eigenaar kiest wie meewerkt")
    emails = {e.strip().lower() for e in body.emails if e.strip()}
    found = (
        (await session.scalars(select(User).where(func.lower(User.email).in_(emails)))).all()
        if emails
        else []
    )
    missing = emails - {u.email.lower() for u in found}
    if missing:
        raise fail(422, "budget_invalid", f"Onbekende gebruiker: {', '.join(sorted(missing))}")
    b.members = [str(u.id) for u in found if u.id != user.id and u.role != "guest"]
    await session.commit()
    return await _book_out(session, b, user)


@router.put("/import/actual", status_code=201)
async def import_actual(
    request: Request, user: Me, session: Session, name: str = ""
) -> dict[str, Any]:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_ACTUAL:
            raise fail(413, "too_large", "Te groot (hooguit 300 MB)")
    if not data:
        raise fail(422, "budget_import", "Geef de zip uit Actual")
    try:
        b, stats = await actual.import_zip(session, user, bytes(data), name[:200])
    except (actual.ActualError, store.Invalid) as e:
        raise fail(422, "budget_import", str(e)) from None
    return {"book": await _book_out(session, b, user), "stats": stats}


# --- rekeningen -----------------------------------------------------------------------------


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = "checking"
    on_budget: bool = True
    balance: int = 0
    date: dt.date | None = None


class AccountPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    kind: str | None = None
    on_budget: bool | None = None
    closed: bool | None = None
    notes: str | None = Field(None, max_length=5000)
    sort: int | None = None


def _account_out(a: BudgetAccount, bal: dict[str, int] | None) -> dict[str, Any]:
    bal = bal or {"total": 0, "cleared": 0, "uncleared": 0}
    return {
        "id": str(a.id),
        "name": a.name,
        "kind": a.kind,
        "on_budget": a.on_budget,
        "closed": a.closed,
        "notes": a.notes,
        "sort": a.sort,
        "balance": bal["total"],
        "cleared": bal["cleared"],
        "uncleared": bal["uncleared"],
    }


async def _account(session, b, account_id) -> BudgetAccount:
    try:
        return await store.account(session, b, account_id)
    except store.NotFound:
        raise not_found() from None


@router.get("/books/{book_id}/accounts")
async def accounts(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    bal = await store.balances(session, b)
    rows = (
        await session.scalars(
            select(BudgetAccount)
            .where(BudgetAccount.book_id == b.id)
            .order_by(BudgetAccount.closed, BudgetAccount.sort, BudgetAccount.name)
        )
    ).all()
    return {"items": [_account_out(a, bal.get(a.id)) for a in rows]}


@router.post("/books/{book_id}/accounts", status_code=201)
async def add_account(
    book_id: uuid.UUID, body: AccountIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    try:
        a = await store.create_account(
            session, b, body.name, body.kind, body.on_budget, body.balance, body.date
        )
    except store.Invalid as e:
        raise invalid(e) from None
    return _account_out(a, (await store.balances(session, b)).get(a.id))


@router.patch("/books/{book_id}/accounts/{account_id}")
async def change_account(
    book_id: uuid.UUID, account_id: uuid.UUID, body: AccountPatch, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    a = await _account(session, b, account_id)
    if body.kind is not None:
        if body.kind not in store.KINDS:
            raise invalid(store.Invalid("Onbekende soort rekening"))
        a.kind = body.kind
    for k in ("name", "on_budget", "closed", "notes", "sort"):
        v = getattr(body, k)
        if v is not None:
            setattr(a, k, v)
    if body.on_budget is False:
        # Buiten het budget: geen categorieën meer (zoals Actual)
        await session.execute(
            update(BudgetTx).where(BudgetTx.account_id == a.id).values(category_id=None)
        )
    await session.commit()
    return _account_out(a, (await store.balances(session, b)).get(a.id))


@router.delete("/books/{book_id}/accounts/{account_id}", status_code=204)
async def remove_account(
    book_id: uuid.UUID, account_id: uuid.UUID, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    a = await _account(session, b, account_id)
    # De andere helft van overschrijvingen verliest haar tegenrekening: gewone transactie
    halves = select(BudgetTx.transfer_id).where(
        BudgetTx.account_id == a.id, BudgetTx.transfer_id.is_not(None)
    )
    await session.execute(update(BudgetTx).where(BudgetTx.id.in_(halves)).values(transfer_id=None))
    await session.delete(a)
    await session.commit()
    return Response(status_code=204)


class ReconcileIn(BaseModel):
    balance: int


@router.post("/books/{book_id}/accounts/{account_id}/reconcile")
async def reconcile(
    book_id: uuid.UUID, account_id: uuid.UUID, body: ReconcileIn, user: Me, session: Session
) -> dict[str, int]:
    b = await _book(session, user, book_id)
    a = await _account(session, b, account_id)
    return await store.reconcile(session, b, a, body.balance)


class ImportIn(BaseModel):
    text: str = Field(min_length=1, max_length=imports.MAX_TEXT)
    format: Literal["auto", "csv", "ofx", "qfx", "qif", "camt"] = "auto"
    mapping: dict[str, int | None] | None = None
    order: Literal["", "dmy", "mdy"] = ""
    cleared: bool = True


class PreviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=imports.MAX_TEXT)


@router.post("/books/{book_id}/import/preview")
async def preview(
    book_id: uuid.UUID, body: PreviewIn, user: Me, session: Session
) -> dict[str, Any]:
    await _book(session, user, book_id)
    try:
        return imports.preview(body.text)
    except imports.ImportFailed as e:
        raise fail(422, "budget_import", str(e)) from None


@router.post("/books/{book_id}/accounts/{account_id}/import")
async def import_file(
    book_id: uuid.UUID, account_id: uuid.UUID, body: ImportIn, user: Me, session: Session
) -> dict[str, int]:
    b = await _book(session, user, book_id)
    a = await _account(session, b, account_id)
    try:
        rows = imports.parse(body.format, body.text, body.mapping, body.order)
        return await imports.import_rows(session, b, a, rows, body.cleared)
    except (imports.ImportFailed, store.Invalid) as e:
        raise fail(422, "budget_import", str(e)) from None


# --- categorieën ----------------------------------------------------------------------------


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    is_income: bool = False


class GroupPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    hidden: bool | None = None
    sort: int | None = None


class CategoryIn(BaseModel):
    group_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)


class CategoryPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    group_id: uuid.UUID | None = None
    hidden: bool | None = None
    rollover: bool | None = None
    goal: dict[str, Any] | None = None
    clear_goal: bool = False
    notes: str | None = Field(None, max_length=5000)
    sort: int | None = None


def _check_goal(goal: dict[str, Any]) -> dict[str, Any]:
    kind = goal.get("type")
    try:
        amount = int(goal.get("amount"))
    except (TypeError, ValueError):
        raise invalid(store.Invalid("Geef het bedrag van het doel in centen")) from None
    if kind == "monthly":
        return {"type": "monthly", "amount": max(0, amount)}
    if kind == "target":
        try:
            by = calc.parse_month(str(goal.get("by") or ""))
        except ValueError as e:
            raise invalid(e) from None
        return {"type": "target", "amount": max(0, amount), "by": calc.text(by)}
    raise invalid(store.Invalid("Een doel is monthly of target"))


@router.get("/books/{book_id}/categories")
async def categories(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    groups = (
        await session.scalars(
            select(BudgetGroup)
            .where(BudgetGroup.book_id == b.id)
            .order_by(BudgetGroup.is_income, BudgetGroup.sort, BudgetGroup.name)
        )
    ).all()
    cats = (
        await session.scalars(
            select(BudgetCategory)
            .where(BudgetCategory.book_id == b.id)
            .order_by(BudgetCategory.sort, BudgetCategory.name)
        )
    ).all()
    return {
        "groups": [
            {
                "id": str(g.id),
                "name": g.name,
                "is_income": g.is_income,
                "hidden": g.hidden,
                "sort": g.sort,
                "categories": [
                    {
                        "id": str(c.id),
                        "name": c.name,
                        "hidden": c.hidden,
                        "rollover": c.rollover,
                        "goal": c.goal,
                        "notes": c.notes,
                        "sort": c.sort,
                    }
                    for c in cats
                    if c.group_id == g.id
                ],
            }
            for g in groups
        ]
    }


@router.post("/books/{book_id}/groups", status_code=201)
async def add_group(
    book_id: uuid.UUID, body: GroupIn, user: Me, session: Session
) -> dict[str, str]:
    b = await _book(session, user, book_id)
    n = await session.scalar(
        select(func.count()).select_from(BudgetGroup).where(BudgetGroup.book_id == b.id)
    )
    g = BudgetGroup(
        book_id=b.id, name=body.name.strip(), is_income=body.is_income, sort=int(n or 0)
    )
    session.add(g)
    await session.commit()
    return {"id": str(g.id)}


@router.patch("/books/{book_id}/groups/{group_id}", status_code=204)
async def change_group(
    book_id: uuid.UUID, group_id: uuid.UUID, body: GroupPatch, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    try:
        g = await store.group(session, b, group_id)
    except store.NotFound:
        raise not_found() from None
    for k in ("name", "hidden", "sort"):
        v = getattr(body, k)
        if v is not None:
            setattr(g, k, v)
    await session.commit()
    return Response(status_code=204)


@router.delete("/books/{book_id}/groups/{group_id}", status_code=204)
async def remove_group(
    book_id: uuid.UUID, group_id: uuid.UUID, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    try:
        g = await store.group(session, b, group_id)
    except store.NotFound:
        raise not_found() from None
    await session.delete(g)
    await session.commit()
    return Response(status_code=204)


@router.post("/books/{book_id}/categories", status_code=201)
async def add_category(
    book_id: uuid.UUID, body: CategoryIn, user: Me, session: Session
) -> dict[str, str]:
    b = await _book(session, user, book_id)
    try:
        g = await store.group(session, b, body.group_id)
    except store.NotFound:
        raise not_found() from None
    n = await session.scalar(
        select(func.count()).select_from(BudgetCategory).where(BudgetCategory.group_id == g.id)
    )
    c = BudgetCategory(book_id=b.id, group_id=g.id, name=body.name.strip(), sort=int(n or 0))
    session.add(c)
    await session.commit()
    return {"id": str(c.id)}


async def _category(session, b, cat_id) -> BudgetCategory:
    try:
        return await store.category(session, b, cat_id)
    except store.NotFound:
        raise not_found() from None


@router.patch("/books/{book_id}/categories/{cat_id}", status_code=204)
async def change_category(
    book_id: uuid.UUID, cat_id: uuid.UUID, body: CategoryPatch, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    c = await _category(session, b, cat_id)
    if body.group_id is not None:
        try:
            c.group_id = (await store.group(session, b, body.group_id)).id
        except store.NotFound:
            raise not_found() from None
    for k in ("name", "hidden", "rollover", "notes", "sort"):
        v = getattr(body, k)
        if v is not None:
            setattr(c, k, v)
    if body.clear_goal:
        c.goal = None
    elif body.goal is not None:
        c.goal = _check_goal(body.goal)
    await session.commit()
    return Response(status_code=204)


@router.delete("/books/{book_id}/categories/{cat_id}", status_code=204)
async def remove_category(
    book_id: uuid.UUID, cat_id: uuid.UUID, user: Me, session: Session, to: uuid.UUID | None = None
) -> Response:
    b = await _book(session, user, book_id)
    c = await _category(session, b, cat_id)
    if to is not None:
        target = await _category(session, b, to)
        await session.execute(
            update(BudgetTx).where(BudgetTx.category_id == c.id).values(category_id=target.id)
        )
        # Het gebudgetteerde schuift mee
        for row in (
            await session.scalars(select(BudgetMonth).where(BudgetMonth.category_id == c.id))
        ).all():
            other = await session.scalar(
                select(BudgetMonth).where(
                    BudgetMonth.category_id == target.id, BudgetMonth.month == row.month
                )
            )
            if other is None:
                row.category_id = target.id
            else:
                other.amount += row.amount
                await session.delete(row)
        await session.flush()
    await session.delete(c)
    await session.commit()
    return Response(status_code=204)


# --- begunstigden ---------------------------------------------------------------------------


class PayeePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=300)
    category_id: uuid.UUID | None = None
    merge_into: uuid.UUID | None = None


@router.get("/books/{book_id}/payees")
async def payees(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    counts = dict(
        (
            await session.execute(
                select(BudgetTx.payee_id, func.count())
                .where(BudgetTx.book_id == b.id, BudgetTx.parent_id.is_(None))
                .group_by(BudgetTx.payee_id)
            )
        ).all()
    )
    rows = (
        await session.scalars(
            select(BudgetPayee)
            .where(BudgetPayee.book_id == b.id)
            .order_by(func.lower(BudgetPayee.name))
        )
    ).all()
    return {
        "items": [
            {
                "id": str(p.id),
                "name": p.name,
                "category_id": str(p.category_id) if p.category_id else None,
                "count": int(counts.get(p.id, 0)),
            }
            for p in rows
        ]
    }


@router.patch("/books/{book_id}/payees/{payee_id}", status_code=204)
async def change_payee(
    book_id: uuid.UUID, payee_id: uuid.UUID, body: PayeePatch, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    p = await session.get(BudgetPayee, payee_id)
    if p is None or p.book_id != b.id:
        raise not_found()
    if body.merge_into is not None:
        target = await session.get(BudgetPayee, body.merge_into)
        if target is None or target.book_id != b.id or target.id == p.id:
            raise not_found()
        for model in (BudgetTx, BudgetSchedule):
            await session.execute(
                update(model).where(model.payee_id == p.id).values(payee_id=target.id)
            )
        await session.delete(p)
        await session.commit()
        return Response(status_code=204)
    if body.name:
        p.name = store.clean_payee(body.name)
    if "category_id" in body.model_fields_set:
        try:
            p.category_id = await store.check_category(session, b, body.category_id)
        except store.NotFound:
            raise not_found() from None
    await session.commit()
    return Response(status_code=204)


# --- transacties ----------------------------------------------------------------------------


class SplitIn(BaseModel):
    amount: int
    category_id: uuid.UUID | None = None
    notes: str = Field("", max_length=2000)


class TxIn(BaseModel):
    account_id: uuid.UUID
    date: dt.date
    amount: int
    payee: str = Field("", max_length=300)
    category_id: uuid.UUID | None = None
    notes: str = Field("", max_length=5000)
    cleared: bool = False
    splits: list[SplitIn] | None = Field(None, max_length=100)
    transfer_account_id: uuid.UUID | None = None


class TxPatch(BaseModel):
    account_id: uuid.UUID | None = None
    date: dt.date | None = None
    amount: int | None = None
    payee: str | None = Field(None, max_length=300)
    category_id: uuid.UUID | None = None
    notes: str | None = Field(None, max_length=5000)
    cleared: bool | None = None
    splits: list[SplitIn] | None = Field(None, max_length=100)


class BulkIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)
    category_id: uuid.UUID | None = None
    set_category: bool = False
    cleared: bool | None = None
    delete: bool = False


async def _one(session, b, tx_id) -> dict[str, Any]:
    """Eén transactie zoals in de lijst (een deel: de hele gesplitste transactie)."""
    t = await store.tx(session, b, tx_id)
    rows = await store.list_tx(session, b, limit=1, only=t.parent_id or t.id)
    return rows["items"][0] if rows["items"] else {"id": str(t.id)}


@router.get("/books/{book_id}/transactions")
async def transactions(
    book_id: uuid.UUID,
    user: Me,
    session: Session,
    account: uuid.UUID | None = None,
    category: uuid.UUID | None = None,
    q: str = "",
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    uncategorized: bool = False,
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    return await store.list_tx(
        session,
        b,
        account_id=account,
        category_id=category,
        q=q[:200],
        start=start,
        end=end,
        uncategorized=uncategorized,
        limit=limit,
        offset=offset,
    )


@router.post("/books/{book_id}/transactions", status_code=201)
async def add_tx(book_id: uuid.UUID, body: TxIn, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    if await store.count(session, b) >= store.MAX_TX:
        raise invalid(store.Invalid("Te veel transacties in dit budget"))
    try:
        t = await store.add_tx(
            session,
            b,
            account_id=body.account_id,
            day=body.date,
            amount=body.amount,
            payee_name=body.payee,
            category_id=body.category_id,
            notes=body.notes,
            cleared=body.cleared,
            splits=[s.model_dump() for s in body.splits] if body.splits else None,
            transfer_account_id=body.transfer_account_id,
            use_rules=await store.rules(session, b),
        )
    except store.NotFound:
        raise not_found() from None
    except store.Invalid as e:
        raise invalid(e) from None
    await session.commit()
    return await _one(session, b, t.id)


@router.patch("/books/{book_id}/transactions/{tx_id}")
async def change_tx(
    book_id: uuid.UUID, tx_id: uuid.UUID, body: TxPatch, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    try:
        t = await store.tx(session, b, tx_id)
        ch = body.model_dump(exclude_unset=True)
        splits = ch.pop("splits", None)
        if splits is not None and t.parent_id is None and t.transfer_id is None:
            # Met de delen erbij: eerst het totaal (een gesplitste transactie verandert haar
            # totaal niet zelf), dan splitsen of net niet meer (en dan pas de categorie)
            amount = ch.pop("amount", None)
            if amount is not None and int(amount) != t.amount:
                if t.reconciled:
                    raise store.Invalid("Een afgestemde transactie kan geen ander bedrag krijgen")
                t.amount = int(amount)
            if splits:
                ch.pop("category_id", None)
                await store.change_tx(session, b, t, ch)
                await store.set_splits(session, b, t, splits)
            else:
                await store.set_splits(session, b, t, [])
                await store.change_tx(session, b, t, ch)
        else:
            await store.change_tx(session, b, t, ch)
            if splits is not None:
                await store.set_splits(session, b, t, splits)
    except store.NotFound:
        raise not_found() from None
    except store.Invalid as e:
        await session.rollback()
        raise invalid(e) from None
    await session.commit()
    return await _one(session, b, t.id)


@router.delete("/books/{book_id}/transactions/{tx_id}", status_code=204)
async def remove_tx(book_id: uuid.UUID, tx_id: uuid.UUID, user: Me, session: Session) -> Response:
    b = await _book(session, user, book_id)
    try:
        t = await store.tx(session, b, tx_id)
    except store.NotFound:
        raise not_found() from None
    await store.remove_tx(session, t)
    await session.commit()
    return Response(status_code=204)


@router.post("/books/{book_id}/transactions/bulk")
async def bulk(book_id: uuid.UUID, body: BulkIn, user: Me, session: Session) -> dict[str, int]:
    b = await _book(session, user, book_id)
    rows = (
        await session.scalars(
            select(BudgetTx).where(BudgetTx.book_id == b.id, BudgetTx.id.in_(body.ids))
        )
    ).all()
    n = 0
    try:
        for t in rows:
            if body.delete:
                await store.remove_tx(session, t)
            else:
                ch: dict[str, Any] = {}
                if body.set_category and not t.is_parent and t.transfer_id is None:
                    ch["category_id"] = body.category_id
                if body.cleared is not None:
                    ch["cleared"] = body.cleared
                if ch:
                    await store.change_tx(session, b, t, ch)
            n += 1
    except store.NotFound:
        raise not_found() from None
    except store.Invalid as e:
        await session.rollback()
        raise invalid(e) from None
    await session.commit()
    return {"changed": n}


@router.get("/books/{book_id}/export.csv")
async def export_csv(book_id: uuid.UUID, user: Me, session: Session) -> Response:
    b = await _book(session, user, book_id)
    accounts_ = dict(
        (
            await session.execute(
                select(BudgetAccount.id, BudgetAccount.name).where(BudgetAccount.book_id == b.id)
            )
        ).all()
    )
    cats = dict(
        (
            await session.execute(
                select(BudgetCategory.id, BudgetCategory.name).where(BudgetCategory.book_id == b.id)
            )
        ).all()
    )
    payees_ = dict(
        (
            await session.execute(
                select(BudgetPayee.id, BudgetPayee.name).where(BudgetPayee.book_id == b.id)
            )
        ).all()
    )
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(
        [
            "Datum",
            "Rekening",
            "Begunstigde",
            "Categorie",
            "Notities",
            "Bedrag",
            "Afgepunt",
            "Gesplitst",
        ]
    )
    rows = await session.scalars(
        select(BudgetTx)
        .where(BudgetTx.book_id == b.id, BudgetTx.is_parent.is_(False))
        .order_by(BudgetTx.date, BudgetTx.created_at)
    )
    for t in rows.all():
        w.writerow(
            [
                t.date.isoformat(),
                accounts_.get(t.account_id, ""),
                payees_.get(t.payee_id, "") if t.payee_id else "",
                cats.get(t.category_id, "") if t.category_id else "",
                t.notes,
                f"{t.amount / 100:.2f}".replace(".", ","),
                "ja" if t.cleared else "",
                "ja" if t.parent_id else "",
            ]
        )
    return Response(
        "﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="budget.csv"'},
    )


# --- maanden --------------------------------------------------------------------------------


class AmountIn(BaseModel):
    amount: int


class FillIn(BaseModel):
    how: Literal["vorige", "uitgaven", "gemiddeld3", "doelen", "leeg"]


class MoveIn(BaseModel):
    from_id: uuid.UUID | None = None
    to_id: uuid.UUID | None = None
    amount: int = Field(gt=0)


async def _sheet(session, b, m: int) -> tuple[calc.Data, dict[int, calc.Month]]:
    data = await calc.load(session, b)
    return data, calc.run(data, b, m)


async def _set_budget(session, b, cat_id: uuid.UUID, m: int, amount: int) -> None:
    row = await session.scalar(
        select(BudgetMonth).where(BudgetMonth.category_id == cat_id, BudgetMonth.month == m)
    )
    if row is None:
        session.add(BudgetMonth(book_id=b.id, category_id=cat_id, month=m, amount=amount))
    else:
        row.amount = amount
    await session.flush()


@router.get("/books/{book_id}/months/{month}")
async def month(book_id: uuid.UUID, month: str, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    m = _month(month)
    data, months = await _sheet(session, b, m)
    out = calc.month_out(data, months[m])
    rows = (
        await session.scalars(
            select(BudgetSchedule).where(
                BudgetSchedule.book_id == b.id, BudgetSchedule.active.is_(True)
            )
        )
    ).all()
    last = calc.first_day(calc.add(m, 1))
    from datetime import timedelta

    out["planned"] = [
        x
        for x in schedules.upcoming(list(rows), last - timedelta(days=1))
        if x["date"] >= calc.first_day(m).isoformat()
    ]
    return out


@router.put("/books/{book_id}/months/{month}/categories/{cat_id}")
async def set_budget(
    book_id: uuid.UUID, month: str, cat_id: uuid.UUID, body: AmountIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    m = _month(month)
    c = await _category(session, b, cat_id)
    await _set_budget(session, b, c.id, m, body.amount)
    await session.commit()
    data, months = await _sheet(session, b, m)
    return calc.month_out(data, months[m])


@router.post("/books/{book_id}/months/{month}/fill")
async def fill(
    book_id: uuid.UUID, month: str, body: FillIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    m = _month(month)
    data, months = await _sheet(session, b, m)
    for cid, amount in calc.fill_amounts(data, months, m, body.how).items():
        await _set_budget(session, b, cid, m, amount)
    await session.commit()
    data, months = await _sheet(session, b, m)
    return calc.month_out(data, months[m])


@router.post("/books/{book_id}/months/{month}/move")
async def move(
    book_id: uuid.UUID, month: str, body: MoveIn, user: Me, session: Session
) -> dict[str, Any]:
    """Geld verplaatsen: van een envelop naar een andere (of naar/van Te budgetteren)."""
    b = await _book(session, user, book_id)
    m = _month(month)
    if body.from_id is None and body.to_id is None:
        raise invalid(store.Invalid("Kies van waar en naar waar"))
    for cid, sign in ((body.from_id, -1), (body.to_id, 1)):
        if cid is None:
            continue
        c = await _category(session, b, cid)
        row = await session.scalar(
            select(BudgetMonth).where(BudgetMonth.category_id == c.id, BudgetMonth.month == m)
        )
        await _set_budget(session, b, c.id, m, (row.amount if row else 0) + sign * body.amount)
    await session.commit()
    data, months = await _sheet(session, b, m)
    return calc.month_out(data, months[m])


@router.put("/books/{book_id}/months/{month}/hold")
async def hold(
    book_id: uuid.UUID, month: str, body: AmountIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    m = _month(month)
    h = dict((b.settings or {}).get("hold") or {})
    if body.amount > 0:
        h[str(m)] = body.amount
    else:
        h.pop(str(m), None)
    b.settings = {**(b.settings or {}), "hold": h}
    await session.commit()
    data, months = await _sheet(session, b, m)
    return calc.month_out(data, months[m])


@router.get("/books/{book_id}/reports")
async def report(
    book_id: uuid.UUID,
    user: Me,
    session: Session,
    start: Annotated[str | None, Query(alias="from")] = None,
    end: Annotated[str | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    e = _month(end) if end else calc.key(date.today())
    s = _month(start) if start else calc.add(e, -11)
    if s > e:
        s, e = e, s
    return await reports.report(session, b, s, e)


# --- regels ---------------------------------------------------------------------------------


class RuleIn(BaseModel):
    conditions: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=10)


def _rule_out(r: BudgetRule) -> dict[str, Any]:
    return {"id": str(r.id), "conditions": r.conditions, "actions": r.actions, "sort": r.sort}


@router.get("/books/{book_id}/rules")
async def list_rules(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    return {"items": [_rule_out(r) for r in await store.rules(session, b)]}


@router.post("/books/{book_id}/rules", status_code=201)
async def add_rule(book_id: uuid.UUID, body: RuleIn, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    try:
        store.check_rule(body.conditions, body.actions)
    except store.Invalid as e:
        raise invalid(e) from None
    n = await session.scalar(
        select(func.count()).select_from(BudgetRule).where(BudgetRule.book_id == b.id)
    )
    r = BudgetRule(book_id=b.id, conditions=body.conditions, actions=body.actions, sort=int(n or 0))
    session.add(r)
    await session.commit()
    return _rule_out(r)


@router.patch("/books/{book_id}/rules/{rule_id}")
async def change_rule(
    book_id: uuid.UUID, rule_id: uuid.UUID, body: RuleIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    r = await session.get(BudgetRule, rule_id)
    if r is None or r.book_id != b.id:
        raise not_found()
    try:
        store.check_rule(body.conditions, body.actions)
    except store.Invalid as e:
        raise invalid(e) from None
    r.conditions, r.actions = body.conditions, body.actions
    await session.commit()
    return _rule_out(r)


@router.delete("/books/{book_id}/rules/{rule_id}", status_code=204)
async def remove_rule(
    book_id: uuid.UUID, rule_id: uuid.UUID, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    await session.execute(
        delete(BudgetRule).where(BudgetRule.id == rule_id, BudgetRule.book_id == b.id)
    )
    await session.commit()
    return Response(status_code=204)


@router.post("/books/{book_id}/rules/apply")
async def apply_rules(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, int]:
    """De regels toepassen op de transacties zonder categorie."""
    b = await _book(session, user, book_id)
    rows = await store.rules(session, b)
    payees_ = dict(
        (
            await session.execute(
                select(BudgetPayee.id, BudgetPayee.name).where(BudgetPayee.book_id == b.id)
            )
        ).all()
    )
    found = await store.list_tx(session, b, uncategorized=True, limit=2000)
    n = 0
    for item in found["items"]:
        t = await session.get(BudgetTx, uuid.UUID(item["id"]))
        if t is None:
            continue
        set_ = store.apply_rules(
            rows, payees_.get(t.payee_id, "") if t.payee_id else "", t.notes, t.amount
        )
        if set_.get("category"):
            try:
                t.category_id = await store.check_category(session, b, uuid.UUID(set_["category"]))
                n += 1
            except (store.NotFound, ValueError):
                continue
    await session.commit()
    return {"changed": n}


# --- vaste transacties ----------------------------------------------------------------------


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    account_id: uuid.UUID
    payee: str = Field("", max_length=300)
    category_id: uuid.UUID | None = None
    amount: int
    next_date: date
    every: int = Field(1, ge=1, le=365)
    unit: Literal["day", "week", "month", "year"] = "month"
    auto: bool = False
    active: bool = True
    notes: str = Field("", max_length=2000)


class FromThuisIn(BaseModel):
    account_id: uuid.UUID


async def _fill_schedule(session, b, s: BudgetSchedule, body: ScheduleIn) -> None:
    a = await _account(session, b, body.account_id)
    try:
        cat = await store.check_category(session, b, body.category_id)
    except store.NotFound:
        raise not_found() from None
    p = await store.payee(session, b, body.payee)
    s.name, s.account_id, s.category_id = body.name.strip(), a.id, cat
    s.payee_id = p.id if p else None
    s.amount, s.next_date, s.every, s.unit = body.amount, body.next_date, body.every, body.unit
    s.auto, s.active, s.notes = body.auto, body.active, body.notes


@router.get("/books/{book_id}/schedules")
async def list_schedules(book_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    rows = (
        await session.scalars(
            select(BudgetSchedule)
            .where(BudgetSchedule.book_id == b.id)
            .order_by(BudgetSchedule.next_date)
        )
    ).all()
    payees_ = dict(
        (
            await session.execute(
                select(BudgetPayee.id, BudgetPayee.name).where(BudgetPayee.book_id == b.id)
            )
        ).all()
    )
    items = []
    for s in rows:
        out = schedules.schedule_out(s)
        out["payee"] = payees_.get(s.payee_id, "") if s.payee_id else ""
        items.append(out)
    from datetime import timedelta

    return {
        "items": items,
        "upcoming": schedules.upcoming(list(rows), date.today() + timedelta(days=14)),
    }


@router.post("/books/{book_id}/schedules", status_code=201)
async def add_schedule(
    book_id: uuid.UUID, body: ScheduleIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    s = BudgetSchedule(book_id=b.id)
    await _fill_schedule(session, b, s, body)
    session.add(s)
    await session.commit()
    return schedules.schedule_out(s)


async def _schedule(session, b, sid) -> BudgetSchedule:
    try:
        return await schedules.schedule(session, b, sid)
    except store.NotFound:
        raise not_found() from None


@router.patch("/books/{book_id}/schedules/{sid}")
async def change_schedule(
    book_id: uuid.UUID, sid: uuid.UUID, body: ScheduleIn, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    s = await _schedule(session, b, sid)
    await _fill_schedule(session, b, s, body)
    await session.commit()
    return schedules.schedule_out(s)


@router.delete("/books/{book_id}/schedules/{sid}", status_code=204)
async def remove_schedule(
    book_id: uuid.UUID, sid: uuid.UUID, user: Me, session: Session
) -> Response:
    b = await _book(session, user, book_id)
    s = await _schedule(session, b, sid)
    await session.delete(s)
    await session.commit()
    return Response(status_code=204)


@router.post("/books/{book_id}/schedules/{sid}/post")
async def post_schedule(
    book_id: uuid.UUID, sid: uuid.UUID, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    s = await _schedule(session, b, sid)
    try:
        await schedules.post(session, b, s)
    except store.Invalid as e:
        await session.rollback()
        raise invalid(e) from None
    return schedules.schedule_out(s)


@router.post("/books/{book_id}/schedules/{sid}/skip")
async def skip_schedule(
    book_id: uuid.UUID, sid: uuid.UUID, user: Me, session: Session
) -> dict[str, Any]:
    b = await _book(session, user, book_id)
    s = await _schedule(session, b, sid)
    await schedules.skip(session, s)
    return schedules.schedule_out(s)


@router.post("/books/{book_id}/schedules/from-thuis")
async def from_thuis(
    book_id: uuid.UUID, body: FromThuisIn, user: Me, session: Session
) -> dict[str, int]:
    b = await _book(session, user, book_id)
    try:
        return await schedules.from_costs(session, b, user, body.account_id)
    except store.NotFound:
        raise not_found() from None
