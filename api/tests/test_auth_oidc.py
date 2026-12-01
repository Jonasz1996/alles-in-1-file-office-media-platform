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

ADMIN_PASSWORD = "lang-genoeg-123"  # conftest.ADMIN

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


async def sso(client, provider, start="/api/v1/auth/oidc/start", **claims):
    """Start en callback zoals de browser; geeft de redirect van de callback terug."""
    r = await client.get(start)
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


async def link(client, provider, headers, password=ADMIN_PASSWORD, **claims):
    """Koppelen vanuit Account: bevestigen met het wachtwoord, dan langs de provider."""
    r = await client.post("/api/v1/auth/oidc/link", json={"password": password}, headers=headers)
    assert r.status_code == 200, r.text
    return await sso(client, provider, start=r.json()["url"], **claims)


async def test_oidc_koppelt_nooit_vanzelf(client, admin, provider):
    """Een SSO-login met het adres van een bestaand account koppelt niets en maakt niets aan,
    ook niet met create_users: koppelen doet de gebruiker zelf."""
    headers, tokens = admin
    await configure(client, headers, create_users=True)
    email = tokens["user"]["email"]
    for verified in (True, False):
        r = await sso(client, provider, sub="u1", email=email.upper(), email_verified=verified)
        assert sso_code(r) == ("sso_not_linked" if verified else "sso_email")
        assert r.cookies.get("platform_refresh") is None
    users = (await client.get("/api/v1/users", headers=headers)).json()
    assert len(users) == 1
    state = (await client.get("/api/v1/auth/oidc/link", headers=headers)).json()
    assert state["linked"] is False and state["own_password"] is True
    # Gewoon inloggen werkt nog
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text


async def test_oidc_koppelen_vanuit_account(client, admin, provider):
    headers, tokens = admin
    await configure(client, headers)
    email = tokens["user"]["email"]

    # Zonder het juiste wachtwoord geen koppeling
    r = await client.post("/api/v1/auth/oidc/link", json={"password": "fout"}, headers=headers)
    assert r.status_code == 400
    assert (await client.post("/api/v1/auth/oidc/link", json={"password": "x"})).status_code == 401

    r = await link(client, provider, headers, sub="u1", email="ander@adres.be")
    assert r.headers["location"] == "/account?sso=sso_linked"
    assert r.cookies.get("platform_refresh") is None  # al ingelogd: geen nieuwe tokens
    assert (await client.get("/api/v1/auth/oidc/link", headers=headers)).json()["linked"]

    # Nu logt u1 in als dit account, welk adres Authentik ook geeft
    r = await sso(client, provider, sub="u1", email="iets@anders.be", email_verified=False)
    assert sso_code(r) is None and await who(client, r) == email

    # Een ander account kan u1 niet overnemen
    r = await client.post(
        "/api/v1/users",
        json={"email": "tweede@example.be", "display_name": "Twee", "password": "lang-genoeg-456",
              "role": "user"},
        headers=headers,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    login = await client.post(
        "/api/v1/auth/login", json={"email": "tweede@example.be", "password": "lang-genoeg-456"}
    )
    other = {"Authorization": f"Bearer {login.json()['access_token']}"}
    r = await link(client, provider, other, password="lang-genoeg-456", sub="u1")
    assert r.headers["location"] == "/account?sso=sso_taken"

    # Ontkoppelen: daarna logt u1 niet meer in
    r = await client.delete("/api/v1/auth/oidc/link", headers=headers)
    assert r.status_code == 204
    r = await sso(client, provider, sub="u1", email=email, email_verified=True)
    assert sso_code(r) == "sso_not_linked"


async def test_oidc_account_zonder_eigen_wachtwoord(client, admin, provider):
    """Een account dat SSO aanmaakte, stelt zelf een wachtwoord in zonder het huidige: gewoon
    inloggen werkt dan ook. Ontkoppelen kan pas daarna."""
    headers, _ = admin
    await configure(client, headers, create_users=True, trust_email=True)
    r = await sso(client, provider, sub="n1", email="nieuw@example.be")
    token = r.cookies.get("platform_refresh")
    got = await client.post("/api/v1/auth/refresh", json={"refresh_token": token})
    mine = {"Authorization": f"Bearer {got.json()['access_token']}"}
    state = (await client.get("/api/v1/auth/oidc/link", headers=mine)).json()
    assert state == {"enabled": True, "label": "Authentik", "linked": True, "own_password": False}
    assert (await client.delete("/api/v1/auth/oidc/link", headers=mine)).status_code == 409

    r = await client.post(
        "/api/v1/auth/password",
        json={"current_password": "", "new_password": "mijn-eigen-wachtwoord"},
        headers=mine,
    )
    assert r.status_code == 204, r.text
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "nieuw@example.be", "password": "mijn-eigen-wachtwoord"},
    )
    assert r.status_code == 200, r.text
    mine = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get("/api/v1/auth/oidc/link", headers=mine)).json()["own_password"]
    # Vanaf nu vraagt een wijziging weer het huidige wachtwoord
    r = await client.post(
        "/api/v1/auth/password",
        json={"current_password": "", "new_password": "nog-een-wachtwoord"},
        headers=mine,
    )
    assert r.status_code == 400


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


