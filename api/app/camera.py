"""Camera's (plugin camera, docs/camera.md): de app praat met de camera-opnemer.

De opnemer (infra/camera/opnemer.py) draait los, bv. op de Raspberry Pi met de SSD, en bewaart
de opnames op zijn eigen schijf: niet in SeaweedFS. De app bewaart zelf niets van camera's: de
instellingen staan bij de opnemer, en de app geeft door (met het token uit Beheer → Plugins).

- `call`: een verzoek aan de opnemer; onbereikbaar = 503 camera_offline.
- `media_key` / `read_media_key`: een ondertekende sleutel voor <img> en <video> (die kunnen
  geen Authorization-kop sturen), voor één gebruiker en de camera's die hij mag zien.
- `watch`: de taak van de plugin. Volgt nieuwe bewegingen en geeft een melding (belletje, en via
  de haken ook ntfy en mail) voor camera's met "melding" aan, hoogstens één per camera per
  COOLDOWN_S. Elke STATUS_EVERY_S kijkt ze ook of elke camera nog beeld geeft (`track`): een
  camera of de opnemer zelf die NOTIFY_AFTER_S onbereikbaar is, geeft de beheerders één melding
  "onbereikbaar sinds …" (kind camera_offline), en "weer bereikbaar" als hij terug is
  (bugfixronde 8/12 punt 11). De stand staat in dezelfde setting als de cursor (sleutel down).
- Opnames beheren (Jonas 8-12, opnemer 1.2.0): per uur, downloaden en vastzetten/verwijderen gaan
  via de routers; een clip naar Bestanden is de taak camera.clip (app/camera_clip.py). Een oudere
  opnemer kent die routes niet: dan 502 camera_old ("werk de opnemer bij").
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import errors, notify, plugins, vertaal
from app.config import Settings
from app.db import get_engine
from app.models import Setting, User
from app.security import _decode, _encode

log = logging.getLogger("platform.camera")

PLUGIN = "camera"
CURSOR_KEY = "camera_events"
POLL_S = 5.0
COOLDOWN_S = 300.0
KEY_MINUTES = 12 * 60
CONFIG_TTL_S = 10.0
# Een opnemer 1.0 zegt niet zelf wie onbereikbaar is: zo lang geen nieuw live beeld = weg
DOWN_AFTER_S = 120.0
# Pas na zo lang onbereikbaar een melding: een camera die herstart, is er geen
NOTIFY_AFTER_S = 300.0
STATUS_EVERY_S = 30.0
RECORDER = ""  # de sleutel van de opnemer zelf in cursor["down"]
# De opnemer die opnames beheren kent (per uur, clip, vastzetten, verwijderen; Jonas 8-12)
NEEDS = "1.2.0"

_config: tuple[float, dict[str, Any]] | None = None
_status_at = 0.0


def supports(version: Any, needs: str = NEEDS) -> bool:
    """Of een opnemer van deze versie (zijn /status, bv. "1.2.0") kan wat `needs` vraagt."""

    def parts(value: str) -> tuple[int, ...]:
        return tuple(int(x) for x in re.findall(r"\d+", value)[:3])

    return bool(version) and parts(str(version)) >= parts(needs)


def recorder(state: dict[str, dict[str, Any]]) -> tuple[str, str]:
    opts = plugins.options_of(state, PLUGIN)
    return str(opts.get("recorder_url") or "").rstrip("/"), str(opts.get("token") or "")


async def call(
    state: dict[str, dict[str, Any]],
    method: str,
    path: str,
    *,
    json: Any = None,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,  # noqa: ASYNC109 - de tijd voor httpx, geen asyncio-timeout
) -> Any:
    url, token = recorder(state)
    if not url or not token:
        raise errors.fail(
            503,
            "camera_not_configured",
            "Vul het adres en token van de opnemer in (Beheer → Plugins)",
        )
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(
                method, url + path, json=json, params=params,
                headers={"Authorization": f"Bearer {token}"},
            )  # fmt: skip
    except httpx.HTTPError as e:
        raise errors.fail(503, "camera_offline", f"De opnemer is niet bereikbaar ({e})") from e
    if r.status_code >= 400:
        try:
            body = r.json()
        except ValueError:
            body = {}
        code = body.get("error") or "camera_error"
        message = body.get("message") or f"Fout {r.status_code} van de opnemer"
        status = 502 if r.status_code == 401 else r.status_code
        if r.status_code == 401:
            code, message = "camera_token", "De opnemer weigert het token"
        if r.status_code == 404 and code == "not_found":
            # Een onbekende camera heet camera_not_found; dit is een route die hij niet kent
            raise errors.fail(
                502,
                "camera_old",
                f"Werk de camera-opnemer bij (infra/camera, versie {NEEDS} of nieuwer)",
            )
        # detail: de tekst van de opnemer in het Engels (voor de Engelse tekst op code)
        raise errors.fail(
            status,
            f"camera_{code}" if not code.startswith("camera") else code,
            message,
            detail=vertaal.english(message) or message,
        )
    return r.json()


async def config(state: dict[str, dict[str, Any]], fresh: bool = False) -> dict[str, Any]:
    """De instellingen van de opnemer (zonder wachtwoorden), CONFIG_TTL_S in het geheugen."""
    global _config
    if not fresh and _config is not None and time.monotonic() - _config[0] < CONFIG_TTL_S:
        return _config[1]
    value = await call(state, "GET", "/config")
    _config = (time.monotonic(), value)
    return value


def forget() -> None:
    global _config
    _config = None


def visible(cams: list[dict[str, Any]], user: User) -> list[dict[str, Any]]:
    if user.role == "admin":
        return cams
    if user.role == "guest":
        return []
    return [c for c in cams if c.get("visible_to_all")]


def media_key(settings: Settings, user_id: uuid.UUID, cams: list[str]) -> str:
    claims = {"sub": str(user_id), "typ": "camera", "cams": cams}
    return _encode(settings, claims, KEY_MINUTES)


def read_media_key(settings: Settings, key: str) -> list[str]:
    try:
        claims = _decode(settings, key, "camera")
    except Exception as e:  # noqa: BLE001 - verlopen of vervalst
        raise errors.fail(403, "camera_key", "Sleutel verlopen; laad de pagina opnieuw") from e
    cams = claims.get("cams")
    return [str(c) for c in cams] if isinstance(cams, list) else []


# --- meldingen ---------------------------------------------------------------------------------


async def recipients(session: AsyncSession, cam: dict[str, Any]) -> list[uuid.UUID]:
    roles = ("admin", "user") if cam.get("visible_to_all") else ("admin",)
    rows = await session.scalars(
        select(User.id).where(User.role.in_(roles), User.disabled_at.is_(None))
    )
    return list(rows.all())


async def notify_new(
    session: AsyncSession, state: dict[str, dict[str, Any]], cursor: dict[str, Any]
) -> dict[str, Any]:
    """Eén ronde: nieuwe bewegingen sinds cursor["after"]. Geeft de nieuwe cursor."""
    after = int(cursor.get("after") or 0)
    body = await call(state, "GET", "/events", params={"after": after, "limit": 200})
    last = int(body.get("last") or 0)
    if "after" not in cursor or last < after:
        # De eerste keer, of een nieuwe opnemer: niet alles van vroeger melden
        return {"after": last, "sent": {}}
    cams = {c["id"]: c for c in (await config(state))["cameras"]}
    sent: dict[str, float] = dict(cursor.get("sent") or {})
    now = time.time()
    for ev in body.get("events", []):
        after = max(after, int(ev["id"]))
        cam = cams.get(ev["camera"])
        if not cam or not cam.get("notify"):
            continue
        if now - float(sent.get(cam["id"], 0)) < COOLDOWN_S:
            continue
        sent[cam["id"]] = now
        to = await recipients(session, cam)
        params = {"camera": cam["name"], "at": ev["start"]}
        await notify.add(
            session, to, "camera", params, f"/camera?c={cam['id']}&t={int(ev['start'])}"
        )
    return {"after": after, "sent": sent}


# --- onbereikbaar ------------------------------------------------------------------------------


def offline_since(status: dict[str, Any], now: float) -> float | None:
    """Sinds wanneer een camera geen beeld geeft (Unix-seconden van de opnemer; 0.0 = onbekend),
    of None als hij beeld geeft. Opnemer 1.1 zegt het zelf (down_since), bij 1.0 het laatste
    live beeld (live_at)."""
    if "down_since" in status:
        value = status.get("down_since")
        return float(value) if value else None
    live = status.get("live_at")
    if not live:
        return 0.0
    return float(live) if now - float(live) > DOWN_AFTER_S else None


Alert = tuple[dict[str, Any] | None, dict[str, Any]]


def track(
    cams: list[dict[str, Any]],
    status: dict[str, Any] | None,
    down: dict[str, dict[str, Any]],
    now: float,
) -> tuple[dict[str, dict[str, Any]], list[Alert]]:
    """Eén ronde. status None = de opnemer zelf antwoordt niet. down: wat we wisten,
    {sleutel: {"since", "sent"}} met RECORDER voor de opnemer. Geeft de nieuwe stand en de
    meldingen: (camera, of None voor de opnemer; params)."""
    out: dict[str, dict[str, Any]] = {}
    alerts: list[Alert] = []

    def step(key: str, cam: dict[str, Any] | None, since: float | None, reason: str = "") -> None:
        old = down.get(key)
        if since is None:
            if old and old.get("sent"):
                alerts.append((cam, {"state": "resolved", "since": old["since"]}))
            return
        entry = {
            "since": float(old["since"]) if old else (since or now),
            "sent": bool(old and old.get("sent")),
        }
        if not entry["sent"] and now - entry["since"] >= NOTIFY_AFTER_S:
            entry["sent"] = True
            alerts.append((cam, {"since": entry["since"], "reason": reason[:200]}))
        out[key] = entry

    if status is None:
        step(RECORDER, None, now)
        # Over de camera's weten we nu niets: hun stand blijft
        out.update({k: v for k, v in down.items() if k != RECORDER})
        return out, alerts
    step(RECORDER, None, None)
    # De klok van de opnemer kan wat anders lopen: zijn tijden naar de onze
    skew = now - float(status.get("now") or now)
    states = status.get("cameras") or {}
    for cam in cams:
        if not cam.get("enabled", True):
            continue
        st = states.get(cam["id"]) or {}
        since = offline_since(st, now - skew)
        if since:
            since += skew
        step(cam["id"], cam, since, str(st.get("reason") or ""))
    return out, alerts


def _code(e: HTTPException) -> str:
    return str(e.detail.get("code")) if isinstance(e.detail, dict) else ""


async def check_offline(
    session: AsyncSession,
    state: dict[str, dict[str, Any]],
    settings: Settings,
    down: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Kijkt of de camera's beeld geven, meldt wat al NOTIFY_AFTER_S weg is of terug is, en geeft
    de nieuwe stand."""
    status: dict[str, Any] | None
    try:
        status = await call(state, "GET", "/status", timeout=10)
        cams = (await config(state))["cameras"]
    except HTTPException as e:
        if _code(e) != "camera_offline":
            return down  # bv. een fout token: daar zegt de beheerpagina al iets over
        status, cams = None, []
    new, alerts = track(cams, status, down, time.time())
    if alerts:
        admins = await recipients(session, {"visible_to_all": False})
        zone = _zone(settings.timezone)
        for cam, params in alerts:
            params = dict(params)
            params["since"] = datetime.fromtimestamp(params["since"], zone).isoformat(
                "T", "seconds"
            )
            if cam is None:
                params["recorder"] = True
                link = "/camera"
            else:
                params.update(camera=cam["name"], id=cam["id"])
                link = f"/camera?c={cam['id']}"
            if not params.get("reason"):
                params.pop("reason", None)
            await notify.add(session, admins, "camera_offline", params, link)
    return new


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError):
        return ZoneInfo("Europe/Brussels")


