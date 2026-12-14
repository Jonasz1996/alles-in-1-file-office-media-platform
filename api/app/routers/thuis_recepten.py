"""Thuis → Recepten en boodschappen (plugin thuis-recepten, docs/thuis.md), zoals Mealie en
Nextcloud Cookbook.

/api/v1/thuis/recepten        recepten (crud.py), plus:
    POST .../import/url               {url} → recept (schema.org-Recipe van de pagina)
    POST .../import/cookbook          {folder_id, photos?} → {recipes, photos, skipped}
                                      (de map Recipes van Nextcloud Cookbook in Bestanden)
    POST .../import/nextcloud         {url, username, password, photos?} → idem, via de API
                                      van Cookbook (alleen beheerders: de server haalt op)
    GET  .../export                   → zip in de vorm van Cookbook (<naam>/recipe.json)
    GET  .../{id}/recipe.json         → één recept als schema.org-Recipe
    GET  .../overzicht                → {categories: [{name, n}], labels: [{name, n}]}
    POST .../{id}/boodschappen        {porties?, regels?} → {added}
    GET  .../{id}/geschaald?porties=  → {ingredienten}
/api/v1/thuis/boodschappen    de boodschappenlijst (crud.py), plus:
    POST .../snel                     {text} → {added} (één ding per regel)
    POST .../opruimen                 → {removed} (wat gekocht is weg)
/api/v1/thuis/menu            het weekmenu: maaltijden (crud.py, soort meal)
"""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import cookbook, crud, store, web
from app.thuis import recepten as R
from app.thuis.crud import Me


def recipe_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    d = i.data or {}
    cooked = [x for x in logs if x.kind == "gekookt"]
    return {
        "minutes": (d.get("voorbereiding_min") or 0) + (d.get("bereiding_min") or 0) or None,
        "ingredients": len(d.get("ingredienten") or []),
        "cooked": len(cooked),
        "last_cooked": store.aware(cooked[0].at).date().isoformat() if cooked else None,
    }


recepten = APIRouter(prefix="/api/v1/thuis/recepten", tags=["thuis"])


class UrlIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


class ShopIn(BaseModel):
    porties: int | None = Field(None, ge=1, le=500)
    regels: list[int] | None = None


@recepten.post("/import/url", status_code=201)
async def from_url(body: UrlIn, user: Me, session: Session) -> dict[str, Any]:
    try:
        url, page = await web.fetch(body.url, allow_lan=user.role == "admin")
        found = R.parse(page, url)
    except (web.FetchError, R.NoRecipe) as e:
        raise fail(422, "thuis_import", str(e)) from None
    except Exception as e:  # noqa: BLE001
        raise fail(502, "thuis_import", f"Ophalen mislukt: {type(e).__name__}") from None
    i = await store.create(
        session, user.id, "recipe", found["title"], found["data"], source=f"url:{url[:110]}"
    )
    out = store.item_out(i)
    out["summary"] = recipe_summary(i, [])
    return out


Cfg = Annotated[Settings, Depends(get_settings)]


class CookbookIn(BaseModel):
    folder_id: uuid.UUID
    photos: bool = True


class NextcloudIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=500)
    photos: bool = True


@recepten.post("/import/cookbook")
async def from_cookbook(
    body: CookbookIn, user: Me, session: Session, settings: Cfg
) -> dict[str, int]:
    try:
        return await cookbook.from_folder(session, settings, user, body.folder_id, body.photos)
    except cookbook.CookbookError as e:
        raise fail(422, "thuis_import", str(e)) from None


@recepten.post("/import/nextcloud")
async def from_nextcloud(
    body: NextcloudIn, user: Me, session: Session, settings: Cfg
) -> dict[str, int]:
    if user.role != "admin":
        raise fail(
            403,
            "admin_only",
            "Alleen een beheerder kan rechtstreeks uit Nextcloud overnemen; kopieer de map "
            "Recipes naar Bestanden en neem hem daaruit over",
        )
    try:
        return await cookbook.from_nextcloud(
            session, settings, user, body.url, body.username, body.password, body.photos
        )
    except cookbook.CookbookError as e:
        raise fail(422, "thuis_import", str(e)) from None
    except Exception as e:  # noqa: BLE001 - netwerkfout, onverwacht antwoord
        raise fail(502, "thuis_import", f"Overnemen mislukt: {type(e).__name__}") from None


