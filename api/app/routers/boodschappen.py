"""Boodschappen (plugin boodschappen, docs/boodschappen.md): gedeelde boodschappenlijsten zoals
Bring!, OurGroceries of de lijst van Mealie, per afdeling van de winkel.

GET    /api/v1/boodschappen                       → [lijst] (eigen en gedeeld, met tellers)
POST   /api/v1/boodschappen {name}                → lijst
GET    /api/v1/boodschappen/{id}                  → {list, members, items, categories}
PATCH  /api/v1/boodschappen/{id} {name}           (eigenaar)
DELETE /api/v1/boodschappen/{id}                  (eigenaar; een lid verlaat hem zo)
POST   /api/v1/boodschappen/{id}/leden {user_ids} (eigenaar)
DELETE /api/v1/boodschappen/{id}/leden/{user_id}  (eigenaar, of jezelf: verlaten)
POST   /api/v1/boodschappen/{id}/items {text, category?, note?} → {added, items}
       één ding per regel; "2 kg appels" → hoeveelheid + naam; staat het er al (niet
       afgevinkt), dan komt de hoeveelheid erbij in plaats van een tweede regel
PATCH  /api/v1/boodschappen/{id}/items/{item}     {name?, amount?, note?, category?, checked?}
DELETE /api/v1/boodschappen/{id}/items/{item}
POST   /api/v1/boodschappen/{id}/opruimen         → {removed}: wat afgevinkt is, weg
GET    /api/v1/boodschappen/{id}/suggesties?q=    → [{name, category, times}]: wat deze lijst
       vaak had en nu niet op de lijst staat

Elke wijziging gaat als gebeurtenis "boodschappen.changed" {list_id} naar alle leden, zodat een
open lijst bij de anderen meteen meeloopt (in de winkel met twee). De oude lijst van Thuis →
Recepten verhuist de eerste keer naar een lijst "Boodschappen" (GET zonder lijsten).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import boodschappen as B
from app import errors, events
from app.db import Session
from app.models import HomeItem, ShopItem, ShopKnown, ShopList, ShopMember, User
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/boodschappen", tags=["boodschappen"])

MAX_LISTS = 50
MAX_ITEMS = 1000


def _now() -> datetime:
    return datetime.now(UTC)


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")


class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class MembersIn(BaseModel):
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class ItemsIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    category: str | None = None
    note: str = Field("", max_length=300)


class ItemPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    amount: str | None = Field(None, max_length=60)
    note: str | None = Field(None, max_length=300)
    category: str | None = None
    checked: bool | None = None


def _category(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in B.CATEGORIES:
        raise errors.fail(422, "shop_category", "Onbekende afdeling")
    return value


def item_out(i: ShopItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "name": i.name,
        "amount": i.amount,
        "note": i.note,
        "category": i.category,
        "checked": i.checked,
        "checked_at": i.checked_at.isoformat() if i.checked_at else None,
        "added_by": str(i.added_by) if i.added_by else None,
        "recipe": i.recipe,
        "created_at": i.created_at.isoformat() if i.created_at else None,
    }


async def _member_ids(session: AsyncSession, lst: ShopList) -> set[uuid.UUID]:
    rows = await session.scalars(select(ShopMember.user_id).where(ShopMember.list_id == lst.id))
    return {lst.owner_id, *rows.all()}


async def _list(session: AsyncSession, user: User, list_id: uuid.UUID) -> ShopList:
    _no_guest(user)
    lst = await session.get(ShopList, list_id)
    if lst is None or user.id not in await _member_ids(session, lst):
        raise errors.fail(404, "shop_not_found", "Lijst niet gevonden")
    return lst


async def _changed(session: AsyncSession, lst: ShopList) -> None:
    events.publish(
        await _member_ids(session, lst), "boodschappen.changed", {"list_id": str(lst.id)}
    )


async def _remember(
    session: AsyncSession, list_id: uuid.UUID, name: str, category: str, *, bought: bool
) -> None:
    """Onthoud de naam en de afdeling voor suggesties; `bought` telt een keer gekocht."""
    key = B.key_of(name)
    if not key:
        return
    known = await session.get(ShopKnown, (list_id, key))
    if known is None:
        known = ShopKnown(list_id=list_id, key=key, name=name, category=category, times=0)
        session.add(known)
    known.name = name
    known.category = category
    known.last_at = _now()
    if bought:
        known.times = (known.times or 0) + 1


async def _visible_lists(session: AsyncSession, user: User) -> list[ShopList]:
    member = select(ShopMember.list_id).where(ShopMember.user_id == user.id)
    rows = await session.scalars(
        select(ShopList)
        .where(or_(ShopList.owner_id == user.id, ShopList.id.in_(member)))
        .order_by(ShopList.created_at)
    )
    return list(rows.all())


async def _take_over_thuis(session: AsyncSession, user: User) -> ShopList | None:
    """De boodschappen van Thuis → Recepten (home_item kind "grocery") naar een eerste lijst.
    Alleen als er zo'n boodschappen zijn; daarna staan ze alleen nog hier."""
    rows = (
        await session.scalars(
            select(HomeItem).where(HomeItem.user_id == user.id, HomeItem.kind == "grocery")
        )
    ).all()
    if not rows:
        return None
    lst = ShopList(owner_id=user.id, name="Boodschappen")
    session.add(lst)
    await session.flush()
    for h in rows:
        data = h.data or {}
        name = (h.title or "").strip()[:200]
        if name:
            session.add(
                ShopItem(
                    list_id=lst.id,
                    name=name,
                    amount=str(data.get("hoeveelheid") or "")[:60],
                    category=B.guess(name),
                    checked=bool(data.get("gekocht")),
                    added_by=user.id,
                    recipe=str(data.get("recept") or "")[:200],
                )
            )
    await session.execute(delete(HomeItem).where(HomeItem.id.in_([h.id for h in rows])))
    await session.commit()
    return lst


