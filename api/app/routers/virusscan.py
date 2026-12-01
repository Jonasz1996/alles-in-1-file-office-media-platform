"""Beheer → Plugins → Virusscan: de stand (plugin `virusscan`; uit = deze router bestaat niet)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app import virusscan
from app.db import Session
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/virusscan", tags=["virusscan"])


@router.get("")
async def get_status(admin: AdminUser, session: Session) -> dict[str, Any]:
    """Of clamd bereikbaar is, hoeveel er gescand is en de laatste vondsten."""
    return await virusscan.status(session)
