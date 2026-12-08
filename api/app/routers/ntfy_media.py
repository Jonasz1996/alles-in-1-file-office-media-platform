"""Meldingen naar de centrale ntfy (plugin `ntfy-media`, app/ntfy_media.py): het beheerblok.

GET  /api/v1/admin/ntfy-media        de stand: url, topic, minimale prioriteit, of er een token
                                     is (nooit het token zelf), waar het vandaan komt, wachtrij
POST /api/v1/admin/ntfy-media/test   een testmelding sturen → {ok, detail}
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app import ntfy_media, plugins
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/ntfy-media", tags=["ntfy"])


@router.get("")
async def status(admin: AdminUser) -> dict[str, Any]:
    cfg = ntfy_media.config(plugins.current())
    return {
        "on": cfg.on,
        "url": cfg.url,
        "topic": cfg.topic,
        "min_priority": cfg.min_priority,
        "has_token": bool(cfg.token),
        "source": cfg.source,
        "platform_url": cfg.base,
        "queued": len(ntfy_media._queue),
    }


@router.post("/test")
async def send_test(admin: AdminUser) -> dict[str, Any]:
    cfg = ntfy_media.config(plugins.current())
    if not cfg.on:
        return {"ok": False, "detail": "no_config"}
    ok, detail = await ntfy_media.post(cfg, ntfy_media.test_message())
    return {"ok": ok, "detail": detail}
