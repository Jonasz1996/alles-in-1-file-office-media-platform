"""Het platform als inlogdienst (OpenID Connect) voor andere apps: plugin "sso-apps",
docs/sso-apps.md. Alleen gekoppeld als de plugin aan staat (app/plugins/runtime.py).

Voor de apps (OpenID Connect, authorization code met PKCE):

GET  /api/v1/sso/.well-known/openid-configuration
GET  /api/v1/sso/jwks
GET  /api/v1/sso/authorize    → 302 naar /sso?r=… (de web-app: ingelogd? dan verder)
POST /api/v1/sso/token        (form, client_secret_basic of _post) → {access_token, id_token}
GET  /api/v1/sso/userinfo     (Bearer access_token)

Voor de web-app (ingelogd):

POST /api/v1/sso/request      {r} → {client, allowed}: wat de pagina /sso toont
POST /api/v1/sso/authorize    {r} → {redirect}: de code naar de app

Beheer (Beheer → Plugins → Inloggen bij andere apps):

GET    /api/v1/admin/sso                      → {issuer, discovery, clients}
POST   /api/v1/admin/sso/clients              ClientIn → {client, secret} (geheim één keer)
PUT    /api/v1/admin/sso/clients/{id}         ClientIn → client
POST   /api/v1/admin/sso/clients/{id}/secret  → {client, secret}: een nieuw geheim
DELETE /api/v1/admin/sso/clients/{id}
"""

from __future__ import annotations

import base64
import binascii
import secrets
import time
from typing import Annotated, Any
from urllib.parse import parse_qs, unquote_plus, urlencode, urlsplit

import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import errors, plugins
from app.config import Settings, get_settings
from app.db import Session
from app.security import AdminUser, CurrentUser, client_ip
from app.sso import core

PLUGIN = "sso-apps"
PREFIX = "/api/v1/sso"
REQUEST_MINUTES = 10

router = APIRouter(prefix=PREFIX, tags=["sso"])
admin = APIRouter(prefix="/api/v1/admin/sso", tags=["beheer"])
Conf = Annotated[Settings, Depends(get_settings)]

SCOPES = ("openid", "profile", "email", "groups")


async def issuer(session, request: Request) -> str:
    opts = plugins.options_of(await plugins.read(session), PLUGIN)
    base = str(opts.get("public_url") or "").strip().rstrip("/") or str(request.base_url).rstrip(
        "/"
    )
    return f"{base}{PREFIX}"


def _no_store(resp: JSONResponse) -> JSONResponse:
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp


def _oauth_error(code: str, status: int = 400, description: str = "") -> JSONResponse:
    body = {"error": code}
    if description:
        body["error_description"] = description
    headers = {"WWW-Authenticate": 'Basic realm="sso"'} if status == 401 else None
    return _no_store(JSONResponse(body, status_code=status, headers=headers))


# --- metadata ---


@router.get("/.well-known/openid-configuration")
async def discovery(request: Request, session: Session) -> JSONResponse:
    iss = await issuer(session, request)
    return JSONResponse(
        {
            "issuer": iss,
            "authorization_endpoint": f"{iss}/authorize",
            "token_endpoint": f"{iss}/token",
            "userinfo_endpoint": f"{iss}/userinfo",
            "jwks_uri": f"{iss}/jwks",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": list(SCOPES),
            "claims_supported": [
                "sub",
                "iss",
                "aud",
                "exp",
                "iat",
                "nonce",
                "auth_time",
                "email",
                "email_verified",
                "name",
                "preferred_username",
                "groups",
                "role",
            ],
        }
    )


@router.get("/jwks")
async def keys(session: Session, settings: Conf) -> JSONResponse:
    return JSONResponse(await core.jwks(session, settings))


# --- authorize ---


@router.get("/authorize")
async def authorize_start(request: Request, session: Session, settings: Conf):
    q = request.query_params
    client_id = q.get("client_id", "")
    redirect_uri = q.get("redirect_uri", "")
    client = (await core.clients(session)).get(client_id)
    # Zonder geldige app of adres nooit terugsturen: dat zou een open redirect zijn
    if client is None:
        raise errors.fail(400, "sso_client_unknown", "Deze app is niet bekend bij het platform")
    if not core.redirect_ok(client, redirect_uri):
        raise errors.fail(400, "sso_redirect_bad", "Dit terugkeeradres hoort niet bij de app")
    state = q.get("state")

    def back(error: str) -> RedirectResponse:
        params = {"error": error, **({"state": state} if state else {})}
        return RedirectResponse(_join(redirect_uri, params), status_code=302)

    if q.get("response_type") != "code":
        return back("unsupported_response_type")
    scope = q.get("scope", "openid")
    if "openid" not in scope.split():
        return back("invalid_scope")
    challenge = q.get("code_challenge")
    if challenge and q.get("code_challenge_method", "plain") != "S256":
        return back("invalid_request")
    now = int(time.time())
    req = jwt.encode(
        {
            "typ": "sso_req",
            "cid": client_id,
            "ru": redirect_uri,
            "st": state,
            "no": q.get("nonce"),
            "cc": challenge,
            "sc": scope,
            "iat": now,
            "exp": now + REQUEST_MINUTES * 60,
        },
        settings.secret(),
        algorithm="HS256",
    )
    return RedirectResponse(f"/sso?{urlencode({'r': req})}", status_code=302)


