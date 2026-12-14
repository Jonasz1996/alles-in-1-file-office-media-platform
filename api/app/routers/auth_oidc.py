"""Inloggen via Authentik (of een andere OpenID Connect-provider), naast de eigen accounts.

Instellingen in de tabel setting, rij `auth_oidc` (geen migratie):

    {"issuer", "client_id", "secret": <versleuteld, zoals de sleutel van Vertalen>, "label",
     "create_users", "trust_email", "group", "redirect_base"}

De koppeling provider-gebruiker (het `sub` van de provider) staat in de rij `auth_oidc_links`
als {sub: user_id}; alleen sub telt, zodat een ander e-mailadres in Authentik geen ander account
geeft. SSO komt erbij en vervangt niets: inloggen met wachtwoord (en 2FA) blijft altijd werken.

- Een bestaand account koppelen gebeurt altijd expliciet: de gebruiker logt gewoon in, kiest bij
  Account "Koppelen", bevestigt met zijn wachtwoord (en 2FA-code) en logt dan bij de provider in.
  Een SSO-login met het e-mailadres van een bestaand, niet-gekoppeld account geeft sso_not_linked
  en koppelt of maakt niets.
- Met create_users maakt een eerste login een gewone gebruiker (geen beheerder) aan, alleen als
  er nog geen account met dat (geverifieerde, of met trust_email) adres is. Dat account kan zelf
  een wachtwoord instellen zonder het huidige te kennen (auth.NO_OWN_PASSWORD).

GET    /api/v1/auth/oidc/link     (ingelogd) -> {enabled, label, linked, own_password}
POST   /api/v1/auth/oidc/link     (ingelogd) {password, code?} -> {url}: naar de provider
DELETE /api/v1/auth/oidc/link     (ingelogd) -> ontkoppelen (niet zonder eigen wachtwoord)

GET  /api/v1/auth/oidc            -> {enabled, label} (voor het inlogscherm, zonder login)
GET  /api/v1/auth/oidc/start      -> 302 naar de provider (authorization code met PKCE)
GET  /api/v1/auth/oidc/callback   -> 302 naar / (ingelogd: de refresh-cookie staat) of naar
                                     /?sso=<code> met de reden
GET  /api/v1/admin/oidc           (beheerder) -> de instellingen zonder geheim, met redirect_uri
PUT  /api/v1/admin/oidc           (beheerder) -> opslaan; met een issuer moet de discovery lukken

De client-apps (docs/fase-11/sso-apps.md) gebruiken dezelfde start en callback met
?app=android|desktop&challenge=<S256 van de app>&state=<van de app>[&port=<loopback, desktop>].
De callback geeft dan geen cookie maar een eenmalige, ondertekende app-code (60 s) terug aan de app
(platform://auth?code=…&state=… of http://127.0.0.1:<port>/auth?…), en de app wisselt die in:

POST /api/v1/auth/oidc/app-token  {code, verifier, device} -> Tokens (zoals /auth/login)

De state, de nonce en de PKCE-verifier staan in een ondertekende cookie (10 minuten, alleen
voor /api/v1/auth/oidc). Het id_token wordt nagekeken: handtekening (JWKS van de provider, of
HS256 met het client-geheim), iss, aud, exp en nonce. Een fout bij de callback zegt alleen een
code in de URL, nooit wat de provider antwoordde.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
import time
import uuid
from typing import Annotated, Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import errors, securitylog
from app.config import Settings, get_settings
from app.db import Session
from app.media.providers.secrets import seal, unseal
from app.models import Setting, User
from app.routers.auth import (
    Tokens,
    create_user,
    end_attempt,
    has_own_password,
    issue_tokens,
    mark_no_own_password,
    second_factor,
    start_attempt,
)
from app.security import AdminUser, LoggedInUser, check_password, client_ip, login_limiter
from app.useragent import device_label

log = logging.getLogger("platform.oidc")

router = APIRouter(tags=["auth"])
Config = Annotated[Settings, Depends(get_settings)]

SETTING = "auth_oidc"
LINKS = "auth_oidc_links"
SECRET = "oidc.secret"
COOKIE = "platform_oidc"
COOKIE_PATH = "/api/v1/auth/oidc"
STATE_S = 600
CACHE_S = 3600
TIMEOUT = httpx.Timeout(15.0, connect=5.0)
ALGORITHMS = ("RS256", "RS384", "RS512", "ES256", "ES384", "PS256", "HS256")
CALLBACK = "/api/v1/auth/oidc/callback"
ACCOUNT = "/account"

# Codes in /?sso=… (de web-app zegt er een zin bij)
FAILED = "sso_failed"  # de provider of het token klopt niet
UNKNOWN = "sso_unknown"  # geen account bij dit e-mailadres (en niet automatisch aanmaken)
NOT_LINKED = "sso_not_linked"  # er is een account met dit adres: eerst zelf koppelen
TAKEN = "sso_taken"  # (koppelen) dit account bij de provider hangt al aan een ander account
LINKED = "sso_linked"  # (koppelen) gelukt
NOT_VERIFIED = "sso_email"  # geen (geverifieerd) e-mailadres van de provider
GROUP = "sso_group"  # niet in de groep die mag
DISABLED = "sso_disabled"  # het account is geblokkeerd
EXPIRED = "sso_expired"  # de cookie met de state is weg of te oud
OFF = "sso_off"

# discovery en JWKS per issuer: (tijd, metadata, jwks)
_cache: dict[str, tuple[float, dict, dict]] = {}


class OidcError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- instellingen ---


async def _raw(session, key: str = SETTING) -> dict[str, Any]:
    row = await session.get(Setting, key)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _put(session, key: str, value: dict) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value


def _enabled(conf: dict) -> bool:
    return bool(conf.get("issuer") and conf.get("client_id"))


def redirect_uri(conf: dict, request: Request) -> str:
    base = (conf.get("redirect_base") or str(request.base_url)).rstrip("/")
    return f"{base}{CALLBACK}"


def _valid_url(url: str, *, https_only: bool = False) -> bool:
    parts = urlsplit(url)
    schemes = ("https",) if https_only else ("http", "https")
    return parts.scheme in schemes and bool(parts.netloc) and not parts.username


# --- de provider ---


async def discover(issuer: str, client: httpx.AsyncClient | None = None) -> tuple[dict, dict]:
    """De metadata (/.well-known/openid-configuration) en de JWKS, een uur bewaard."""
    hit = _cache.get(issuer)
    if hit and time.monotonic() - hit[0] < CACHE_S:
        return hit[1], hit[2]
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        resp = await client.get(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
        resp.raise_for_status()
        meta = resp.json()
        if not isinstance(meta, dict):
            raise OidcError(FAILED)
        # De issuer van de provider moet die van de instellingen zijn (met of zonder / achteraan)
        if str(meta.get("issuer", "")).rstrip("/") != issuer.rstrip("/"):
            raise OidcError(FAILED)
        for key in ("authorization_endpoint", "token_endpoint"):
            if not _valid_url(str(meta.get(key, ""))):
                raise OidcError(FAILED)
        jwks: dict = {"keys": []}
        if meta.get("jwks_uri"):
            got = await client.get(str(meta["jwks_uri"]))
            got.raise_for_status()
            jwks = got.json() if isinstance(got.json(), dict) else {"keys": []}
    except (httpx.HTTPError, ValueError):
        raise OidcError(FAILED) from None
    finally:
        if own:
            await client.aclose()
    _cache[issuer] = (time.monotonic(), meta, jwks)
    return meta, jwks


def verify_id_token(
    token: str, meta: dict, jwks: dict, client_id: str, secret: str | None, nonce: str
) -> dict:
    """De claims van het id_token, na alle controles; anders OidcError(FAILED)."""
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        if alg not in ALGORITHMS:
            raise OidcError(FAILED)
        if alg == "HS256":
            if not secret:
                raise OidcError(FAILED)
            key: Any = secret
        else:
            keys = jwt.PyJWKSet.from_dict(jwks).keys
            kid = header.get("kid")
            match = [k for k in keys if kid is None or k.key_id == kid]
            if not match:
                raise OidcError(FAILED)
            key = match[0].key
        claims = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience=client_id,
            issuer=meta["issuer"],
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=60,
        )
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise OidcError(FAILED) from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OidcError(FAILED)
    return claims


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


def _state_cookie(
    settings: Settings,
    state: str,
    nonce: str,
    verifier: str,
    app: dict | None = None,
    link: str | None = None,
) -> str:
    now = int(time.time())
    body = {"typ": "oidc", "s": state, "n": nonce, "v": verifier, "iat": now, "exp": now + STATE_S}
    if app is not None:
        body["app"] = app
    if link is not None:
        body["link"] = link
    return jwt.encode(body, settings.secret(), algorithm="HS256")


# --- koppelen vanuit Account ------------------------------------------------------------------

LINK_S = 120


def new_link_ticket(settings: Settings, user: User) -> str:
    """Kort geldig bewijs dat deze gebruiker net met wachtwoord (en 2FA) koppelen bevestigde. De
    browser neemt het mee naar /start (een navigatie, dus zonder Authorization-header)."""
    now = int(time.time())
    body = {"typ": "oidc-link", "sub": str(user.id), "iat": now, "exp": now + LINK_S}
    return jwt.encode(body, settings.secret(), algorithm="HS256")


def read_link_ticket(settings: Settings, ticket: str) -> str:
    try:
        body = jwt.decode(ticket, settings.secret(), algorithms=["HS256"])
        if body.get("typ") != "oidc-link":
            raise OidcError(EXPIRED)
        return str(uuid.UUID(str(body["sub"])))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise OidcError(EXPIRED) from None


def links_of(links: dict, user_id: uuid.UUID) -> list[str]:
    return [sub for sub, uid in links.items() if str(uid) == str(user_id)]


def _check_group(conf: dict, claims: dict) -> None:
    group = (conf.get("group") or "").strip()
    if group:
        groups = claims.get("groups")
        if not isinstance(groups, list) or group not in [str(g) for g in groups]:
            raise OidcError(GROUP)


async def link_user(session, conf: dict, claims: dict, user_id: str) -> User:
    """Koppelen na een expliciete bevestiging: sub aan dit account (een vorige koppeling van dit
    account vervalt). Een sub van een ander account blijft van dat account."""
    _check_group(conf, claims)
    user = await session.get(User, uuid.UUID(user_id))
    if user is None or user.disabled_at is not None:
        raise OidcError(DISABLED)
    sub = str(claims["sub"])
    links = await _raw(session, LINKS)
    if sub in links and str(links[sub]) != str(user.id):
        raise OidcError(TAKEN)
    for old in links_of(links, user.id):
        links.pop(old, None)
    links[sub] = str(user.id)
    await _put(session, LINKS, links)
    return user


# --- de client-apps ---------------------------------------------------------------------------

APPS = ("android", "desktop")
APP_CODE_S = 60
APP_BAD = "sso_app"  # app-code onbekend, verlopen of de verifier klopt niet
_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")
# De app-code is een ondertekend token (HS256 met het geheim van het platform, 60 s): elke node
# van het cluster kan hem nakijken, ook na een failover tussen callback en inwisselen. Eenmalig
# gebruik houdt dit proces bij (jti -> geldig tot); na een failover kan een code dus nog één keer
# op de andere node, maar alleen met de PKCE-verifier van de app, binnen dezelfde 60 s.
_used_codes: dict[str, float] = {}


def parse_app(params) -> dict | None:
    """De app uit ?app=&challenge=&state=&port= van /start, of None (de website). Een vrij
    terugkeer-adres kan niet: het platform kiest het zelf (eigen scheme of loopback)."""
    app = params.get("app")
    if app is None:
        return None
    challenge = str(params.get("challenge") or "")
    state = str(params.get("state") or "")
    if app not in APPS or len(challenge) != 43 or not _B64URL.match(challenge):
        raise OidcError(FAILED)
    if not (8 <= len(state) <= 100) or not _B64URL.match(state):
        raise OidcError(FAILED)
    out = {"a": app, "c": challenge, "s": state}
    if app == "desktop":
        try:
            port = int(str(params.get("port") or ""))
        except ValueError:
            raise OidcError(FAILED) from None
        if not 1024 <= port <= 65535:
            raise OidcError(FAILED)
        out["p"] = port
    return out


def app_target(app: dict, code: str | None = None, error: str | None = None) -> str:
    """Waar de browser na de callback heen gaat: terug naar de app."""
    query = urlencode(
        {k: v for k, v in (("code", code), ("error", error), ("state", app["s"])) if v}
    )
    if app["a"] == "android":
        return f"platform://auth?{query}"
    return f"http://127.0.0.1:{int(app['p'])}/auth?{query}"


def _to_app(app: dict, code: str | None = None, error: str | None = None) -> RedirectResponse:
    resp = RedirectResponse(app_target(app, code, error), status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.delete_cookie(COOKIE, path=COOKIE_PATH)
    return resp


def new_app_code(settings: Settings, user_id: uuid.UUID, challenge: str, label: str) -> str:
    now = int(time.time())
    body = {
        "typ": "oidc-app",
        "sub": str(user_id),
        "c": challenge,
        "l": label,
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "exp": now + APP_CODE_S,
    }
    return jwt.encode(body, settings.secret(), algorithm="HS256")


def take_app_code(settings: Settings, code: str, verifier: str) -> tuple[uuid.UUID, str]:
    """(user_id, label) bij een geldige code en verifier; de code werkt maar één keer (ook een
    poging met een verkeerde verifier maakt hem op)."""
    try:
        body = jwt.decode(code, settings.secret(), algorithms=["HS256"])
        if body.get("typ") != "oidc-app":
            raise OidcError(APP_BAD)
        jti, user_id = str(body["jti"]), uuid.UUID(str(body["sub"]))
        challenge, label = str(body["c"]), str(body["l"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise OidcError(APP_BAD) from None
    now = time.time()
    for key in [k for k, until in _used_codes.items() if until < now]:
        _used_codes.pop(key, None)
    if jti in _used_codes:
        raise OidcError(APP_BAD)
    _used_codes[jti] = float(body.get("exp", now + APP_CODE_S))
    digest = hashlib.sha256(verifier.encode()).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    if not secrets.compare_digest(expected, challenge):
        raise OidcError(APP_BAD)
    return user_id, label


def _read_state(settings: Settings, cookie: str | None) -> dict:
    if not cookie:
        raise OidcError(EXPIRED)
    try:
        body = jwt.decode(cookie, settings.secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise OidcError(EXPIRED) from None
    if body.get("typ") != "oidc":
        raise OidcError(EXPIRED)
    return body


# --- wie is het? ---


async def find_user(session, settings: Settings, conf: dict, claims: dict) -> User:
    """Het account bij deze claims: via de koppeling (sub), anders aanmaken als dat mag en er
    nog geen account met dat e-mailadres is. Een bestaand account koppelt nooit vanzelf."""
    _check_group(conf, claims)
    sub = str(claims["sub"])
    links = await _raw(session, LINKS)
    if sub in links:
        try:
            user = await session.get(User, uuid.UUID(str(links[sub])))
        except ValueError:
            user = None
        if user is not None:
            return user
    email = claims.get("email")
    verified = claims.get("email_verified") is True or bool(conf.get("trust_email"))
    if not isinstance(email, str) or "@" not in email or not verified:
        raise OidcError(NOT_VERIFIED)
    email = email.strip().lower()[:320]
    existing = await session.scalar(select(User.id).where(func.lower(User.email) == email))
    if existing is not None:
        # Zelfde adres als een bestaand account: dat koppelt de gebruiker zelf, vanuit Account
        raise OidcError(NOT_LINKED)
    if not conf.get("create_users"):
        raise OidcError(UNKNOWN)
    name = str(claims.get("name") or claims.get("preferred_username") or email)[:200]
    # Een wachtwoord dat niemand kent; de gebruiker stelt er zelf een in bij Account (zonder het
    # huidige), zodat gewoon inloggen ook voor dit account werkt
    user = await create_user(
        session, email, name, secrets.token_urlsafe(32), "user", settings.default_quota_bytes
    )
    await mark_no_own_password(session, user)
    log.warning("Inloggen via %s: nieuw account %s", conf.get("label") or "OIDC", user.id)
    links[sub] = str(user.id)
    await _put(session, LINKS, links)
    return user


# --- de routes ---


class OidcStatus(BaseModel):
    enabled: bool
    label: str


@router.get("/api/v1/auth/oidc")
async def status(session: Session) -> OidcStatus:
    conf = await _raw(session)
    return OidcStatus(enabled=_enabled(conf), label=str(conf.get("label") or "Authentik"))


def _back(code: str | None = None, page: str = "/") -> RedirectResponse:
    target = page if code is None else f"{page}?{urlencode({'sso': code})}"
    resp = RedirectResponse(target, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@router.get("/api/v1/auth/oidc/start")
async def start(request: Request, session: Session, settings: Config) -> Response:
    conf = await _raw(session)
    if not _enabled(conf):
        return _back(OFF)
    try:
        meta, _jwks = await discover(conf["issuer"])
    except OidcError as e:
        return _back(e.code)
    link: str | None = None
    if request.query_params.get("link") is not None:
        try:
            link = read_link_ticket(settings, str(request.query_params["link"]))
        except OidcError as e:
            return _back(e.code, ACCOUNT)
    try:
        app = None if link is not None else parse_app(request.query_params)
    except OidcError as e:
        return _back(e.code)
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier, challenge = _pkce()
    query = urlencode(
        {
            "response_type": "code",
            "client_id": conf["client_id"],
            "redirect_uri": redirect_uri(conf, request),
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    endpoint = str(meta["authorization_endpoint"])
    resp = RedirectResponse(f"{endpoint}{'&' if '?' in endpoint else '?'}{query}", 302)
    resp.headers["Cache-Control"] = "no-store"
    resp.set_cookie(
        COOKIE,
        _state_cookie(settings, state, nonce, verifier, app, link),
        max_age=STATE_S,
        httponly=True,
        secure=settings.secure_cookies or request.url.scheme == "https",
        samesite="lax",  # de terugweg van de provider is een navigatie van een andere site
        path=COOKIE_PATH,
    )
    return resp


async def exchange(
    meta: dict, conf: dict, secret: str | None, code: str, verifier: str, redirect: str
) -> dict:
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect,
        "code_verifier": verifier,
        "client_id": conf["client_id"],
    }
    auth = (conf["client_id"], secret) if secret else None
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.post(str(meta["token_endpoint"]), data=data, auth=auth)
        if resp.status_code != 200:
            raise OidcError(FAILED)
        body = resp.json()
    except (httpx.HTTPError, ValueError):
        raise OidcError(FAILED) from None
    if not isinstance(body, dict) or not isinstance(body.get("id_token"), str):
        raise OidcError(FAILED)
    return body


@router.get("/api/v1/auth/oidc/callback")
async def callback(request: Request, session: Session, settings: Config) -> Response:
    login_limiter.check(client_ip(request))
    params = request.query_params
    app: dict | None = None
    link: str | None = None
    try:
        state = _read_state(settings, request.cookies.get(COOKIE))
        app = state.get("app") if isinstance(state.get("app"), dict) else None
        link = str(state["link"]) if state.get("link") else None
        if not secrets.compare_digest(str(params.get("state", "")), str(state["s"])):
            raise OidcError(EXPIRED)
        if params.get("error") or not params.get("code"):
            raise OidcError(FAILED)
        conf = await _raw(session)
        if not _enabled(conf):
            raise OidcError(OFF)
        secret = unseal(settings, SECRET, conf.get("secret"))
        meta, jwks = await discover(conf["issuer"])
        tokens = await exchange(
            meta, conf, secret, params["code"], state["v"], redirect_uri(conf, request)
        )
        claims = verify_id_token(
            tokens["id_token"], meta, jwks, conf["client_id"], secret, state["n"]
        )
        if link is not None:
            user = await link_user(session, conf, claims, link)
        else:
            user = await find_user(session, settings, conf, claims)
        if user.disabled_at is not None:
            raise OidcError(DISABLED)
    except OidcError as e:
        await session.rollback()
        log.info("inloggen via OIDC: %s", e.code)
        if e.code not in (OFF, EXPIRED):  # zonder geldige state: geen echte poging
            await securitylog.record(
                session, "login_failed", ip=client_ip(request), detail=f"sso: {e.code}"
            )
        if app is not None:
            return _to_app(app, error=e.code)
        resp = _back(e.code, ACCOUNT if link is not None else "/")
        resp.delete_cookie(COOKIE, path=COOKIE_PATH)
        return resp
    label = str(conf.get("label") or "Authentik")[:40]
    if link is not None:
        # Gekoppeld; de gebruiker was al ingelogd, er komen geen nieuwe tokens
        await session.commit()
        await securitylog.record(
            session, "sso_linked", user_id=user.id, email=user.email, ip=client_ip(request),
            detail=label,
        )  # fmt: skip
        resp = _back(LINKED, ACCOUNT)
        resp.delete_cookie(COOKIE, path=COOKIE_PATH)
        return resp
    if app is not None:
        # Een app: een eenmalige code terug naar de app (die wisselt hem in met haar verifier)
        await session.commit()
        return _to_app(app, code=new_app_code(settings, user.id, app["c"], label))
    resp = _back()
    resp.delete_cookie(COOKIE, path=COOKIE_PATH)
    device = f"{device_label(request.headers.get('user-agent'))} ({label})"[:200]
    # issue_tokens zet de refresh-cookie op resp; de web-app logt in met /auth/refresh
    await issue_tokens(session, settings, request, resp, user, device)
    await securitylog.record(
        session, "sso_login", user_id=user.id, email=user.email, ip=client_ip(request), detail=label
    )
    return resp


class AppTokenIn(BaseModel):
    code: str = Field(min_length=10, max_length=1000)
    verifier: str = Field(min_length=43, max_length=128)
    device: str = Field(default="", max_length=200)


@router.post("/api/v1/auth/oidc/app-token")
async def app_token(
    body: AppTokenIn, request: Request, response: Response, session: Session, settings: Config
) -> Tokens:
    """De app-code van de callback inwisselen voor tokens (client-apps, PKCE met de app)."""
    login_limiter.check(client_ip(request))
    try:
        user_id, label = take_app_code(settings, body.code, body.verifier)
    except OidcError:
        raise errors.fail(400, APP_BAD, "De code is ongeldig of verlopen; log opnieuw in") from None
    user = await session.get(User, user_id)
    if user is None or user.disabled_at is not None:
        raise errors.fail(400, APP_BAD, "De code is ongeldig of verlopen; log opnieuw in")
    device = (body.device.strip() or device_label(request.headers.get("user-agent")))[:150]
    tokens = await issue_tokens(
        session, settings, request, response, user, f"{device} ({label})"[:200]
    )
    await securitylog.record(
        session,
        "sso_login",
        user_id=user.id,
        email=user.email,
        ip=client_ip(request),
        detail=f"{label}, app",
    )
    return tokens


class LinkState(BaseModel):
    enabled: bool
    label: str
    linked: bool
    own_password: bool


class LinkIn(BaseModel):
    password: str = Field(default="", max_length=200)
    code: str | None = Field(default=None, max_length=32)


class LinkStart(BaseModel):
    url: str


@router.get("/api/v1/auth/oidc/link", tags=["account"])
async def link_state(user: LoggedInUser, session: Session) -> LinkState:
    conf = await _raw(session)
    return LinkState(
        enabled=_enabled(conf),
        label=str(conf.get("label") or "Authentik"),
        linked=bool(links_of(await _raw(session, LINKS), user.id)),
        own_password=await has_own_password(session, user),
    )


@router.post("/api/v1/auth/oidc/link", tags=["account"])
async def link_start(
    body: LinkIn, request: Request, user: LoggedInUser, session: Session, settings: Config
) -> LinkStart:
    """Koppelen bevestigen met het wachtwoord (en de 2FA-code als die aan staat). Geeft het adres
    waar de browser heen gaat; na de provider komt hij terug op /account?sso=sso_linked. Een
    fout telt mee voor dezelfde blokkade als bij 2FA."""
    if not _enabled(await _raw(session)):
        raise errors.fail(409, OFF, "Inloggen via een provider staat uit")
    if user.totp_secret is not None:
        if not body.code:
            raise errors.fail(400, "totp_required", "Vul ook de code uit je authenticator-app in")
        if not await second_factor(session, user, request, body.code, body.password):
            raise errors.fail(400, "bad_password_or_code", "Wachtwoord of code klopt niet")
    elif await has_own_password(session, user):
        failures = await start_attempt(session, user, "pogingen")
        ok = await check_password(user.password_hash, body.password)
        await end_attempt(session, user, request, ok, failures, "Fout wachtwoord bij koppelen")
        if not ok:
            raise errors.fail(400, "wrong_current_password", "Je huidige wachtwoord klopt niet")
    else:
        # Zonder eigen wachtwoord is het account er een van SSO, dus al gekoppeld
        raise errors.fail(409, "sso_need_password", "Stel eerst een eigen wachtwoord in")
    ticket = new_link_ticket(settings, user)
    return LinkStart(url=f"/api/v1/auth/oidc/start?{urlencode({'link': ticket})}")


@router.delete("/api/v1/auth/oidc/link", tags=["account"], status_code=204)
async def unlink(request: Request, user: LoggedInUser, session: Session) -> None:
    """Ontkoppelen. Niet zonder eigen wachtwoord: dan kon je niet meer inloggen."""
    if not await has_own_password(session, user):
        raise errors.fail(409, "sso_need_password", "Stel eerst een eigen wachtwoord in")
    links = await _raw(session, LINKS)
    gone = links_of(links, user.id)
    if not gone:
        return
    for sub in gone:
        links.pop(sub, None)
    await _put(session, LINKS, links)
    await session.commit()
    await securitylog.record(
        session, "sso_unlinked", user_id=user.id, email=user.email, ip=client_ip(request)
    )


class OidcConfigOut(BaseModel):
    enabled: bool
    issuer: str
    client_id: str
    has_secret: bool
    label: str
    create_users: bool
    trust_email: bool
    group: str
    redirect_base: str
    redirect_uri: str


class OidcConfigIn(BaseModel):
    issuer: str = Field(default="", max_length=2000)
    client_id: str = Field(default="", max_length=500)
    secret: str = Field(default="", max_length=2000)
    keep_secret: bool = True
    label: str = Field(default="Authentik", max_length=40)
    create_users: bool = False
    trust_email: bool = False
    group: str = Field(default="", max_length=200)
    redirect_base: str = Field(default="", max_length=2000)


def _out(conf: dict, request: Request) -> OidcConfigOut:
    return OidcConfigOut(
        enabled=_enabled(conf),
        issuer=str(conf.get("issuer") or ""),
        client_id=str(conf.get("client_id") or ""),
        has_secret=bool(conf.get("secret")),
        label=str(conf.get("label") or "Authentik"),
        create_users=bool(conf.get("create_users")),
        trust_email=bool(conf.get("trust_email")),
        group=str(conf.get("group") or ""),
        redirect_base=str(conf.get("redirect_base") or ""),
        redirect_uri=redirect_uri(conf, request),
    )


@router.get("/api/v1/admin/oidc", tags=["beheer"])
async def get_config(request: Request, _: AdminUser, session: Session) -> OidcConfigOut:
    return _out(await _raw(session), request)


@router.put("/api/v1/admin/oidc", tags=["beheer"])
async def put_config(
    body: OidcConfigIn, request: Request, _: AdminUser, session: Session, settings: Config
) -> OidcConfigOut:
    old = await _raw(session)
    issuer = body.issuer.strip()
    base = body.redirect_base.strip().rstrip("/")
    if issuer and not _valid_url(issuer):
        raise errors.fail(422, "invalid_input", "Het adres van de provider klopt niet")
    if base and not _valid_url(base):
        raise errors.fail(422, "invalid_input", "Het adres van het platform klopt niet")
    if issuer and not body.client_id.strip():
        raise errors.fail(422, "invalid_input", "Vul het client-ID in")
    value: dict[str, Any] = {
        "issuer": issuer or None,
        "client_id": body.client_id.strip() or None,
        "label": body.label.strip() or "Authentik",
        "create_users": body.create_users,
        "trust_email": body.trust_email,
        "group": body.group.strip() or None,
        "redirect_base": base or None,
        "secret": old.get("secret")
        if body.keep_secret
        else (seal(settings, SECRET, body.secret) if body.secret else None),
    }
    if issuer:
        _cache.pop(issuer, None)
        try:
            await discover(issuer)
        except OidcError:
            raise errors.fail(
                503, "sso_unreachable", "De provider is niet bereikbaar of de issuer klopt niet"
            ) from None
    await _put(session, SETTING, value)
    await session.commit()
    return _out(value, request)
