"""Wie in de browser mag (plugin chromium, docs/browser.md).

Het ticket: POST /api/v1/chromium/ticket (een beheerder, met zijn access-token) geeft een JWT met
het app-geheim: typ chromium_ticket, de gebruiker (sub), zijn login (fam) en een jti, 1 minuut
geldig. Het eigen adres wisselt het in op /.platform/enter (host.py), één keer: de jti blijft
tot zijn exp in het geheugen (er draait één proces).

Het cookie: platform_browser, een JWT typ chromium_gate met dezelfde gebruiker en login, 12 uur
geldig. HttpOnly, SameSite=Strict, Path=/, Secure over https, zonder Domain: alleen het eigen
adres krijgt het. Het platform zelf ziet het nooit, en het gaat nooit door naar de container
(host.py stuurt geen Cookie door).

check(app, settings, headers): het cookie, dan allowed(). allowed(): de gebruiker bestaat, is niet
geblokkeerd, is beheerder, heeft geen tijdelijk wachtwoord, zijn login is niet ingetrokken
(uitgelogd), en eist het beleid 2FA, dan heeft hij 2FA. Een ja staat CACHE_SECONDS (15 s) in het
geheugen, met als sleutel de sha-256 van het cookie, en nooit langer dan het cookie geldig is; een
nee niet. still(app, settings, user): dezelfde controle voor een open WebSocket, op de gebruiker
en login van toen. forget_login / forget_user: na uitloggen of intrekken (app/office/tunnel.py
roept ze aan, samen met het sluiten van de tunnels).
"""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any

import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import Headers

from app import security
from app.config import Settings
from app.db import get_engine
from app.models import User
from app.office.gate import GateUser
from app.security import _encode

COOKIE = "platform_browser"
TICKET_TYPE = "chromium_ticket"
GATE_TYPE = "chromium_gate"
TICKET_MINUTES = 1
GATE_MINUTES = 12 * 60
CACHE_SECONDS = 15.0
CACHE_LIMIT = 1000

# De klok van de cache (de tests zetten hem vooruit)
clock = time.monotonic


@dataclass(frozen=True)
class _Entry:
    until: float
    user: GateUser


# sha-256 van het cookie -> wie, tot wanneer (clock)
_by_cookie: dict[str, _Entry] = {}
# (gebruiker, login) -> tot wanneer; voor still()
_by_user: dict[tuple[uuid.UUID, uuid.UUID | None], _Entry] = {}
# De jti van ingewisselde tickets -> hun exp (time.time())
_used: dict[str, float] = {}


def _claims(user_id: uuid.UUID, family: uuid.UUID | None, typ: str) -> dict[str, Any]:
    claims: dict[str, Any] = {"sub": str(user_id), "typ": typ}
    if family is not None:
        claims["fam"] = str(family)
    return claims


def ticket(settings: Settings, user: User, family: uuid.UUID | None) -> str:
    claims = _claims(user.id, family, TICKET_TYPE)
    claims["jti"] = secrets.token_urlsafe(16)
    return _encode(settings, claims, TICKET_MINUTES)


def gate_token(settings: Settings, user: GateUser) -> str:
    return _encode(settings, _claims(user.user_id, user.family, GATE_TYPE), GATE_MINUTES)


def set_cookie(value: str, https: bool) -> bytes:
    """De Set-Cookie-kop van het poort-cookie."""
    parts = [
        f"{COOKIE}={value}",
        "Path=/",
        f"Max-Age={GATE_MINUTES * 60}",
        "HttpOnly",
        "SameSite=Strict",
    ]
    if https:
        parts.append("Secure")
    return "; ".join(parts).encode("latin-1")


