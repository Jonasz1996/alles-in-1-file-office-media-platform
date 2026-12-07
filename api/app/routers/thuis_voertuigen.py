"""Thuis → Voertuigen (plugin thuis-voertuigen, docs/thuis.md): de LubeLogger-vervanger.

Een voertuig met tanken, onderhoud, herstellingen, upgrades, andere kosten (belasting,
verzekering) en kilometerstanden; vaste herinneringen voor keuring, verzekering en onderhoud
(om de zoveel maanden). De gewone routes: app/thuis/crud.py. Daarbij:

    GET  /api/v1/thuis/voertuigen/{id}/statistiek   → verbruik, kosten per jaar en per km
    POST /api/v1/thuis/voertuigen/import/lubelogger {url, username?, password?, api_key?}
                                                     → {vehicles, logs, reminders, skipped}
                                                     (alleen beheerders: de server haalt op)
    POST /api/v1/thuis/voertuigen/{id}/import/csv   {text, kind?, order?} → {logs, skipped, kind}
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, importeren, store
from app.thuis.crud import Me

PREFIX = "/api/v1/thuis/voertuigen"
COSTS = ("onderhoud", "herstelling", "upgrade", "kost")


def _f(x: Any) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    """Kilometerstand, verbruik (l/100 km tussen twee volle tanks), kosten."""
    data = i.data or {}
    kms = [_f((x.data or {}).get("km")) for x in logs]
    kms = [k for k in kms if k is not None]
    start = _f(data.get("km_start"))
    km_now = max(kms + ([start] if start is not None else []), default=None)
    tanks = sorted(
        (x for x in logs if x.kind == "tank" and _f((x.data or {}).get("km")) is not None),
        key=lambda x: (_f(x.data["km"]), store.aware(x.at)),
    )
    usage: list[float] = []
    last_full: float | None = None
    liters = 0.0
    for x in tanks:
        d = x.data or {}
        if d.get("gemist"):
            last_full, liters = None, 0.0
            if d.get("vol", True):
                last_full = _f(d["km"])
            continue
        liters += _f(d.get("liters")) or 0.0
        if d.get("vol", True) is False:
            continue
        km = _f(d["km"])
        if last_full is not None and km is not None and km > last_full and liters > 0:
            usage.append(round(liters / (km - last_full) * 100, 2))
        last_full, liters = km, 0.0
    fuel = sum(_f((x.data or {}).get("prijs")) or 0 for x in logs if x.kind == "tank")
    fuel_l = sum(_f((x.data or {}).get("liters")) or 0 for x in logs if x.kind == "tank")
    other = sum(_f((x.data or {}).get("kost")) or 0 for x in logs if x.kind in COSTS)
    distance = (
        (km_now - (min(kms + ([start] if start is not None else []), default=km_now) or 0))
        if km_now
        else 0
    )
    return {
        "km": km_now,
        "usage_avg": round(sum(usage) / len(usage), 2) if usage else None,
        "usage_last": usage[-1] if usage else None,
        "fuel_cost": round(fuel, 2),
        "fuel_liters": round(fuel_l, 2),
        "other_cost": round(other, 2),
        "total_cost": round(fuel + other, 2),
        "per_km": round((fuel + other) / distance, 3) if distance and distance > 0 else None,
        "price_per_liter": round(fuel / fuel_l, 3) if fuel_l else None,
    }


def statistics(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    years: dict[int, dict[str, float]] = defaultdict(
        lambda: {"fuel": 0.0, "other": 0.0, "liters": 0.0}
    )
    points = []
    for x in logs:
        d = x.data or {}
        y = store.aware(x.at).year
        if x.kind == "tank":
            years[y]["fuel"] += _f(d.get("prijs")) or 0
            years[y]["liters"] += _f(d.get("liters")) or 0
            if _f(d.get("prijs")) and _f(d.get("liters")):
                points.append(
                    {
                        "at": store.aware(x.at).date().isoformat(),
                        "price": round(_f(d["prijs"]) / _f(d["liters"]), 3),
                    }
                )
        elif x.kind in COSTS:
            years[y]["other"] += _f(d.get("kost")) or 0
    out = summary(i, logs)
    out["years"] = [
        {"year": y, **{k: round(v, 2) for k, v in years[y].items()}} for y in sorted(years)
    ]
    out["fuel_prices"] = sorted(points, key=lambda p: p["at"])[-200:]
    return out


router = APIRouter(prefix=PREFIX, tags=["thuis"])


class LubeIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    username: str = Field("", max_length=200)
    password: str = Field("", max_length=500)
    api_key: str = Field("", max_length=500)


class CsvIn(BaseModel):
    text: str = Field(min_length=1, max_length=importeren.MAX_CSV)
    kind: Literal["auto", "tank", "onderhoud", "herstelling", "upgrade", "kost", "km"] = "auto"
    order: Literal["", "dmy", "mdy"] = ""


@router.post("/import/lubelogger")
async def import_lubelogger(body: LubeIn, user: Me, session: Session) -> dict[str, Any]:
    if user.role != "admin":
        raise fail(
            403,
            "admin_only",
            "Alleen een beheerder kan rechtstreeks uit LubeLogger overnemen; gebruik de CSV-export",
        )
    try:
        return await importeren.lubelogger(
            session, user, body.url, body.username, body.password, body.api_key
        )
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None
    except Exception as e:  # noqa: BLE001 - netwerkfout, onverwacht antwoord
        raise fail(502, "thuis_import", f"Overnemen mislukt: {type(e).__name__}") from None


@router.get("/{item_id}/statistiek")
async def stats(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    try:
        i = await store.own(session, user.id, item_id, ("vehicle",))
    except store.NotFound:
        raise crud.not_found() from None
    return statistics(i, await store.logs(session, i.id))


@router.post("/{item_id}/import/csv")
async def import_csv(item_id: uuid.UUID, body: CsvIn, user: Me, session: Session) -> dict[str, Any]:
    try:
        i = await store.own(session, user.id, item_id, ("vehicle",))
    except store.NotFound:
        raise crud.not_found() from None
    try:
        return await importeren.lubelogger_csv(session, user, i, body.text, body.kind, body.order)
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None


router = crud.build(PREFIX, ("vehicle",), summary, router=router)
