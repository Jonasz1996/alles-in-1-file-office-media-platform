"""Een stuk camera-opname als mp4 in Bestanden (plugin camera, Jonas 8-12: "clip kopiëren naar
Bestanden/NAS"; docs/camera.md).

De taak camera.clip haalt de clip bij de opnemer (`/cameras/<id>/clip.mp4`, opnemer 1.2.0: één
stuk rechtstreeks, meer stukken achter elkaar met ffmpeg zonder hercoderen), zet hem met
place_file in de gekozen map (een nieuwe naam als die al bestaat) en geeft een melding (kind
task, task camera) met een link naar het bestand; mislukt hij definitief, dan een melding met de
reden. Een NAS ziet de clip via de shares van Bestanden. Tijdens het downloaden houdt de taak
geen databaseverbinding vast (SQLite heeft één schrijver).
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio
import httpx
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import camera, jobs, notify, plugins
from app.config import Settings
from app.db import get_engine
from app.models import User

log = logging.getLogger("platform.camera")

TYPE = "camera.clip"
# Hoe lang een clip hoogstens is (zoals de opnemer: CLIP_MAX_S)
MAX_S = 86400.0
TIMEOUT = httpx.Timeout(30.0, read=300.0)
_BAD = re.compile(r"[/\\\x00-\x1f\x7f]+")


def clip_name(camera_name: str, frm: float, to: float, tz: str) -> str:
    """ "Voordeur 08-12-2026 08.10-08.20.mp4" in de tijdzone van het platform (een punt in de
    tijd: Windows en Samba aanvaarden geen dubbele punt)."""
    zone = camera._zone(tz)
    a = datetime.fromtimestamp(frm, zone)
    b = datetime.fromtimestamp(to, zone)
    end = f"{b:%H.%M}" if b.date() == a.date() else f"{b:%d-%m-%Y %H.%M}"
    base = _BAD.sub("-", camera_name).strip(" .-")[:120] or "Camera"
    return f"{base} {a:%d-%m-%Y %H.%M}-{end}.mp4"


async def enqueue(
    session: AsyncSession,
    user: User,
    cam: dict[str, Any],
    frm: float,
    to: float,
    folder_id: uuid.UUID,
    tz: str,
) -> str:
    """Zet de taak klaar (dezelfde vraag twee keer = één taak) en geeft de naam van de clip."""
    name = clip_name(str(cam.get("name") or cam["id"]), frm, to, tz)
    payload = {
        "user": str(user.id),
        "camera": cam["id"],
        "name": name,
        "from": frm,
        "to": to,
        "folder": str(folder_id),
    }
    key = f"{TYPE}:{user.id}:{cam['id']}:{int(frm)}:{int(to)}:{folder_id}"
    await jobs.enqueue(session, TYPE, payload, key=key)
    await session.commit()
    return name


def _reason(e: HTTPException) -> str:
    detail = e.detail if isinstance(e.detail, dict) else {}
    return str(detail.get("message") or "De map kan niet")


async def _download(
    blobs: Any, url: str, token: str, payload: dict[str, Any], max_bytes: int
) -> tuple[Path, str, int]:
    """De clip naar een tijdelijk bestand van de BlobStore (met de SHA-256 erbij)."""
    from app.storage import TooLarge

    path = f"{url}/cameras/{payload['camera']}/clip.mp4"
    params = {"from": f"{float(payload['from']):.3f}", "to": f"{float(payload['to']):.3f}"}
    try:
        async with (
            httpx.AsyncClient(timeout=TIMEOUT) as client,
            client.stream(
                "GET", path, params=params, headers={"Authorization": f"Bearer {token}"}
            ) as r,
        ):
            if r.status_code >= 400:
                await r.aread()
                raise jobs.JobError(_recorder_error(r))
            return await blobs.receive(r.aiter_bytes(), max_bytes)
    except TooLarge:
        raise jobs.JobError("De clip past niet meer in de opslag van de eigenaar") from None
    except (httpx.HTTPError, TimeoutError):
        raise jobs.JobError("De opnemer is niet bereikbaar of stopte halverwege") from None


def _recorder_error(r: httpx.Response) -> str:
    try:
        code = str(r.json().get("error") or "")
    except ValueError:
        code = ""
    if code == "no_recording":
        return "Geen opnames meer in dat stuk (intussen opgeruimd of verwijderd?)"
    if code == "not_found":
        return f"Werk de camera-opnemer bij (versie {camera.NEEDS} of nieuwer)"
    if r.status_code == 401:
        return "De opnemer weigert het token"
    return f"De opnemer antwoordt {r.status_code}"


async def run(settings: Settings, payload: dict[str, Any]) -> None:
    from app.routers.files import place_file, room_left
    from app.routers.office_new import target_folder
    from app.storage import BlobStore

    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    folder_id = uuid.UUID(payload["folder"])
    async with maker() as session:
        user = await session.get(User, uuid.UUID(payload["user"]))
        if user is None or user.disabled_at is not None:
            return  # intussen weg: niets te doen
        try:
            target = await target_folder(session, user, folder_id)
        except HTTPException as e:
            raise jobs.JobError(_reason(e)) from None
        left = await room_left(session, target.owner)
        state = await plugins.read(session)
        await session.commit()  # geen verbinding vasthouden tijdens het downloaden
    if left is not None and left <= 0:
        raise jobs.JobError("De opslag van de eigenaar van de map is vol")
    url, token = camera.recorder(state)
    if not url or not token:
        raise jobs.JobError("De opnemer is niet ingesteld (Beheer → Plugins → Camera's)")
    blobs = BlobStore(settings.blob_dir)
    tmp, sha, size = await _download(blobs, url, token, payload, left or 0)
    try:
        if size == 0:
            raise jobs.JobError("De opnemer gaf een lege clip")
        async with maker() as session:
            user = await session.get(User, uuid.UUID(payload["user"]))
            if user is None:
                return
            try:
                target = await target_folder(session, user, folder_id)
            except HTTPException as e:
                raise jobs.JobError(_reason(e)) from None
            node = await place_file(
                session,
                blobs,
                target.owner,
                target.parent,
                str(payload["name"]),
                "rename",
                sha,
                size,
                tmp,
                actor=user,
                guard=target.guard,
                tz=settings.timezone,
            )
            params = {"task": "camera", "state": "done", "title": node.name}
            link = f"/map/{target.parent.id}?bestand={node.id}"
            await notify.add(session, [user.id], "task", params, link)
            await session.commit()
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    log.info("camera: clip van %s in Bestanden gezet (%d bytes)", payload["camera"], size)


async def dead(settings: Settings, payload: dict[str, Any], error: str) -> None:
    """Definitief mislukt: een melding met de reden aan wie de clip vroeg."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.get(User, uuid.UUID(payload["user"]))
        if user is None:
            return
        params = {
            "task": "camera",
            "state": "failed",
            "title": str(payload.get("name") or ""),
            "reason": error[:200],
        }
        await notify.add(session, [user.id], "task", params, f"/camera?c={payload['camera']}")
        await session.commit()


# Twee pogingen: een opnemer die even weg is, krijgt een tweede kans. Een dag continu opnemen
# kan tientallen GB zijn: drie uur.
jobs.register(TYPE, run, dead, max_attempts=2, lane="default", timeout=3 * 3600.0)
