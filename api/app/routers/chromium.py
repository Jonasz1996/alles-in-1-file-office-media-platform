"""Browser (plugin chromium, docs/browser.md): de pagina /browser van het platform.

- GET /api/v1/chromium → {address, state}: het eigen adres van de browser en hoe de container
  ervoor staat: "unset" (adres of container niet ingevuld), "down" (antwoordt niet), "auth" (weigert
  de login uit de opties) of "ok".
- POST /api/v1/chromium/ticket → {url}: het eigen adres met een ticket (1 minuut, één keer) om er
  aan te melden (app/chromium/gate.py). 409 chromium_not_configured zonder adres of container,
  409 chromium_same_host als het eigen adres dat van het platform is (dan zou het platform zelf
  de browser worden).

Alleen voor beheerders: er is één browser, met de tabbladen en logins van wie hem gebruikt.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app import errors, plugins
from app.chromium import gate, host
from app.config import Settings, get_settings
from app.db import Session
from app.security import AdminUser, TokenFamily

router = APIRouter(prefix="/api/v1/chromium", tags=["chromium"])


class Status(BaseModel):
    address: str
    state: Literal["unset", "down", "auth", "ok"]


class Ticket(BaseModel):
    url: str


@router.get("", response_model=Status)
async def status(admin: AdminUser, session: Session) -> Status:
    target = host.target_of(await plugins.read(session))
    if not target.ready:
        return Status(address=target.origin, state="unset")
    return Status(address=target.origin, state=await host.probe(target))


@router.post("/ticket", response_model=Ticket)
async def ticket(
    admin: AdminUser,
    family: TokenFamily,
    session: Session,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Ticket:
    target = host.target_of(await plugins.read(session))
    if not target.ready:
        raise errors.fail(
            409, "chromium_not_configured", "Stel eerst het adres van de browser en de container in"
        )
    here = plugins.host_of(f"http://{request.headers.get('host', '')}")
    if plugins.host_of(target.origin) == here:
        raise errors.fail(
            409,
            "chromium_same_host",
            "Het eigen adres van de browser is het adres van het platform; kies een ander",
        )
    return Ticket(url=f"{target.origin}/.platform/enter?t={gate.ticket(settings, admin, family)}")
