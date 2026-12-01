"""Recent (BACKLOG punt 13; routers/recent.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import User
from tests.conftest import ADMIN
from tests.factories import create_file, create_folder, create_user, maker

pytestmark = pytest.mark.anyio
URL = "/api/v1/recent"


async def test_nieuwste_eerst_met_pad_zonder_prullenbak_en_anderen(client, admin, settings):
    headers, _ = admin
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    async with maker(settings)() as session:
        owner = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        eva = await create_user(session, "eva@voorbeeld.nl")
        vakantie = await create_folder(session, owner, name="Vakantie")
        weg = await create_folder(session, owner, name="Weg")
        oud = await create_file(session, owner, vakantie.id, "oud.txt")
        nieuw = await create_file(session, owner, None, "nieuw.txt", data=b"nieuw")
        onder_weg = await create_file(session, owner, weg.id, "onder-weg.txt", data=b"weg")
        van_eva = await create_file(session, eva, None, "eva.txt", data=b"eva")
        for i, node in enumerate((oud, onder_weg, nieuw, van_eva)):
            node.modified_at = start + timedelta(hours=i)
        await session.commit()
        ids = {n.name: str(n.id) for n in (oud, nieuw)}
        vakantie_id, weg_id = str(vakantie.id), weg.id
    # Een map in de prullenbak: wat eronder staat telt niet meer mee
    assert (await client.delete(f"/api/v1/files/{weg_id}", headers=headers)).status_code == 204

    r = await client.get(URL, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["more"] is False
    assert [h["node"]["name"] for h in body["results"]] == ["nieuw.txt", "oud.txt"]
    assert [h["node"]["id"] for h in body["results"]] == [ids["nieuw.txt"], ids["oud.txt"]]
    assert body["results"][0]["node"]["permission"] == "owner"
    assert [p["name"] for p in body["results"][1]["path"]][-1] == "Vakantie"
    assert body["results"][1]["path"][-1]["id"] == vakantie_id

    r = await client.get(URL, params={"limit": 1}, headers=headers)
    assert r.json()["more"] is True
    assert [h["node"]["name"] for h in r.json()["results"]] == ["nieuw.txt"]


async def test_limiet_en_inloggen(client, admin):
    headers, _ = admin
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, params={"limit": 0}, headers=headers)).status_code == 422
    assert (await client.get(URL, params={"limit": 201}, headers=headers)).status_code == 422
    r = await client.get(URL, headers=headers)
    assert r.json() == {"results": [], "more": False}
