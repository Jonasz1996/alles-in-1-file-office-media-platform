"""Gaming (plugin gaming, docs/gaming.md).

GET /api/v1/gaming → {url, reachable}: het adres van Moonlight Web (leeg als de beheerder het nog
niet invulde) en of het nu antwoordt. Niet voor gasten.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app import errors, gaming, plugins
from app.db import Session
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/gaming", tags=["gaming"])


class Status(BaseModel):
    url: str
    reachable: bool


@router.get("", response_model=Status)
async def status(user: CurrentUser, session: Session):
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")
    url = gaming.address(await plugins.read(session))
    return Status(url=url, reachable=bool(url) and await gaming.reachable(url))
