"""Ontvangstkant van de VaultX-sync (plugin vaultx, docs/vaultx.md).

Voor VaultX (Bearer-token uit Beheer → Plugins → VaultX):
PUT    /api/vaultx-sync/v1/snapshots/{id}      octet-stream → 201 {id, size, sha256}
GET    /api/vaultx-sync/v1/snapshots           → {snapshots: [...]} (nieuwste eerst)
GET    /api/vaultx-sync/v1/snapshots/{id|latest}  → de blob (ook met een getekend adres)
DELETE /api/vaultx-sync/v1/snapshots/{id}      → 204 | 404 | 409 (de nieuwste)
PUT    /api/vaultx-sync/v1/viewer              text/html → 200
GET    /api/vaultx-sync/v1/viewer?exp=&sig=    → de viewer (sandbox), getekend adres

Voor ingelogde gebruikers (niet de gast):
GET    /api/v1/vaultx                          → {snapshots, viewer, viewer_url}
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from app import errors, plugins, vaultx
from app.config import Settings, get_settings
from app.db import Session
from app.security import CurrentUser

router = APIRouter(tags=["vaultx"])
Config = Annotated[Settings, Depends(get_settings)]
MB = 1024 * 1024


async def _options(session) -> dict[str, Any]:
    return plugins.options_of(await plugins.read(session), "vaultx")


async def _require_token(request: Request, session) -> dict[str, Any]:
    opts = await _options(session)
    if not vaultx.token_ok(str(opts.get("token") or ""), request.headers.get("authorization")):
        raise errors.fail(401, "unauthorized", "Ongeldig token")
    return opts


def _check_id(snap_id: str) -> None:
    if not vaultx.SNAP_ID.match(snap_id):
        raise errors.fail(422, "invalid_input", "Ongeldige id (JJJJMMDDTHHMMSSZ)")


@router.put(f"{vaultx.API}/snapshots/{{snap_id}}", status_code=201)
async def put_snapshot(snap_id: str, request: Request, session: Session, settings: Config):
    opts = await _require_token(request, session)
    _check_id(snap_id)
    limit = max(1, int(opts.get("max_mb") or 1024)) * MB
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise errors.fail(413, "too_large", "Snapshot te groot")
    base = vaultx.folder(settings)
    await anyio.Path(base).mkdir(parents=True, exist_ok=True)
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
    await _require_token(request, session)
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
        await _require_token(request, session)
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
    await _require_token(request, session)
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
    await _require_token(request, session)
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
async def status(user: CurrentUser, settings: Config):
    """Wat er op media staat, voor de pagina VaultX (niet voor een gast)."""
    if user.role == "guest":
        raise errors.fail(403, "forbidden", "Niet voor een gast")
    found = [_public(m) for m in await vaultx.snapshots(settings)]
    viewer = await anyio.Path(vaultx.viewer_path(settings)).is_file()
    return JSONResponse(
        {
            "snapshots": found,
            "viewer": viewer,
            "viewer_url": vaultx.link(settings, "viewer", "/viewer") if viewer else None,
            "download_url": vaultx.link(settings, "snapshot:latest", "/snapshots/latest")
            if found
            else None,
        },
        headers={"Cache-Control": "no-store"},
    )
