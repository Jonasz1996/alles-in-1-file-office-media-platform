"""Wie mag wat via de NAS-protocollen (Beheer → NAS-toegang), en inloggen.

De rechten staan in setting "nas_access": {"users": {"<user-id>": {"sftp": "write", ...}}}.
Per gebruiker en per protocol: geen rij of "off" = geen toegang, "read" = alleen lezen,
"write" = lezen en schrijven. Standaard heeft niemand toegang.

Inloggen gaat met het e-mailadres (of het id) en een app-wachtwoord, zoals WebDAV
(app/nc/auth.py); het gewone wachtwoord werkt niet (2FA). Mislukte pogingen tellen per IP mee in
dezelfde teller als WebDAV.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppPassword, Setting, User
from app.nc.auth import dav_limiter, matches
from app.security import hash_token

KEY = "nas_access"
Level = Literal["off", "read", "write"]
LEVELS: tuple[Level, ...] = ("off", "read", "write")
PROTOCOLS = ("sftp", "ftp", "nfs", "smb")


async def load(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    users = value.get("users")
    value["users"] = dict(users) if isinstance(users, dict) else {}
    return value


def level(value: dict[str, Any], user_id: uuid.UUID, protocol: str) -> Level:
    row = value["users"].get(str(user_id))
    got = row.get(protocol) if isinstance(row, dict) else None
    return got if got in LEVELS else "off"


async def set_level(
    session: AsyncSession, user_id: uuid.UUID, protocol: str, new: Level
) -> dict[str, Any]:
    value = await load(session)
    users = value["users"]
    row = dict(users.get(str(user_id)) or {})
    if new == "off":
        row.pop(protocol, None)
    else:
        row[protocol] = new
    if row:
        users[str(user_id)] = row
    else:
        users.pop(str(user_id), None)
    value["users"] = users
    stored = await session.get(Setting, KEY)
    if stored is None:
        session.add(Setting(key=KEY, value=value))
    else:
        stored.value = dict(value)
    await session.commit()
    return value


async def login(
    session: AsyncSession, name: str, password: str, ip: str, protocol: str
) -> tuple[User, Level] | None:
    """De gebruiker en zijn recht voor dit protocol, of None (fout wachtwoord, geen toegang,
    uitgeschakeld, of te veel pogingen vanaf dit IP)."""
    try:
        dav_limiter.refuse(ip)
    except HTTPException:
        return None
    row = await session.scalar(
        select(AppPassword).where(AppPassword.token_hash == hash_token(password.strip()))
    )
    user = await session.get(User, row.user_id) if row is not None else None
    if row is None or user is None or not matches(user, name) or user.disabled_at is not None:
        dav_limiter.add(ip)
        return None
    if user.role == "guest" or user.root_id is None:
        return None
    got = level(await load(session), user.id, protocol)
    if got == "off":
        return None
    return user, got
