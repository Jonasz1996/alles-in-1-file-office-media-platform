"""Camera's (plugin camera, docs/camera.md): live beeld, tijdlijn en beheer, doorgegeven aan de
camera-opnemer (app/camera.py). Uit = deze routers niet gekoppeld.

Gebruikers (ingelogd): GET /api/v1/camera/cameras, …/{id}/timeline, …/{id}/live.jpg
Beelden en video (<img>/<video>, zonder Authorization-kop): /api/v1/camera/media/{sleutel}/…
Beheer: /api/v1/admin/camera/config|status|onvif/probe|onvif/discover
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from app import camera, errors, plugins
from app.config import Settings, get_settings
from app.db import Session
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/camera", tags=["camera"])
media_router = APIRouter(prefix="/api/v1/camera/media", tags=["camera"])
admin_router = APIRouter(prefix="/api/v1/admin/camera", tags=["camera"])
Config = Annotated[Settings, Depends(get_settings)]

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEGMENT = re.compile(r"^\d{6}\.mp4$")
CAMERA_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


async def _state(session) -> dict[str, dict[str, Any]]:
    return await plugins.read(session)


@router.get("/cameras")
async def cameras(user: CurrentUser, session: Session, settings: Config) -> dict[str, Any]:
    """De camera's die je mag zien, met hun stand, en een sleutel voor de beelden."""
    state = await _state(session)
    conf = await camera.config(state)
    mine = camera.visible(conf["cameras"], user)
    try:
        status = await camera.call(state, "GET", "/status", timeout=5)
    except Exception:  # noqa: BLE001 - zonder stand toch de lijst
        status = {"cameras": {}}
    out = []
    now = time.time()
    # De klok van de opnemer kan wat anders lopen (zijn tijden naar de onze)
    skew = now - float(status.get("now") or now)
    for c in mine:
        if not c.get("enabled", True):
            continue
        s = status.get("cameras", {}).get(c["id"], {})
        since = camera.offline_since(s, now - skew) if s else None
        out.append(
            {
                "id": c["id"],
                "name": c["name"],
                "mode": c["mode"],
                "recording": bool(s.get("recording")),
                "motion": bool(s.get("motion")),
                "live_at": s.get("live_at"),
                "first": s.get("first"),
                # Geen beeld meer (sinds, als bekend): "onbereikbaar sinds …" op de pagina
                "offline": since is not None,
                "offline_since": since + skew if since else None,
            }
        )
    key = camera.media_key(settings, user.id, [c["id"] for c in out])
    return {"cameras": out, "key": key, "segment_s": status.get("segment_s"), "now": time.time()}


def _moment(value: str, field: str) -> float:
    """Unix-seconden, of een tijdstip in ISO 8601 (de assistent: een model rekent slecht in
    Unix-seconden); zonder tijdzone in UTC."""
    try:
        return float(value)
    except ValueError:
        pass
    try:
        at = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise errors.fail(
            422, "invalid_input", "Geef een tijdstip (ISO 8601 of Unix-seconden)", field=field
        ) from None
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).timestamp()


async def _mine(session, user, cam: str) -> dict[str, dict[str, Any]]:
    """De stand van de plugins, als deze camera bestaat en de gebruiker ze mag zien."""
    state = await _state(session)
    conf = await camera.config(state)
    if not CAMERA_ID.match(cam) or cam not in {
        c["id"] for c in camera.visible(conf["cameras"], user) if c.get("enabled", True)
    }:
        raise errors.fail(404, "camera_not_found", "Onbekende camera")
    return state


@router.get("/cameras/{cam}/timeline")
async def timeline(
    cam: str,
    user: CurrentUser,
    session: Session,
    frm: Annotated[str, Query(alias="from", max_length=40)],
    to: Annotated[str, Query(max_length=40)],
) -> dict[str, Any]:
    """Opnames en bewegingen tussen from en to (Unix-seconden of ISO 8601, hoogstens 3 dagen)."""
    start, end = _moment(frm, "query.from"), _moment(to, "query.to")
    state = await _mine(session, user, cam)
    return await camera.call(
        state, "GET", f"/cameras/{cam}/timeline", params={"from": start, "to": end}
    )


