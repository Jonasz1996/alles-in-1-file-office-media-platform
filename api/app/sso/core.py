"""De bouwstenen van de plugin "sso-apps" (zie app/sso/__init__.py en docs/sso-apps.md)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
import uuid
from typing import Any, Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.media.providers.secrets import seal, unseal
from app.models import Setting, User
from app.security import RateLimiter, hash_token

CLIENTS = "sso_clients"
KEY = "sso_key"
CODES = "sso_codes"

Who = Literal["users", "admins"]

# Hoe lang een code en een access_token gelden
CODE_S = 60
TOKEN_S = 600
# Zoveel openstaande codes samen (de oudste gaan eerst weg)
CODES_MAX = 500

# Foute app-geheimen bij /token per IP
token_limiter = RateLimiter(limit=20, window_seconds=300)


def now_s() -> int:
    return int(time.time())


async def _get(session: AsyncSession, key: str, *, lock: bool = False) -> dict[str, Any]:
    stmt = select(Setting).where(Setting.key == key).execution_options(populate_existing=True)
    if lock:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _put(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value  # een nieuw dict: SQLAlchemy ziet de wijziging


# --- apps (clients) ---


def secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "app"
    return f"{base}-{secrets.token_hex(3)}"


async def clients(session: AsyncSession) -> dict[str, dict[str, Any]]:
    value = await _get(session, CLIENTS)
    got = value.get("clients")
    return (
        {k: dict(v) for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}
    )


async def save_clients(session: AsyncSession, value: dict[str, dict[str, Any]]) -> None:
    await _put(session, CLIENTS, {"clients": value})
    await session.commit()


async def client_by_credentials(
    session: AsyncSession, client_id: str, secret: str
) -> dict[str, Any] | None:
    client = (await clients(session)).get(client_id)
    if client is None or not secret:
        return None
    if not hmac.compare_digest(str(client.get("secret_hash", "")), secret_hash(secret)):
        return None
    return {**client, "id": client_id}


def redirect_ok(client: dict[str, Any], uri: str) -> bool:
    """Exact gelijk aan een van de ingestelde adressen (geen jokers, geen prefix)."""
    return uri in (client.get("redirect_uris") or [])


def user_allowed(client: dict[str, Any], user: User) -> bool:
    if user.disabled_at is not None or user.role == "guest":
        return False
    return client.get("who", "users") != "admins" or user.role == "admin"


# --- de sleutel ---

_keys: dict[str, Any] = {}


async def signing_key(session: AsyncSession, settings: Settings) -> tuple[str, Any]:
    """(kid, private key). Eén sleutel voor het hele platform, de eerste keer gemaakt; in het
    cluster maakt de eerste node hem en lezen de andere dezelfde rij."""
    value = await _get(session, KEY)
    if not value:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        value = {"kid": secrets.token_hex(8), "private": seal(settings, KEY, pem)}
        try:
            session.add(Setting(key=KEY, value=value))
            await session.commit()
        except IntegrityError:  # een andere node was net eerder
            await session.rollback()
            value = await _get(session, KEY)
    kid = str(value["kid"])
    if kid not in _keys:
        pem = unseal(settings, KEY, value.get("private"))
        if pem is None:
            raise RuntimeError("sso: de sleutel is niet te ontsleutelen (ander app-geheim?)")
        _keys[kid] = serialization.load_pem_private_key(pem.encode(), password=None)
    return kid, _keys[kid]


def _b64(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


async def jwks(session: AsyncSession, settings: Settings) -> dict[str, Any]:
    kid, key = await signing_key(session, settings)
    pub = key.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": kid,
                "n": _b64(pub.n),
                "e": _b64(pub.e),
            }
        ]
    }


async def sign(session: AsyncSession, settings: Settings, claims: dict[str, Any]) -> str:
    kid, key = await signing_key(session, settings)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


async def verify(
    session: AsyncSession, settings: Settings, token: str, issuer: str, typ: str
) -> dict[str, Any] | None:
    _, key = await signing_key(session, settings)
    try:
        claims = jwt.decode(
            token,
            key.public_key(),
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_aud": False},
        )
    except jwt.PyJWTError:
        return None
    return claims if claims.get("typ") == typ else None


# --- wie je bent, voor de app ---


def groups(user: User) -> list[str]:
    return ["platform-admins", "platform-users"] if user.role == "admin" else ["platform-users"]


def claims_for(user: User) -> dict[str, Any]:
    return {
        "sub": str(user.id),
        "email": user.email,
        "email_verified": True,
        "name": user.display_name,
        "preferred_username": user.email,
        "groups": groups(user),
        "role": user.role,
    }


# --- codes ---


async def new_code(session: AsyncSession, data: dict[str, Any]) -> str:
    code = secrets.token_urlsafe(32)
    value = await _get(session, CODES, lock=True)
    now = now_s()
    live = {k: v for k, v in value.items() if isinstance(v, dict) and v.get("exp", 0) > now}
    if len(live) >= CODES_MAX:
        for k in sorted(live, key=lambda k: live[k]["exp"])[: len(live) - CODES_MAX + 1]:
            del live[k]
    live[hash_token(code)] = {**data, "exp": now + CODE_S}
    await _put(session, CODES, live)
    await session.commit()
    return code


async def take_code(session: AsyncSession, code: str) -> dict[str, Any] | None:
    """De gegevens van een code, en die code meteen weg (eenmalig, ook in het cluster)."""
    value = await _get(session, CODES, lock=True)
    got = value.pop(hash_token(code), None)
    if got is None:
        await session.rollback()
        return None
    await _put(session, CODES, value)
    await session.commit()
    return got if isinstance(got, dict) and got.get("exp", 0) > now_s() else None


def pkce_ok(challenge: str | None, verifier: str | None) -> bool:
    if not challenge:
        return True
    if not verifier:
        return False
    digest = hashlib.sha256(verifier.encode()).digest()
    want = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return hmac.compare_digest(want, challenge)


async def user_by_id(session: AsyncSession, user_id: str) -> User | None:
    try:
        return await session.get(User, uuid.UUID(user_id))
    except ValueError:
        return None
