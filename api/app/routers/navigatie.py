"""Navigatie (plugin navigatie, docs/navigatie.md): offline kaart, routes en verkeersinfo.

Voor iedereen die ingelogd is:
    GET  /api/v1/navigatie/info                      → wat er is: gebied, routeserver, verkeer
    GET  /api/v1/navigatie/tegels/{z}/{x}/{y}.mvt    → een vectortegel uit de lokale kaart
    GET  /api/v1/navigatie/fonts/{stapel}/{bereik}.pbf, /sprites/{naam} → labels en iconen
    GET  /api/v1/navigatie/zoek?q=&lat=&lon=         → adressen en plaatsen (Nominatim)
    GET  /api/v1/navigatie/adres?lat=&lon=           → het adres bij een punt
    POST /api/v1/navigatie/route                     → route(s) via Valhalla + verkeer onderweg
    GET  /api/v1/navigatie/verkeer?bbox=w,s,e,n      → verkeersmeldingen in een gebied
    GET  /api/v1/navigatie/regios/{id}/bestand       → de kaart van een regio (Range; fase 2:
                                                       offline in de Android-app)
    GET  /api/v1/navigatie/stijl/{light|dark}.json   → de kaartstijl (MapLibre Native, de app)
Beheerders:
    GET    /api/v1/navigatie/regios                  → regio's, groottes, opslag, routeserver
    POST   /api/v1/navigatie/regios/{id}/grootte     → exacte grootte berekenen
    POST   /api/v1/navigatie/regios/{id}/installeren
    DELETE /api/v1/navigatie/regios/{id}
Zonder login (ClusterForge, de routeserver):
    GET  /api/v1/navigatie/routedata                 → OSM-extracten voor Valhalla (tekst)
    GET  /api/v1/navigatie/gezondheid
"""

from __future__ import annotations

import gzip
import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app import vertaal
from app.config import Settings, get_settings
from app.errors import fail
from app.navigatie import dienst, regios, route, verkeer
from app.navigatie import pmtiles as P
from app.security import AdminUser, CurrentUser

router = APIRouter(
    prefix="/api/v1/navigatie", tags=["navigatie"], dependencies=[Depends(vertaal.taal)]
)
Config = Annotated[Settings, Depends(get_settings)]
CACHE = "private, max-age=86400"
# 1x1 doorzichtig (de lege iconenset)
EMPTY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


def _opts() -> dict[str, Any]:
    return dienst.options()


@router.get("/info")
async def info(settings: Config, user: CurrentUser) -> dict[str, Any]:
    opts = _opts()
    have = dienst.installed(settings)
    names = {r.id: r.name for r in regios.REGIOS}
    center = None
    if have:
        r = regios.by_id()[have[0]["id"]]
        center = list(r.center)
    by_id = regios.by_id()
    return {
        # bytes, installed_at (= versie), bbox: voor offline in de Android-app (fase 2)
        "regions": [
            {
                "id": i["id"],
                "name": names.get(i["id"], i["id"]),
                "bytes": i.get("bytes") or 0,
                "installed_at": i.get("installed_at") or "",
                "bbox": _bbox(by_id[i["id"]]),
                "center": list(by_id[i["id"]].center),
            }
            for i in have
        ],
        "bounds": dienst.bounds(settings),
        "maxzoom": dienst.maxzoom(settings),
        "center": center,
        "routing": bool(str(opts.get("routeserver") or "").strip()),
        "traffic": bool(opts.get("verkeer", True)),
        "attribution": [
            "© OpenStreetMap-bijdragers (ODbL)",
            "Kaart: Protomaps",
            *(b.vermelding for b in verkeer.bronnen(opts) if opts.get("verkeer", True)),
        ],
        "admin": user.role == "admin",
        # Wat de app meeneemt voor offline: lettertypes (stapels x bereiken) en iconen
        "offline": {
            "fonts": list(dienst.FONT_STACKS),
            "ranges": list(dienst.FONT_RANGES),
            "sprites": list(dienst.SPRITES),
        },
    }


def _bbox(r: regios.Regio) -> list[float] | None:
    return None if r.heel or not r.bboxes else list(r.bbox)


STIJL = Path(__file__).resolve().parent.parent / "navigatie" / "stijl"


@lru_cache(maxsize=2)
def _layers(flavor: str) -> list[Any]:
    return json.loads((STIJL / f"{flavor}.json").read_text())


