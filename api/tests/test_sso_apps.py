"""Plugin "sso-apps" (docs/sso-apps.md): het platform als OpenID Connect-provider voor andere
apps, zoals Home Assistant (knop "Inloggen met platform")."""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest

from app.main import app
from app.plugins import runtime

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/sso"
SSO = "/api/v1/sso"
HA = "https://ha.example/auth/platform_sso/callback"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
async def on(client, admin, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/sso-apps/enable", headers=headers)
    assert r.status_code == 200, r.text
    return headers


async def new_client(client, headers, **extra):
    body = {"name": "Home Assistant", "redirect_uris": [HA], **extra}
    r = await client.post(f"{ADMIN}/clients", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["client"]["id"], r.json()["secret"]


def pkce() -> tuple[str, str]:
    verifier = "v" * 50
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


async def get_code(client, headers, cid, challenge, nonce="n1") -> str:
    r = await client.get(
        f"{SSO}/authorize",
        params={
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": HA,
            "scope": "openid profile email",
            "state": "s1",
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert r.status_code == 302, r.text
    loc = urlsplit(r.headers["location"])
    assert loc.path == "/sso"
    req = parse_qs(loc.query)["r"][0]
    info = await client.post(f"{SSO}/request", json={"r": req}, headers=headers)
    assert info.json() == {
        "client": "Home Assistant",
        "allowed": True,
        "redirect_host": "ha.example",
    }
    r = await client.post(f"{SSO}/authorize", json={"r": req}, headers=headers)
    assert r.status_code == 200, r.text
    back = urlsplit(r.json()["redirect"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == HA
    q = parse_qs(back.query)
    assert q["state"] == ["s1"]
    return q["code"][0]


async def test_uit_is_404(client, admin, rt):
    headers, _ = admin
    assert (await client.get(f"{SSO}/.well-known/openid-configuration")).status_code == 404
    assert (await client.get(ADMIN, headers=headers)).status_code == 404


async def test_heel_de_login(client, on):
    cid, secret = await new_client(client, on)
    meta = (await client.get(f"{SSO}/.well-known/openid-configuration")).json()
    assert meta["issuer"] == "http://test/api/v1/sso"
    assert meta["token_endpoint"] == "http://test/api/v1/sso/token"
    keys = (await client.get(f"{SSO}/jwks")).json()

    verifier, challenge = pkce()
    code = await get_code(client, on, cid, challenge)
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": HA}

    # Zonder verifier, of met een fout geheim: niets (en de code blijft niet bruikbaar voor de
    # tweede poging met het verkeerde geheim)
    r = await client.post(f"{SSO}/token", data=form, auth=(cid, "fout"))
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"
    r = await client.post(
        f"{SSO}/token", data={**form, "code_verifier": verifier}, auth=(cid, secret)
    )
    assert r.status_code == 200, r.text
    tokens = r.json()
    assert r.headers["cache-control"] == "no-store"

    key = jwt.PyJWK(keys["keys"][0]).key
    claims = jwt.decode(
        tokens["id_token"], key, algorithms=["RS256"], audience=cid, issuer=meta["issuer"]
    )
    assert claims["email"] == "jonas@example.nl" and claims["nonce"] == "n1"
    assert claims["groups"] == ["platform-admins", "platform-users"]

    info = await client.get(
        f"{SSO}/userinfo", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert info.status_code == 200 and info.json()["name"] == "Jonas"
    # Het id_token is geen access_token
    bad = await client.get(
        f"{SSO}/userinfo", headers={"Authorization": f"Bearer {tokens['id_token']}"}
    )
    assert bad.status_code == 401

    # Eenmalig
    r = await client.post(
        f"{SSO}/token", data={**form, "code_verifier": verifier}, auth=(cid, secret)
    )
    assert r.json()["error"] == "invalid_grant"


async def test_pkce_en_adres_moeten_kloppen(client, on):
    cid, secret = await new_client(client, on)
    verifier, challenge = pkce()
    code = await get_code(client, on, cid, challenge)
    r = await client.post(
        f"{SSO}/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": HA,
            "code_verifier": "x" * 50,
            "client_id": cid,
            "client_secret": secret,
        },
    )
    assert r.json()["error"] == "invalid_grant"


async def test_onbekend_adres_geen_redirect(client, on):
    cid, _ = await new_client(client, on)
    r = await client.get(
        f"{SSO}/authorize",
        params={"response_type": "code", "client_id": cid, "redirect_uri": "https://boos.example/"},
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "sso_redirect_bad"
    r = await client.get(f"{SSO}/authorize", params={"client_id": "nee", "redirect_uri": HA})
    assert r.status_code == 400
    # Een fout na een geldig adres gaat wel terug naar de app
    r = await client.get(
        f"{SSO}/authorize",
        params={"response_type": "token", "client_id": cid, "redirect_uri": HA, "state": "x"},
    )
    assert r.status_code == 302
    assert r.headers["location"] == f"{HA}?error=unsupported_response_type&state=x"


async def test_alleen_beheerders(client, on):
    cid, _ = await new_client(client, on, who="admins")
    r = await client.post(
        "/api/v1/users",
        json={"email": "ines@example.nl", "display_name": "Ines", "password": "lang-genoeg-123"},
        headers=on,
    )
    assert r.status_code == 201, r.text
    login = await client.post(
        "/api/v1/auth/login", json={"email": "ines@example.nl", "password": "lang-genoeg-123"}
    )
    ines = {"Authorization": f"Bearer {login.json()['access_token']}"}
    _, challenge = pkce()
    r = await client.get(
        f"{SSO}/authorize",
        params={
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": HA,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    req = parse_qs(urlsplit(r.headers["location"]).query)["r"][0]
    assert (await client.post(f"{SSO}/request", json={"r": req}, headers=ines)).json()[
        "allowed"
    ] is False
    r = await client.post(f"{SSO}/authorize", json={"r": req}, headers=ines)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sso_not_allowed"


async def test_beheer(client, on):
    cid, secret = await new_client(client, on)
    got = (await client.get(ADMIN, headers=on)).json()
    assert got["discovery"] == "http://test/api/v1/sso/.well-known/openid-configuration"
    [c] = got["clients"]
    assert c["id"] == cid and c["redirect_uris"] == [HA] and "secret_hash" not in json.dumps(got)

    r = await client.post(f"{ADMIN}/clients/{cid}/secret", headers=on)
    assert r.json()["secret"] != secret
    body = {"name": "HA", "redirect_uris": ["javascript:alert(1)"]}
    r = await client.put(f"{ADMIN}/clients/{cid}", json=body, headers=on)
    assert r.status_code == 422
    body = {"name": "HA", "redirect_uris": [HA, HA], "who": "admins"}
    r = await client.put(f"{ADMIN}/clients/{cid}", json=body, headers=on)
    assert r.json()["redirect_uris"] == [HA] and r.json()["who"] == "admins"

    # Het publieke adres uit de instellingen
    r = await client.put(
        "/api/v1/admin/plugins/sso-apps/options",
        json={"values": {"public_url": "https://media.example/"}},
        headers=on,
    )
    assert r.status_code == 200, r.text
    meta = (await client.get(f"{SSO}/.well-known/openid-configuration")).json()
    assert meta["issuer"] == "https://media.example/api/v1/sso"

    assert (await client.delete(f"{ADMIN}/clients/{cid}", headers=on)).status_code == 204
    assert (await client.get(ADMIN, headers=on)).json()["clients"] == []
