"""Beheer → Over & updates (plugin `updates`, docs/updates.md). Alleen voor beheerders.

GET  /api/v1/updates             versie, commit, builddatum, wie bijwerkt, links, laatste status
GET  /api/v1/updates/releases    releases van GitHub (cache 15 min; ?vernieuwen=1 haalt opnieuw)
POST /api/v1/updates/start       zelfupdate naar een tag (alleen zonder ClusterForge)
GET  /api/v1/updates/log         de laatste regels van de laatste zelfupdate
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app import updates
from app.config import Settings, get_settings
from app.errors import fail
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/updates", tags=["updates"])
Cfg = Annotated[Settings, Depends(get_settings)]


@router.get("")
async def overzicht(_: AdminUser, settings: Cfg) -> dict[str, Any]:
    return updates.overview(settings)


@router.get("/releases")
async def releases(_: AdminUser, vernieuwen: Annotated[bool, Query()] = False) -> dict[str, Any]:
    try:
        return await updates.releases(fresh=vernieuwen)
    except updates.BronFout as exc:
        raise fail(502, "updates_source", f"GitHub gaf geen releases: {exc}") from exc


class Start(BaseModel):
    tag: str = Field(min_length=1, max_length=64)


@router.post("/start", status_code=202)
async def start(body: Start, admin: AdminUser, settings: Cfg) -> dict[str, Any]:
    if settings.mode == "cluster":
        raise fail(409, "updates_managed", "Beheerd door ClusterForge: werk bij via ClusterForge")
    if updates.updater(settings) is None:
        raise fail(
            409,
            "updates_no_updater",
            "Geen zelfupdate hier (install.sh opnieuw draaien)",
        )
    if not updates.TAG_RE.match(body.tag) or updates.semver(body.tag) is None:
        raise fail(422, "updates_bad_tag", "Geen geldige versie")
    if updates.running(settings):
        raise fail(409, "updates_running", "Er loopt al een update")
    # Alleen een release die de bron echt heeft (en geen draft): nooit een willekeurige ref
    try:
        found = await updates.releases()
    except updates.BronFout as exc:
        raise fail(502, "updates_source", f"GitHub gaf geen releases: {exc}") from exc
    if not any(r["tag"] == body.tag for r in found["releases"]):
        raise fail(404, "updates_unknown_tag", "Die versie staat niet bij de releases")
    try:
        req = updates.request_update(settings, body.tag, admin.email)
    except OSError as exc:
        raise fail(500, "updates_write", "Kon de aanvraag niet wegschrijven") from exc
    return {"ok": True, "request": req}


@router.get("/log")
async def log(_: AdminUser, settings: Cfg) -> dict[str, Any]:
    return {"lines": updates.log_tail(settings)}
