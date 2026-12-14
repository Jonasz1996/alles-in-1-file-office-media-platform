"""QR-codes (plugin qr, docs/qr.md): de QR-code-generator op /qr.

POST /api/v1/qr-codes/matrix {text, ecc, boost?} → {size, version, ecc, rows}
    De modules van een QR-code (segno, dat al in de app zit voor 2FA): `rows` is één tekst
    "0101…" per rij, zonder rand. De browser tekent er de stijl op (kleuren, ronde punten,
    logo) en maakt de SVG of PNG; zo blijft de server dom en snel. `ecc` is het minimum:
    met `boost` (standaard aan) kiest segno een hoger niveau als dat in dezelfde versie past.
    Hooguit 2953 bytes (QR versie 40, niveau L). Niet voor gasten: die hebben de pagina niet.
"""

from __future__ import annotations

from typing import Literal

import segno
from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import errors
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/qr-codes", tags=["qr-codes"])


class MatrixIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    ecc: Literal["l", "m", "q", "h"] = "m"
    boost: bool = True


class MatrixOut(BaseModel):
    size: int
    version: int
    ecc: str
    rows: list[str]


@router.post("/matrix", response_model=MatrixOut)
async def matrix(body: MatrixIn, user: CurrentUser) -> MatrixOut:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")
    try:
        code = segno.make_qr(body.text, error=body.ecc, boost_error=body.boost)
    except segno.DataOverflowError as e:
        raise errors.fail(422, "qr_too_long", "Te veel tekst voor één QR-code") from e
    rows = ["".join("1" if m else "0" for m in row) for row in code.matrix]
    return MatrixOut(size=len(rows), version=int(code.version), ecc=code.error.lower(), rows=rows)
