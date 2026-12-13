"""Sport → Uitrusting: kilometerteller, standaard per sport, waarschuwing, koppelen aan een
activiteit, filteren, weghalen."""

from __future__ import annotations

import pytest

from tests.sport.test_sport_api import _import
from tests.sport.test_sport_core import gpx, line
from tests.test_shares import person

pytestmark = pytest.mark.anyio
API = "/api/v1/sport"


async def _gear(client, h, **body):
    r = await client.post(f"{API}/gear", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _notices(client, h):
    r = await client.get("/api/v1/notifications", headers=h)
    return [n for n in r.json()["items"] if n["kind"] == "gear"]


async def test_uitrusting_teller_standaard_en_melding(client, admin):
    jonas, _ = admin
    shoes = await _gear(
        client,
        jonas,
        name="Pegasus 41",
        kind="shoes",
        start_distance=1500,
        alert_distance=3000,
        default_sports=["run", "trail"],
    )
    bike = await _gear(client, jonas, name="Canyon", kind="bike", default_sports=["ride"])
    assert shoes["distance"] == 1500 and shoes["count"] == 0 and not shoes["over"]

    # Een loop van 1,2 km krijgt vanzelf de schoenen (standaard voor lopen), de fiets niet
    [res] = await _import(client, jonas, "loop.gpx", gpx(line(400)))
    r = await client.get(f"{API}/activities/{res['id']}", headers=jonas)
    assert [g["name"] for g in r.json()["gear"]] == ["Pegasus 41"]
    r = await client.get(f"{API}/gear", headers=jonas)
    got = {g["name"]: g for g in r.json()}
    assert got["Pegasus 41"]["count"] == 1
    assert got["Pegasus 41"]["distance"] == pytest.approx(1500 + 1197, abs=5)
    assert not got["Pegasus 41"]["over"] and await _notices(client, jonas) == []

    # Een tweede loop gaat over de grens van 3 km: één melding
    [two] = await _import(client, jonas, "loop2.gpx", gpx(line(300), name="Twee"))
    r = await client.get(f"{API}/gear", headers=jonas)
    assert {g["name"]: g for g in r.json()}["Pegasus 41"]["over"]
    [notice] = await _notices(client, jonas)
    assert notice["params"]["name"] == "Pegasus 41" and notice["params"]["limit"] == 3
    assert notice["link"] == "/sport/uitrusting"

    # Zelf koppelen: de fiets erbij, de schoenen eraf
    r = await client.patch(
        f"{API}/activities/{two['id']}", json={"gear": [bike["id"]]}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert [g["name"] for g in r.json()["gear"]] == ["Canyon"]
    r = await client.get(f"{API}/activities?gear={bike['id']}", headers=jonas)
    assert [i["id"] for i in r.json()["items"]] == [two["id"]]

    # Een hogere grens: opnieuw waarschuwen pas als die overschreden wordt
    r = await client.patch(
        f"{API}/gear/{shoes['id']}", json={"alert_distance": 100_000}, headers=jonas
    )
    assert r.status_code == 200 and not r.json()["over"]
    # Uit dienst: niet meer standaard
    r = await client.patch(f"{API}/gear/{shoes['id']}", json={"active": False}, headers=jonas)
    assert r.json()["active"] is False
    [three] = await _import(client, jonas, "loop3.gpx", gpx(line(200), name="Drie"))
    r = await client.get(f"{API}/activities/{three['id']}", headers=jonas)
    assert r.json()["gear"] == []

    # Zelf ingevoerd: ook de standaard
    r = await client.post(
        f"{API}/activities",
        json={"sport": "ride", "start_at": "2026-05-03T10:00", "elapsed": 3600, "distance": 30000},
        headers=jonas,
    )
    assert [g["name"] for g in r.json()["gear"]] == ["Canyon"]

    # Weghalen: van de activiteiten ook, de activiteiten blijven
    r = await client.delete(f"{API}/gear/{bike['id']}", headers=jonas)
    assert r.status_code == 204
    r = await client.get(f"{API}/activities/{two['id']}", headers=jonas)
    assert r.status_code == 200 and r.json()["gear"] == []


async def test_uitrusting_is_van_jou(client, admin):
    jonas, _ = admin
    mine = await _gear(client, jonas, name="Ski's", kind="skis")
    other, _ = await person(client, jonas, "ines@example.com")
    r = await client.get(f"{API}/gear", headers=other)
    assert r.json() == []
    r = await client.patch(f"{API}/gear/{mine['id']}", json={"name": "x"}, headers=other)
    assert r.status_code == 404
    [res] = await _import(client, other, "loop.gpx", gpx(line(100)))
    r = await client.patch(
        f"{API}/activities/{res['id']}", json={"gear": [mine["id"]]}, headers=other
    )
    assert r.status_code == 200 and r.json()["gear"] == []
    r = await client.post(f"{API}/gear", json={"name": "x", "kind": "auto"}, headers=jonas)
    assert r.status_code == 422