@router.get("")
async def lists(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    _no_guest(user)
    found = await _visible_lists(session, user)
    if not found:
        first = await _take_over_thuis(session, user)
        found = [first] if first else []
    out = []
    for lst in found:
        open_n = await session.scalar(
            select(func.count()).where(ShopItem.list_id == lst.id, ShopItem.checked.is_(False))
        )
        members = await _member_ids(session, lst)
        out.append(
            {
                "id": str(lst.id),
                "name": lst.name,
                "owner": lst.owner_id == user.id,
                "open": open_n or 0,
                "shared": len(members) > 1,
            }
        )
    return out


@router.post("", status_code=201)
async def create_list(body: ListIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    n = await session.scalar(select(func.count()).where(ShopList.owner_id == user.id))
    if (n or 0) >= MAX_LISTS:
        raise errors.fail(422, "shop_too_many", "Te veel lijsten")
    lst = ShopList(owner_id=user.id, name=body.name.strip())
    session.add(lst)
    await session.commit()
    return {"id": str(lst.id), "name": lst.name, "owner": True, "open": 0, "shared": False}


@router.get("/{list_id}")
async def get_list(list_id: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    lst = await _list(session, user, list_id)
    ids = await _member_ids(session, lst)
    people = (await session.scalars(select(User).where(User.id.in_(ids)))).all()
    items = (
        await session.scalars(
            select(ShopItem).where(ShopItem.list_id == lst.id).order_by(ShopItem.created_at)
        )
    ).all()
    return {
        "list": {"id": str(lst.id), "name": lst.name, "owner": lst.owner_id == user.id},
        "members": sorted(
            (
                {"id": str(p.id), "name": p.display_name, "owner": p.id == lst.owner_id}
                for p in people
            ),
            key=lambda m: (not m["owner"], m["name"].lower()),
        ),
        "items": [item_out(i) for i in items],
        "categories": list(B.CATEGORIES),
    }


def _owner(lst: ShopList, user: User) -> None:
    if lst.owner_id != user.id:
        raise errors.fail(403, "shop_owner", "Alleen de eigenaar van de lijst kan dit")


@router.patch("/{list_id}")
async def rename(
    list_id: uuid.UUID, body: ListIn, user: CurrentUser, session: Session
) -> dict[str, str]:
    lst = await _list(session, user, list_id)
    _owner(lst, user)
    lst.name = body.name.strip()
    await session.commit()
    await _changed(session, lst)
    return {"id": str(lst.id), "name": lst.name}


@router.delete("/{list_id}", status_code=204)
async def remove_list(list_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    lst = await _list(session, user, list_id)
    members = await _member_ids(session, lst)
    if lst.owner_id == user.id:
        await session.delete(lst)
    else:
        await session.execute(
            delete(ShopMember).where(ShopMember.list_id == lst.id, ShopMember.user_id == user.id)
        )
    await session.commit()
    events.publish(members, "boodschappen.changed", {"list_id": str(list_id)})
    return Response(status_code=204)


@router.post("/{list_id}/leden")
async def add_members(
    list_id: uuid.UUID, body: MembersIn, user: CurrentUser, session: Session
) -> dict[str, int]:
    lst = await _list(session, user, list_id)
    _owner(lst, user)
    ids = set(body.user_ids) - {lst.owner_id}
    found = (
        await session.scalars(
            select(User.id).where(
                User.id.in_(ids), User.disabled_at.is_(None), User.role != "guest"
            )
        )
    ).all()
    if set(found) != ids:
        raise errors.fail(404, "user_not_found", "Gebruiker niet gevonden")
    have = await _member_ids(session, lst)
    added = 0
    for uid in ids - have:
        session.add(ShopMember(list_id=lst.id, user_id=uid))
        added += 1
    await session.commit()
    await _changed(session, lst)
    return {"added": added}


@router.delete("/{list_id}/leden/{user_id}", status_code=204)
async def remove_member(
    list_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, session: Session
) -> Response:
    lst = await _list(session, user, list_id)
    if user_id != user.id:
        _owner(lst, user)
    members = await _member_ids(session, lst)
    await session.execute(
        delete(ShopMember).where(ShopMember.list_id == lst.id, ShopMember.user_id == user_id)
    )
    await session.commit()
    events.publish(members, "boodschappen.changed", {"list_id": str(lst.id)})
    return Response(status_code=204)


async def add_lines(
    session: AsyncSession,
    lst: ShopList,
    user_id: uuid.UUID,
    lines: list[tuple[str, str]],
    *,
    category: str | None = None,
    note: str = "",
    recipe: str = "",
) -> list[ShopItem]:
    """Zet (hoeveelheid, naam) op de lijst. Staat dezelfde naam er al niet-afgevinkt op, dan komt
    de hoeveelheid erbij ("1 l + 2 l") in plaats van een tweede regel. Commit niet."""
    current = (
        await session.scalars(
            select(ShopItem).where(ShopItem.list_id == lst.id, ShopItem.checked.is_(False))
        )
    ).all()
    by_key = {B.key_of(i.name): i for i in current}
    total = await session.scalar(select(func.count()).where(ShopItem.list_id == lst.id)) or 0
    touched: list[ShopItem] = []
    for amount, name in lines:
        name = name.strip()[:200]
        if not name:
            continue
        key = B.key_of(name)
        same = by_key.get(key)
        if same is not None:
            if amount:
                same.amount = (f"{same.amount} + {amount}" if same.amount else amount)[:60]
            touched.append(same)
            continue
        if total >= MAX_ITEMS:
            raise errors.fail(422, "shop_full", "De lijst is vol")
        known = await session.get(ShopKnown, (lst.id, key))
        cat = category or (known.category if known else None) or B.guess(name)
        item = ShopItem(
            list_id=lst.id,
            name=name,
            amount=amount[:60],
            note=note,
            category=cat,
            added_by=user_id,
            recipe=recipe[:200],
            created_at=_now(),
        )
        session.add(item)
        by_key[key] = item
        touched.append(item)
        total += 1
        await _remember(session, lst.id, name, cat, bought=False)
    return touched


@router.post("/{list_id}/items")
async def add_items(
    list_id: uuid.UUID, body: ItemsIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    lst = await _list(session, user, list_id)
    lines = [B.split_amount(line) for line in body.text.splitlines() if line.strip()]
    items = await add_lines(
        session, lst, user.id, lines, category=_category(body.category), note=body.note.strip()
    )
    await session.commit()
    await _changed(session, lst)
    return {"added": len(items), "items": [item_out(i) for i in items]}


async def _item(session: AsyncSession, lst: ShopList, item_id: uuid.UUID) -> ShopItem:
    item = await session.get(ShopItem, item_id)
    if item is None or item.list_id != lst.id:
        raise errors.fail(404, "shop_item_not_found", "Niet gevonden op deze lijst")
    return item


@router.patch("/{list_id}/items/{item_id}")
async def patch_item(
    list_id: uuid.UUID, item_id: uuid.UUID, body: ItemPatch, user: CurrentUser, session: Session
) -> dict[str, Any]:
    lst = await _list(session, user, list_id)
    item = await _item(session, lst, item_id)
    if body.name is not None:
        item.name = body.name.strip()
    if body.amount is not None:
        item.amount = body.amount.strip()
    if body.note is not None:
        item.note = body.note.strip()
    cat = _category(body.category)
    if cat is not None:
        item.category = cat
    if body.checked is not None and body.checked != item.checked:
        item.checked = body.checked
        item.checked_at = _now() if body.checked else None
    await _remember(
        session, lst.id, item.name, item.category, bought=bool(body.checked and item.checked)
    )
    await session.commit()
    await _changed(session, lst)
    return item_out(item)


@router.delete("/{list_id}/items/{item_id}", status_code=204)
async def delete_item(
    list_id: uuid.UUID, item_id: uuid.UUID, user: CurrentUser, session: Session
) -> Response:
    lst = await _list(session, user, list_id)
    item = await _item(session, lst, item_id)
    await session.delete(item)
    await session.commit()
    await _changed(session, lst)
    return Response(status_code=204)


@router.post("/{list_id}/opruimen")
async def clear_checked(list_id: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, int]:
    lst = await _list(session, user, list_id)
    r = await session.execute(
        delete(ShopItem).where(ShopItem.list_id == lst.id, ShopItem.checked.is_(True))
    )
    await session.commit()
    await _changed(session, lst)
    return {"removed": r.rowcount or 0}


@router.get("/{list_id}/suggesties")
async def suggestions(
    list_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 12,
) -> list[dict[str, Any]]:
    lst = await _list(session, user, list_id)
    on_list = {
        B.key_of(n)
        for n in (
            await session.scalars(
                select(ShopItem.name).where(ShopItem.list_id == lst.id, ShopItem.checked.is_(False))
            )
        ).all()
    }
    stmt = select(ShopKnown).where(ShopKnown.list_id == lst.id)
    key = B.key_of(q)
    if key:
        stmt = stmt.where(ShopKnown.key.contains(key, autoescape=True))
    rows = (
        await session.scalars(
            stmt.order_by(ShopKnown.times.desc(), ShopKnown.last_at.desc()).limit(limit + 50)
        )
    ).all()
    out = [
        {"name": k.name, "category": k.category, "times": k.times}
        for k in rows
        if k.key not in on_list
    ]
    return out[:limit]


# --- haak voor Thuis → Recepten (shopping_add) ---------------------------------------------


async def hook_add(
    session: AsyncSession, user_id: uuid.UUID, lines: list[tuple[str, str]], recipe: str
) -> int:
    """De ingrediënten van een recept op de eerste lijst van de gebruiker (die van hem zelf,
    anders een gedeelde; geen lijst: een nieuwe "Boodschappen"). Commit en meldt."""
    user = await session.get(User, user_id)
    if user is None:
        return 0
    found = await _visible_lists(session, user)
    own = [x for x in found if x.owner_id == user_id]
    lst = (own or found or [None])[0]
    if lst is None:
        lst = ShopList(owner_id=user_id, name="Boodschappen")
        session.add(lst)
        await session.flush()
    items = await add_lines(session, lst, user_id, lines, recipe=recipe)
    await session.commit()
    await _changed(session, lst)
    return len(items)
