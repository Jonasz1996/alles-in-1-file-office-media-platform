"""Dashboard met widgets (plugin dashboard, docs/dashboard.md): per gebruiker de indeling.

Setting "dashboards" = {user_id: {"widgets": [{id, type, size, options}]}} (geen migratie).
Welke soorten er zijn, weet de web-app; hier alleen de vorm en de grenzen, zodat een nieuwe
widget geen wijziging aan de server vraagt. Een onbekende soort slaat de web-app over.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting

KEY = "dashboards"
MAX_WIDGETS = 40
MAX_OPTION = 4000
TYPE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
WID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class Widget(BaseModel):
    id: str
    type: str
    size: Literal["s", "m", "l"] = "m"
    options: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not WID.match(v):
            raise ValueError("ongeldig id")
        return v

    @field_validator("type")
    @classmethod
    def _type(cls, v: str) -> str:
        if not TYPE.match(v):
            raise ValueError("ongeldige soort")
        return v

    @field_validator("options")
    @classmethod
    def _options(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > 10 or any(len(k) > 40 or len(x) > MAX_OPTION for k, x in v.items()):
            raise ValueError("te veel of te lange opties")
        return v


class Layout(BaseModel):
    # null: nog nooit bewaard (de web-app toont dan de standaardindeling)
    widgets: list[Widget] | None = None

    @field_validator("widgets")
    @classmethod
    def _widgets(cls, v: list[Widget] | None) -> list[Widget] | None:
        if v is None:
            return v
        if len(v) > MAX_WIDGETS:
            raise ValueError(f"hooguit {MAX_WIDGETS} widgets")
        if len({w.id for w in v}) != len(v):
            raise ValueError("dubbel id")
        return v


async def _all(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def load(session: AsyncSession, user_id: uuid.UUID) -> Layout:
    value = (await _all(session)).get(str(user_id))
    if not isinstance(value, dict):
        return Layout()
    try:
        return Layout.model_validate(value)
    except ValueError:
        return Layout()


async def save(session: AsyncSession, user_id: uuid.UUID, layout: Layout) -> Layout:
    value = await _all(session)
    if layout.widgets is None:
        value.pop(str(user_id), None)
    else:
        value[str(user_id)] = layout.model_dump()
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = value
    await session.commit()
    return layout