@router.get("/stijl/{flavor}.json")
async def stijl(
    flavor: Literal["light", "dark"], settings: Config, user: CurrentUser
) -> dict[str, Any]:
    """De stijl met paden op dit platform (zonder host): de app zet er het adres voor, of voor
    offline de eigen bestanden (pmtiles://file://..., file://...). De lagen komen uit
    web/scripts/navigatie-stijl.mjs (dezelfde als de web-app)."""
    base = "/api/v1/navigatie"
    src: dict[str, Any] = {
        "type": "vector",
        "tiles": [f"{base}/tegels/{{z}}/{{x}}/{{y}}.mvt"],
        "minzoom": 0,
        "maxzoom": dienst.maxzoom(settings),
        "attribution": "© OpenStreetMap-bijdragers (ODbL) · Kaart: Protomaps",
    }
    if b := dienst.bounds(settings):
        src["bounds"] = b
    return {
        "version": 8,
        "glyphs": f"{base}/fonts/{{fontstack}}/{{range}}.pbf",
        "sprite": f"{base}/sprites/{flavor}",
        "sources": {"protomaps": src},
        "layers": _layers(flavor),
    }


@router.get("/tegels/{z}/{x}/{y}.mvt")
async def tegel(z: int, x: int, y: int, request: Request, settings: Config, user: CurrentUser):
    if not (0 <= z <= 22 and 0 <= x < (1 << z) and 0 <= y < (1 << z)):
        raise fail(404, "not_found", "Geen tegel")
    import anyio

    hit = await anyio.to_thread.run_sync(dienst.tile, settings, z, x, y)
    if hit is None:
        # Geen tegel (zee, buiten de regio): leeg en cachebaar, geen fout in de console
        return Response(status_code=204, headers={"Cache-Control": CACHE})
    data, comp = hit
    headers = {"Cache-Control": CACHE, "Vary": "Accept-Encoding"}
    if comp == P.C_GZIP:
        if "gzip" in request.headers.get("accept-encoding", ""):
            headers["Content-Encoding"] = "gzip"
        else:
            data = gzip.decompress(data)
    elif comp not in (P.C_NONE, P.C_UNKNOWN):
        raise fail(500, "navigatie_compressie", "Onbekende compressie in de kaart")
    return Response(data, media_type="application/vnd.mapbox-vector-tile", headers=headers)


@router.get("/fonts/{stack}/{rng}.pbf")
async def font(stack: str, rng: str, settings: Config, user: CurrentUser):
    path = dienst.font_path(settings, stack, rng)
    if path is None:
        raise fail(404, "not_found", "Geen lettertype")
    data = await dienst.asset(settings, path, f"fonts/{path.parent.name}/{path.name}")
    if data is None:
        # MapLibre tekent dan zonder die tekens, geen fout
        return Response(status_code=204)
    return Response(data, media_type="application/x-protobuf", headers={"Cache-Control": CACHE})


@router.get("/sprites/{name}")
async def sprite(name: str, settings: Config, user: CurrentUser):
    path = dienst.sprite_path(settings, name)
    if path is None:
        raise fail(404, "not_found", "Geen icoon")
    data = await dienst.asset(settings, path, f"sprites/v4/{name}")
    kind = "application/json" if name.endswith(".json") else "image/png"
    if data is None:
        # Nog geen iconen (offline geïnstalleerd): een lege set, zodat de kaart toch tekent
        data = b"{}" if name.endswith(".json") else EMPTY_PNG
        return Response(data, media_type=kind, headers={"Cache-Control": "no-cache"})
    return Response(data, media_type=kind, headers={"Cache-Control": CACHE})