async def poll_once(settings: Settings) -> None:
    global _status_at
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        state = await plugins.read(session)
        url, token = recorder(state)
        if not url or not token:
            return
        row = await session.scalar(
            select(Setting).where(Setting.key == CURSOR_KEY).with_for_update()
        )
        cursor = dict(row.value) if row is not None else {}
        new = dict(cursor)
        failed: Exception | None = None
        if time.monotonic() - _status_at >= STATUS_EVERY_S:
            _status_at = time.monotonic()
            new["down"] = await check_offline(session, state, settings, cursor.get("down") or {})
        try:
            new.update(await notify_new(session, state, cursor))
        except HTTPException as e:
            failed = e  # de opnemer is weg: de stand hierboven toch bewaren
        if new != cursor:
            if row is None:
                session.add(Setting(key=CURSOR_KEY, value=new))
            else:
                row.value = new
        await session.commit()
        if failed is not None:
            raise failed


async def watch(settings: Settings) -> None:
    """De taak van de plugin (app/plugins/runtime.py): elke POLL_S seconden; een opnemer die
    even weg is, geeft een waarschuwing in het log en niets anders."""
    quiet_until = 0.0
    while True:
        try:
            await poll_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            if time.monotonic() > quiet_until:
                log.warning("camera: bewegingen niet opgehaald: %s", e)
                quiet_until = time.monotonic() + 600
        await asyncio.sleep(POLL_S)
