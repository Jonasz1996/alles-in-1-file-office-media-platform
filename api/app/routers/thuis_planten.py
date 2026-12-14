"""Thuis → Planten (plugin thuis-planten, docs/thuis.md): de Plant-it-vervanger.

Planten met water geven, bemesten, verpotten, snoeien, … in een dagboek, foto's in Bestanden
(Thuis/Planten/<naam>) en vaste herinneringen: water, bemesten en sproeien om de zoveel dagen,
verpotten om de zoveel maanden (vanaf de laatste keer; winterrust: kinds.plant_autos). Een status
(gekocht … dood), verzorging (licht, vochtigheid, temperatuur, pH) en een ingebouwde plantengids
(app/thuis/plantgids.py). De gewone routes: app/thuis/crud.py. Daarbij:

    POST /api/v1/thuis/planten/water            {ids: [...], kind?} → {done} (meerdere tegelijk)
    GET  /api/v1/thuis/planten/gids?q=          → {items: [soort]} (de plantengids)
    GET  /api/v1/thuis/planten/dagboek?plant=&soort=&van=&tot=&limit=  → {items: [log + plant]}
    GET  /api/v1/thuis/planten/overzicht        → tellingen (planten per status, logs per soort, …)
    GET  /api/v1/thuis/planten/export.csv       → alle planten als CSV (opnieuw in te lezen)
    POST /api/v1/thuis/planten/import/plantit   {url, api_key, photos?} (alleen beheerders)
    POST /api/v1/thuis/planten/import/csv       {text} → {plants, skipped}
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, importeren, plantgids, store
from app.thuis import herinneringen as H
from app.thuis import kinds as K
from app.thuis.crud import Cfg, Me

PREFIX = "/api/v1/thuis/planten"


def summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    last: dict[str, str] = {}
    for x in logs:  # nieuwste eerst
        last.setdefault(x.kind, store.aware(x.at).date().isoformat())
    photos = sum(1 for x in logs if x.kind == "foto")
    # Groei: de metingen (hoogte in cm), oudste eerst
    growth = [
        {"at": store.aware(x.at).date().isoformat(), "cm": x.value}
        for x in reversed(logs)
        if x.kind == "meting" and x.value is not None
    ][-60:]
    out: dict[str, Any] = {
        "last_water": last.get("water"),
        "last_bemest": last.get("bemest"),
        "last": last,
        "photos": photos,
        "growth": growth,
    }
    d = i.data or {}
    s = plantgids.BY_ID.get(str(d.get("gids") or ""))
    if s is None and d.get("latijn"):
        s = plantgids.match(d.get("latijn"))
    if s is not None:
        out["tip"] = {"nl": s.tip_nl, "en": s.tip_en}
    return out


router = APIRouter(prefix=PREFIX, tags=["thuis"])


class ManyIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    kind: Literal["water", "bemest", "sproei", "verpot", "snoei", "behandel"] = "water"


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


@router.get("/gids")
async def gids(user: Me, q: str = Query("", max_length=100)) -> dict[str, Any]:
    return {"items": [s.out() for s in plantgids.search(q, 30)]}


@router.get("/dagboek")
async def dagboek(
    user: Me,
    session: Session,
    plant: uuid.UUID | None = None,
    soort: str | None = Query(None, max_length=24),
    van: str | None = Query(None, max_length=10),
    tot: str | None = Query(None, max_length=10),
    limit: int = Query(300, ge=1, le=2000),
) -> dict[str, Any]:
    """Het dagboek van alle planten (zoals de lijst van Plant-it): filteren op plant, soort en
    periode, nieuwste eerst."""
    q = (
        select(HomeLog, HomeItem.title)
        .join(HomeItem, HomeItem.id == HomeLog.item_id)
        .where(HomeLog.user_id == user.id, HomeItem.kind == "plant")
    )
    if plant is not None:
        q = q.where(HomeLog.item_id == plant)
    if soort:
        q = q.where(HomeLog.kind == soort)
    if van and (d := K.parse_date(van)):
        q = q.where(HomeLog.at >= store.at_of(d.isoformat()) - timedelta(hours=12))
    if tot and (d := K.parse_date(tot)):
        q = q.where(HomeLog.at < store.at_of(d.isoformat()) + timedelta(hours=12))
    rows = (await session.execute(q.order_by(HomeLog.at.desc()).limit(limit))).all()
    return {"items": [{**store.log_out(x), "plant": title} for x, title in rows]}


@router.get("/overzicht")
async def overzicht(user: Me, session: Session) -> dict[str, Any]:
    """Tellingen (zoals de statistiek van Plant-it, en meer): planten per status en locatie,
    gebeurtenissen per soort (alles en de laatste 30 dagen), soorten, foto's."""
    plants = await store.items(session, user.id, ("plant",))
    states: dict[str, int] = {}
    places: dict[str, int] = {}
    species: set[str] = set()
    toxic = 0
    for p in plants:
        d = p.data or {}
        st = str(d.get("status") or ("" if not p.archived else "archief")) or "levend"
        states[st] = states.get(st, 0) + 1
        if not p.archived and st not in K.PLANT_GONE:
            loc = str(d.get("locatie") or "").strip() or "-"
            places[loc] = places.get(loc, 0) + 1
            if str(d.get("giftig") or "") == "ja":
                toxic += 1
        name = str(d.get("latijn") or d.get("soort") or "").strip().lower()
        if name:
            species.add(name)
    base = (
        select(HomeLog.kind, func.count())
        .join(HomeItem, HomeItem.id == HomeLog.item_id)
        .where(HomeLog.user_id == user.id, HomeItem.kind == "plant")
        .group_by(HomeLog.kind)
    )
    logs = dict((await session.execute(base)).all())
    since = store.now() - timedelta(days=30)
    recent = dict((await session.execute(base.where(HomeLog.at >= since))).all())
    return {
        "plants": len(plants),
        "active": sum(1 for p in plants if not p.archived),
        "states": states,
        "places": dict(sorted(places.items(), key=lambda x: -x[1])),
        "species": len(species),
        "toxic": toxic,
        "logs": logs,
        "logs_30d": recent,
        "photos": logs.get("foto", 0),
        "total_logs": sum(v for k, v in logs.items() if k != "foto"),
    }


EXPORT_FIELDS = (
    "soort",
    "latijn",
    "familie",
    "status",
    "locatie",
    "water_dagen",
    "bemest_dagen",
    "sproei_dagen",
    "verpot_maanden",
    "winterrust",
    "licht",
    "vochtigheid",
    "temp_min",
    "temp_max",
    "giftig",
    "aangekocht",
    "prijs",
    "winkel",
    "notities",
)


@router.get("/export.csv")
async def export(user: Me, session: Session) -> Response:
    """Alle planten als CSV (met de laatste waterbeurt); de CSV-import leest hem terug."""
    plants = await store.items(session, user.id, ("plant",))
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(("naam", *EXPORT_FIELDS, "laatst_water", "gearchiveerd"))
    for p in plants:
        d = p.data or {}
        last = await store.last_per_kind(session, p.id)
        w.writerow(
            (
                p.title,
                *(
                    "ja" if d.get(k) is True else "" if d.get(k) is None else d.get(k)
                    for k in EXPORT_FIELDS
                ),
                last["water"].isoformat() if "water" in last else "",
                "ja" if p.archived else "",
            )
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="planten.csv"'},
    )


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
