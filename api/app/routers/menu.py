"""Het menu van een gebruiker (tabbladbalk, testronde 8/12): de apps die hij vastpinde. De
web-app toont ze als knoppen rechts in de balk (op een telefoon in de onderbalk) en met een ster in
de launcher (web/src/nav/). Per gebruiker één rij in de tabel setting (sleutel `menu:<id>`), dus
geen migratie en geen gedeelde rij waarin twee gebruikers elkaars wijziging overschrijven.

Een id is de naam van een app in web/src/nav/apps.ts; de server kent die lijst niet en bewaart
alleen wat er zo uitziet. Een app die later verdwijnt (plugin uit), laat de web-app weg.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.db import Session
from app.models import Setting
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/menu", tags=["menu"])
PREFIX = "menu:"
MAX_FAVORITES = 6

AppId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,40}$")]


class MenuOut(BaseModel):
    favorites: list[str]


class MenuIn(BaseModel):
    favorites: list[AppId] = Field(max_length=MAX_FAVORITES)

    @field_validator("favorites")
    @classmethod
    def _once(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("dubbel")
        return v


def _key(user_id: uuid.UUID) -> str:
    return f"{PREFIX}{user_id}"


@router.get("", response_model=MenuOut)
async def get_menu(user: CurrentUser, session: Session) -> MenuOut:
    row = await session.get(Setting, _key(user.id))
    found = row.value.get("favorites") if row is not None and isinstance(row.value, dict) else None
    if not isinstance(found, list):
        return MenuOut(favorites=[])
    return MenuOut(favorites=[f for f in found if isinstance(f, str)][:MAX_FAVORITES])


@router.put("", response_model=MenuOut)
async def put_menu(body: MenuIn, user: CurrentUser, session: Session) -> MenuOut:
    row = await session.get(Setting, _key(user.id))
    value = {"favorites": body.favorites}
    if row is None:
        session.add(Setting(key=_key(user.id), value=value))
    else:
        row.value = value
    await session.commit()
    return MenuOut(favorites=body.favorites)
