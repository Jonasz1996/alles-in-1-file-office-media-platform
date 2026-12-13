"""Inloggen bij het printen (IPP met Basic-auth): het e-mailadres, de naam of het deel vóór de @,
met het gewone wachtwoord of een app-wachtwoord, zoals SMB (docs/nas-protocollen.md, bug 5 van
6/12). Mislukte pogingen tellen per IP mee in de teller van WebDAV en de NAS-protocollen.

Een geslaagde aanmelding blijft een minuut in het geheugen (per naam en wachtwoord, gehasht), zodat
een printer die bij elke vraag opnieuw inlogt niet telkens argon2 laat rekenen.
"""

from __future__ import annotations

import base64
import hashlib
import time
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppPassword, User
from app.nc.auth import dav_limiter
from app.printserver import config
from app.security import check_password, hash_token

CACHE_S = 60.0
_cache: dict[str, tuple[float, str]] = {}  # sha256(naam, wachtwoord) → (tot, user-id)


def basic(header: str | None) -> tuple[str, str] | None:
    """(naam, wachtwoord) uit "Basic …", of None."""
    if not header or not header[:6].lower() == "basic ":
        return None
    try:
        raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    name, sep, password = raw.partition(":")
    return (name, password) if sep and name else None


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def find_user(session: AsyncSession, name: str) -> User | None:
    """Op e-mailadres, naam (zoals "Jonas") of het deel vóór de @; een naam of deel dat bij meer
    dan één account past, telt niet."""
    name = name.strip()
    if "\\" in name:  # DOMEIN\naam van Windows
        name = name.split("\\", 1)[1]
    if not name:
        return None
    user = await session.scalar(select(User).where(func.lower(User.email) == name.lower()))
    if user is not None or "@" in name:
        return user
    by_name = list(
        await session.scalars(
            select(User).where(func.lower(User.display_name) == name.lower()).limit(2)
        )
    )
    if len(by_name) == 1:
        return by_name[0]
    by_local = list(
        await session.scalars(
            select(User)
            .where(func.lower(User.email).like(f"{_like(name.lower())}@%", escape="\\"))
            .limit(2)
        )
    )
    return by_local[0] if len(by_local) == 1 else None


async def login(session: AsyncSession, name: str, password: str, ip: str) -> config.Who | None:
    """Wie het is, of None (fout, uitgeschakeld, of te veel pogingen vanaf dit IP)."""
    try:
        dav_limiter.refuse(ip)
    except HTTPException:
        return None
    key = hashlib.sha256(f"{name}\0{password}".encode()).hexdigest()
    hit = _cache.get(key)
    if hit is not None and hit[0] > time.monotonic():
        user = await session.get(User, uuid.UUID(hit[1]))
        if user is not None and user.disabled_at is None:
            return await config.who_of(session, user, ip)
    user = await find_user(session, name)
    ok = False
    if user is not None and user.disabled_at is None:
        row = await session.scalar(
            select(AppPassword).where(AppPassword.token_hash == hash_token(password.strip()))
        )
        ok = row is not None and row.user_id == user.id
        if not ok:
            ok = await check_password(user.password_hash, password)
    if not ok or user is None:
        dav_limiter.add(ip)
        return None
    if len(_cache) > 1000:
        _cache.clear()
    _cache[key] = (time.monotonic() + CACHE_S, str(user.id))
    return await config.who_of(session, user, ip)
