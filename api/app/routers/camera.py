"""Camera's (plugin camera, docs/camera.md): live beeld, tijdlijn en beheer, doorgegeven aan de
camera-opnemer (app/camera.py). Uit = deze routers niet gekoppeld.

Gebruikers (ingelogd): GET /api/v1/camera/cameras, …/{id}/timeline, …/{id}/live.jpg, …/{id}/hours
(per uur, voor de lijst per dag), POST …/{id}/copy (een stuk als mp4 naar Bestanden: taak
camera.clip)
Beelden en video (<img>/<video>/<a download>, zonder Authorization-kop):
/api/v1/camera/media/{sleutel}/{id}/live.jpg|segments/…|events/…|clip.mp4?from=&to=[&download=1]
Beheer: /api/v1/admin/camera/config|status|onvif/probe|onvif/discover, en per camera pins
(vastzetten: niet opruimen), pins/{pid} (losmaken) en delete (een stuk verwijderen; vastgezette
stukken blijven). Opnames beheren vraagt opnemer 1.2.0 (camera.NEEDS); de lijst zegt het met
"manage" (Jonas 8-12).
"""

from __future__ import annotations

import logging
import math
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from app import camera, camera_clip, disposition, errors, plugins, vertaal
from app.config import Settings, get_settings
from app.db import Session
from app.models import User
from app.security import AdminUser, CurrentUser

log = logging.getLogger("platform.camera")

router = APIRouter(prefix="/api/v1/camera", tags=["camera"])
media_router = APIRouter(prefix="/api/v1/camera/media", tags=["camera"])
admin_router = APIRouter(prefix="/api/v1/admin/camera", tags=["camera"])
Config = Annotated[Settings, Depends(get_settings)]

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEGMENT = re.compile(r"^\d{6}\.mp4$")
CAMERA_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
# Zoals de opnemer: een clip hoogstens een dag, vastzetten en verwijderen hoogstens 31 dagen
CLIP_MAX_S = camera_clip.MAX_S
MANAGE_MAX_S = 31 * 86400.0


class PeriodIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    frm: float = Field(alias="from")
    to: float


class PinIn(PeriodIn):
    note: str = Field(default="", max_length=200)


class CopyIn(PeriodIn):
    folder_id: uuid.UUID


def _period(frm: float, to: float, longest: float) -> tuple[float, float]:
    """from en to (Unix-seconden): to na from, hoogstens `longest`."""
    if not (math.isfinite(frm) and math.isfinite(to)) or frm < 0 or to <= frm or to - frm > longest:
        hours = int(longest // 3600)
        raise errors.fail(
            422, "camera_period", f"Kies een stuk van hoogstens {hours} uur", hours=hours
        )
    return frm, to


def _known(cam: str) -> str:
    if not CAMERA_ID.match(cam):
        raise errors.fail(404, "camera_not_found", "Onbekende camera")
    return cam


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
        # Zelfde regel als de melding (camera.track): een camera die de opnemer niet kent, heeft
        # geen beeld; alleen zonder antwoord van de opnemer weten we het niet (testronde 13/12)
        known = bool(status.get("cameras"))
        since = camera.offline_since(s, now - skew) if (s or known) else None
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
                # Schijfgebruik en bewaartijd per camera (Jonas 8-12)
                "bytes": int(s.get("bytes") or 0),
                "retention_days": c.get("retention_days"),
            }
        )
    key = camera.media_key(settings, user.id, [c["id"] for c in out])
    disk = status.get("disk") if isinstance(status.get("disk"), dict) else None
    return {
        "cameras": out,
        "key": key,
        "segment_s": status.get("segment_s"),
        "now": time.time(),
        "disk": {"total": disk.get("total"), "free": disk.get("free")} if disk else None,
        # Opnames beheren (per dag, downloaden, naar Bestanden, vastzetten, verwijderen)
        "manage": camera.supports(status.get("version")),
    }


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


