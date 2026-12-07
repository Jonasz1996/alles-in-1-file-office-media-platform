"""Verbruik (plugin thuis-verbruik, docs/thuis.md): P1-meter en andere meters uit Home Assistant.

De plugin heeft het adres van Home Assistant en een long-lived token als instellingen. Een meter
is een ding (soort meter) met een entity_id van HA (bv. sensor.p1_meter_energy_import) en een
soort: stroom_afname, stroom_injectie, gas, water (tellers, oplopend) of vermogen (W, een
momentopname). De taak leest elke SAMPLE_S de stand van alle meters (GET /api/states/<id>) en
bewaart hem als log "stand"; een teller alleen als hij veranderde of na een uur. Ouder dan een
dag kan ook in één keer uit de geschiedenis van HA (GET /api/history/period, backfill).

Het verbruik per dag/week/maand is het verschil van de laatste stand in die periode met de laatste
stand ervoor (een teller die terugvalt, bv. een nieuwe meter: 0 voor die stap).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import HomeItem, HomeLog
from app.thuis import store

log = logging.getLogger("platform.thuis")

SAMPLE_S = 900.0
KEEP_SAME = timedelta(hours=1)
COUNTERS = ("stroom_afname", "stroom_injectie", "gas", "water", "teller")
TIMEOUT = 15.0
MAX_BACKFILL_DAYS = 400
_transport: httpx.AsyncBaseTransport | None = None  # tests


class HaError(RuntimeError):
    pass


def options() -> tuple[str, str]:
    from app import plugins

    o = plugins.options_of(plugins.current(), "thuis-verbruik")
    return str(o.get("ha_url") or "").rstrip("/"), str(o.get("ha_token") or "")


def _client() -> httpx.AsyncClient:
    url, token = options()
    if not url or not token:
        raise HaError(
            "Vul eerst het adres en de token van Home Assistant in (Beheer → Plugins → Verbruik)"
        )
    return httpx.AsyncClient(
        base_url=url,
        timeout=TIMEOUT,
        transport=_transport,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )


async def _json(client: httpx.AsyncClient, path: str, **params: Any) -> Any:
    try:
        r = await client.get(path, params=params or None)
    except httpx.HTTPError as e:
        raise HaError(f"Home Assistant is niet bereikbaar ({type(e).__name__})") from None
    if r.status_code == 401:
        raise HaError("Home Assistant weigert de token")
    if r.status_code == 404:
        raise HaError("Niet gevonden in Home Assistant")
    if r.status_code >= 400:
        raise HaError(f"Home Assistant gaf {r.status_code}")
    return r.json()


def _num(state: Any) -> float | None:
    try:
        v = float(state)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) < 1e12 else None  # geen NaN


async def entities() -> list[dict[str, Any]]:
    """De sensoren van HA die als meter passen: energie, gas, water, vermogen (en alles met een
    eenheid kWh, Wh, m³, L, W)."""
    async with _client() as client:
        states = await _json(client, "/api/states")
    out = []
    for s in states if isinstance(states, list) else []:
        eid = str(s.get("entity_id") or "")
        if not eid.startswith("sensor."):
            continue
        a = s.get("attributes") or {}
        unit = str(a.get("unit_of_measurement") or "")
        dc = str(a.get("device_class") or "")
        if dc not in ("energy", "gas", "water", "power") and unit not in (
            "kWh",
            "Wh",
            "m³",
            "L",
            "W",
            "kW",
        ):
            continue
        out.append(
            {
                "entity_id": eid,
                "name": a.get("friendly_name") or eid,
                "unit": unit,
                "device_class": dc,
                "state": s.get("state"),
                "state_class": a.get("state_class"),
            }
        )
    return sorted(out, key=lambda x: x["name"].lower())


async def state(entity_id: str) -> tuple[float | None, str]:
    async with _client() as client:
        s = await _json(client, f"/api/states/{entity_id}")
    return _num(s.get("state")), str((s.get("attributes") or {}).get("unit_of_measurement") or "")


async def _last(session: AsyncSession, item_id: uuid.UUID) -> HomeLog | None:
    return await session.scalar(
        select(HomeLog)
        .where(HomeLog.item_id == item_id, HomeLog.kind == "stand")
        .order_by(HomeLog.at.desc())
        .limit(1)
    )


async def sample(
    session: AsyncSession, meter: HomeItem, value: float, at: datetime | None = None
) -> bool:
    at = at or store.now()
    soort = (meter.data or {}).get("soort") or "teller"
    last = await _last(session, meter.id)
    if (
        last is not None
        and soort in COUNTERS
        and last.value == value
        and at - store.aware(last.at) < KEEP_SAME
    ):
        return False
    session.add(
        HomeLog(user_id=meter.user_id, item_id=meter.id, kind="stand", at=at, value=value, data={})
    )
    return True


async def run_round(settings: Settings) -> int:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    n = 0
    async with maker() as session:
        meters = (
            await session.scalars(
                select(HomeItem).where(HomeItem.kind == "meter", HomeItem.archived.is_(False))
            )
        ).all()
        if not meters:
            return 0
        try:
            async with _client() as client:
                for m in meters:
                    eid = (m.data or {}).get("entity_id")
                    if not eid:
                        continue
                    try:
                        s = await _json(client, f"/api/states/{eid}")
                    except HaError as e:
                        log.info("verbruik: %s: %s", eid, e)
                        continue
                    v = _num(s.get("state"))
                    if v is not None and await sample(session, m, v):
                        n += 1
        except HaError as e:
            log.info("verbruik: %s", e)
            return 0
        await session.commit()
    return n


async def backfill(session: AsyncSession, meter: HomeItem, days: int) -> int:
    """De geschiedenis van HA voor deze meter (hooguit MAX_BACKFILL_DAYS), één stand per kwartier;
    wat er al is (zelfde tijd) niet dubbel."""
    eid = (meter.data or {}).get("entity_id")
    if not eid:
        raise HaError("Deze meter heeft geen entity_id")
    days = max(1, min(days, MAX_BACKFILL_DAYS))
    stop = store.now()
    start = stop - timedelta(days=days)
    added = 0
    async with _client() as client:
        # Per maand ophalen: één groot antwoord kan HA flink belasten
        cursor = start
        while cursor < stop:
            end = min(cursor + timedelta(days=31), stop)
            rows = await _json(
                client,
                f"/api/history/period/{cursor.isoformat()}",
                filter_entity_id=eid,
                end_time=end.isoformat(),
                minimal_response="",
                no_attributes="",
            )
            series = (
                rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], list) else []
            )
            have = set(
                (
                    await session.scalars(
                        select(HomeLog.at).where(
                            HomeLog.item_id == meter.id,
                            HomeLog.kind == "stand",
                            HomeLog.at >= cursor,
                            HomeLog.at <= end,
                        )
                    )
                ).all()
            )
            have_q = {store.aware(a).replace(second=0, microsecond=0) for a in have}
            slot_seen: set[datetime] = set()
            for p in series:
                v = _num(p.get("state") if isinstance(p, dict) else None)
                when = (
                    p.get("last_changed") or p.get("last_updated") if isinstance(p, dict) else None
                )
                if v is None or not when:
                    continue
                try:
                    at = store.aware(datetime.fromisoformat(str(when).replace("Z", "+00:00")))
                except ValueError:
                    continue
                slot = at.replace(minute=at.minute - at.minute % 15, second=0, microsecond=0)
                if slot in slot_seen or slot in have_q:
                    continue
                slot_seen.add(slot)
                session.add(
                    HomeLog(
                        user_id=meter.user_id,
                        item_id=meter.id,
                        kind="stand",
                        at=slot,
                        value=v,
                        data={"ha": True},
                    )
                )
                added += 1
            await session.commit()
            cursor = end
    return added


def bucket_of(at: datetime, period: str, tz) -> date:
    d = at.astimezone(tz).date()
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "maand":
        return d.replace(day=1)
    if period == "jaar":
        return d.replace(month=1, day=1)
    return d


def series(
    points: list[tuple[datetime, float]], soort: str, period: str, tz, start: datetime
) -> list[dict[str, Any]]:
    """Per periode (dag, week, maand, jaar; of uur) het verbruik (teller) of gemiddelde/maximum
    (vermogen). points: oud naar nieuw."""
    out: dict[Any, dict[str, Any]] = {}
    if soort in COUNTERS:
        prev: float | None = None
        for at, v in points:
            if prev is not None and at >= start:
                key = (
                    at.astimezone(tz).replace(minute=0, second=0, microsecond=0)
                    if period == "uur"
                    else bucket_of(at, period, tz)
                )
                step = v - prev
                b = out.setdefault(key, {"value": 0.0})
                b["value"] += step if step > 0 else 0.0
            prev = v
        return [
            {"at": k.isoformat(), "value": round(b["value"], 3)} for k, b in sorted(out.items())
        ]
    for at, v in points:
        if at < start:
            continue
        key = (
            at.astimezone(tz).replace(minute=0, second=0, microsecond=0)
            if period == "uur"
            else bucket_of(at, period, tz)
        )
        b = out.setdefault(key, {"sum": 0.0, "n": 0, "max": v})
        b["sum"] += v
        b["n"] += 1
        b["max"] = max(b["max"], v)
    return [
        {"at": k.isoformat(), "value": round(b["sum"] / b["n"], 1), "max": round(b["max"], 1)}
        for k, b in sorted(out.items())
    ]


async def points_of(
    session: AsyncSession, meter_id: uuid.UUID, since: datetime
) -> list[tuple[datetime, float]]:
    """De standen sinds `since`, met de laatste ervoor (voor het eerste verschil)."""
    before = await session.scalar(
        select(HomeLog)
        .where(HomeLog.item_id == meter_id, HomeLog.kind == "stand", HomeLog.at < since)
        .order_by(HomeLog.at.desc())
        .limit(1)
    )
    rows = (
        await session.execute(
            select(HomeLog.at, HomeLog.value)
            .where(
                HomeLog.item_id == meter_id,
                HomeLog.kind == "stand",
                HomeLog.at >= since,
                HomeLog.value.is_not(None),
            )
            .order_by(HomeLog.at)
        )
    ).all()
    pts = [(store.aware(a), float(v)) for a, v in rows]
    if before is not None and before.value is not None:
        pts.insert(0, (store.aware(before.at), float(before.value)))
    return pts


async def count(session: AsyncSession, meter_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(HomeLog).where(HomeLog.item_id == meter_id)
        )
        or 0
    )


async def loop(settings: Settings) -> None:
    await asyncio.sleep(20)
    while True:
        try:
            await run_round(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("verbruik: ronde mislukt")
        await asyncio.sleep(SAMPLE_S)
