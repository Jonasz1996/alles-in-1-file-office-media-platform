"""Favorieten (BACKLOG punt 25, app/routers/favorites.py)."""

from __future__ import annotations

import pytest

from tests.factories import code_of
from tests.test_files import mkdir, new_user, put

pytestmark = pytest.mark.anyio
FAV = "/api/v1/favorites"


async def test_ster_zetten_tonen_en_weghalen(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    root = (await client.get("/api/v1/auth/me", headers=eva)).json()["root_id"]
    werk = await mkdir(client, eva, root, "Werk")
    sub = await mkdir(client, eva, werk, "Offertes")
    r = await put(client, eva, werk, "plan.txt", b"plan")
    plan = r.json()["id"]

    assert (await client.get(FAV, headers=eva)).json() == {"results": [], "more": False}
    for node in (plan, sub, sub):  # twee keer is geen fout
        assert (await client.put(f"{FAV}/{node}", headers=eva)).status_code == 204
    body = (await client.get(FAV, headers=eva)).json()
    # Mappen eerst, met het pad naar hun map
    assert [h["node"]["name"] for h in body["results"]] == ["Offertes", "plan.txt"]
    assert [p["name"] for p in body["results"][0]["path"]][-1] == "Werk"
    assert sorted((await client.get(f"{FAV}/ids", headers=eva)).json()) == sorted([plan, sub])

    # In de prullenbak: niet in de lijst, wel nog een ster (terug na terugzetten)
    assert (await client.delete(f"/api/v1/files/{werk}", headers=eva)).status_code in (200, 204)
    assert (await client.get(FAV, headers=eva)).json()["results"] == []
    assert len((await client.get(f"{FAV}/ids", headers=eva)).json()) == 2

    for _ in range(2):
        assert (await client.delete(f"{FAV}/{sub}", headers=eva)).status_code == 204
    assert (await client.get(f"{FAV}/ids", headers=eva)).json() == [plan]


async def test_alleen_eigen_mappen_en_bestanden(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    bram = await new_user(client, headers, "bram@example.nl")
    root = (await client.get("/api/v1/auth/me", headers=eva)).json()["root_id"]
    werk = await mkdir(client, eva, root, "Werk")
    r = await client.put(f"{FAV}/{werk}", headers=bram)
    assert r.status_code == 404 and code_of(r) == "not_found"
    assert (await client.put(f"{FAV}/{root}", headers=eva)).status_code == 204
    assert (await client.get(FAV)).status_code == 401
    # Bram ziet niets van Eva
    assert (await client.get(f"{FAV}/ids", headers=bram)).json() == []
