"""Inloggen via Authentik (OIDC): de hele weg met een nagebootste provider (eigen RSA-sleutel),
zodat de controle van het id_token echt draait."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.routers import auth_oidc

pytestmark = pytest.mark.anyio

ISSUER = "https://auth.example/application/o/platform/"
CLIENT = "platform-client"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks() -> dict:
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}


META = {
    "issuer": ISSUER,
    "authorization_endpoint": "https://auth.example/application/o/authorize/",
    "token_endpoint": "https://auth.example/application/o/token/",
    "jwks_uri": "https://auth.example/application/o/platform/jwks/",
}


@pytest.fixture
def provider(monkeypatch):
    """discover en exchange nagebootst; next_claims bepaalt het volgende id_token."""
    state: dict = {"claims": {}, "key": KEY, "nonce": None}

    async def discover(issuer, client=None):
        assert issuer == ISSUER
        return META, jwks()

    async def exchange(meta, conf, secret, code, verifier, redirect):
        assert code == "de-code" and secret == "geheim" and verifier
        assert redirect == "http://test/api/v1/auth/oidc/callback"
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT,
            "iat": now,
            "exp": now + 300,
            "nonce": state["nonce"],
            **state["claims"],
        }
        token = jwt.encode(claims, state["key"], algorithm="RS256", headers={"kid": "k1"})
        return {"id_token": token}

    monkeypatch.setattr(auth_oidc, "discover", discover)
    monkeypatch.setattr(auth_oidc, "exchange", exchange)
    return state


async def configure(client, headers, **extra):
    body = {"issuer": ISSUER, "client_id": CLIENT, "secret": "geheim", "keep_secret": False}
    r = await client.put("/api/v1/admin/oidc", json={**body, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def sso(client, provider, **claims):
    """Start en callback zoals de browser; geeft de redirect van de callback terug."""
    r = await client.get("/api/v1/auth/oidc/start")
    assert r.status_code == 302
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"] and query["client_id"] == [CLIENT]
    provider["nonce"] = query["nonce"][0]
    provider["claims"] = claims
    return await client.get(
        "/api/v1/auth/oidc/callback", params={"code": "de-code", "state": query["state"][0]}
    )


def sso_code(r) -> str | None:
    assert r.status_code == 302
    query = parse_qs(urlsplit(r.headers["location"]).query)
    return query.get("sso", [None])[0]


async def who(client, r) -> str:
    """Wie is ingelogd met de refresh-cookie uit deze redirect?"""
    token = r.cookies.get("platform_refresh")
    assert token, "geen refresh-cookie"
    got = await client.post("/api/v1/auth/refresh", json={"refresh_token": token})
    assert got.status_code == 200, got.text
    return got.json()["user"]["email"]


async def test_oidc_uit_en_instellen(client, admin, provider):
    headers, _ = admin
    assert (await client.get("/api/v1/auth/oidc")).json() == {
        "enabled": False,
        "label": "Authentik",
    }
    assert sso_code(await client.get("/api/v1/auth/oidc/start")) == "sso_off"
    conf = await configure(client, headers)
    assert conf["has_secret"] and conf["redirect_uri"] == "http://test/api/v1/auth/oidc/callback"
    assert "secret" not in conf
    assert (await client.get("/api/v1/auth/oidc")).json()["enabled"] is True
    # Alleen een beheerder
    r = await client.get("/api/v1/admin/oidc")
    assert r.status_code == 401
    r = await client.put(
        "/api/v1/admin/oidc", json={"issuer": "ftp://x", "client_id": "a"}, headers=headers
    )
    assert r.status_code == 422


async def test_oidc_inloggen_en_koppelen(client, admin, provider):
    headers, tokens = admin
    await configure(client, headers)
    email = tokens["user"]["email"]

    # Geverifieerd e-mailadres van een bestaand account: ingelogd en gekoppeld
    r = await sso(client, provider, sub="u1", email=email, email_verified=True)
    assert sso_code(r) is None and r.headers["location"] == "/"
    assert await who(client, r) == email

    # Daarna telt alleen sub: een ander e-mailadres in Authentik geeft hetzelfde account
    r = await sso(client, provider, sub="u1", email="iets@anders.be", email_verified=False)
    assert await who(client, r) == email

    # Een ander sub met hetzelfde adres: dat account hangt al aan u1
    r = await sso(client, provider, sub="u2", email=email, email_verified=True)
    assert sso_code(r) == "sso_unknown"


async def test_oidc_weigert(client, admin, provider):
    headers, _ = admin
    await configure(client, headers, group="platform")
    ok = {"sub": "x", "email": "nieuw@example.be", "email_verified": True, "groups": ["platform"]}

    assert sso_code(await sso(client, provider, **{**ok, "email_verified": False})) == "sso_email"
    assert sso_code(await sso(client, provider, **{**ok, "groups": ["anders"]})) == "sso_group"
    assert sso_code(await sso(client, provider, **ok)) == "sso_unknown"  # geen account

    # Een token met een andere sleutel, of een andere nonce: geweigerd
    provider["key"] = OTHER
    assert sso_code(await sso(client, provider, **ok)) == "sso_failed"
    provider["key"] = KEY
    r = await client.get("/api/v1/auth/oidc/start")
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    provider["nonce"], provider["claims"] = "verkeerd", ok
    r = await client.get("/api/v1/auth/oidc/callback", params={"code": "de-code", "state": state})
    assert sso_code(r) == "sso_failed"

    # Een state die niet bij de cookie hoort
    await client.get("/api/v1/auth/oidc/start")
    r = await client.get("/api/v1/auth/oidc/callback", params={"code": "de-code", "state": "x"})
    assert sso_code(r) == "sso_expired"


async def test_oidc_maakt_een_gebruiker_aan(client, admin, provider):
    headers, _ = admin
    await configure(client, headers, create_users=True, trust_email=True)
    r = await sso(client, provider, sub="n1", email="Nieuw@Example.be", name="Nieuw")
    assert sso_code(r) is None
    assert await who(client, r) == "nieuw@example.be"
    users = (await client.get("/api/v1/users", headers=headers)).json()
    made = [u for u in users if u["email"] == "nieuw@example.be"]
    assert made and made[0]["role"] == "user" and made[0]["display_name"] == "Nieuw"
