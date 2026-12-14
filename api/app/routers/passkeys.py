"""Passkeys: wachtwoordloos inloggen met WebAuthn (BACKLOG punt 8; app/webauthn.py).

Beheren (ingelogd):
GET    /api/v1/auth/passkeys                       → [PasskeyOut]
POST   /api/v1/auth/passkeys/options      → CreateOptions (voor credentials.create)
POST   /api/v1/auth/passkeys                       → PasskeyOut (201)
DELETE /api/v1/auth/passkeys/{id}                  → 204

Inloggen (zonder account vooraf: de passkey zegt wie je bent):
POST   /api/v1/auth/passkey/options                → GetOptions (voor navigator.credentials.get)
POST   /api/v1/auth/passkey/login                  → Tokens, zoals /auth/login

Een passkey vraagt altijd om verificatie op het toestel (vingerafdruk, gezicht of pincode), en
telt dus als wachtwoord en tweede factor samen. Passkeys werken alleen via https (of op
localhost): de browser weigert ze op een gewoon LAN-adres met http.

Fouten: 400 passkey_invalid (de browser stuurde iets wat niet klopt; details in de log), 401
passkey_unknown (geen passkey van dit platform), 403 account_disabled, 404 not_found, 409
passkey_exists, 429 te vaak.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app import errors, notify, securitylog
from app import webauthn as wa
from app.config import Settings, get_settings
from app.db import Session
from app.models import Passkey, User
from app.routers.auth import Tokens, issue_tokens
from app.security import ACCOUNT_DISABLED, CurrentUser, client_ip, login_limiter
from app.useragent import device_label

log = logging.getLogger("platform.auth")
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
MAX_PER_USER = 20
INVALID = "De passkey kon niet worden gecontroleerd. Probeer het opnieuw."
Settings_ = Annotated[Settings, Depends(get_settings)]


class PasskeyOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None


class CreateOptions(BaseModel):
    state: str
    # Wat de web-app (na base64url → ArrayBuffer) aan navigator.credentials.create geeft
    public_key: dict[str, Any]


class GetOptions(BaseModel):
    state: str
    public_key: dict[str, Any]


class NewPasskey(BaseModel):
    state: str = Field(max_length=1000)
    name: str = Field(default="", max_length=100)
    client_data_json: str = Field(max_length=4096)
    attestation_object: str = Field(max_length=16384)


class PasskeyLogin(BaseModel):
    state: str = Field(max_length=1000)
    id: str = Field(max_length=1400)
    client_data_json: str = Field(max_length=4096)
    authenticator_data: str = Field(max_length=4096)
    signature: str = Field(max_length=2048)
    user_handle: str | None = Field(default=None, max_length=200)
    device: str = Field(default="", max_length=200)


def rp_id(request: Request) -> str:
    """De rp-id is de hostnaam waarop de web-app draait (zoals de browser hem ziet)."""
    host = request.url.hostname
    if not host:
        raise errors.fail(400, "passkey_invalid", INVALID)
    return host


def _out(p: Passkey) -> PasskeyOut:
    return PasskeyOut(id=p.id, name=p.name, created_at=p.created_at, last_used_at=p.last_used_at)


@router.get("/passkeys", response_model=list[PasskeyOut])
async def passkeys(user: CurrentUser, session: Session) -> list[PasskeyOut]:
    rows = await session.scalars(
        select(Passkey).where(Passkey.user_id == user.id).order_by(Passkey.created_at)
    )
    return [_out(p) for p in rows]


@router.post("/passkeys/options", response_model=CreateOptions)
async def create_options(
    request: Request, user: CurrentUser, session: Session, settings: Settings_
) -> CreateOptions:
    challenge, state = wa.new_state(settings.secret(), "create", str(user.id))
    existing = await session.scalars(
        select(Passkey.credential_id).where(Passkey.user_id == user.id)
    )
    return CreateOptions(
        state=state,
        public_key={
            "challenge": challenge,
            "rp": {"id": rp_id(request), "name": "Platform"},
            "user": {
                "id": wa.b64url(user.id.bytes),
                "name": user.email,
                "displayName": user.display_name,
            },
            "pubKeyCredParams": [{"type": "public-key", "alg": a} for a in wa.ALGS],
            "timeout": wa.STATE_TTL * 1000,
            "attestation": "none",
            "authenticatorSelection": {
                "residentKey": "required",
                "requireResidentKey": True,
                "userVerification": "required",
            },
            "excludeCredentials": [
                {"type": "public-key", "id": wa.b64url(c)} for c in existing.all()
            ],
        },
    )


@router.post("/passkeys", response_model=PasskeyOut, status_code=201)
async def add_passkey(
    body: NewPasskey, request: Request, user: CurrentUser, session: Session, settings: Settings_
) -> PasskeyOut:
    user_id = user.id
    try:
        challenge = wa.open_state(settings.secret(), body.state, "create", str(user_id))
        cred = wa.verify_registration(
            wa.unb64url(body.client_data_json),
            wa.unb64url(body.attestation_object),
            challenge,
            rp_id(request),
        )
    except wa.WebAuthnError as exc:
        log.info("passkey toevoegen geweigerd voor %s: %s", user_id, exc)
        raise errors.fail(400, "passkey_invalid", INVALID) from exc
    count = await session.scalar(
        select(func.count()).select_from(Passkey).where(Passkey.user_id == user_id)
    )
    if (count or 0) >= MAX_PER_USER:
        raise errors.fail(409, "passkey_limit", f"Hoogstens {MAX_PER_USER} passkeys per account")
    if await session.scalar(select(Passkey.id).where(Passkey.credential_id == cred.credential_id)):
        raise errors.fail(409, "passkey_exists", "Deze passkey staat er al")
    name = body.name.strip() or device_label(request.headers.get("user-agent"))
    row = Passkey(
        user_id=user_id,
        credential_id=cred.credential_id,
        public_key=cred.public_key,
        alg=cred.alg,
        sign_count=cred.sign_count,
        name=name[:100],
        created_at=datetime.now(UTC),
    )
    session.add(row)
    await session.commit()
    await securitylog.record(
        session, "passkey_added", user_id=user_id, ip=client_ip(request), detail=row.name
    )
    return _out(row)


@router.delete("/passkeys/{passkey_id}", status_code=204)
async def remove_passkey(
    passkey_id: uuid.UUID, request: Request, user: CurrentUser, session: Session
) -> Response:
    user_id = user.id
    name = await session.scalar(
        select(Passkey.name).where(Passkey.id == passkey_id, Passkey.user_id == user_id)
    )
    if name is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    await session.execute(delete(Passkey).where(Passkey.id == passkey_id))
    await session.commit()
    await securitylog.record(
        session, "passkey_removed", user_id=user_id, ip=client_ip(request), detail=name
    )
    return Response(status_code=204)


@router.post("/passkey/options", response_model=GetOptions)
async def get_options(request: Request, settings: Settings_) -> GetOptions:
    login_limiter.check(client_ip(request))
    challenge, state = wa.new_state(settings.secret(), "get")
    return GetOptions(
        state=state,
        public_key={
            "challenge": challenge,
            "rpId": rp_id(request),
            "timeout": wa.STATE_TTL * 1000,
            "userVerification": "required",
            # Leeg: de browser toont de passkeys die hij voor dit adres heeft
            "allowCredentials": [],
        },
    )


@router.post("/passkey/login")
async def passkey_login(
    body: PasskeyLogin,
    request: Request,
    response: Response,
    session: Session,
    settings: Settings_,
) -> Tokens:
    ip = client_ip(request)
    login_limiter.check(ip)
    try:
        challenge = wa.open_state(settings.secret(), body.state, "get")
        credential_id = wa.unb64url(body.id)
    except wa.WebAuthnError as exc:
        log.info("passkey-login geweigerd: %s", exc)
        raise errors.fail(400, "passkey_invalid", INVALID) from exc
    key = await session.scalar(select(Passkey).where(Passkey.credential_id == credential_id))
    if key is None:
        await securitylog.record(session, "login_failed", ip=ip, detail="onbekende passkey")
        raise errors.fail(401, "passkey_unknown", "Deze passkey hoort niet bij dit platform")
    user = await session.get(User, key.user_id)
    if user is None:
        raise errors.fail(401, "passkey_unknown", "Deze passkey hoort niet bij dit platform")
    if body.user_handle is not None:
        try:
            handle_ok = wa.unb64url(body.user_handle) == user.id.bytes
        except wa.WebAuthnError:
            handle_ok = False
        if not handle_ok:
            raise errors.fail(400, "passkey_invalid", INVALID)
    try:
        count = wa.verify_assertion(
            client_data=wa.unb64url(body.client_data_json),
            authenticator_data=wa.unb64url(body.authenticator_data),
            signature=wa.unb64url(body.signature),
            challenge=challenge,
            rp_id=rp_id(request),
            alg=key.alg,
            public_key=key.public_key,
            stored_count=key.sign_count,
        )
    except wa.WebAuthnError as exc:
        log.info("passkey-login geweigerd voor %s: %s", user.id, exc)
        await session.commit()
        await securitylog.record(
            session, "login_failed", user_id=user.id, email=user.email, ip=ip, detail="passkey"
        )
        raise errors.fail(400, "passkey_invalid", INVALID) from exc
    if user.disabled_at is not None:
        raise errors.fail(403, "account_disabled", ACCOUNT_DISABLED)
    key.sign_count = count
    key.last_used_at = datetime.now(UTC)
    device = body.device.strip() or device_label(request.headers.get("user-agent"))
    user_id, email = user.id, user.email
    tokens = await issue_tokens(session, settings, request, response, user, device)
    await notify.new_device(session, user_id, device, ip)
    await securitylog.record(
        session, "login_ok", user_id=user_id, email=email, ip=ip, detail=device
    )
    return tokens
