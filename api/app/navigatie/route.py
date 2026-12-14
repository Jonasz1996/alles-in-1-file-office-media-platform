"""Routes (Valhalla, de routeserver uit infra/valhalla) en adressen zoeken (Nominatim).

Valhalla draait als eigen container op het cluster: de browser praat er nooit rechtstreeks mee,
alleen de server (Beheer → Plugins → Navigatie → "Adres van de routeserver"). Zoeken gaat naar
een Nominatim-server (standaard de publieke van OpenStreetMap, met hooguit één verzoek per
seconde en een cache; een eigen Nominatim kan in dezelfde instelling).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from app.navigatie import net

TIMEOUT_S = 30.0
PROFIELEN = {"auto": "auto", "fiets": "bicycle", "voet": "pedestrian"}
DEFAULT_NOMINATIM = "https://nominatim.openstreetmap.org"
MAX_PUNTEN = 10
# Hoeveel afsluitingen Valhalla hooguit mag vermijden (service_limits.max_exclude_locations)
MAX_EXCLUDE = 50


class RouteFout(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    """Valhalla-shape (polyline met 6 decimalen) → [[lon, lat], ...]."""
    factor = 10**precision
    out: list[list[float]] = []
    i = lat = lon = 0
    n = len(encoded)
    while i < n:
        vals = []
        for _ in range(2):
            shift = result = 0
            while True:
                if i >= n:
                    raise ValueError("afgekapte polyline")
                b = ord(encoded[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(result >> 1) if result & 1 else result >> 1)
        lat += vals[0]
        lon += vals[1]
        out.append([lon / factor, lat / factor])
    return out


def _trip(trip: dict[str, Any]) -> dict[str, Any]:
    line: list[list[float]] = []
    stappen: list[dict[str, Any]] = []
    for leg in trip.get("legs") or []:
        base = max(0, len(line) - 1) if line else 0
        shape = decode_polyline(leg.get("shape") or "")
        line.extend(shape if not line else shape[1:])
        for m in leg.get("maneuvers") or []:
            stappen.append(
                {
                    "tekst": m.get("instruction") or "",
                    "spraak": m.get("verbal_pre_transition_instruction")
                    or m.get("instruction")
                    or "",
                    "km": round(float(m.get("length") or 0), 3),
                    "s": round(float(m.get("time") or 0)),
                    "type": int(m.get("type") or 0),
                    "straat": ", ".join(m.get("street_names") or []),
                    "i": base + int(m.get("begin_shape_index") or 0),
                }
            )
    summ = trip.get("summary") or {}
    return {
        "km": round(float(summ.get("length") or 0), 2),
        "s": round(float(summ.get("time") or 0)),
        "lijn": line,
        "stappen": stappen,
    }


async def plan(
    base: str,
    punten: list[dict[str, float]],
    profiel: str,
    *,
    vermijd: list[list[float]] | None = None,
    alternatieven: int = 1,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Een route (en alternatieven) via Valhalla. `vermijd`: punten [lon, lat] (afsluitingen)."""
    if not base:
        raise RouteFout("navigatie_geen_routeserver", "Er is nog geen routeserver ingesteld")
    if profiel not in PROFIELEN:
        raise RouteFout("navigatie_profiel", "Onbekend vervoermiddel")
    if not 2 <= len(punten) <= MAX_PUNTEN:
        raise RouteFout("navigatie_punten", "Kies een vertrek en een bestemming")
    body: dict[str, Any] = {
        "locations": [{"lat": p["lat"], "lon": p["lon"]} for p in punten],
        "costing": PROFIELEN[profiel],
        "directions_options": {"language": "nl-NL", "units": "kilometers"},
        "alternates": max(0, min(2, alternatieven)) if len(punten) == 2 else 0,
    }
    if vermijd:
        body["exclude_locations"] = [{"lon": p[0], "lat": p[1]} for p in vermijd[:MAX_EXCLUDE]]
    own = client is None
    c = client or net.client(TIMEOUT_S)
    try:
        try:
            r = await c.post(f"{base.rstrip('/')}/route", json=body)
        except httpx.HTTPError as exc:
            raise RouteFout(
                "navigatie_routeserver_plat", f"De routeserver antwoordt niet ({exc})"
            ) from exc
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200:
            msg = str(data.get("error") or f"HTTP {r.status_code}")
            # Valhalla: 442 = geen route, 171/170 = punt niet op het wegennet
            code = int(data.get("error_code") or 0)
            if code in (442, 443, 171, 170, 154, 155):
                raise RouteFout("navigatie_geen_route", msg)
            raise RouteFout("navigatie_routeserver", msg)
    finally:
        if own:
            await c.aclose()
    trips = [data.get("trip") or {}]
    for alt in data.get("alternates") or []:
        if isinstance(alt, dict) and alt.get("trip"):
            trips.append(alt["trip"])
    return [_trip(t) for t in trips if t.get("legs")]


