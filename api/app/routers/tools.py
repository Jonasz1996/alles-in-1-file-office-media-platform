"""De pagina Tools (/tools): snelkoppelingen en de hulpjes die de server nodig hebben.

De meeste tools (IT-Tools-achtig: base64, JSON, hashes, UUID, JWT, ...) draaien helemaal in de
browser en hebben de server niet nodig. Hier alleen wat wel:

GET /api/v1/tools/shortcuts            -> Shortcuts {items, can_edit}
    De snelkoppelingen naar andere diensten (bijv. een container met IT-Tools of Stirling PDF),
    zolang die nog niet in het platform zitten. Voor iedereen die is ingelogd.
PUT /api/v1/tools/shortcuts {items}    -> Shortcuts            (alleen beheerders)
    De hele lijst in één keer (hooguit 50). Alleen http(s)-adressen.
POST /api/v1/tools/qr {text, ecc}      -> image/svg+xml
    Een QR-code als SVG (segno, dat al in de app zit voor 2FA). Hooguit 2000 tekens.

De lijst staat in de tabel setting, rij `tools_shortcuts`: geen migratie nodig.
"""

from __future__ import annotations

import io
from typing import Literal
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, field_validator

from app.db import Session
from app.models import Setting
from app.security import AdminUser, CurrentUser

SVG_RESPONSES = {
    200: {
        "description": "De QR-code",
        "content": {
            "image/svg+xml": {},
        },
    }
}

router = APIRouter(prefix="/api/v1/tools", tags=["tools"])

SETTING = "tools_shortcuts"
MAX_SHORTCUTS = 50


class Shortcut(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=2000)
    description: str = Field(default="", max_length=300)

    @field_validator("name", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("url")
    @classmethod
    def _http(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("Een adres begint met http:// of https://")
        return value


class ShortcutsIn(BaseModel):
    items: list[Shortcut] = Field(max_length=MAX_SHORTCUTS)


class Shortcuts(BaseModel):
    items: list[Shortcut]
    can_edit: bool


def _items(row: Setting | None) -> list[Shortcut]:
    if row is None or not isinstance(row.value, dict):
        return []
    out: list[Shortcut] = []
    for raw in row.value.get("items") or []:
        try:
            out.append(Shortcut.model_validate(raw))
        except ValueError:
            continue  # een oude of kapotte rij: overslaan, niet de hele pagina laten vallen
    return out


@router.get("/shortcuts")
async def shortcuts(user: CurrentUser, session: Session) -> Shortcuts:
    row = await session.get(Setting, SETTING)
    return Shortcuts(items=_items(row), can_edit=user.role == "admin")


@router.put("/shortcuts")
async def save_shortcuts(body: ShortcutsIn, user: AdminUser, session: Session) -> Shortcuts:
    value = {"items": [s.model_dump() for s in body.items]}
    row = await session.get(Setting, SETTING)
    if row is None:
        session.add(Setting(key=SETTING, value=value))
    else:
        row.value = value
    await session.commit()
    return Shortcuts(items=body.items, can_edit=True)


class QrIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    ecc: Literal["l", "m", "q", "h"] = "m"


@router.post("/qr", responses=SVG_RESPONSES)
async def qr(body: QrIn, user: CurrentUser) -> Response:
    """Een QR-code als SVG (tekst, link of wifi)."""
    code = segno.make(body.text, error=body.ecc, micro=False)
    out = io.BytesIO()
    code.save(out, kind="svg", scale=8, border=2, xmldecl=False, svgns=True)
    return Response(
        out.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store", "Content-Disposition": 'inline; filename="qr.svg"'},
    )
