"""Wie Netwerk testen mag gebruiken: wie ingelogd is, maar geen gast."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends

from app.errors import fail
from app.security import CurrentUser


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]