async def status(base: str) -> dict[str, Any]:
    """Draait de routeserver, en welke versie? (GET /status)"""
    if not base:
        return {"ok": False, "error": "niet ingesteld"}
    try:
        async with net.client(5.0) as c:
            r = await c.get(f"{base.rstrip('/')}/status")
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        data = r.json()
        return {
            "ok": True,
            "version": data.get("version"),
            "tileset": data.get("tileset_last_modified"),
        }
    except (httpx.HTTPError, ValueError) as exc:
        return {"ok": False, "error": str(exc)[:200]}


# --- adressen zoeken ---

_search: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_last_call = 0.0
_search_lock = asyncio.Lock()
SEARCH_S = 24 * 3600


def _place(row: dict[str, Any]) -> dict[str, Any] | None:
    try:
        lat, lon = float(row["lat"]), float(row["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    name = row.get("name") or ""
    full = row.get("display_name") or name
    return {"name": name or full.split(",")[0], "label": full, "lat": lat, "lon": lon}


async def _nominatim(url: str, params: dict[str, Any]) -> Any:
    global _last_call
    async with _search_lock:
        wait = 1.0 - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call = time.monotonic()
        async with net.client(15.0) as c:
            r = await c.get(url, params={**params, "format": "jsonv2", "accept-language": "nl"})
    if r.status_code != 200:
        raise RouteFout("navigatie_zoeken", f"Zoeken mislukt (HTTP {r.status_code})")
    try:
        return r.json()
    except ValueError as exc:
        # Een foutpagina in HTML (overbelast, geblokkeerd): een nette fout, geen 500
        raise RouteFout("navigatie_zoeken", "Zoeken mislukt (geen geldig antwoord)") from exc


def _viewbox(near: tuple[float, float]) -> str:
    """Zoeken in de buurt: een vak van ±1° rond je plek, op 0,1° afgerond. Zo krijgt de
    zoekdienst (standaard de publieke van OpenStreetMap) niet je precieze plek, en past het
    bij de cache (die ook per 0,1° werkt)."""
    lon, lat = round(near[0], 1), round(near[1], 1)
    w, e = max(-180.0, lon - 1), min(180.0, lon + 1)
    n, s = min(90.0, lat + 1), max(-90.0, lat - 1)
    return f"{w:.1f},{n:.1f},{e:.1f},{s:.1f}"


async def search(
    base: str, q: str, near: tuple[float, float] | None = None
) -> list[dict[str, Any]]:
    base = (base.strip() or DEFAULT_NOMINATIM).rstrip("/")
    key = f"{base}|{q.lower()}|{near and (round(near[0], 1), round(near[1], 1))}"
    hit = _search.get(key)
    if hit and time.monotonic() - hit[0] < SEARCH_S:
        return hit[1]
    params: dict[str, Any] = {"q": q, "limit": 8}
    if near:
        params["viewbox"] = _viewbox(near)
    try:
        data = await _nominatim(f"{base}/search", params)
    except httpx.HTTPError as exc:
        raise RouteFout("navigatie_zoeken", f"Zoeken mislukt ({exc})") from exc
    out = [p for p in (_place(r) for r in data if isinstance(r, dict)) if p]
    if len(_search) > 2000:
        _search.clear()
    _search[key] = (time.monotonic(), out)
    return out


async def reverse(base: str, lat: float, lon: float) -> dict[str, Any] | None:
    base = (base.strip() or DEFAULT_NOMINATIM).rstrip("/")
    key = f"r|{base}|{lat:.5f},{lon:.5f}"
    hit = _search.get(key)
    if hit and time.monotonic() - hit[0] < SEARCH_S:
        return hit[1][0] if hit[1] else None
    try:
        data = await _nominatim(f"{base}/reverse", {"lat": lat, "lon": lon, "zoom": 18})
    except (httpx.HTTPError, RouteFout, ValueError):
        return None
    p = _place(data) if isinstance(data, dict) else None
    _search[key] = (time.monotonic(), [p] if p else [])
    return p