@recepten.get("/export")
async def export(user: Me, session: Session, settings: Cfg) -> Response:
    data = await cookbook.export_zip(session, settings, user)
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="recepten.zip"'},
    )


@recepten.get("/overzicht")
async def overview(user: Me, session: Session) -> dict[str, Any]:
    rows = await store.items(session, user.id, ("recipe",), archived=False)
    cats = Counter(str((i.data or {}).get("categorie") or "") for i in rows)
    labels = Counter(x for i in rows for x in (i.data or {}).get("labels") or [])
    return {
        "categories": [{"name": k, "n": n} for k, n in sorted(cats.items()) if k],
        "uncategorized": cats.get("", 0),
        "labels": [{"name": k, "n": n} for k, n in labels.most_common(60)],
    }


async def _recipe(session, user, item_id: uuid.UUID) -> HomeItem:
    try:
        return await store.own(session, user.id, item_id, ("recipe",))
    except store.NotFound:
        raise crud.not_found() from None


def _factor(i: HomeItem, porties: int | None) -> float:
    base = (i.data or {}).get("porties")
    return porties / base if porties and base else 1.0


@recepten.get("/{item_id}/recipe.json")
async def as_schema(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    i = await _recipe(session, user, item_id)
    doc = R.to_schema(i.title, i.data or {})
    doc["id"] = str(i.id)
    return doc


@recepten.get("/{item_id}/geschaald")
async def scaled(
    item_id: uuid.UUID, user: Me, session: Session, porties: int = 0
) -> dict[str, Any]:
    i = await _recipe(session, user, item_id)
    f = _factor(i, porties or None)
    return {"ingredienten": [R.scale(x, f) for x in (i.data or {}).get("ingredienten") or []]}


@recepten.post("/{item_id}/boodschappen")
async def to_shopping(
    item_id: uuid.UUID, body: ShopIn, user: Me, session: Session
) -> dict[str, int]:
    i = await _recipe(session, user, item_id)
    f = _factor(i, body.porties)
    lines = (i.data or {}).get("ingredienten") or []
    picked = (
        [lines[n] for n in body.regels if 0 <= n < len(lines)] if body.regels is not None else lines
    )
    # Staat de plugin boodschappen aan, dan gaat het naar zijn lijst (haak shopping_add)
    for _plugin, hook in plugins.hooks(await plugins.read(session), "shopping_add"):
        split = [R.split_amount(R.scale(line, f)) for line in picked]
        return {"added": await hook(session, user.id, [(a, nm) for a, nm in split if nm], i.title)}
    n = 0
    for line in picked:
        amount, name = R.split_amount(R.scale(line, f))
        if not name:
            continue
        await store.create(
            session,
            user.id,
            "grocery",
            name[:300],
            {"hoeveelheid": amount, "recept": i.title},
            commit=False,
        )
        n += 1
    await session.commit()
    return {"added": n}


recepten = crud.build("/api/v1/thuis/recepten", ("recipe",), recipe_summary, router=recepten)


boodschappen = APIRouter(prefix="/api/v1/thuis/boodschappen", tags=["thuis"])


class QuickIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@boodschappen.post("/snel")
async def quick(body: QuickIn, user: Me, session: Session) -> dict[str, int]:
    n = 0
    for line in body.text.splitlines():
        line = line.strip(" -*•\t")
        if not line:
            continue
        amount, name = R.split_amount(line)
        await store.create(
            session, user.id, "grocery", (name or line)[:300], {"hoeveelheid": amount}, commit=False
        )
        n += 1
    await session.commit()
    return {"added": n}


@boodschappen.post("/opruimen")
async def clear_bought(user: Me, session: Session) -> dict[str, int]:
    rows = await store.items(session, user.id, ("grocery",))
    gone = [i.id for i in rows if (i.data or {}).get("gekocht")]
    if gone:
        await session.execute(delete(HomeItem).where(HomeItem.id.in_(gone)))
        await session.commit()
    return {"removed": len(gone)}


boodschappen = crud.build("/api/v1/thuis/boodschappen", ("grocery",), None, router=boodschappen)
menu = crud.build("/api/v1/thuis/menu", ("meal",), None)

__all__ = ["boodschappen", "menu", "recepten"]
