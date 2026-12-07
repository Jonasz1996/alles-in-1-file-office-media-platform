"""Camera's (plugin camera, docs/camera.md): de app praat met de camera-opnemer.

De opnemer (infra/camera/opnemer.py) draait los, bv. op de Raspberry Pi met de SSD, en bewaart
de opnames op zijn eigen schijf: niet in SeaweedFS. De app bewaart zelf niets van camera's: de
instellingen staan bij de opnemer, en de app geeft door (met het token uit Beheer → Plugins).

- `call`: een verzoek aan de opnemer; onbereikbaar = 503 camera_offline.
- `media_key` / `read_media_key`: een ondertekende sleutel voor <img> en <video> (die kunnen
  geen Authorization-kop sturen), voor één gebruiker en de camera's die hij mag zien.
- `watch`: de taak van de plugin. Volgt nieuwe bewegingen en geeft een melding (belletje, en via
  de haken ook ntfy en mail) voor camera's met "melding" aan, hoogstens één per camera per
  COOLDOWN_S.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import errors, notify, plugins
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

_config: tuple[float, dict[str, Any]] | None = None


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
        raise errors.fail(
            status, f"camera_{code}" if not code.startswith("camera") else code, message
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


async def poll_once(settings: Settings) -> None:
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
        new = await notify_new(session, state, cursor)
        if new != cursor:
            if row is None:
                session.add(Setting(key=CURSOR_KEY, value=new))
            else:
                row.value = new
        await session.commit()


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
