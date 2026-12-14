"""Passkeys (BACKLOG punt 8; app/webauthn.py en routers/passkeys.py), met een passkey in
software (tests/webauthn_soft.py)."""

from __future__ import annotations

import pytest

from app import webauthn as wa
from app.security import login_limiter
from tests.webauthn_soft import SoftKey, cbor

pytestmark = pytest.mark.anyio
HOST = "http://localhost"
MINE = f"{HOST}/api/v1/auth/passkeys"
LOGIN = f"{HOST}/api/v1/auth/passkey"


async def register(client, headers, key: SoftKey, name: str = "Telefoon") -> dict:
    opts = (await client.post(f"{MINE}/options", headers=headers)).json()
    pk = opts["public_key"]
    assert (
        pk["rp"]["id"] == "localhost"
        and pk["authenticatorSelection"]["userVerification"] == "required"
    )
    key.user_handle = wa.unb64url(pk["user"]["id"])
    made = key.create(pk["challenge"])
    r = await client.post(
        MINE,
        json={
            "state": opts["state"],
            "name": name,
            "client_data_json": made["clientDataJSON"],
            "attestation_object": made["attestationObject"],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def sign_in(client, key: SoftKey, **kw):
    login_limiter.reset()
    opts = (await client.post(f"{LOGIN}/options")).json()
    got = key.get(opts["public_key"]["challenge"], **kw)
    return await client.post(
        f"{LOGIN}/login",
        json={
            "state": opts["state"],
            "id": got["id"],
            "client_data_json": got["clientDataJSON"],
            "authenticator_data": got["authenticatorData"],
            "signature": got["signature"],
            "user_handle": got["userHandle"],
        },
    )


def test_cbor_en_state():
    assert wa.cbor_decode(cbor({1: [b"ab", "x", -7, True]})) == {1: [b"ab", "x", -7, True]}
    with pytest.raises(wa.WebAuthnError):
        wa.cbor_decode(cbor(1) + b"\x00")
    _, state = wa.new_state("geheim", "get")
    with pytest.raises(wa.WebAuthnError):
        wa.open_state("ander", state, "get")
    with pytest.raises(wa.WebAuthnError):
        wa.open_state("geheim", state, "create")
    wa.open_state("geheim", state, "get")
    with pytest.raises(wa.WebAuthnError):  # geen twee keer
        wa.open_state("geheim", state, "get")


async def test_toevoegen_inloggen_en_weghalen(client, admin):
    headers, tokens = admin
    key = SoftKey()
    pk = await register(client, headers, key)
    assert pk["name"] == "Telefoon" and pk["last_used_at"] is None
    [listed] = (await client.get(MINE, headers=headers)).json()
    assert listed["id"] == pk["id"]

    r = await sign_in(client, key)
    assert r.status_code == 200, r.text
    assert r.json()["user"]["id"] == tokens["user"]["id"] and r.json()["access_token"]
    assert (await client.get(MINE, headers=headers)).json()[0]["last_used_at"]

    # Dezelfde teller nog eens: een gekopieerde sleutel
    assert (await sign_in(client, key, bump=0)).status_code == 400
    # Zonder verificatie op het toestel (UV): nee
    assert (await sign_in(client, key, flags=0x01)).status_code == 400
    # Van een andere site
    r = await sign_in(client, key, origin="https://boos.example")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "passkey_invalid"
    # Een onbekende passkey
    assert (await sign_in(client, SoftKey())).json()["detail"]["code"] == "passkey_unknown"

    assert (await client.delete(f"{MINE}/{pk['id']}", headers=headers)).status_code == 204
    assert (await sign_in(client, key)).status_code == 401


async def test_registreren_controleert(client, admin):
    headers, _ = admin
    key = SoftKey()
    opts = (await client.post(f"{MINE}/options", headers=headers)).json()
    # Zonder UV: geweigerd
    made = key.create(opts["public_key"]["challenge"], flags=0x41)
    body = {
        "state": opts["state"],
        "client_data_json": made["clientDataJSON"],
        "attestation_object": made["attestationObject"],
    }
    r = await client.post(MINE, json=body, headers=headers)
    assert r.status_code == 400
    # Dezelfde state werkt geen tweede keer
    made = key.create(opts["public_key"]["challenge"])
    body.update(
        client_data_json=made["clientDataJSON"], attestation_object=made["attestationObject"]
    )
    assert (await client.post(MINE, json=body, headers=headers)).status_code == 400
    # Twee keer dezelfde passkey: 409
    await register(client, headers, key)
    opts = (await client.post(f"{MINE}/options", headers=headers)).json()
    assert opts["public_key"]["excludeCredentials"][0]["id"] == wa.b64url(key.credential_id)
    made = key.create(opts["public_key"]["challenge"])
    r = await client.post(
        MINE,
        json={
            "state": opts["state"],
            "client_data_json": made["clientDataJSON"],
            "attestation_object": made["attestationObject"],
        },
        headers=headers,
    )
    assert r.status_code == 409
