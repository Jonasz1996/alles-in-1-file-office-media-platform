"""Thuis → Inventaris, Huisonderhoud, Vaste kosten en Documentenkluis (docs/thuis.md). Elk een
eigen plugin met een eigen router hier (uit = geen route):

- thuis-inventaris  /api/v1/thuis/inventaris   (zoals Homebox): dingen met garantie, aankoop,
  locatie; GET .../totaal (waarde per categorie en locatie), POST .../import/csv (Homebox-export).
- thuis-onderhoud   /api/v1/thuis/onderhoud    taken om de zoveel dagen/weken/maanden/jaren.
- thuis-kosten      /api/v1/thuis/kosten       abonnementen en vaste kosten; GET .../totaal.
- thuis-documenten  /api/v1/thuis/documenten   documenten (paspoort, verzekering, garantiebewijs)
  met de bestanden in Bestanden/Thuis/Documentenkluis/<naam> en een herinnering voor ze vervallen.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, importeren, store
from app.thuis import kinds as K
from app.thuis.crud import Me


def _days(value: Any) -> int | None:
    d = K.parse_date(value) if value else None
    return (d - store.today()).days if d else None


# --- inventaris -----------------------------------------------------------------------------


def thing_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    d = i.data or {}
    left = _days(d.get("garantie_tot"))
    return {
        "warranty_days": left,
        "warranty": None
        if left is None
        else ("expired" if left < 0 else "soon" if left <= 60 else "ok"),
        "costs": round(sum(x.value or 0 for x in logs if x.value), 2),
    }


inventaris = APIRouter(prefix="/api/v1/thuis/inventaris", tags=["thuis"])


class CsvIn(BaseModel):
    text: str = Field(min_length=1, max_length=importeren.MAX_CSV)


@inventaris.get("/totaal")
async def inventaris_totaal(user: Me, session: Session) -> dict[str, Any]:
    rows = await store.items(session, user.id, ("thing",), archived=False)
    by_cat: dict[str, float] = defaultdict(float)
    by_loc: dict[str, float] = defaultdict(float)
    total = 0.0
    for i in rows:
        d = i.data or {}
        value = float(d.get("waarde") or d.get("prijs") or 0) * float(d.get("aantal") or 1)
        total += value
        by_cat[d.get("categorie") or "—"] += value
        by_loc[d.get("locatie") or "—"] += value
    return {
        "count": len(rows),
        "value": round(total, 2),
        "categories": sorted(
            ({"name": k, "value": round(v, 2)} for k, v in by_cat.items()),
            key=lambda x: -x["value"],
        ),
        "locations": sorted(
            ({"name": k, "value": round(v, 2)} for k, v in by_loc.items()),
            key=lambda x: -x["value"],
        ),
    }


@inventaris.post("/import/csv")
async def inventaris_csv(body: CsvIn, user: Me, session: Session) -> dict[str, int]:
    """Een CSV met één ding per regel: de export van Homebox (HB.name, HB.location, …) of eigen
    kolommen (naam, categorie, locatie, merk, model, serienummer, prijs, garantie_tot, …)."""
    try:
        rows = importeren.read_csv(body.text)
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None
    order = K.guess_order([importeren.pick(r, "hb.purchase_time", "aankoopdatum") for r in rows])
    p = importeren.pick
    items, _ = await importeren._existing_sources(session, user.id, "csv:thing:")
    stats = {"items": 0, "skipped": 0}
    for r in rows:
        name = p(r, "hb.name", "naam", "name")
        if not name:
            stats["skipped"] += 1
            continue
        ref = p(r, "hb.import_ref", "hb.asset_id") or name
        source = f"csv:thing:{importeren._key(ref, p(r, 'hb.serial_number', 'serienummer'))}"
        if source in items:
            stats["skipped"] += 1
            continue
        labels = p(r, "hb.labels", "labels")
        data = {
            "categorie": p(r, "categorie", "category") or (labels.split(";")[0] if labels else ""),
            "locatie": p(r, "hb.location", "locatie", "location"),
            "merk": p(r, "hb.manufacturer", "merk", "manufacturer"),
            "model": p(r, "hb.model_number", "model"),
            "serienummer": p(r, "hb.serial_number", "serienummer", "serial"),
            "aantal": p(r, "hb.quantity", "aantal", "quantity"),
            "winkel": p(r, "hb.purchase_from", "winkel"),
            "prijs": p(r, "hb.purchase_price", "prijs", "price"),
            "notities": "\n".join(
                x
                for x in (
                    p(r, "hb.description", "omschrijving"),
                    p(r, "hb.notes", "notities", "notes"),
                )
                if x
            ),
            "labels": [x.strip() for x in labels.replace(",", ";").split(";") if x.strip()],
        }
        for key, cols in (
            ("aankoopdatum", ("hb.purchase_time", "aankoopdatum")),
            ("garantie_tot", ("hb.warranty_expires", "garantie_tot")),
        ):
            d = K.parse_date(p(r, *cols), order)
            if d and d.year > 1971:
                data[key] = d.isoformat()
        try:
            await store.create(session, user.id, "thing", name, data, source=source, commit=False)
        except K.Invalid:
            stats["skipped"] += 1
            continue
        items[source] = None  # type: ignore[assignment]
        stats["items"] += 1
    await session.commit()
    return stats


inventaris = crud.build("/api/v1/thuis/inventaris", ("thing",), thing_summary, router=inventaris)


# --- huisonderhoud --------------------------------------------------------------------------


def chore_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    done = [x for x in logs if x.kind == "gedaan"]
    return {
        "last": store.aware(done[0].at).date().isoformat() if done else None,
        "times": len(done),
        "costs": round(sum(x.value or 0 for x in done), 2),
    }


onderhoud = crud.build("/api/v1/thuis/onderhoud", ("chore",), chore_summary)


# --- vaste kosten ---------------------------------------------------------------------------


def monthly(d: dict[str, Any]) -> float:
    if d.get("actief", True) is False:
        return 0.0
    return float(d.get("bedrag") or 0) * K.PER_MONTH.get(str(d.get("periode") or "maand"), 1.0)


def cost_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    d = i.data or {}
    nxt = None
    period = K.PERIODS.get(str(d.get("periode") or "maand"))
    start = K.parse_date(d.get("volgende_betaling")) if d.get("volgende_betaling") else None
    if start and period:
        nxt = K.next_on_or_after(start, period[0], period[1], store.today()).isoformat()
    return {
        "month": round(monthly(d), 2),
        "year": round(monthly(d) * 12, 2),
        "next_payment": nxt,
        "contract_days": _days(d.get("contract_einde")),
        "paid": round(sum(x.value or 0 for x in logs if x.kind == "betaald"), 2),
    }


kosten = APIRouter(prefix="/api/v1/thuis/kosten", tags=["thuis"])


@kosten.get("/totaal")
async def kosten_totaal(user: Me, session: Session) -> dict[str, Any]:
    rows = await store.items(session, user.id, ("cost",), archived=False)
    by_cat: dict[str, float] = defaultdict(float)
    upcoming = []
    today = store.today()
    for i in rows:
        d = i.data or {}
        m = monthly(d)
        by_cat[d.get("categorie") or "—"] += m
        s = cost_summary(i, [])
        if s["next_payment"] and m:
            due = date.fromisoformat(s["next_payment"])
            if (due - today).days <= 31:
                upcoming.append(
                    {
                        "id": str(i.id),
                        "title": i.title,
                        "due": s["next_payment"],
                        "amount": d.get("bedrag"),
                    }
                )
    month = sum(by_cat.values())
    return {
        "month": round(month, 2),
        "year": round(month * 12, 2),
        "categories": sorted(
            ({"name": k, "month": round(v, 2)} for k, v in by_cat.items()),
            key=lambda x: -x["month"],
        ),
        "upcoming": sorted(upcoming, key=lambda x: x["due"]),
    }


kosten = crud.build("/api/v1/thuis/kosten", ("cost",), cost_summary, router=kosten)


# --- documentenkluis ------------------------------------------------------------------------


def document_summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    left = _days((i.data or {}).get("vervalt"))
    return {
        "days_left": left,
        "state": None
        if left is None
        else ("expired" if left < 0 else "soon" if left <= 60 else "ok"),
    }


documenten = crud.build("/api/v1/thuis/documenten", ("document",), document_summary)