# --- de client-apps (docs/fase-11/sso-apps.md) ---


def _pair() -> tuple[str, str]:
    import base64
    import hashlib
    import secrets

    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


async def app_sso(client, provider, params: dict, **claims):
    r = await client.get("/api/v1/auth/oidc/start", params=params)
    assert r.status_code == 302
    location = r.headers["location"]
    if not location.startswith("https://auth.example/"):
        return r
    query = parse_qs(urlsplit(location).query)
    provider["nonce"] = query["nonce"][0]
    provider["claims"] = claims
    return await client.get(
        "/api/v1/auth/oidc/callback", params={"code": "de-code", "state": query["state"][0]}
    )


async def test_oidc_app_android(client, admin, provider):
    headers, tokens = admin
    await configure(client, headers)
    email = tokens["user"]["email"]
    verifier, challenge = _pair()
    params = {"app": "android", "challenge": challenge, "state": "app-state-123"}
    # Nog niet gekoppeld: de app hoort waarom (en krijgt geen code)
    r = await app_sso(client, provider, params, sub="u1", email=email, email_verified=True)
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert query["error"] == ["sso_not_linked"] and "code" not in query
    await link(client, provider, headers, sub="u1")
    r = await app_sso(client, provider, params, sub="u1", email=email, email_verified=True)
    assert r.status_code == 302
    target = r.headers["location"]
    assert target.startswith("platform://auth?")
    query = parse_qs(urlsplit(target).query)
    assert query["state"] == ["app-state-123"]
    # Geen cookie voor de browser: de tokens gaan alleen naar de app
    assert r.cookies.get("platform_refresh") is None
    code = query["code"][0]

    # Een andere verifier (een app die de terugkeer onderschept): geweigerd, en de code is op
    other, _ = _pair()
    bad = await client.post("/api/v1/auth/oidc/app-token", json={"code": code, "verifier": other})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "sso_app"
    again = await client.post(
        "/api/v1/auth/oidc/app-token", json={"code": code, "verifier": verifier}
    )
    assert again.status_code == 400

    # Opnieuw, nu goed: tokens zoals /auth/login
    r = await app_sso(client, provider, params, sub="u1", email=email, email_verified=True)
    code = parse_qs(urlsplit(r.headers["location"]).query)["code"][0]
    got = await client.post(
        "/api/v1/auth/oidc/app-token",
        json={"code": code, "verifier": verifier, "device": "Android-app"},
    )
    assert got.status_code == 200, got.text
    assert got.json()["user"]["email"] == email and got.json()["refresh_token"]


