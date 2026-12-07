"""Thuis → Planten (plugin thuis-planten, docs/thuis.md): de Plant-it-vervanger.

Planten met water geven, bemesten, verpotten, snoeien, … in een dagboek, foto's in Bestanden
(Thuis/Planten/<naam>) en vaste herinneringen: water om de water_dagen, bemesten om de
bemest_dagen (vanaf de laatste keer). De gewone routes: app/thuis/crud.py. Daarbij:

    POST /api/v1/thuis/planten/water            {ids: [...]} → {done} (meerdere tegelijk)
    POST /api/v1/thuis/planten/import/plantit   {url, api_key, photos?} (alleen beheerders)
    POST /api/v1/thuis/planten/import/csv       {text} → {plants, skipped}
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, importeren, store
from app.thuis import herinneringen as H
from app.thuis.crud import Cfg, Me

PREFIX = "/api/v1/thuis/planten"


def summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    last: dict[str, str] = {}
    for x in logs:  # nieuwste eerst
        last.setdefault(x.kind, store.aware(x.at).date().isoformat())
    photos = sum(1 for x in logs if x.kind == "foto")
    return {
        "last_water": last.get("water"),
        "last_bemest": last.get("bemest"),
        "last": last,
        "photos": photos,
    }


router = APIRouter(prefix=PREFIX, tags=["thuis"])


class ManyIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    kind: Literal["water", "bemest", "sproei"] = "water"


class PlantitIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    api_key: str = Field(min_length=1, max_length=500)
    photos: bool = True


class CsvIn(BaseModel):
    text: str = Field(min_length=1, max_length=importeren.MAX_CSV)


@router.post("/water")
async def water_many(body: ManyIn, user: Me, session: Session, settings: Cfg) -> dict[str, int]:
    n = 0
    for item_id in dict.fromkeys(body.ids):
        try:
            i = await store.own(session, user.id, item_id, ("plant",))
        except store.NotFound:
            continue
        await store.add_log(session, i, body.kind, None, {})
        n += 1
    await H.sync_agenda_soon(settings, user.id)
    return {"done": n}


@router.post("/import/plantit")
async def import_plantit(
    body: PlantitIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    if user.role != "admin":
        raise fail(
            403,
            "admin_only",
            "Alleen een beheerder kan rechtstreeks uit Plant-it overnemen; gebruik een CSV",
        )
    try:
        out = await importeren.plantit(session, settings, user, body.url, body.api_key, body.photos)
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None
    except Exception as e:  # noqa: BLE001
        raise fail(502, "thuis_import", f"Overnemen mislukt: {type(e).__name__}") from None
    await H.sync_agenda_soon(settings, user.id)
    return out


@router.post("/import/csv")
async def import_csv(body: CsvIn, user: Me, session: Session, settings: Cfg) -> dict[str, Any]:
    try:
        out = await importeren.plants_csv(session, user, body.text)
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None
    await H.sync_agenda_soon(settings, user.id)
    return out


router = crud.build(PREFIX, ("plant",), summary, router=router)
