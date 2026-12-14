"""Weer (plugin weer, docs/weer.md): het weer uit de cache van de server (app/weer).

    GET  /api/v1/weer/huidig?lat=&lon=        → samenvatting (Start-tegel, homepage, Android)
    GET  /api/v1/weer/voorspelling?lat=&lon=&name=&ophalen=1
                                              → alles voor de Weer-pagina
    GET  /api/v1/weer/zoek?q=                 → plaatsen (Open-Meteo Geocoding, nl)
    GET  /api/v1/weer/voorkeuren              → standaardlocatie, favorieten, drempels, ...
    PUT  /api/v1/weer/voorkeuren
    GET  /api/v1/weer/radar?lat=&lon=         → frames van de radar (RainViewer, verleden)
    GET  /api/v1/weer/radar/{tijd}.png?lat=&lon= → één frame rond de plek (PNG)
    GET  /api/v1/weer/thuis                   → adviezen voor Thuis + graaddagen en zonuren
    GET  /api/v1/weer/gezondheid              → per bron de laatste geslaagde verversing (CF)
    POST /api/v1/weer/vernieuwen              → beheerder: nu alles verversen

Geen enkele GET doet een aanroep naar een bron, behalve `zoek` en `voorspelling` met
`ophalen=1` voor een plek die nog niet in de cache zit (een klik van de gebruiker), en een
radarframe dat nog niet in het geheugen zit.
"""

from __future__ import annotations

import asyncio
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from app.db import Session
from app.errors import fail, wants_english
from app.security import AdminUser, CurrentUser
from app.weer import bron as B
from app.weer import cache, dienst, radar, regels, taal


async def _taal(request: Request) -> None:
    """De teksten van dit verzoek in de taal van de app (Accept-Language; webcheck 14/12)."""
    taal.LANG.set("en" if wants_english(request) else "nl")


router = APIRouter(prefix="/api/v1/weer", tags=["weer"], dependencies=[Depends(_taal)])
Lat = Annotated[float | None, Query(ge=-90, le=90)]
Lon = Annotated[float | None, Query(ge=-180, le=180)]
SEARCH_S = 24 * 3600
_search: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_fetch_lock = asyncio.Lock()


async def _loc(
    session, user, lat: float | None, lon: float | None, name: str | None = None
) -> dict[str, Any]:
    p = await dienst.prefs(session, user.id)
    if lat is None or lon is None:
        return p["default"]
    key = cache.loc_key(lat, lon)
    for loc in [p["default"], *p["favorites"]]:
        if cache.loc_key(loc["lat"], loc["lon"]) == key:
            return loc
    loc = dienst.clean_loc(
        {"name": (name or "").strip() or f"{lat:.2f}, {lon:.2f}", "lat": lat, "lon": lon}
    )
    if loc is None:
        raise fail(422, "weer_locatie", "Ongeldige locatie")
    return loc


def _attribution() -> str:
    return dienst.source_of(dienst.options()).vermelding


@router.get("/huidig")
async def huidig(
    session: Session, user: CurrentUser, lat: Lat = None, lon: Lon = None
) -> dict[str, Any]:
    loc = await _loc(session, user, lat, lon)
    entry = await dienst.read_entry(session, loc)
    return regels.summary(loc, entry, await dienst.read_alarm(session), _attribution())


@router.get("/voorspelling")
async def voorspelling(
    session: Session,
    user: CurrentUser,
    lat: Lat = None,
    lon: Lon = None,
    name: Annotated[str | None, Query(max_length=100)] = None,
    ophalen: bool = False,
) -> dict[str, Any]:
    loc = await _loc(session, user, lat, lon, name)
    entry = await dienst.read_entry(session, loc)
    if ophalen and not cache.fresh((entry or {}).get("kort") if isinstance(entry, dict) else None):
        async with _fetch_lock:
            entry = await dienst.refresh_location(session, loc, dienst.options(), force=True)
    out = regels.forecast(loc, entry, await dienst.read_alarm(session), _attribution())
    out["air_text"] = regels.aqi_text((out.get("air") or {}).get("european_aqi"))
    return out


@router.get("/zoek")
async def zoek(
    user: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=80)]
) -> list[dict[str, Any]]:
    key = " ".join(q.lower().split())
    hit = _search.get(key)
    if hit and time.monotonic() - hit[0] < SEARCH_S:
        return hit[1]
    try:
        found = await dienst.source_of(dienst.options()).zoek(q.strip())
    except B.BronFout as exc:
        raise fail(502, "weer_bron", f"Zoeken lukt nu niet ({exc})") from exc
    _search[key] = (time.monotonic(), found)
    if len(_search) > 500:
        _search.pop(next(iter(_search)))
    return found


