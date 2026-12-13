"""De plugin weer aan het werk: voorkeuren, cache verversen, meldingen, ochtendsamenvatting.

De taak (`loop`) draait elke ROUND_S op elke node, maar het werk gebeurt op één node tegelijk
(singleton "weer"). Ze ververst alleen locaties die iemand als standaard of favoriet heeft (en
de standaardlocatie van de plugin), elk blok volgens cache.EVERY. Een pagina of de Start-tegel
leest alleen de cache; alleen een nieuwe zoekopdracht (een klik) mag één keer zelf ophalen.

Een storing van een bron is GEEN weermelding (dat meldt ClusterForge als infra): dan blijft de
laatste goede data staan (tot 24 u, met het tijdstip) en zegt health welke bron faalt.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.weer import bron as B
from app.weer import cache, regels

log = logging.getLogger("platform.weer")

PLUGIN = "weer"
ROUND_S = 60.0
# Zonder standaardlocatie in Beheer → Plugins → Weer: Brussel (publieke release, 13/12)
DEFAULT_LOC = {
    "name": "Brussel",
    "lat": 50.846,
    "lon": 4.352,
    "province": "Brussel",
    "country": "BE",
}
MAX_FAVORITES = 12
STATE_KEY = "weer:meldingen"
OCHTEND_KEY = "weer:ochtend"
STATUS_KEY = "weer:status"
HIST_DAYS = 800


# --- instellingen van de plugin ---


def options(state: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    from app import plugins

    return plugins.options_of(state if state is not None else plugins.current(), PLUGIN)


def plugin_location(opts: dict[str, Any]) -> dict[str, Any]:
    """De standaardlocatie uit Beheer → Plugins → Weer: "Naam, breedte, lengte"."""
    raw = str(opts.get("standaardlocatie") or "").strip()
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) == 3:
        lat, lon = regels.num(parts[1]), regels.num(parts[2])
        if (
            lat is not None
            and lon is not None
            and -90 <= lat <= 90
            and -180 <= lon <= 180
            and parts[0]
        ):
            return clean_loc({"name": parts[0], "lat": lat, "lon": lon, "country": "BE"}) or dict(
                DEFAULT_LOC
            )
    return dict(DEFAULT_LOC)


def source_of(opts: dict[str, Any]) -> B.Bron:
    return B.bron(str(opts.get("bron") or ""), str(opts.get("sleutel") or ""))


# --- voorkeuren per gebruiker ---


def clean_loc(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    lat, lon = regels.num(raw.get("lat")), regels.num(raw.get("lon"))
    name = str(raw.get("name") or "").strip()[:100]
    if lat is None or lon is None or not name or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    country = str(raw.get("country") or "").upper()[:2]
    province = str(raw.get("province") or "")
    if province not in B.PROVINCIES:
        province = (
            B.province_of(lat, lon)
            if country in ("BE", "") and 49.4 < lat < 51.6 and 2.4 < lon < 6.5
            else ""
        )
    return {
        "name": name,
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "province": province,
        "country": country,
    }


def clean_prefs(raw: Any, opts: dict[str, Any]) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    favorites = []
    seen = set()
    for f in raw.get("favorites") or []:
        loc = clean_loc(f)
        if loc and (k := cache.loc_key(loc["lat"], loc["lon"])) not in seen:
            seen.add(k)
            favorites.append(loc)
    hour = regels.num(raw.get("ochtend_uur"))
    return {
        "default": clean_loc(raw.get("default")) or plugin_location(opts),
        "favorites": favorites[:MAX_FAVORITES],
        "drempels": regels.merge_drempels(raw.get("drempels")),
        "meldingen": raw.get("meldingen") is not False and bool(opts.get("meldingen", True)),
        "waarschuwingen": raw.get("waarschuwingen") is not False,
        "ochtend": raw.get("ochtend") is True,
        "ochtend_uur": int(hour)
        if hour is not None and 4 <= hour <= 11
        else int(regels.num(opts.get("ochtend_uur")) or 7),
        "thuis": raw.get("thuis") is not False,
    }


def user_key(user_id: uuid.UUID) -> str:
    return f"weer:u:{user_id}"


async def prefs(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    return clean_prefs(await cache.get(session, user_key(user_id)), options())


async def save_prefs(
    session: AsyncSession, user_id: uuid.UUID, raw: dict[str, Any]
) -> dict[str, Any]:
    p = clean_prefs(raw, options())
    await cache.put(session, user_key(user_id), p)
    return p


async def all_prefs(session: AsyncSession) -> dict[uuid.UUID, dict[str, Any]]:
    from app.models import Setting

    rows = (await session.execute(select(Setting).where(Setting.key.like("weer:u:%")))).scalars()
    out = {}
    opts = options()
    for row in rows:
        try:
            out[uuid.UUID(row.key[len("weer:u:") :])] = clean_prefs(row.value, opts)
        except ValueError:
            continue
    return out


def entry_key(loc: dict[str, Any]) -> str:
    return "weer:c:" + cache.loc_key(loc["lat"], loc["lon"])


# --- lezen (pagina's, Start-tegel, API): alleen de cache ---


async def read_entry(session: AsyncSession, loc: dict[str, Any]) -> Any:
    return await cache.get(session, entry_key(loc))


async def read_alarm(session: AsyncSession) -> Any:
    return await cache.get(session, "weer:alarm")


# --- verversen ---


async def _status(session: AsyncSession, source: str, error: str | None) -> None:
    st = await cache.get(session, STATUS_KEY, mem=False)
    st = dict(st) if isinstance(st, dict) else {}
    row = dict(st.get(source) or {})
    now = cache.now().isoformat()
    if error is None:
        row["ok_at"] = now
        row.pop("error", None)
    else:
        row["error"] = error[:200]
        row["error_at"] = now
    st[source] = row
    await cache.put(session, STATUS_KEY, st)


async def refresh_location(
    session: AsyncSession, loc: dict[str, Any], opts: dict[str, Any], *, force: bool = False
) -> Any:
    """Ververs wat vervallen is voor deze locatie (force: alles, nu)."""
    key = entry_key(loc)
    entry = await cache.get(session, key, mem=False)
    entry = dict(entry) if isinstance(entry, dict) else {}
    entry.update(lat=round(loc["lat"], 2), lon=round(loc["lon"], 2), name=loc.get("name"))
    src = source_of(opts)
    changed = False
    now = cache.now()
    for kind, call in (("kort", src.kort), ("dagen", src.dagen), ("lucht", src.lucht)):
        block = entry.get(kind)
        if not force and not cache.due(block, kind, now):
            continue
        try:
            data = await call(loc["lat"], loc["lon"])
        except B.BronFout as exc:
            log.warning("weer: %s voor %s mislukt (%s)", kind, key, exc)
            entry[kind] = {**(block or {}), "tried": now.isoformat(), "error": str(exc)[:200]}
            await _status(session, f"{src.id}:{kind}", str(exc))
        else:
            entry[kind] = {"data": data, "at": now.isoformat()}
            await _status(session, f"{src.id}:{kind}", None)
            if kind == "dagen":
                await _history(session, loc, data)
        changed = True
    entry["attribution"] = src.vermelding
    if changed:
        await cache.put(session, key, entry)
    return entry


async def _history(session: AsyncSession, loc: dict[str, Any], data: dict[str, Any]) -> None:
    """Graaddagen en zonuren per dag bewaren (Thuis → Verbruik). Gisteren is dan definitief;
    vandaag wordt elke keer overschreven."""
    from app.weer import codes

    key = "weer:h:" + cache.loc_key(loc["lat"], loc["lon"])
    hist = await cache.get(session, key, mem=False)
    hist = dict(hist) if isinstance(hist, dict) else {}
    today = codes.today_local().isoformat()
    for d in data.get("daily") or []:
        day = d.get("time")
        if not isinstance(day, str) or day > today:
            continue
        sun = regels.num(d.get("sunshine_duration"))
        hist[day] = {
            "hdd": codes.degree_days(d.get("temperature_2m_min"), d.get("temperature_2m_max")),
            "sun_h": round(sun / 3600, 1) if sun is not None else None,
            "min": regels.num(d.get("temperature_2m_min")),
            "max": regels.num(d.get("temperature_2m_max")),
            "mm": regels.num(d.get("precipitation_sum")),
        }
    for old in sorted(hist)[:-HIST_DAYS]:
        hist.pop(old)
    await cache.put(session, key, hist)


async def refresh_alarm(session: AsyncSession, *, force: bool = False) -> None:
    block = await cache.get(session, "weer:alarm", mem=False)
    if not force and not cache.due(block, "alarm"):
        return
    now = cache.now().isoformat()
    try:
        items = B.parse_meteoalarm(await B.fetch_json(B.METEOALARM))
    except B.BronFout as exc:
        log.warning("weer: MeteoAlarm mislukt (%s)", exc)
        await cache.put(
            session, "weer:alarm", {**(block or {}), "tried": now, "error": str(exc)[:200]}
        )
        await _status(session, "meteoalarm", str(exc))
        return
    await cache.put(session, "weer:alarm", {"data": {"items": items}, "at": now})
    await _status(session, "meteoalarm", None)


async def refresh_radar(session: AsyncSession, *, force: bool = False) -> Any:
    block = await cache.get(session, "weer:radar", mem=False)
    if not force and not cache.due(block, "radar"):
        return block
    now = cache.now().isoformat()
    try:
        data = B.parse_radar(await B.fetch_json(B.RAINVIEWER))
    except B.BronFout as exc:
        log.warning("weer: RainViewer mislukt (%s)", exc)
        block = {**(block or {}), "tried": now, "error": str(exc)[:200]}
        await cache.put(session, "weer:radar", block)
        await _status(session, "rainviewer", str(exc))
        return block
    block = {"data": data, "at": now}
    await cache.put(session, "weer:radar", block)
    await _status(session, "rainviewer", None)
    return block


def locations(
    opts: dict[str, Any], users: dict[uuid.UUID, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """De locaties die de taak bijhoudt: de standaard van de plugin, en van elke gebruiker de
    standaard en de favorieten."""
    out = {entry_key(plugin_location(opts)): plugin_location(opts)}
    for p in users.values():
        for loc in [p["default"], *p["favorites"]]:
            out.setdefault(entry_key(loc), loc)
    return out


async def forget_unused(session: AsyncSession, keep: set[str]) -> None:
    """Locaties die iemand ooit zocht maar niet bewaarde: na FORGET weg uit de cache."""
    from app.models import Setting

    rows = (
        (await session.execute(select(Setting).where(Setting.key.like("weer:c:%")))).scalars().all()
    )
    limit = cache.now() - cache.FORGET
    for row in rows:
        if row.key in keep:
            continue
        kort = (row.value or {}).get("kort") if isinstance(row.value, dict) else None
        at = cache.parse((kort or {}).get("at")) or cache.parse((kort or {}).get("tried"))
        if at is None or at < limit:
            await cache.drop(session, row.key)


async def run_round(settings: Settings, session: AsyncSession) -> None:
    from app import plugins

    state = plugins.current()
    opts = options(state)
    users = await all_prefs(session)
    locs = locations(opts, users)
    for loc in locs.values():
        await refresh_location(session, loc, opts)
    await refresh_alarm(session)
    if opts.get("radar", True):
        await refresh_radar(session)
    await forget_unused(session, set(locs))
    from app.weer import meldingen

    await meldingen.run(session, users, opts)


async def loop(settings: Settings) -> None:
    """De taak van de plugin (alleen terwijl hij aan staat)."""
    from app import singleton
    from app.db import get_engine

    engine = get_engine(settings)
    await asyncio.sleep(5)
    while True:
        try:
            async with singleton.once(settings, "weer") as mine:
                if mine:
                    async with AsyncSession(engine, expire_on_commit=False) as session:
                        await run_round(settings, session)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("weer: ronde mislukt")
        await asyncio.sleep(ROUND_S)


async def health(session: AsyncSession) -> dict[str, Any]:
    """Per bron de laatste geslaagde verversing en de laatste fout (CF/Zabbix)."""
    st = await cache.get(session, STATUS_KEY)
    st = st if isinstance(st, dict) else {}
    now = cache.now()
    sources = {}
    worst = 0
    for name, row in sorted(st.items()):
        ok = cache.parse(row.get("ok_at"))
        age = int((now - ok).total_seconds()) if ok else None
        sources[name] = {
            "ok_at": row.get("ok_at"),
            "age_s": age,
            "error": row.get("error"),
            "error_at": row.get("error_at"),
        }
        if age is None or age > 3 * 3600:
            worst = max(worst, 2)
        elif age > 3600:
            worst = max(worst, 1)
    return {
        "status": ("ok", "traag", "fout")[worst] if sources else "leeg",
        "sources": sources,
        "checked_at": now.isoformat(),
    }
