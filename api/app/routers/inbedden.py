"""Ingebedde pagina's (plugins home-assistant en homepage, docs/inbedden.md; bugfixronde 8/12
punt 18): het adres dat de web-app in een iframe toont. Niet voor gasten.

GET /api/v1/home-assistant en GET /api/v1/homepage → {url}: leeg als de beheerder nog niets
invulde. De CSP van de web-app (main.web_csp) laat precies die origin toe in frame-src, zolang de
plugin aan staat. Het platform logt nergens in: dat gebeurt in de ingebedde site zelf.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app import errors, plugins
from app.db import Session
from app.security import CurrentUser


class Embed(BaseModel):
    url: str


def _router(plugin_id: str) -> APIRouter:
    router = APIRouter(prefix=f"/api/v1/{plugin_id}", tags=["inbedden"])

    @router.get("", response_model=Embed)
    async def address(user: CurrentUser, session: Session) -> Embed:
        if user.role == "guest":
            raise errors.fail(403, "guest", "Niet voor gasten")
        return Embed(url=plugins.frame_url(await plugins.read(session), plugin_id))

    return router


home_assistant = _router("home-assistant")
homepage = _router("homepage")
