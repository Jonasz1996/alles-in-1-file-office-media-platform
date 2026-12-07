"""RustDesk (plugin rustdesk, docs/rustdesk.md).

GET /api/v1/rustdesk → de serverinstellingen voor toestellen (ID-server, relay, sleutel), de
webclient (of leeg) en of hbbs antwoordt. Niet voor gasten.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app import errors, plugins, rustdesk
from app.db import Session
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/rustdesk", tags=["rustdesk"])


class Status(BaseModel):
    id_server: str
    relay_server: str
    key: str
    web_url: str
    reachable: bool


@router.get("", response_model=Status)
async def status(user: CurrentUser, session: Session):
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")
    cfg = rustdesk.config(await plugins.read(session))
    host = cfg["id_server"]
    return Status(
        id_server=host,
        relay_server=f"{host}:{rustdesk.RELAY_PORT}" if host else "",
        key=cfg["key"],
        web_url=cfg["web_url"],
        reachable=bool(host) and await rustdesk.reachable(host),
    )