@router.get("/zoek")
async def zoek(
    user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> list[dict[str, Any]]:
    near = (lon, lat) if lat is not None and lon is not None else None
    try:
        return await route.search(str(_opts().get("zoekdienst") or ""), q.strip(), near)
    except route.RouteFout as exc:
        raise fail(502, exc.code, str(exc)) from exc


@router.get("/adres")
async def adres(
    user: CurrentUser,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
) -> dict[str, Any]:
    p = await route.reverse(str(_opts().get("zoekdienst") or ""), lat, lon)
    return p or {"name": f"{lat:.5f}, {lon:.5f}", "label": "", "lat": lat, "lon": lon}


class Punt(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RouteIn(BaseModel):
    punten: list[Punt] = Field(min_length=2, max_length=route.MAX_PUNTEN)
    profiel: Literal["auto", "fiets", "voet"] = "auto"
    vermijd_afsluitingen: bool = True
    alternatieven: int = Field(default=1, ge=0, le=2)


@router.post("/route")
async def plan_route(body: RouteIn, user: CurrentUser) -> dict[str, Any]:
    opts = _opts()
    items: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    if opts.get("verkeer", True):
        tr = await verkeer.current(opts)
        items, errors = tr["items"], tr["errors"]
    vermijd: list[list[float]] = []
    if body.vermijd_afsluitingen and body.profiel == "auto" and items:
        pts = [[p.lon, p.lat] for p in body.punten]
        pad = 0.5
        w, e = min(p[0] for p in pts) - pad, max(p[0] for p in pts) + pad
        s, n = min(p[1] for p in pts) - pad, max(p[1] for p in pts) + pad
        for m in verkeer.in_bbox(items, (w, s, e, n)):
            if m["dicht"] and m["punten"]:
                vermijd.append(m["punten"][len(m["punten"]) // 2])
    try:
        trips = await route.plan(
            str(opts.get("routeserver") or "").strip(),
            [p.model_dump() for p in body.punten],
            body.profiel,
            vermijd=vermijd,
            alternatieven=body.alternatieven,
        )
    except route.RouteFout as exc:
        status = 422 if exc.code in ("navigatie_geen_route", "navigatie_punten") else 503
        raise fail(status, exc.code, str(exc)) from exc
    if not trips:
        raise fail(422, "navigatie_geen_route", "Geen route gevonden")
    for t in trips:
        onderweg = verkeer.along(items, t["lijn"]) if body.profiel == "auto" else []
        t["verkeer"] = onderweg
        t["vertraging_s"] = sum(m.get("vertraging_s") or 0 for m in onderweg)
    return {"routes": trips, "vermeden": len(vermijd), "verkeer_fouten": errors}


@router.get("/verkeer")
async def verkeer_in(
    user: CurrentUser,
    bbox: Annotated[str, Query(pattern=r"^-?[\d.]+,-?[\d.]+,-?[\d.]+,-?[\d.]+$")],
) -> dict[str, Any]:
    w, s, e, n = (float(v) for v in bbox.split(","))
    if e - w > 20 or n - s > 20:
        return {"items": [], "too_large": True, "attribution": [], "errors": {}}
    tr = await verkeer.current(_opts())
    return {
        "items": verkeer.in_bbox(tr["items"], (w, s, e, n))[:2000],
        "attribution": tr["attribution"],
        "errors": tr["errors"],
        "ok_at": tr["ok_at"],
    }


@router.get("/regios/{regio}/bestand")
async def regio_bestand(regio: str, settings: Config, user: CurrentUser):
    if regio not in regios.by_id():
        raise fail(404, "not_found", "Onbekende regio")
    path = dienst.map_path(settings, regio)
    if not path.is_file():
        raise fail(404, "not_found", "Deze regio is niet geïnstalleerd")
    # De versie (installed_at uit /info): de app zet een afgebroken download alleen verder als het
    # nog dezelfde kaart is (plus ETag/If-Range van FileResponse)
    have = {i["id"]: i for i in dienst.installed(settings)}
    version = str(have.get(regio, {}).get("installed_at") or "")
    return FileResponse(
        path,
        media_type="application/vnd.pmtiles",
        filename=f"{regio}.pmtiles",
        headers={"X-Kaart-Versie": version} if version else None,
    )


# --- beheer ---


@router.get("/regios")
async def regio_lijst(settings: Config, admin: AdminUser) -> dict[str, Any]:
    out = dienst.overview(settings)
    out["routeserver"] = await route.status(str(_opts().get("routeserver") or "").strip())
    return out


def _regio(regio: str) -> str:
    if regio not in regios.by_id():
        raise fail(404, "not_found", "Onbekende regio")
    return regio


@router.post("/regios/{regio}/grootte")
async def regio_grootte(regio: str, settings: Config, admin: AdminUser) -> dict[str, Any]:
    try:
        return await dienst.compute_size(settings, _regio(regio))
    except P.PMTilesFout as exc:
        raise fail(502, "navigatie_bron", str(exc)) from exc


@router.post("/regios/{regio}/installeren", status_code=202)
async def regio_installeren(regio: str, settings: Config, admin: AdminUser) -> dict[str, Any]:
    job = dienst.start_install(settings, _regio(regio))
    return job.public()


@router.delete("/regios/{regio}", status_code=204)
async def regio_weg(regio: str, settings: Config, admin: AdminUser) -> Response:
    dienst.remove(settings, _regio(regio))
    return Response(status_code=204)


@router.get("/routedata", response_class=PlainTextResponse)
async def routedata(settings: Config) -> str:
    """Eén adres per regel; de routeserver (infra/valhalla) bouwt daaruit zijn wegennet."""
    return "".join(f"{u}\n" for u in dienst.routedata(settings))


@router.get("/gezondheid")
async def gezondheid(settings: Config) -> dict[str, Any]:
    opts = _opts()
    rs = await route.status(str(opts.get("routeserver") or "").strip())
    have = dienst.installed(settings)
    ok_at = verkeer._cache.get("ok_at") or {}
    state = "ok"
    if not have:
        state = "leeg"
    elif not rs.get("ok"):
        state = "fout"
    # Zonder login: geen foutteksten (adressen, en later sleutels van verkeersbronnen in een
    # foutmelding), alleen of het werkt; de details staan in Beheer → Plugins → Navigatie
    return {
        "status": state,
        "regions": [i["id"] for i in have],
        "routeserver": {"ok": bool(rs.get("ok")), "version": rs.get("version")},
        "traffic": {
            "ok_at": ok_at,
            "errors": dict.fromkeys(verkeer._cache.get("errors") or {}, "fout"),
        },
    }