async def _mine_cam(
    session, user: User, cam: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """De stand van de plugins en de camera, als die bestaat, aanstaat en de gebruiker hem mag
    zien; anders 404."""
    state = await _state(session)
    conf = await camera.config(state)
    if CAMERA_ID.match(cam):
        for c in camera.visible(conf["cameras"], user):
            if c["id"] == cam and c.get("enabled", True):
                return state, c
    raise errors.fail(404, "camera_not_found", "Onbekende camera")


async def _mine(session, user: User, cam: str) -> dict[str, dict[str, Any]]:
    """De stand van de plugins, als deze camera bestaat en de gebruiker ze mag zien."""
    return (await _mine_cam(session, user, cam))[0]


@router.get("/cameras/{cam}/timeline")
async def timeline(
    cam: str,
    user: CurrentUser,
    session: Session,
    frm: Annotated[str, Query(alias="from", max_length=40)],
    to: Annotated[str, Query(max_length=40)],
) -> dict[str, Any]:
    """Opnames, bewegingen en (opnemer 1.2) vastgezette stukken tussen from en to
    (Unix-seconden of ISO 8601, hoogstens 3 dagen)."""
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


@router.get("/cameras/{cam}/hours")
async def hours(cam: str, user: CurrentUser, session: Session) -> dict[str, Any]:
    """Per uur (UTC) wat er is: stukken, seconden, bytes en bewegingen, met de vastgezette
    stukken en de bewaartijd. De web-app maakt er dagen van in de tijdzone van de kijker."""
    state = await _mine(session, user, cam)
    return await camera.call(state, "GET", f"/cameras/{cam}/hours", timeout=30)


@router.post("/cameras/{cam}/copy", status_code=202)
async def copy(
    cam: str, body: CopyIn, user: CurrentUser, session: Session, settings: Config
) -> dict[str, Any]:
    """Een stuk opname (hoogstens een dag) als mp4 naar een map in Bestanden. Op de achtergrond
    (taak camera.clip); een melding met een link als het bestand er staat."""
    from app.routers.office_new import target_folder

    state, c = await _mine_cam(session, user, cam)
    frm, to = _period(body.frm, body.to, CLIP_MAX_S)
    # Meteen zeggen wat niet kan (de map, alleen lezen), niet pas in de melding
    await target_folder(session, user, body.folder_id)
    found = await camera.call(
        state, "GET", f"/cameras/{cam}/timeline", params={"from": frm, "to": to}
    )
    if not found.get("segments"):
        raise errors.fail(404, "camera_no_recording", "Geen opnames in dat stuk")
    name = await camera_clip.enqueue(session, user, c, frm, to, body.folder_id, settings.timezone)
    return {"name": name}


# --- beelden en video --------------------------------------------------------------------------


async def _proxy(
    state: dict[str, dict[str, Any]],
    path: str,
    request: Request,
    params: dict[str, str] | None = None,
    extra: dict[str, str] | None = None,
) -> StreamingResponse:
    url, token = camera.recorder(state)
    if not url or not token:
        raise errors.fail(503, "camera_not_configured", "De opnemer is niet ingesteld")
    headers = {"Authorization": f"Bearer {token}"}
    if rng := request.headers.get("range"):
        headers["Range"] = rng
    client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
    try:
        r = await client.send(
            client.build_request("GET", url + path, headers=headers, params=params), stream=True
        )
    except httpx.HTTPError as e:
        await client.aclose()
        raise errors.fail(503, "camera_offline", "De opnemer is niet bereikbaar") from e
    if r.status_code >= 400 and r.status_code != 416:
        code = ""
        if r.status_code == 404:
            try:
                await r.aread()
                code = str(r.json().get("error") or "")
            except (httpx.HTTPError, ValueError, AttributeError):
                code = ""
        await r.aclose()
        await client.aclose()
        if code == "no_recording":
            raise errors.fail(404, "camera_no_recording", "Geen opnames in dat stuk")
        raise errors.fail(404 if r.status_code == 404 else 502, "camera_media", "Niet gevonden")

    async def close() -> None:
        await r.aclose()
        await client.aclose()

    keep = ("content-type", "content-length", "content-range", "accept-ranges", "cache-control")
    out = {k: v for k, v in r.headers.items() if k.lower() in keep}
    out.update(extra or {})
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


@media_router.get("/{key}/{cam}/clip.mp4")
async def clip(
    key: str,
    cam: str,
    request: Request,
    session: Session,
    settings: Config,
    frm: Annotated[float, Query(alias="from")],
    to: Annotated[float, Query()],
    download: bool = False,
):
    """Een stuk (hoogstens een dag) als één mp4; met download=1 als bestand met een naam als
    "Voordeur 08-12-2026 08.10-08.20.mp4"."""
    _allowed(settings, key, cam)
    frm, to = _period(frm, to, CLIP_MAX_S)
    state = await _state(session)
    extra = {}
    if download:
        names = {c["id"]: c.get("name") for c in (await camera.config(state))["cameras"]}
        name = camera_clip.clip_name(str(names.get(cam) or cam), frm, to, settings.timezone)
        extra["Content-Disposition"] = disposition.attachment(name, "camera.mp4")
    params = {"from": f"{frm:.3f}", "to": f"{to:.3f}"}
    return await _proxy(state, f"/cameras/{cam}/clip.mp4", request, params, extra)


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
async def status(request: Request, admin: AdminUser, session: Session) -> dict[str, Any]:
    found = await camera.call(await _state(session), "GET", "/status")
    # De redenen van de opnemer (Nederlands) in de taal van de app
    cams = found.get("cameras") if isinstance(found, dict) else None
    for cam in (cams or {}).values():
        if not isinstance(cam, dict):
            continue
        if isinstance(cam.get("reason"), str):
            cam["reason"] = vertaal.for_request(request, cam["reason"])
        if isinstance(cam.get("errors"), dict):
            cam["errors"] = {
                k: [vertaal.for_request(request, e) if isinstance(e, str) else e for e in v]
                if isinstance(v, list)
                else v
                for k, v in cam["errors"].items()
            }
    return found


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


@admin_router.post("/cameras/{cam}/pins")
async def pin(cam: str, body: PinIn, admin: AdminUser, session: Session) -> dict[str, Any]:
    """Een stuk vastzetten: de opnemer ruimt het niet op (bewaartijd, schijf bijna vol) tot het
    weer losgemaakt is. Hoogstens 31 dagen per keer."""
    frm, to = _period(body.frm, body.to, MANAGE_MAX_S)
    return await camera.call(
        await _state(session),
        "POST",
        f"/cameras/{_known(cam)}/pins",
        json={"from": frm, "to": to, "note": body.note.strip()},
    )


@admin_router.delete("/cameras/{cam}/pins/{pid}")
async def unpin(cam: str, pid: int, admin: AdminUser, session: Session) -> dict[str, Any]:
    return await camera.call(await _state(session), "DELETE", f"/cameras/{_known(cam)}/pins/{pid}")


@admin_router.post("/cameras/{cam}/delete")
async def delete(cam: str, body: PeriodIn, admin: AdminUser, session: Session) -> dict[str, Any]:
    """De opnames die in [from, to) beginnen verwijderen (hoogstens 31 dagen); vastgezette
    stukken en het stuk dat nog loopt blijven. Geeft {deleted, bytes, pinned, open, events}."""
    frm, to = _period(body.frm, body.to, MANAGE_MAX_S)
    out = await camera.call(
        await _state(session),
        "POST",
        f"/cameras/{_known(cam)}/delete",
        json={"from": frm, "to": to},
        timeout=60,
    )
    log.info("camera: %s stukken van %s verwijderd door een beheerder", out.get("deleted"), cam)
    return out