def read(settings: Settings, token: str, typ: str) -> tuple[GateUser, float, dict] | None:
    """(wie, exp, claims) uit een ticket of cookie van dit soort, of None als het niet klopt."""
    try:
        claims = jwt.decode(
            token, settings.secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]}
        )
    except jwt.PyJWTError:
        return None
    if not isinstance(claims, dict) or claims.get("typ") != typ:
        return None
    try:
        user_id = uuid.UUID(str(claims["sub"]))
        family = uuid.UUID(str(claims["fam"])) if claims.get("fam") else None
        exp = float(claims["exp"])
    except (TypeError, ValueError):
        return None
    return GateUser(user_id, family), exp, claims


def redeem(settings: Settings, token: str) -> GateUser | None:
    """Een ticket inwisselen, één keer. None: ongeldig, verlopen of al gebruikt."""
    found = read(settings, token, TICKET_TYPE)
    if found is None:
        return None
    user, exp, claims = found
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti:
        return None
    now = time.time()
    for old in [k for k, until in _used.items() if until <= now]:
        del _used[old]
    if jti in _used:
        return None
    _used[jti] = exp
    return user


def cookies(headers: Headers) -> list[str]:
    """Elke waarde van het cookie platform_browser in de koppen (meestal één)."""
    found = []
    for raw in headers.getlist("cookie"):
        for part in raw.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name.strip() == COOKIE and value.strip():
                found.append(value.strip())
    return found


async def check(app: Any, settings: Settings, headers: Headers) -> GateUser | None:
    for token in cookies(headers):
        found = read(settings, token, GATE_TYPE)
        if found is None:
            continue
        user, exp, _ = found
        left = exp - time.time()
        if left <= 0:
            continue
        slot = hashlib.sha256(token.encode()).hexdigest()
        now = clock()
        hit = _by_cookie.get(slot)
        if hit is not None and hit.until > now:
            return hit.user
        if await allowed(app, settings, user):
            _remember(_by_cookie, slot, now + min(CACHE_SECONDS, left), user)
            return user
    return None


async def still(app: Any, settings: Settings, user: GateUser) -> bool:
    """Mag deze gebruiker (met deze login) nog in de browser? Voor een open WebSocket."""
    slot = (user.user_id, user.family)
    now = clock()
    hit = _by_user.get(slot)
    if hit is not None and hit.until > now:
        return True
    if await allowed(app, settings, user):
        _remember(_by_user, slot, now + CACHE_SECONDS, user)
        return True
    return False


def forget_user(user_id: uuid.UUID | str) -> None:
    try:
        wanted = uuid.UUID(str(user_id))
    except ValueError:
        return
    for cache in (_by_cookie, _by_user):
        for slot in [s for s, entry in cache.items() if entry.user.user_id == wanted]:
            cache.pop(slot, None)


def forget_login(family: uuid.UUID) -> None:
    for cache in (_by_cookie, _by_user):
        for slot in [s for s, entry in cache.items() if entry.user.family == family]:
            cache.pop(slot, None)


def forget() -> None:
    """Alles vergeten (tests)."""
    _by_cookie.clear()
    _by_user.clear()
    _used.clear()


def _remember(cache: dict, slot, until: float, user: GateUser) -> None:
    if len(cache) >= CACHE_LIMIT:
        now = clock()
        for old in [s for s, entry in cache.items() if entry.until <= now]:
            del cache[old]
        if len(cache) >= CACHE_LIMIT:
            cache.clear()
    cache[slot] = _Entry(until, user)


# --- de controle zelf (database) ---


async def allowed(app: Any, settings: Settings, user: GateUser) -> bool:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        try:
            return await _allowed(session, app, user)
        finally:
            await session.commit()


async def _allowed(session: AsyncSession, app: Any, user: GateUser) -> bool:
    row = await session.get(User, user.user_id)
    if row is None or row.disabled_at is not None or row.role != "admin":
        return False
    if row.password_temp_until is not None:
        return False
    if user.family is not None and await security.family_revoked(session, user.family):
        return False
    state = getattr(app, "state", None)
    policy = security.security_policy(app) if state is not None else security.SecurityPolicy()
    return not ((await policy.get(session)).require_2fa and row.totp_secret is None)