def _join(uri: str, params: dict[str, str]) -> str:
    sep = "&" if urlsplit(uri).query else "?"
    return f"{uri}{sep}{urlencode(params)}"


class RequestIn(BaseModel):
    r: str = Field(max_length=8000)


EXPIRED = "Deze aanvraag is verlopen; probeer opnieuw vanuit de app"
UNKNOWN = "Deze app is niet (meer) bekend bij het platform"


def _read_request(settings: Settings, r: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(r, settings.secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise errors.fail(400, "sso_request_expired", EXPIRED) from None
    if claims.get("typ") != "sso_req":
        raise errors.fail(400, "sso_request_expired", EXPIRED)
    return claims


class RequestOut(BaseModel):
    client: str
    allowed: bool
    redirect_host: str


@router.post("/request")
async def request_info(
    body: RequestIn, user: CurrentUser, session: Session, settings: Conf
) -> RequestOut:
    claims = _read_request(settings, body.r)
    client = (await core.clients(session)).get(claims["cid"])
    if client is None or not core.redirect_ok(client, claims["ru"]):
        raise errors.fail(400, "sso_client_unknown", UNKNOWN)
    return RequestOut(
        client=str(client.get("name") or claims["cid"]),
        allowed=core.user_allowed(client, user),
        redirect_host=urlsplit(claims["ru"]).netloc,
    )


class AuthorizeOut(BaseModel):
    redirect: str


@router.post("/authorize")
async def authorize_finish(
    body: RequestIn, user: CurrentUser, session: Session, settings: Conf
) -> AuthorizeOut:
    claims = _read_request(settings, body.r)
    client = (await core.clients(session)).get(claims["cid"])
    if client is None or not core.redirect_ok(client, claims["ru"]):
        raise errors.fail(400, "sso_client_unknown", UNKNOWN)
    if not core.user_allowed(client, user):
        raise errors.fail(403, "sso_not_allowed", "Je account mag niet inloggen bij deze app")
    code = await core.new_code(
        session,
        {
            "cid": claims["cid"],
            "uid": str(user.id),
            "ru": claims["ru"],
            "no": claims.get("no"),
            "cc": claims.get("cc"),
            "sc": claims.get("sc") or "openid",
            "at": int(time.time()),
        },
    )
    params = {"code": code}
    if claims.get("st"):
        params["state"] = claims["st"]
    return AuthorizeOut(redirect=_join(claims["ru"], params))


# --- token en userinfo ---


def _basic(request: Request) -> tuple[str, str] | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or not value:
        return None
    try:
        raw = base64.b64decode(value.strip(), validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return None
    cid, sep, secret = raw.partition(":")
    if not sep:
        return None
    return unquote_plus(cid), unquote_plus(secret)


@router.post("/token")
async def token(request: Request, session: Session, settings: Conf) -> JSONResponse:
    core.token_limiter.refuse(client_ip(request))
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
    creds = _basic(request) or (form.get("client_id", ""), form.get("client_secret", ""))
    client = await core.client_by_credentials(session, *creds)
    if client is None:
        core.token_limiter.add(client_ip(request))
        return _oauth_error("invalid_client", 401)
    if form.get("grant_type") != "authorization_code":
        return _oauth_error("unsupported_grant_type")
    data = await core.take_code(session, form.get("code", ""))
    if (
        data is None
        or data.get("cid") != client["id"]
        or data.get("ru") != form.get("redirect_uri")
        or not core.pkce_ok(data.get("cc"), form.get("code_verifier"))
    ):
        return _oauth_error("invalid_grant")
    user = await core.user_by_id(session, data["uid"])
    if user is None or not core.user_allowed(client, user):
        return _oauth_error("invalid_grant")
    iss = await issuer(session, request)
    now = int(time.time())
    id_claims = {
        **core.claims_for(user),
        "iss": iss,
        "aud": client["id"],
        "iat": now,
        "exp": now + core.TOKEN_S,
        "auth_time": data.get("at", now),
    }
    if data.get("no"):
        id_claims["nonce"] = data["no"]
    access = await core.sign(
        session,
        settings,
        {
            "typ": "sso_access",
            "iss": iss,
            "sub": str(user.id),
            "aud": client["id"],
            "scope": data.get("sc", "openid"),
            "iat": now,
            "exp": now + core.TOKEN_S,
            "jti": secrets.token_hex(8),
        },
    )
    return _no_store(
        JSONResponse(
            {
                "access_token": access,
                "token_type": "Bearer",
                "expires_in": core.TOKEN_S,
                "id_token": await core.sign(session, settings, {**id_claims, "typ": "id"}),
                "scope": data.get("sc", "openid"),
            }
        )
    )


@router.api_route("/userinfo", methods=["GET", "POST"])
async def userinfo(request: Request, session: Session, settings: Conf) -> JSONResponse:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value:
        return _oauth_error("invalid_token", 401)
    claims = await core.verify(
        session, settings, value.strip(), await issuer(session, request), "sso_access"
    )
    user = await core.user_by_id(session, claims["sub"]) if claims else None
    client = (await core.clients(session)).get(claims["aud"]) if claims else None
    if user is None or client is None or not core.user_allowed(client, user):
        return _oauth_error("invalid_token", 401)
    return _no_store(JSONResponse(core.claims_for(user)))


# --- beheer ---


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    redirect_uris: list[str] = Field(default_factory=list, max_length=10)
    who: core.Who = "users"


class ClientOut(BaseModel):
    id: str
    name: str
    redirect_uris: list[str]
    who: core.Who
    created_at: str


class ClientWithSecret(BaseModel):
    client: ClientOut
    secret: str


class AdminOut(BaseModel):
    issuer: str
    discovery: str
    clients: list[ClientOut]


def _out(cid: str, c: dict[str, Any]) -> ClientOut:
    return ClientOut(
        id=cid,
        name=str(c.get("name") or cid),
        redirect_uris=list(c.get("redirect_uris") or []),
        who=c.get("who") if c.get("who") in ("users", "admins") else "users",
        created_at=str(c.get("created_at") or ""),
    )


def _clean_uris(uris: list[str]) -> list[str]:
    out: list[str] = []
    for uri in uris:
        uri = uri.strip()
        if not uri:
            continue
        parts = urlsplit(uri)
        if (
            parts.scheme not in ("http", "https")
            or not parts.netloc
            or parts.username
            or parts.fragment
        ):
            raise errors.fail(422, "sso_redirect_bad", f"Geen geldig terugkeeradres: {uri}")
        if uri not in out:
            out.append(uri)
    return out


@admin.get("")
async def admin_get(_: AdminUser, request: Request, session: Session) -> AdminOut:
    iss = await issuer(session, request)
    return AdminOut(
        issuer=iss,
        discovery=f"{iss}/.well-known/openid-configuration",
        clients=[_out(k, v) for k, v in sorted((await core.clients(session)).items())],
    )


@admin.post("/clients", status_code=201)
async def admin_create(body: ClientIn, _: AdminUser, session: Session) -> ClientWithSecret:
    all_ = await core.clients(session)
    cid = core.slug(body.name)
    secret = core.new_secret()
    all_[cid] = {
        "name": body.name.strip(),
        "redirect_uris": _clean_uris(body.redirect_uris),
        "who": body.who,
        "secret_hash": core.secret_hash(secret),
        "created_at": plugins.now_iso(),
    }
    await core.save_clients(session, all_)
    return ClientWithSecret(client=_out(cid, all_[cid]), secret=secret)


async def _existing(session, cid: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    all_ = await core.clients(session)
    if cid not in all_:
        raise errors.fail(404, "sso_client_unknown", "Deze app bestaat niet")
    return all_, all_[cid]


@admin.put("/clients/{cid}")
async def admin_change(cid: str, body: ClientIn, _: AdminUser, session: Session) -> ClientOut:
    all_, c = await _existing(session, cid)
    c.update(
        name=body.name.strip(),
        redirect_uris=_clean_uris(body.redirect_uris),
        who=body.who,
    )
    all_[cid] = c
    await core.save_clients(session, all_)
    return _out(cid, c)


@admin.post("/clients/{cid}/secret")
async def admin_secret(cid: str, _: AdminUser, session: Session) -> ClientWithSecret:
    all_, c = await _existing(session, cid)
    secret = core.new_secret()
    c["secret_hash"] = core.secret_hash(secret)
    all_[cid] = c
    await core.save_clients(session, all_)
    return ClientWithSecret(client=_out(cid, c), secret=secret)


@admin.delete("/clients/{cid}", status_code=204)
async def admin_delete(cid: str, _: AdminUser, session: Session) -> None:
    all_, _c = await _existing(session, cid)
    del all_[cid]
    await core.save_clients(session, all_)
