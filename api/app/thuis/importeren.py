"""Gegevens overnemen uit LubeLogger en Plant-it (docs/thuis.md, "Overnemen").

LubeLogger (voertuigen): via zijn API (adres + gebruiker + wachtwoord, of een API-sleutel):
/api/vehicles en per voertuig gasrecords, servicerecords, repairrecords, upgraderecords,
taxrecords, odometerrecords en reminders. Of uit een CSV-export (per soort record; de kolommen
zoals LubeLogger ze kent: Date, Odometer, FuelConsumed, Cost, IsFillToFull, Description, Notes).

Plant-it (planten, server 0.x): via zijn API (adres + API-sleutel, kop "Key"): /api/plant (met
status, einddatum, prijs, winkel), /api/botanical-info/{id} (Latijnse naam, familie, geslacht,
synoniemen, verzorging), /api/diary/entry (alle 12 soorten), /api/reminder (water, bemesten,
sproeien, verpotten → vaste ritmes; de rest eigen herinneringen) en de foto's per plant
(/api/image/entity/all/{id}, /api/image/metadata/{id} voor datum en beschrijving,
/api/image/content/{id}; de avatar wordt de hoofdfoto). Wat de plantengids kent, vult lege
verzorgingsvelden aan. Of een CSV met een plant per regel (ook onze eigen export).

Opnieuw overnemen zet niets dubbel: elk ding en elke log onthoudt waar hij vandaan kwam (source).
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HomeItem, HomeLog, HomeReminder, User
from app.thuis import kinds as K
from app.thuis import plantgids, store

log = logging.getLogger("platform.thuis")

TIMEOUT = 30.0
MAX_CSV = 5 * 1024 * 1024
MAX_PAGES = 200
MAX_PHOTO = 20 * 1024 * 1024


class ImportError_(RuntimeError):
    pass


def _key(*parts: Any) -> str:
    raw = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def _fp(data: dict[str, Any]) -> tuple[Any, ...]:
    """De velden die een record herkenbaar maken (om niet dubbel over te nemen)."""
    return tuple(data.get(k) for k in ("km", "kost", "prijs", "liters", "omschrijving"))


def _base(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url.lower().startswith(("http://", "https://")):
        raise ImportError_("Geef het adres met http:// of https://")
    return url.removesuffix("/api")


async def _existing_sources(
    session: AsyncSession, user_id, prefix: str
) -> tuple[dict[str, HomeItem], set[str]]:
    items = {
        i.source: i
        for i in (
            await session.scalars(
                select(HomeItem).where(
                    HomeItem.user_id == user_id, HomeItem.source.like(f"{prefix}%")
                )
            )
        ).all()
        if i.source
    }
    logs = set(
        (
            await session.scalars(
                select(HomeLog.source).where(
                    HomeLog.user_id == user_id, HomeLog.source.like(f"{prefix}%")
                )
            )
        ).all()
    )
    return items, logs


# --- CSV ------------------------------------------------------------------------------------


def read_csv(text: str) -> list[dict[str, str]]:
    """Regels van een CSV als dicts met kleine, opgeschoonde kolomnamen; , of ; als scheiding."""
    if len(text) > MAX_CSV:
        raise ImportError_("Het bestand is te groot (hooguit 5 MB)")
    text = text.lstrip("﻿")
    first = text.split("\n", 1)[0]
    delim = ";" if first.count(";") > first.count(",") else ("\t" if "\t" in first else ",")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    out = []
    for r in rows:
        out.append({_col(k): (v or "").strip() for k, v in r.items() if k})
    return out


def _col(name: str) -> str:
    return "".join(ch for ch in name.strip().lower() if ch.isalnum())


def pick(row: dict[str, str], *names: str) -> str:
    for n in names:
        v = row.get(_col(n))
        if v not in (None, ""):
            return v
    return ""


def _truthy(v: Any) -> bool | None:
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("true", "1", "yes", "ja", "y", "waar")


# --- LubeLogger -----------------------------------------------------------------------------

LUBE_TYPES = {
    "gasrecords": "tank",
    "servicerecords": "onderhoud",
    "repairrecords": "herstelling",
    "upgraderecords": "upgrade",
    "taxrecords": "kost",
    "odometerrecords": "km",
}


def lube_log(log_kind: str, r: dict[str, Any], order: str) -> tuple[str | None, dict[str, Any]]:
    """(datum, velden) van één LubeLogger-record (uit de API of een CSV-regel)."""
    g = {_col(k): v for k, v in r.items()}

    def val(*names: str) -> Any:
        for n in names:
            v = g.get(_col(n))
            if v not in (None, ""):
                return v
        return None

    day = K.parse_date(val("date", "fuelup_date", "datum") or "", order)
    km = K.number(val("odometer", "odo", "mileage", "km"))
    data: dict[str, Any] = {}
    if km is not None:
        data["km"] = km
    notes = val("notes", "note", "notities")
    if notes:
        data["notities"] = str(notes)
    if log_kind == "tank":
        data["liters"] = K.number(
            val("fuelconsumed", "gallons", "liters", "litres", "consumption", "quantity", "qty")
        )
        data["prijs"] = K.number(val("cost", "totalcost", "total cost", "total price", "prijs"))
        full = _truthy(val("isfilltofull", "filled up", "vol"))
        partial = _truthy(val("partial_fuelup", "partial tank", "partial_fill"))
        data["vol"] = full if full is not None else (not partial if partial is not None else True)
        if _truthy(val("missedfuelup", "missed_fuelup", "missed fill up")):
            data["gemist"] = True
    elif log_kind == "km":
        pass
    else:
        data["omschrijving"] = str(val("description", "omschrijving") or "")
        data["kost"] = K.number(val("cost", "kost", "bedrag"))
    return (day.isoformat() if day else None), {
        k: v for k, v in data.items() if v not in (None, "")
    }


async def _get(client: httpx.AsyncClient, url: str, **params: Any) -> Any:
    r = await client.get(url, params=params)
    if r.status_code in (401, 403):
        raise ImportError_("Aanmelden mislukt: kijk de gebruiker, het wachtwoord of de sleutel na")
    if r.status_code >= 400:
        raise ImportError_(f"De server gaf {r.status_code} op {url}")
    try:
        return r.json()
    except ValueError:
        raise ImportError_("Geen JSON terug: is dit het juiste adres?") from None


async def lubelogger(
    session: AsyncSession,
    user: User,
    url: str,
    username: str = "",
    password: str = "",
    api_key: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, int]:
    base = _base(url)
    headers = {"Accept": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key
    auth = httpx.BasicAuth(username, password) if username else None
    stats = {"vehicles": 0, "logs": 0, "reminders": 0, "skipped": 0}
    items, seen = await _existing_sources(session, user.id, "lubelogger:")
    async with httpx.AsyncClient(
        timeout=TIMEOUT, headers=headers, auth=auth, transport=transport, follow_redirects=True
    ) as client:
        vehicles = await _get(client, f"{base}/api/vehicles")
        if not isinstance(vehicles, list):
            raise ImportError_("Onverwacht antwoord van /api/vehicles")
        for v in vehicles:
            vid = v.get("id")
            source = f"lubelogger:{vid}"
            title = " ".join(
                str(x)
                for x in (v.get("year") or "", v.get("make") or "", v.get("model") or "")
                if x
            ).strip()
            plate = v.get("licensePlate") or ""
            data = {
                "merk": v.get("make"),
                "model": v.get("model"),
                "bouwjaar": v.get("year") or None,
                "nummerplaat": plate,
                "brandstof": "elektrisch"
                if v.get("isElectric")
                else ("diesel" if v.get("isDiesel") else None),
                "aankoopprijs": v.get("purchasePrice") or None,
                "labels": v.get("tags") or [],
            }
            item = items.get(source)
            if item is None:
                item = await store.create(
                    session,
                    user.id,
                    "vehicle",
                    title or plate or f"Voertuig {vid}",
                    data,
                    source=source,
                    commit=False,
                )
                items[source] = item
                stats["vehicles"] += 1
            records: list[tuple[str, dict]] = []
            for path, log_kind in LUBE_TYPES.items():
                rows = await _get(client, f"{base}/api/vehicle/{path}", vehicleId=vid)
                for r in rows if isinstance(rows, list) else []:
                    records.append((log_kind, r))
            order = K.guess_order([str(r.get("date") or "") for _, r in records])
            for log_kind, r in records:
                day, data = lube_log(log_kind, r, order)
                key = f"lubelogger:{_key(vid, log_kind, day, *_fp(data))}"
                if key in seen or day is None:
                    stats["skipped"] += 1
                    continue
                seen.add(key)
                await store.add_log(
                    session, item, log_kind, day, data, source=key, commit=False, sync=False
                )
                stats["logs"] += 1
            rems = await _get(client, f"{base}/api/vehicle/reminders", vehicleId=vid)
            rorder = (
                K.guess_order([str(r.get("dueDate") or "") for r in rems if isinstance(r, dict)])
                if isinstance(rems, list)
                else "dmy"
            )
            for r in rems if isinstance(rems, list) else []:
                due = K.parse_date(r.get("dueDate") or "", rorder)
                title = str(r.get("description") or "").strip()
                if due is None or not title or due.year < 2000:
                    continue
                exists = await session.scalar(
                    select(HomeReminder.id).where(
                        HomeReminder.item_id == item.id,
                        HomeReminder.title == title[:300],
                        HomeReminder.due == due,
                    )
                )
                if exists:
                    continue
                session.add(
                    HomeReminder(
                        user_id=user.id,
                        item_id=item.id,
                        plugin="thuis-voertuigen",
                        title=title[:300],
                        due=due,
                        notes=str(r.get("notes") or ""),
                        lead_days=7,
                        created_at=store.now(),
                    )
                )
                stats["reminders"] += 1
            await store.sync_auto(session, item)
            await session.commit()
    return stats


async def lubelogger_csv(
    session: AsyncSession,
    user: User,
    item: HomeItem,
    text: str,
    kind: str = "auto",
    order: str = "",
) -> dict[str, int]:
    rows = read_csv(text)
    if not rows:
        raise ImportError_("Er staat niets in dat bestand")
    cols = set(rows[0])
    if kind == "auto":
        if cols & {"fuelconsumed", "gallons", "liters", "litres", "quantity", "qty"}:
            kind = "tank"
        elif "initialodometer" in cols or (
            cols <= {"date", "odometer", "notes", "tags", "extrafields", "initialodometer"}
        ):
            kind = "km"
        else:
            kind = "onderhoud"
    if kind not in ("tank", "onderhoud", "herstelling", "upgrade", "kost", "km"):
        raise ImportError_("Onbekende soort")
    order = order or K.guess_order([pick(r, "date", "fuelup_date") for r in rows])
    _, seen = await _existing_sources(session, user.id, "lubelogger:")
    stats = {"logs": 0, "skipped": 0, "kind": kind}
    for r in rows:
        day, data = lube_log(kind, r, order)
        key = f"lubelogger:{_key('csv', item.id, kind, day, *_fp(data))}"
        if day is None or key in seen:
            stats["skipped"] += 1
            continue
        seen.add(key)
        await store.add_log(session, item, kind, day, data, source=key, commit=False, sync=False)
        stats["logs"] += 1
    await store.sync_auto(session, item)
    await session.commit()
    return stats


# --- Plant-it -------------------------------------------------------------------------------

PLANTIT_TYPES = {
    "WATERING": "water",
    "FERTILIZING": "bemest",
    "BIOSTIMULATING": "biostimuleer",
    "MISTING": "sproei",
    "TRANSPLANTING": "verplant",
    "REPOTTING": "verpot",
    "PRUNING": "snoei",
    "TREATMENT": "behandel",
    "OBSERVATION": "observatie",
    "SEEDING": "zaai",
    "PROPAGATING": "stek",
    "WATER_CHANGING": "water_ververs",
}
PLANTIT_STATES = {
    "PURCHASED": "gekocht",
    "PLANTED": "geplant",
    "ALIVE": "levend",
    "GIFTED": "geschonken",
    "DEAD": "dood",
}
# Een herinnering van Plant-it voor deze soort wordt een vast ritme van de plant
PLANTIT_RHYTHM = {
    "WATERING": ("water_dagen", "day"),
    "FERTILIZING": ("bemest_dagen", "day"),
    "MISTING": ("sproei_dagen", "day"),
    "REPOTTING": ("verpot_maanden", "month"),
}
PLANTIT_ACTION_NL = {
    "BIOSTIMULATING": "Biostimuleren",
    "TRANSPLANTING": "Verplanten",
    "PRUNING": "Snoeien",
    "TREATMENT": "Behandelen",
    "OBSERVATION": "Bekijken",
    "SEEDING": "Zaaien",
    "PROPAGATING": "Stekken",
    "WATER_CHANGING": "Water verversen",
    "WATERING": "Water geven",
    "FERTILIZING": "Bemesten",
    "MISTING": "Sproeien",
    "REPOTTING": "Verpotten",
}
UNIT_DAYS = {"DAYS": 1, "WEEKS": 7, "MONTHS": 30, "YEARS": 365}
UNITS = {"DAYS": "day", "WEEKS": "week", "MONTHS": "month", "YEARS": "year"}


async def _pages(client: httpx.AsyncClient, url: str, size: int = 100) -> list[dict]:
    out: list[dict] = []
    for page in range(MAX_PAGES):
        data = await _get(client, url, pageNo=page, pageSize=size)
        content = data.get("content") if isinstance(data, dict) else data
        if not isinstance(content, list):
            break
        out.extend(c for c in content if isinstance(c, dict))
        total = data.get("totalPages") if isinstance(data, dict) else None
        if (
            not content
            or (total is not None and page + 1 >= int(total))
            or total is None
            and len(content) < size
        ):
            break
    return out


async def _try(client: httpx.AsyncClient, url: str) -> Any:
    """Een GET die mag mislukken (oudere Plant-it zonder dat adres): None."""
    try:
        return await _get(client, url)
    except (ImportError_, httpx.HTTPError, ValueError):
        return None


def _rhythm(freq: Any, unit_kind: str) -> int | None:
    """Een frequentie van Plant-it ({quantity, unit}) in dagen of maanden."""
    if not isinstance(freq, dict):
        return None
    try:
        q = int(freq.get("quantity") or 0)
    except (TypeError, ValueError):
        return None
    unit = str(freq.get("unit") or "DAYS").upper()
    if q <= 0 or unit not in UNIT_DAYS:
        return None
    if unit_kind == "month":
        return max(1, round(q * UNIT_DAYS[unit] / 30))
    return q * UNIT_DAYS[unit]


def _botanical(b: dict[str, Any]) -> dict[str, Any]:
    care = b.get("plantCareInfo") or {}
    out: dict[str, Any] = {
        "latijn": b.get("scientificName"),
        "familie": b.get("family"),
        "geslacht": b.get("genus"),
        "synoniemen": [str(x) for x in (b.get("synonyms") or []) if x][:30],
        "vochtigheid": care.get("humidity"),
        "temp_min": care.get("minTemp"),
        "temp_max": care.get("maxTemp"),
        "ph_min": care.get("phMin"),
        "ph_max": care.get("phMax"),
    }
    light = care.get("light")
    if isinstance(light, (int, float)) and light:
        # Plant-it: 0-10 (Trefle); hoe hoger, hoe meer zon
        out["licht"] = (
            "zon"
            if light >= 8
            else "helder"
            if light >= 6
            else "halfschaduw"
            if light >= 4
            else "schaduw"
        )
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _fill_missing(item: HomeItem, extra: dict[str, Any]) -> bool:
    """Lege velden van een ding aanvullen (opnieuw overnemen overschrijft niets)."""
    data = dict(item.data or {})
    changed = False
    try:
        clean = K.coerce(item.kind, extra)
    except K.Invalid:
        clean = {}
        for k, v in extra.items():
            try:
                clean.update(K.coerce(item.kind, {k: v}))
            except K.Invalid:
                continue
    for k, v in clean.items():
        if data.get(k) in (None, "", []):
            data[k] = v
            changed = True
    if changed:
        item.data = data
    return changed


async def plantit(
    session: AsyncSession,
    settings: Any,
    user: User,
    url: str,
    api_key: str,
    photos: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, int]:
    base = _base(url)
    stats = {"plants": 0, "logs": 0, "photos": 0, "reminders": 0, "skipped": 0}
    items, seen = await _existing_sources(session, user.id, "plantit:")
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        headers={"Key": api_key, "Accept": "application/json"},
        transport=transport,
        follow_redirects=True,
    ) as client:
        plants = await _pages(client, f"{base}/api/plant", 50)
        by_id: dict[Any, HomeItem] = {}
        avatars: dict[Any, str] = {}
        botanical: dict[Any, dict[str, Any]] = {}
        for p in plants:
            pid = p.get("id")
            info = p.get("info") or {}
            source = f"plantit:{pid}"
            state = PLANTIT_STATES.get(str(info.get("state") or "").upper())
            data: dict[str, Any] = {
                "soort": p.get("botanicalInfoSpecies"),
                "locatie": info.get("location"),
                "notities": info.get("note"),
                "aangekocht": info.get("startDate"),
                "einddatum": info.get("endDate"),
                "status": state,
                "prijs": info.get("purchasedPrice"),
                "winkel": info.get("seller"),
            }
            bid = p.get("botanicalInfoId")
            if bid is not None:
                if bid not in botanical:
                    b = await _try(client, f"{base}/api/botanical-info/{bid}")
                    botanical[bid] = _botanical(b) if isinstance(b, dict) else {}
                data.update({k: v for k, v in botanical[bid].items() if v})
            data = {k: v for k, v in data.items() if v not in (None, "", [])}
            if p.get("avatarImageId"):
                avatars[pid] = str(p["avatarImageId"])
            item = items.get(source)
            if item is None:
                title = info.get("personalName") or p.get("botanicalInfoSpecies") or f"Plant {pid}"
                item = await _create_lenient(session, user, str(title), data, source)
                stats["plants"] += 1
            else:
                _fill_missing(item, data)
            if state in K.PLANT_GONE and not item.archived:
                item.archived = True
            by_id[pid] = item
        await session.commit()
        entries = await _pages(client, f"{base}/api/diary/entry", 100)
        for e in entries:
            item = by_id.get(e.get("diaryTargetId"))
            typ = str(e.get("type") or "").upper()
            if item is None:
                stats["skipped"] += 1
                continue
            log_kind = PLANTIT_TYPES.get(typ, "notitie")
            key = f"plantit:e{e.get('id')}"
            if key in seen:
                stats["skipped"] += 1
                continue
            seen.add(key)
            data = {}
            if e.get("note"):
                data["notitie"] = str(e["note"])
            if log_kind == "notitie" and typ not in PLANTIT_TYPES:
                data["soort"] = typ.lower()
            await store.add_log(
                session, item, log_kind, e.get("date"), data, source=key, commit=False, sync=False
            )
            stats["logs"] += 1
        await session.commit()
        stats["reminders"] += await _plantit_reminders(session, client, base, by_id, seen)
        for item in by_id.values():
            # Hoe vaak water: het gemiddelde van de laatste keren, als er geen vaste waarde is
            # (Plant-it zelf); daarna vult de plantengids aan wat nog leeg is
            if not (item.data or {}).get("water_dagen"):
                guess = await _interval(session, item, "water")
                if guess:
                    item.data = {**(item.data or {}), "water_dagen": guess}
            d = item.data or {}
            soort = plantgids.match(d.get("latijn"), d.get("soort"))
            if soort is not None:
                _fill_missing(item, soort.fields())
            await store.sync_auto(session, item)
        await session.commit()
        if photos:
            for pid, item in by_id.items():
                stats["photos"] += await _plantit_photos(
                    session, settings, user, client, base, pid, item, seen, avatars.get(pid)
                )
    return stats


async def _create_lenient(
    session: AsyncSession, user: User, title: str, data: dict[str, Any], source: str
) -> HomeItem:
    """Een plant maken; een veld dat niet klopt (bv. een rare datum) laten vallen."""
    try:
        return await store.create(
            session, user.id, "plant", title, data, source=source, commit=False
        )
    except K.Invalid:
        ok: dict[str, Any] = {}
        for k, v in data.items():
            try:
                K.coerce("plant", {k: v})
            except K.Invalid:
                continue
            ok[k] = v
        return await store.create(session, user.id, "plant", title, ok, source=source, commit=False)


async def _plantit_reminders(
    session: AsyncSession,
    client: httpx.AsyncClient,
    base: str,
    by_id: dict[Any, HomeItem],
    seen: set[str],
) -> int:
    """De herinneringen van Plant-it: water, bemesten, sproeien en verpotten worden het vaste
    ritme van de plant (als die er nog geen heeft); de andere een eigen herinnering."""
    rows = await _try(client, f"{base}/api/reminder")
    if not isinstance(rows, list):
        return 0
    have_notes = set(
        (
            await session.scalars(
                select(HomeReminder.notes).where(
                    HomeReminder.item_id.in_([i.id for i in by_id.values()] or [None]),
                    HomeReminder.notes.like("%(plantit:r%"),
                )
            )
        ).all()
    )
    n = 0
    for r in rows:
        if not isinstance(r, dict) or r.get("enabled") is False:
            continue
        item = by_id.get(r.get("targetId"))
        action = str(r.get("action") or "").upper()
        if item is None or not action:
            continue
        if action in PLANTIT_RHYTHM:
            field_, unit_kind = PLANTIT_RHYTHM[action]
            every = _rhythm(r.get("frequency"), unit_kind)
            if every and not (item.data or {}).get(field_):
                item.data = {**(item.data or {}), field_: every}
                n += 1
            continue
        key = f"plantit:r{r.get('id')}"
        if any(f"({key})" in x for x in have_notes) or key in seen:
            continue
        freq = r.get("frequency") or {}
        unit = UNITS.get(str(freq.get("unit") or "DAYS").upper(), "day")
        try:
            every = int(freq.get("quantity") or 0) or None
        except (TypeError, ValueError):
            every = None
        start = K.parse_date(r.get("start")) or store.today()
        due = start
        if every:
            due = K.next_on_or_after(start, every, unit, store.today())
        session.add(
            HomeReminder(
                user_id=item.user_id,
                item_id=item.id,
                plugin="thuis-planten",
                key=None,
                title=f"{PLANTIT_ACTION_NL.get(action, action.title())}: {item.title}"[:300],
                due=due,
                every=every,
                unit=unit,
                notes=f"Plant-it ({key})",
                created_at=store.now(),
            )
        )
        seen.add(key)
        n += 1
    await session.commit()
    return n


async def _interval(session: AsyncSession, item: HomeItem, kind: str) -> int | None:
    rows = (
        await session.scalars(
            select(HomeLog.at)
            .where(HomeLog.item_id == item.id, HomeLog.kind == kind)
            .order_by(HomeLog.at.desc())
            .limit(6)
        )
    ).all()
    if len(rows) < 3:
        return None
    gaps = [(store.aware(a) - store.aware(b)).days for a, b in zip(rows, rows[1:], strict=False)]
    gaps = [g for g in gaps if g > 0]
    return round(sum(gaps) / len(gaps)) if gaps else None


async def _plantit_photos(
    session, settings, user, client, base, pid, item: HomeItem, seen: set[str], avatar=None
) -> int:
    try:
        ids = await _get(client, f"{base}/api/image/entity/all/{pid}")
    except ImportError_:
        return 0
    n = 0
    for x in ids if isinstance(ids, list) else []:
        image_id = x.get("id") if isinstance(x, dict) else x
        if not image_id:
            continue
        key = f"plantit:i{image_id}"
        if key in seen:
            continue
        r = await client.get(f"{base}/api/image/content/{image_id}")
        if r.status_code != 200 or not r.content or len(r.content) > MAX_PHOTO:
            continue
        # Datum en beschrijving van de foto (Plant-it 0.5+), anders vandaag
        meta = await _try(client, f"{base}/api/image/metadata/{image_id}")
        meta = meta if isinstance(meta, dict) else {}
        kind = r.headers.get("content-type", "image/jpeg").split(";")[0]
        ext = {"image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(kind, "jpg")
        folder = await store.folder_of(session, user, item)
        node = await store.save_file(
            session, settings, user, folder, f"plantit-{image_id}.{ext}", r.content
        )
        data: dict[str, Any] = {"node": str(node.id)}
        if meta.get("description"):
            data["notitie"] = str(meta["description"])
        await store.add_log(
            session,
            item,
            "foto",
            meta.get("createOn") or store.now(),
            data,
            source=key,
            commit=False,
            sync=False,
        )
        if str(image_id) == str(avatar or "") or not (item.data or {}).get("foto"):
            item.data = {**(item.data or {}), "foto": str(node.id)}
        await session.commit()
        seen.add(key)
        n += 1
    return n


async def plants_csv(session: AsyncSession, user: User, text: str) -> dict[str, int]:
    """Planten uit een CSV: naam (of name), soort, locatie, water_dagen, bemest_dagen, notities,
    laatst_water, en de andere velden van een plant met hun eigen naam (zoals onze export)."""
    rows = read_csv(text)
    stats = {"plants": 0, "skipped": 0}
    items, _ = await _existing_sources(session, user.id, "plantcsv:")
    extra = [
        k
        for k in K.KINDS["plant"].fields
        if k not in ("soort", "locatie", "water_dagen", "bemest_dagen", "notities", "foto", "gids")
    ]
    for r in rows:
        name = pick(r, "naam", "name", "personalname", "plant")
        if not name:
            stats["skipped"] += 1
            continue
        source = f"plantcsv:{_key(name, pick(r, 'locatie', 'location'))}"
        if source in items:
            stats["skipped"] += 1
            continue
        data: dict[str, Any] = {
            "soort": pick(r, "soort", "species", "botanicalinfospecies"),
            "locatie": pick(r, "locatie", "location"),
            "water_dagen": pick(r, "water_dagen", "waterdays", "watering"),
            "bemest_dagen": pick(r, "bemest_dagen", "fertilizedays", "fertilizing"),
            "notities": pick(r, "notities", "notes", "note"),
        }
        for k in extra:
            v = pick(r, k)
            if v:
                data[k] = (
                    (v.lower() in ("ja", "yes", "true", "1"))
                    if K.KINDS["plant"].fields[k] == "bool"
                    else v
                )
        try:
            item = await store.create(
                session, user.id, "plant", name, data, source=source, commit=False
            )
        except K.Invalid:
            stats["skipped"] += 1
            continue
        if _truthy(pick(r, "gearchiveerd", "archived")):
            item.archived = True
        last = pick(r, "laatst_water", "lastwatered")
        if last:
            await store.add_log(session, item, "water", last, {}, commit=False)
        items[source] = item
        stats["plants"] += 1
    await session.commit()
    return stats
