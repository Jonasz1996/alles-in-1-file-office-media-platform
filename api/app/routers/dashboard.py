"""Dashboard met widgets (plugin dashboard, docs/dashboard.md).

GET /api/v1/dashboard → Layout (widgets null: nog niets bewaard, de standaard)
PUT /api/v1/dashboard → Layout bewaren; met widgets null terug naar de standaard
"""

from __future__ import annotations

from fastapi import APIRouter

from app import dashboard
from app.db import Session
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


@router.get("", response_model=dashboard.Layout)
async def get_layout(user: CurrentUser, session: Session):
    return await dashboard.load(session, user.id)


@router.put("", response_model=dashboard.Layout)
async def put_layout(body: dashboard.Layout, user: CurrentUser, session: Session):
    return await dashboard.save(session, user.id, body)
