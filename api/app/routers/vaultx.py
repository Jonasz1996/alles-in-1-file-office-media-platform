"""Ontvangstkant van de VaultX-sync (plugin vaultx, docs/vaultx.md).

Voor VaultX (Bearer-token uit Beheer → Plugins → VaultX):
PUT    /api/vaultx-sync/v1/snapshots/{id}      octet-stream → 201 {id, size, sha256}
GET    /api/vaultx-sync/v1/snapshots           → {snapshots: [...]} (nieuwste eerst)
GET    /api/vaultx-sync/v1/snapshots/{id|latest}  → de blob (ook met een getekend adres)
DELETE /api/vaultx-sync/v1/snapshots/{id}      → 204 | 404 | 409 (de nieuwste)
PUT    /api/vaultx-sync/v1/viewer              text/html → 200
GET    /api/vaultx-sync/v1/viewer?exp=&sig=    → de viewer (sandbox), getekend adres

Voor ingelogde gebruikers (niet de gast):
GET    /api/v1/vaultx                          → {snapshots, viewer, viewer_url, last}

Bugfixronde 8/12 punt 12: elke poging van VaultX komt in het log ("VaultX-snapshot ontvangen" of
"VaultX-snapshot geweigerd: ongeldig token", nooit het token zelf) en de laatste staat in de
instelling vaultx_last ({at, ok, what, error}), zodat de pagina VaultX haar toont.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from datetime import UTC, datetime
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from app import errors, plugins, vaultx
from app.config import Settings, get_settings
from app.db import Session
from app.models import Setting
from app.security import CurrentUser

router = APIRouter(tags=["vaultx"])
Config = Annotated[Settings, Depends(get_settings)]
MB = 1024 * 1024
log = logging.getLogger("platform.vaultx")
LAST_KEY = "vaultx_last"
# Dezelfde weigering kort na elkaar (VaultX probeert opnieuw): één keer bewaren en loggen
_QUIET_S = 60.0
_last_noted: tuple[tuple[bool, str, str | None], float] | None = None


async def _options(session) -> dict[str, Any]:
    return plugins.options_of(await plugins.read(session), "vaultx")


def _from(request: Request) -> str:
    return request.client.host if request.client else "?"


def _safe(text: str) -> str:
    """Wat er in het log en op de pagina komt: geen regeleinden of vreemde tekens uit het adres."""
    return "".join(c if c.isprintable() else "?" for c in text)[:80]


async def _note(session, request: Request, ok: bool, what: str, error: str | None = None) -> None:
    """De laatste poging van VaultX: in het log en in de instelling vaultx_last (zonder token).
    Lukt bewaren niet (de database hapert), dan blijft het bij het log."""
    global _last_noted
    key = (ok, what, error)
    now = time.monotonic()
    if not ok and _last_noted and _last_noted[0] == key and now - _last_noted[1] < _QUIET_S:
        return
    _last_noted = (key, now)
    if ok:
        log.info("VaultX-snapshot ontvangen: %s (van %s)", what, _from(request))
    else:
        log.warning("VaultX-snapshot geweigerd: %s (%s, van %s)", error, what, _from(request))
    value = {"at": datetime.now(UTC).isoformat(), "ok": ok, "what": what, "error": error}
    try:
        row = await session.get(Setting, LAST_KEY)
        if row is None:
            session.add(Setting(key=LAST_KEY, value=value))
        else:
            row.value = value
        await session.commit()
    except Exception:  # noqa: BLE001 - het log heeft het al
        log.warning("VaultX: laatste poging niet bewaard", exc_info=True)
        await session.rollback()


def _reason(e: HTTPException) -> str:
    detail = e.detail
    return str(detail.get("message")) if isinstance(detail, dict) else str(detail)


async def _require_token(request: Request, session, what: str = "verzoek") -> dict[str, Any]:
    opts = await _options(session)
    if not vaultx.token_ok(str(opts.get("token") or ""), request.headers.get("authorization")):
        if not request.headers.get("authorization"):
            await _note(session, request, False, what, "geen token")
        else:
            await _note(session, request, False, what, "ongeldig token")
        raise errors.fail(401, "unauthorized", "Ongeldig token")
    return opts


def _check_id(snap_id: str) -> None:
    if not vaultx.SNAP_ID.match(snap_id):
        raise errors.fail(422, "invalid_input", "Ongeldige id (JJJJMMDDTHHMMSSZ)")


@router.put(f"{vaultx.API}/snapshots/{{snap_id}}", status_code=201)
async def put_snapshot(snap_id: str, request: Request, session: Session, settings: Config):
    what = _safe(f"snapshot {snap_id}")
    opts = await _require_token(request, session, what)
    try:
        out = await _receive(snap_id, request, opts, settings)
    except HTTPException as e:
        await _note(session, request, False, what, _reason(e))
        raise
    except Exception as e:
        # Bv. geen rechten op de map (bugfixronde 8/12 punt 1): herkenbaar in het log
        log.exception("VaultX-snapshot %s: opslaan mislukt", snap_id)
        await _note(
            session, request, False, what, f"opslaan mislukt: {type(e).__name__}: {e}"[:300]
        )
        raise
    await _note(session, request, True, f"{what} ({out['size']} bytes)")
    return out


async def _receive(snap_id: str, request: Request, opts: dict[str, Any], settings: Settings):
    _check_id(snap_id)
    limit = max(1, int(opts.get("max_mb") or 1024)) * MB
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise errors.fail(413, "too_large", "Snapshot te groot")
    base = await anyio.to_thread.run_sync(vaultx.folder, settings)
    tmp = base / f".{snap_id}.{secrets.token_hex(4)}.tmp"
    digest = hashlib.sha256()
    size = 0
    first = b""
    try:
        async with await anyio.open_file(tmp, "wb") as out:
            async for chunk in request.stream():
                if not chunk:
                    continue
                size += len(chunk)
                if size > limit:
                    raise errors.fail(413, "too_large", "Snapshot te groot")
                if len(first) < vaultx.MAX_HEAD:
                    first += chunk[: vaultx.MAX_HEAD - len(first)]
                digest.update(chunk)
                await out.write(chunk)
        head = vaultx.head_of(first)
        if head is None:
            raise errors.fail(422, "invalid_input", "Geen VaultX-snapshot (VXSNAP1)")
        sha = digest.hexdigest()
        wanted = (request.headers.get("x-vaultx-sha256") or "").strip().lower()
        if wanted and wanted != sha:
            raise errors.fail(422, "invalid_input", "sha256 klopt niet")
        meta = {
            "id": snap_id,
            "size": size,
            "sha256": sha,
            "created_at": request.headers.get("x-vaultx-created-at") or head.get("created_at"),
            "instance": request.headers.get("x-vaultx-instance") or head.get("instance"),
            "head": head,
        }
        await anyio.Path(tmp).rename(vaultx.snap_path(settings, snap_id))
        await anyio.Path(base / f"{snap_id}.json").write_text(json.dumps(meta))
    finally:
        if await anyio.Path(tmp).exists():
            await anyio.Path(tmp).unlink()
    return {"id": snap_id, "size": size, "sha256": sha}


def _public(meta: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "size", "sha256", "created_at", "instance", "head")
    return {k: meta.get(k) for k in keys}


@router.get(f"{vaultx.API}/snapshots")
async def list_snapshots(request: Request, session: Session, settings: Config):
    await _require_token(request, session, "lijst")
    return {"snapshots": [_public(m) for m in await vaultx.snapshots(settings)]}


@router.get(f"{vaultx.API}/snapshots/{{snap_id}}")
async def get_snapshot(
    snap_id: str,
    request: Request,
    session: Session,
    settings: Config,
    exp: int = 0,
    sig: str = "",
):
    signed = bool(sig) and vaultx.signed_ok(settings, f"snapshot:{snap_id}", exp, sig)
    if not signed:
        await _require_token(request, session, _safe(f"ophalen {snap_id}"))
    if snap_id == "latest":
        found = await vaultx.newest(settings)
        if found is None:
            raise errors.fail(404, "not_found", "Nog geen snapshot")
        snap_id = found
    _check_id(snap_id)
    path = vaultx.snap_path(settings, snap_id)
    if not await anyio.Path(path).is_file():
        raise errors.fail(404, "not_found", "Niet gevonden")
    headers = {
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="vaultx-{snap_id}.vxsnap"',
    }
    if signed:
        headers["Access-Control-Allow-Origin"] = "*"
    return FileResponse(path, media_type="application/octet-stream", headers=headers)


@router.delete(f"{vaultx.API}/snapshots/{{snap_id}}", status_code=204)
async def delete_snapshot(snap_id: str, request: Request, session: Session, settings: Config):
    await _require_token(request, session, _safe(f"verwijderen {snap_id}"))
    _check_id(snap_id)
    path = vaultx.snap_path(settings, snap_id)
    if not await anyio.Path(path).is_file():
        raise errors.fail(404, "not_found", "Niet gevonden")
    if await vaultx.newest(settings) == snap_id:
        raise errors.fail(409, "conflict", "De nieuwste snapshot blijft staan")
    await anyio.Path(path).unlink()
    meta = vaultx.folder(settings) / f"{snap_id}.json"
    if await anyio.Path(meta).exists():
        await anyio.Path(meta).unlink()
    return Response(status_code=204)


@router.put(f"{vaultx.API}/viewer")
async def put_viewer(request: Request, session: Session, settings: Config):
    await _require_token(request, session, "viewer")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > vaultx.MAX_VIEWER:
            raise errors.fail(413, "too_large", "Viewer te groot")
    if not body.lstrip()[:200].lower().startswith((b"<!doctype html", b"<html")):
        raise errors.fail(422, "invalid_input", "Geen HTML")
    base = vaultx.folder(settings)
    await anyio.Path(base).mkdir(parents=True, exist_ok=True)
    tmp = base / f".viewer.{secrets.token_hex(4)}.tmp"
    await anyio.Path(tmp).write_bytes(body)
    await anyio.to_thread.run_sync(os.replace, tmp, vaultx.viewer_path(settings))
    return {"ok": True}


@router.get(f"{vaultx.API}/viewer")
async def get_viewer(settings: Config, exp: int = 0, sig: str = ""):
    if not vaultx.signed_ok(settings, "viewer", exp, sig):
        raise errors.fail(403, "link_invalid", "Deze link is ongeldig of verlopen")
    path = vaultx.viewer_path(settings)
    if not await anyio.Path(path).is_file():
        raise errors.fail(404, "not_found", "VaultX stuurde nog geen viewer")
    html = await anyio.Path(path).read_bytes()
    url = vaultx.link(settings, "snapshot:latest", "/snapshots/latest")
    return Response(
        vaultx.viewer_html(html, url),
        media_type="text/html; charset=utf-8",
        headers={"Content-Security-Policy": vaultx.VIEWER_CSP, "Cache-Control": "no-store"},
    )


@router.get("/api/v1/vaultx")
async def status(user: CurrentUser, session: Session, settings: Config):
    """Wat er op media staat, voor de pagina VaultX (niet voor een gast), met de laatste poging
    van VaultX."""
    if user.role == "guest":
        raise errors.fail(403, "forbidden", "Niet voor een gast")
    found = [_public(m) for m in await vaultx.snapshots(settings)]
    viewer = await anyio.Path(vaultx.viewer_path(settings)).is_file()
    row = await session.get(Setting, LAST_KEY)
    last = dict(row.value) if row and isinstance(row.value, dict) else None
    return JSONResponse(
        {
            "snapshots": found,
            "last": last,
            "viewer": viewer,
            "viewer_url": vaultx.link(settings, "viewer", "/viewer") if viewer else None,
            "download_url": vaultx.link(settings, "snapshot:latest", "/snapshots/latest")
            if found
            else None,
        },
        headers={"Cache-Control": "no-store"},
    )
