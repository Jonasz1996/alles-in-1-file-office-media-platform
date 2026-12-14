"""Online-test 13/12: met Accept-Language: en gaf de API toch Nederlandse foutmeldingen."""

import pytest

pytestmark = pytest.mark.anyio


async def test_foutmelding_in_de_taal_van_de_client(client):
    nl = await client.get("/api/v1/auth/me")
    assert nl.status_code == 401
    assert nl.json()["detail"]["message"] == "Niet ingelogd"
    en = await client.get("/api/v1/auth/me", headers={"Accept-Language": "en-GB,en;q=0.9"})
    assert en.json()["detail"] == {"code": "not_logged_in", "message": "You are not logged in"}
    # De hoogste q telt, niet de eerste
    mixed = await client.get("/api/v1/auth/me", headers={"Accept-Language": "en;q=0.2, nl"})
    assert mixed.json()["detail"]["message"] == "Niet ingelogd"


async def test_inloggen_en_validatie_in_het_engels(client):
    en = {"Accept-Language": "en"}
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "niemand@example.org", "password": "fout-fout-fout"},
        headers=en,
    )
    assert r.status_code == 401
    assert r.json()["detail"]["message"] != "E-mailadres of wachtwoord klopt niet"
    r = await client.post("/api/v1/auth/login", json={}, headers=en)
    assert r.status_code == 422
    assert r.json()["detail"]["message"] == 'Invalid input for "email": this field is required'