@router.get("/cameras/{cam}/live.jpg")
async def live_now(cam: str, request: Request, user: CurrentUser, session: Session):
    """Het live beeld met de sessie, zonder sleutel (de assistent: camera_beeld); dezelfde
    camera's als /cameras."""
    return await _proxy(await _mine(session, user, cam), f"/cameras/{cam}/live.jpg", request)


# --- beelden en video --------------------------------------------------------------------------


async def _proxy(
    state: dict[str, dict[str, Any]], path: str, request: Request
) -> StreamingResponse:
    url, token = camera.recorder(state)
    if not url or not token:
        raise errors.fail(503, "camera_not_configured", "De opnemer is niet ingesteld")
    headers = {"Authorization": f"Bearer {token}"}
    if rng := request.headers.get("range"):
        headers["Range"] = rng
    client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
    try:
        r = await client.send(client.build_request("GET", url + path, headers=headers), stream=True)
    except httpx.HTTPError as e:
        await client.aclose()
        raise errors.fail(503, "camera_offline", "De opnemer is niet bereikbaar") from e
    if r.status_code >= 400 and r.status_code != 416:
        await r.aclose()
        await client.aclose()
        raise errors.fail(404 if r.status_code == 404 else 502, "camera_media", "Niet gevonden")

    async def close() -> None:
        await r.aclose()
        await client.aclose()

    keep = ("content-type", "content-length", "content-range", "accept-ranges", "cache-control")
    out = {k: v for k, v in r.headers.items() if k.lower() in keep}
    return StreamingResponse(
        r.aiter_raw(), status_code=r.status_code, headers=out, background=BackgroundTask(close)
    )


def _allowed(settings: Settings, key: str, cam: str) -> None:
    if not CAMERA_ID.match(cam) or cam not in camera.read_media_key(settings, key):
        raise errors.fail(404, "camera_not_found", "Onbekende camera")


@media_router.get("/{key}/{cam}/live.jpg")
async def live(key: str, cam: str, request: Request, session: Session, settings: Config):
    _allowed(settings, key, cam)
    return await _proxy(await _state(session), f"/cameras/{cam}/live.jpg", request)


@media_router.get("/{key}/{cam}/segments/{day}/{name}")
async def segment(
    key: str, cam: str, day: str, name: str, request: Request, session: Session, settings: Config
):
    _allowed(settings, key, cam)
    if not DAY.match(day) or not SEGMENT.match(name):
        raise errors.fail(404, "camera_media", "Niet gevonden")
    return await _proxy(await _state(session), f"/cameras/{cam}/segments/{day}/{name}", request)


@media_router.get("/{key}/{cam}/events/{eid}.jpg")
async def event_image(
    key: str, cam: str, eid: int, request: Request, session: Session, settings: Config
):
    _allowed(settings, key, cam)
    return await _proxy(await _state(session), f"/cameras/{cam}/events/{eid}.jpg", request)


# --- beheer ------------------------------------------------------------------------------------


@admin_router.get("/config")
async def get_config(admin: AdminUser, session: Session) -> dict[str, Any]:
    return await camera.config(await _state(session), fresh=True)


@admin_router.put("/config")
async def put_config(body: dict[str, Any], admin: AdminUser, session: Session) -> dict[str, Any]:
    """Alle camera's in één keer (de opnemer controleert; een leeg wachtwoord houdt het oude)."""
    out = await camera.call(await _state(session), "PUT", "/config", json=body, timeout=30)
    camera.forget()
    return out


@admin_router.get("/status")
async def status(admin: AdminUser, session: Session) -> dict[str, Any]:
    return await camera.call(await _state(session), "GET", "/status")


@admin_router.post("/onvif/probe")
async def probe(body: dict[str, Any], admin: AdminUser, session: Session) -> dict[str, Any]:
    """De profielen (stream-adressen) van een ONVIF-camera, gevraagd door de opnemer (die staat
    in het netwerk van de camera's)."""
    return await camera.call(await _state(session), "POST", "/onvif/probe", json=body, timeout=40)


@admin_router.get("/onvif/discover")
async def discover(admin: AdminUser, session: Session) -> dict[str, Any]:
    return await camera.call(
        await _state(session), "GET", "/onvif/discover", params={"timeout": 3}, timeout=15
    )
