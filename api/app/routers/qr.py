"""QR-codes (BACKLOG punt 26): de web-app toont bij een openbare link een QR-code om met een
telefoon te scannen. Dezelfde maker als bij 2FA (segno, app/totp.py), dus geen extra
bibliotheek in de web-app.

POST /api/v1/qr {"text": "..."} → {"svg": "data:image/svg+xml,..."} (hooguit MAX tekens; alleen
voor wie ingelogd is)
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import totp
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/qr", tags=["delen"])
MAX = 1000


class QrIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX)


class QrOut(BaseModel):
    svg: str


@router.post("", response_model=QrOut)
async def qr(body: QrIn, user: CurrentUser) -> QrOut:
    return QrOut(svg=totp.qr_data_uri(body.text))