class PrefsIn(BaseModel):
    default: dict[str, Any] | None = None
    favorites: list[dict[str, Any]] = []
    drempels: dict[str, Any] = {}
    meldingen: bool = True
    waarschuwingen: bool = True
    ochtend: bool = False
    ochtend_uur: int | None = None
    thuis: bool = True


@router.get("/voorkeuren")
async def voorkeuren(session: Session, user: CurrentUser) -> dict[str, Any]:
    p = await dienst.prefs(session, user.id)
    opts = dienst.options()
    return {
        **p,
        "provinces": list(B.PROVINCIES),
        "radar": bool(opts.get("radar", True)),
        "plugin_meldingen": bool(opts.get("meldingen", True)),
    }


@router.put("/voorkeuren")
async def bewaar(session: Session, user: CurrentUser, body: PrefsIn) -> dict[str, Any]:
    if len(body.favorites) > dienst.MAX_FAVORITES:
        raise fail(422, "weer_te_veel", f"Hooguit {dienst.MAX_FAVORITES} favorieten")
    p = await dienst.save_prefs(session, user.id, body.model_dump())
    return p


@router.get("/radar")
async def radar_index(
    session: Session, user: CurrentUser, lat: Lat = None, lon: Lon = None
) -> dict[str, Any]:
    if not dienst.options().get("radar", True):
        raise fail(404, "weer_radar_uit", "De radar staat uit (Beheer → Plugins → Weer)")
    loc = await _loc(session, user, lat, lon)
    block = await cache.get(session, "weer:radar")
    data = (block or {}).get("data") if isinstance(block, dict) else None
    frames = (data or {}).get("frames") or []
    return {
        "location": loc,
        "zoom": radar.ZOOM,
        "tile": radar.TILE,
        "size": radar.SIZE,
        "frames": [{"time": f["time"]} for f in frames],
        "updated": (block or {}).get("at") if isinstance(block, dict) else None,
        "attribution": radar.ATTRIBUTION,
    }


@router.get("/radar/{tijd}.png")
async def radar_frame(
    session: Session,
    user: CurrentUser,
    tijd: int,
    lat: Annotated[float, Query(ge=-85, le=85)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> Response:
    if not dienst.options().get("radar", True):
        raise fail(404, "weer_radar_uit", "De radar staat uit (Beheer → Plugins → Weer)")
    block = await cache.get(session, "weer:radar")
    data = (block or {}).get("data") if isinstance(block, dict) else None
    frame = next((f for f in (data or {}).get("frames") or [] if f["time"] == tijd), None)
    if frame is None:
        raise fail(404, "weer_frame", "Dit radarbeeld is er niet (meer)")
    try:
        png = await radar.image(data["host"], frame["path"], round(lat, 2), round(lon, 2))
    except B.BronFout as exc:
        raise fail(502, "weer_bron", f"Radar nu niet beschikbaar ({exc})") from exc
    return Response(
        png, media_type="image/png", headers={"Cache-Control": "private, max-age=10800, immutable"}
    )


@router.get("/thuis")
async def thuis_route(
    session: Session, user: CurrentUser, dagen: Annotated[int, Query(ge=1, le=800)] = 60
) -> dict[str, Any]:
    from app.weer import thuis

    p = await dienst.prefs(session, user.id)
    loc = p["default"]
    entry = await dienst.read_entry(session, loc)
    tips = await thuis.advice(session, user.id, entry, p["drempels"]) if p.get("thuis") else []
    hist = await cache.get(session, "weer:h:" + cache.loc_key(loc["lat"], loc["lon"]))
    hist = hist if isinstance(hist, dict) else {}
    days = sorted(hist)[-dagen:]
    return {"location": loc, "advice": tips, "history": [{"date": d, **hist[d]} for d in days]}


@router.get("/gezondheid")
async def gezondheid(session: Session) -> dict[str, Any]:
    """Zonder login (zoals /api/v1/health): alleen tijdstippen en fouten van de bronnen."""
    return await dienst.health(session)


@router.post("/vernieuwen")
async def vernieuwen(session: Session, admin: AdminUser) -> dict[str, Any]:
    opts = dienst.options()
    async with _fetch_lock:
        users = await dienst.all_prefs(session)
        for loc in dienst.locations(opts, users).values():
            await dienst.refresh_location(session, loc, opts, force=True)
        await dienst.refresh_alarm(session, force=True)
        if opts.get("radar", True):
            await dienst.refresh_radar(session, force=True)
    return await dienst.health(session)