async def test_oidc_app_desktop_en_fouten(client, admin, provider):
    headers, _ = admin
    await configure(client, headers)
    _, challenge = _pair()
    params = {"app": "desktop", "challenge": challenge, "state": "desk-state", "port": "51234"}
    # Een fout bij de provider gaat ook terug naar de app, met de reden
    r = await app_sso(client, provider, params, sub="x", email="nieuw@example.be")
    target = r.headers["location"]
    assert target.startswith("http://127.0.0.1:51234/auth?")
    assert parse_qs(urlsplit(target).query)["error"] == ["sso_email"]

    # Ongeldige app-parameters: geen vrij adres, geen rare poort
    for bad in (
        {**params, "app": "ios"},
        {**params, "port": "80"},
        {**params, "challenge": "kort"},
        {"app": "android", "challenge": challenge, "state": "a b"},
    ):
        r = await client.get("/api/v1/auth/oidc/start", params=bad)
        assert sso_code(r) == "sso_failed", bad


def test_app_code_werkt_op_elke_node():
    """De app-code is ondertekend (geen geheugen nodig): een andere node met hetzelfde geheim
    neemt hem aan; verlopen, vervalst of een tweede keer in hetzelfde proces niet."""
    import base64
    import hashlib
    import uuid
    from types import SimpleNamespace

    conf = SimpleNamespace(secret=lambda: "x" * 40)
    verifier = "v" * 43
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    user = uuid.uuid4()
    code = auth_oidc.new_app_code(conf, user, challenge, "Authentik")
    auth_oidc._used_codes.clear()  # een andere node: niets in het geheugen
    assert auth_oidc.take_app_code(conf, code, verifier) == (user, "Authentik")
    with pytest.raises(auth_oidc.OidcError):
        auth_oidc.take_app_code(conf, code, verifier)  # eenmalig
    other = SimpleNamespace(secret=lambda: "y" * 40)
    with pytest.raises(auth_oidc.OidcError):
        auth_oidc.take_app_code(other, auth_oidc.new_app_code(conf, user, challenge, "A"), verifier)
    old = jwt.encode(
        {"typ": "oidc-app", "sub": str(user), "c": challenge, "l": "A", "jti": "j",
         "exp": int(time.time()) - 1},
        "x" * 40,
        algorithm="HS256",
    )  # fmt: skip
    with pytest.raises(auth_oidc.OidcError):
        auth_oidc.take_app_code(conf, old, verifier)
    # Het state-token van de website is geen app-code
    state = jwt.encode({"typ": "oidc", "sub": str(user), "c": challenge, "l": "A", "jti": "k",
                        "exp": int(time.time()) + 60}, "x" * 40, algorithm="HS256")  # fmt: skip
    with pytest.raises(auth_oidc.OidcError):
        auth_oidc.take_app_code(conf, state, verifier)


async def test_app_code_raden_loopt_tegen_de_limiet(client):
    """Codes raden bij /app-token telt mee met de inloglimiet per IP: na 10 pogingen 429."""
    body = {"code": "geen.echte.code", "verifier": "v" * 43, "device": "test"}
    for _ in range(10):
        r = await client.post("/api/v1/auth/oidc/app-token", json=body)
        assert r.status_code == 400, r.text
    r = await client.post("/api/v1/auth/oidc/app-token", json=body)
    assert r.status_code == 429
    assert "retry-after" in r.headers


async def test_oidc_komt_in_het_beveiligingslog(client, admin, provider):
    headers, _ = admin
    await configure(client, headers)
    await link(client, provider, headers, sub="u1")
    r = await sso(client, provider, sub="u1")
    assert sso_code(r) is None
    r = await sso(client, provider, sub="u2", email="vreemd@example.be", email_verified=True)
    assert sso_code(r) == "sso_unknown"

    r = await client.get(
        "/api/v1/admin/security/events", params={"kind": "sso_login"}, headers=headers
    )
    (ok,) = r.json()["events"]
    assert ok["user_name"] == "Jonas" and ok["detail"] == "Authentik" and ok["ip"]
    r = await client.get(
        "/api/v1/admin/security/events", params={"kind": "login_failed"}, headers=headers
    )
    (bad,) = r.json()["events"]
    assert bad["detail"] == "sso: sso_unknown" and bad["user_id"] is None
    # Nooit het token of de code in het log
    assert "de-code" not in r.text
