"""Overnemen uit FitTrackee (app/sport/fittrackee.py), plugin sport.

POST   /api/v1/sport/fittrackee   {url, email, password} → 202 de stand (409 als het al loopt)
GET    /api/v1/sport/fittrackee   de stand van het laatste overnemen (null als er geen is)

Het overnemen loopt op de achtergrond; de pagina vraagt elke paar seconden de stand op. Het
wachtwoord gaat alleen naar FitTrackee en wordt niet bewaard.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import errors
from app.config import Settings, get_settings
from app.routers.photos import owner_only
from app.security import CurrentUser
from app.sport import fittrackee

router = APIRouter(prefix="/api/v1/sport/fittrackee", tags=["sport"])


class FtIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=500, repr=False)


class FtState(BaseModel):
    state: str
    message: str
    total: int
    done: int
    new: int
    linked: int
    updated: int
    manual: int
    failed: int
    gear: int
    photos: int
    version: str
    errors: list[str]
    started_at: datetime
    finished_at: datetime | None


@router.get("")
async def ft_state(user: CurrentUser) -> FtState | None:
    owner_only(user)
    job = fittrackee.JOBS.get(user.id)
    return FtState(**job.view()) if job else None


@router.post("", status_code=202)
async def ft_start(
    body: FtIn,
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FtState:
    owner_only(user)
    if fittrackee.running(user.id):
        raise errors.fail(409, "sport_ft_running", "Het overnemen uit FitTrackee loopt al")
    try:
        job = fittrackee.start(settings, user.id, body.url, body.email, body.password)
    except fittrackee.FtError as exc:
        raise errors.fail(422, "sport_ft_url", f"FitTrackee: {exc}") from None
    return FtState(**job.view())
