"""Huisstijl (zoals bij Nextcloud): een eigen logo en achtergrond, ingesteld door een beheerder.

GET    /api/v1/branding                    (openbaar: het inlogscherm heeft het nodig)
       -> {logo: v | null, background: v | null}; v verandert bij elke nieuwe afbeelding
GET    /api/v1/branding/{soort}?v=<v>      (openbaar) de afbeelding; met de juiste v voor altijd in
       de cache
PUT    /api/v1/admin/branding/{soort}      (beheerder) de afbeelding als body: PNG, JPEG of WebP;
       logo hooguit 1 MB, achtergrond hooguit 5 MB -> zoals GET /api/v1/branding
DELETE /api/v1/admin/branding/{soort}      (beheerder) terug naar de standaard
PUT    /api/v1/admin/branding                {accent: "#rrggbb" | null, locale: "nl" | "en" | null}
       (beheerder): de accentkleur van knoppen, links en de selectie (null is weer het
       standaardblauw) en de standaardtaal van deze installatie (null: PLATFORM_DEFAULT_LOCALE,
       anders de taal van de browser). Alleen de velden die meekomen, veranderen.

soort: logo of background. In de database (setting "branding", base64), niet op schijf: zo
zien alle nodes van een cluster dezelfde. Geen SVG (kan script bevatten).

Fouten: 404 not_found; 413 too_large; 422 invalid_input (geen PNG, JPEG of WebP).
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app import errors
from app.config import get_settings
from app.db import Session
from app.models import Setting
from app.security import AdminUser

router = APIRouter(tags=["huisstijl"])

KEY = "branding"
Kind = Literal["logo", "background"]
MAX = {"logo": 1024 * 1024, "background": 5 * 1024 * 1024}
IMMUTABLE = "public, max-age=31536000, immutable"
# Wat er in het geheugen staat: (v, type, bytes) per soort; de database blijft de bron
_cache: dict[str, tuple[str, str, bytes]] = {}


def sniff(data: bytes) -> str | None:
    """Het type aan de eerste bytes (niet aan wat de browser zegt)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


# De talen van de app (web/src/i18n/locale.ts, LOCALES); een taal erbij = een vertaalbestand erbij
LOCALES = ("nl", "en")
Locale = Literal["nl", "en"]


class BrandingOut(BaseModel):
    logo: str | None = None
    background: str | None = None
    accent: str | None = None
    # De standaardtaal van deze installatie (voor wie zelf nog niets koos); None = de browser
    locale: str | None = None
    # Of ze uit de instelling in Beheer komt (anders uit PLATFORM_DEFAULT_LOCALE of niets)
    locale_set: bool = False


class BrandingIn(BaseModel):
    accent: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    locale: Locale | None = None


async def _value(session) -> dict[str, Any]:
    row = await session.get(Setting, KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def _out(value: dict[str, Any]) -> BrandingOut:
    accent = value.get("accent")
    own = value.get("locale") if value.get("locale") in LOCALES else None
    env = get_settings().default_locale
    return BrandingOut(
        locale=own or (env if env in LOCALES else None),
        locale_set=own is not None,
        logo=(value.get("logo") or {}).get("v"),
        background=(value.get("background") or {}).get("v"),
        accent=accent
        if isinstance(accent, str) and re.fullmatch(r"#[0-9a-f]{6}", accent)
        else None,
    )


@router.get("/api/v1/branding")
async def get_branding(session: Session) -> BrandingOut:
    return _out(await _value(session))


@router.get("/api/v1/branding/{kind}")
async def get_image(kind: Kind, request: Request, session: Session) -> Response:
    value = await _value(session)
    item = value.get(kind)
    if not item:
        raise errors.fail(404, "not_found", "Niet gevonden")
    v = item["v"]
    cached = _cache.get(kind)
    if cached is None or cached[0] != v:
        cached = (v, item["type"], base64.b64decode(item["data"]))
        _cache[kind] = cached
    etag = f'"{v}"'
    headers = {
        "ETag": etag,
        "Cache-Control": IMMUTABLE if request.query_params.get("v") == v else "no-cache",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(cached[2], media_type=cached[1], headers=headers)


@router.put("/api/v1/admin/branding")
async def put_settings(body: BrandingIn, admin: AdminUser, session: Session) -> BrandingOut:
    value = await _value(session)
    fields = body.model_fields_set
    if "accent" in fields or not fields:
        if body.accent:
            value["accent"] = body.accent.lower()
        else:
            value.pop("accent", None)
    if "locale" in fields:
        if body.locale:
            value["locale"] = body.locale
        else:
            value.pop("locale", None)
    await _save(session, value)
    return _out(value)


@router.put("/api/v1/admin/branding/{kind}")
async def put_image(
    kind: Kind, request: Request, admin: AdminUser, session: Session
) -> BrandingOut:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX[kind]:
            limit = MAX[kind] // (1024 * 1024)
            raise errors.fail(413, "too_large", f"Te groot (hooguit {limit} MB)")
    kind_type = sniff(bytes(data))
    if kind_type is None:
        raise errors.fail(422, "invalid_input", "Alleen een PNG-, JPEG- of WebP-afbeelding")
    value = await _value(session)
    value[kind] = {
        "v": hashlib.sha256(data).hexdigest()[:16],
        "type": kind_type,
        "data": base64.b64encode(bytes(data)).decode("ascii"),
    }
    await _save(session, value)
    return _out(value)


@router.delete("/api/v1/admin/branding/{kind}")
async def delete_image(kind: Kind, admin: AdminUser, session: Session) -> BrandingOut:
    value = await _value(session)
    value.pop(kind, None)
    _cache.pop(kind, None)
    await _save(session, value)
    return _out(value)


async def _save(session, value: dict[str, Any]) -> None:
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = dict(value)
    await session.commit()
