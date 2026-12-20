"""Thuis (plugins thuis en thuis-*; app/thuis/, routers/thuis*.py, docs/thuis.md). Home
Assistant, LubeLogger, Plant-it en receptensites zijn nagebootst met httpx.MockTransport."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.main import app
from app.models import DavCollection, DavObject, HomeLog, HomeReminder, Node, Notification
from app.plugins import catalog, runtime
from app.thuis import herinneringen as H
from app.thuis import importeren, store, verbruik, web
from app.thuis import kinds as K
from app.thuis import recepten as R
from tests.factories import maker

pytestmark = pytest.mark.anyio
V = "/api/v1/thuis/voertuigen"
P = "/api/v1/thuis/planten"


def dag(delta: int) -> str:
    """Een dag ten opzichte van vandaag: de overzichten tellen vanaf nu terug."""
    return (date.today() + timedelta(days=delta)).isoformat()


@pytest.fixture
async def rt(settings, client, monkeypatch):
    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(H, "sync_agenda_soon", nothing)
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def mock_client(monkeypatch, module, handler):
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(module.httpx, "AsyncClient", client)


def test_manifest():
    by = catalog.by_id()
    assert by["thuis"].migrations == ("0049",) and by["thuis"].default_on
    assert by["thuis"].tasks == ("app.thuis.herinneringen:loop",)
    for pid in K.PLUGIN_KINDS:
        assert by[pid].requires == ("thuis",) and by[pid].builtin, pid
    assert {o.key for o in by["thuis-verbruik"].options} == {"ha_url", "ha_token"}


def test_getallen_datums_perioden():
    assert K.number("€ 1.234,56") == 1234.56
    assert K.number("1,234.5") == 1234.5
    assert K.number("12,5") == 12.5
    assert K.number("1,234,567") == 1234567
    assert K.number("") is None
    assert K.parse_date("2026-03-04T10:00:00") == date(2026, 3, 4)
    assert K.parse_date("4/3/2026") == date(2026, 3, 4)
    assert K.parse_date("3/4/2026", "mdy") == date(2026, 3, 4)
    assert K.parse_date("25/12/26") == date(2026, 12, 25)
    assert K.guess_order(["1/2/2026", "12/25/2026"]) == "mdy"
    assert K.guess_order(["13/2/2026"]) == "dmy"
    assert K.add_period(date(2026, 1, 31), 1, "month") == date(2026, 2, 28)
    assert K.add_period(date(2024, 2, 29), 1, "year") == date(2025, 2, 28)
    assert K.next_on_or_after(date(2026, 1, 15), 1, "month", date(2026, 4, 16)) == date(2026, 5, 15)
    with pytest.raises(K.Invalid):
        K.coerce("vehicle", {"bouwjaar": "geen"})
    assert K.coerce("vehicle", {"bouwjaar": "2019", "onbekend": 1, "labels": "a\nb"}) == {
        "bouwjaar": 2019,
        "labels": ["a", "b"],
    }


async def test_voertuig_verbruik_en_herinneringen(client, admin, settings, rt):
    headers, _ = admin
    keuring = (date.today() + timedelta(days=20)).isoformat()
    r = await client.post(
        V,
        json={"title": "Golf", "data": {"merk": "VW", "km_start": 10000, "keuring_tot": keuring}},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    car = r.json()
    assert [x["key"] for x in car["reminders"]] == ["keuring"]
    assert car["reminders"][0]["lead_days"] == 30
    vid = car["id"]
    for day, km, liters, prijs in (
        ("2026-01-01", 10000, 40, 70),
        ("2026-01-15", 10500, 30, 54),
        ("2026-02-01", 11000, 35, 63),
    ):
        r = await client.post(
            f"{V}/{vid}/log",
            json={"kind": "tank", "at": day, "data": {"km": km, "liters": liters, "prijs": prijs}},
            headers=headers,
        )
        assert r.status_code == 201, r.text
    await client.post(
        f"{V}/{vid}/log",
        json={"kind": "onderhoud", "at": "2026-02-10", "data": {"kost": "250,50", "km": 11100}},
        headers=headers,
    )
    one = (await client.get(f"{V}/{vid}", headers=headers)).json()
    s = one["summary"]
    assert s["km"] == 11100 and s["usage_avg"] == 6.5 and s["usage_last"] == 7.0
    assert s["fuel_cost"] == 187 and s["other_cost"] == 250.5
    assert len(one["logs"]) == 4
    st = (await client.get(f"{V}/{vid}/statistiek", headers=headers)).json()
    assert st["years"][0]["year"] == 2026 and st["years"][0]["fuel"] == 187
    bad = await client.post(f"{V}/{vid}/log", json={"kind": "vliegen"}, headers=headers)
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "thuis_invalid"

    # De keuring valt binnen 30 dagen: een melding "soon", één keer, ook bij een tweede ronde
    assert await H.run_round(settings) == 1
    assert await H.run_round(settings) == 0
    async with maker(settings)() as session:
        n = (await session.scalars(select(Notification).where(Notification.kind == "thuis"))).all()
        assert len(n) == 1 and n[0].params["stage"] == "soon"
        assert n[0].link == f"/thuis/voertuigen/{vid}"
    # Op de dag zelf: nog een
    assert await H.run_round(settings, date.fromisoformat(keuring)) == 1

    # Nieuwe keuringsdatum: de herinnering schuift mee en meldt opnieuw
    later = (date.today() + timedelta(days=400)).isoformat()
    r = await client.patch(f"{V}/{vid}", json={"data": {"keuring_tot": later}}, headers=headers)
    assert r.json()["reminders"][0]["due"] == later
    # Een vaste herinnering wijzig je via het ding
    rid = r.json()["reminders"][0]["id"]
    r = await client.patch(
        f"/api/v1/thuis/herinneringen/{rid}", json={"title": "x"}, headers=headers
    )
    assert r.status_code == 422

    # Overzicht
    o = (await client.get("/api/v1/thuis", headers=headers)).json()
    assert o["counts"]["vehicle"] == 1 and "thuis-voertuigen" in o["plugins"]

    # Weg met log en herinneringen
    assert (await client.delete(f"{V}/{vid}", headers=headers)).status_code == 204
    async with maker(settings)() as session:
        assert (await session.scalars(select(HomeLog))).all() == []
        assert (await session.scalars(select(HomeReminder))).all() == []


async def test_eigen_herinnering_gedaan_en_agenda(client, admin, settings, rt):
    headers, tokens = admin
    due = date.today().isoformat()
    r = await client.post(
        "/api/v1/thuis/herinneringen",
        json={"title": "Rookmelders testen", "due": due, "every": 3, "unit": "month"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["days_left"] == 0
    async with maker(settings)() as session:
        user_id = await session.scalar(select(HomeReminder.user_id))
        await H.sync_agenda(session, settings, user_id)
        c = await session.scalar(select(DavCollection).where(DavCollection.slug == "thuis"))
        assert c is not None and c.name == "Thuis"
        objs = (
            await session.scalars(select(DavObject).where(DavObject.collection_id == c.id))
        ).all()
        assert len(objs) == 1 and objs[0].summary == "Rookmelders testen"
        assert "VALUE=DATE" in objs[0].data and "VALARM" not in objs[0].data
        # Nog eens: niets veranderd, geen nieuwe stand
        seq = c.seq
        await H.sync_agenda(session, settings, user_id)
        await session.refresh(c)
        assert c.seq == seq
    r = await client.post(f"/api/v1/thuis/herinneringen/{rid}/gedaan", json={}, headers=headers)
    assert r.json()["due"] == K.add_period(date.today(), 3, "month").isoformat()
    r = await client.post(
        f"/api/v1/thuis/herinneringen/{rid}/uitstellen", json={"days": 7}, headers=headers
    )
    assert r.json()["days_left"] > 90
    assert (
        await client.delete(f"/api/v1/thuis/herinneringen/{rid}", headers=headers)
    ).status_code == 204
    async with maker(settings)() as session:
        await H.sync_agenda(session, settings, user_id)
        live = (
            await session.scalars(
                select(DavObject).where(
                    DavObject.deleted.is_(False), DavObject.name.like("thuis-%")
                )
            )
        ).all()
        assert live == []


async def test_planten_water_en_map(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post(
        P,
        json={"title": "Monstera", "data": {"water_dagen": 7, "bemest_dagen": 30}},
        headers=headers,
    )
    plant = r.json()
    keys = {x["key"]: x for x in plant["reminders"]}
    assert set(keys) == {"water", "bemest"}
    assert keys["water"]["due"] == (date.today() + timedelta(days=7)).isoformat()
    # Water gegeven 3 dagen geleden: vervalt over 4 dagen
    ago = (date.today() - timedelta(days=3)).isoformat()
    await client.post(f"{P}/{plant['id']}/log", json={"kind": "water", "at": ago}, headers=headers)
    one = (await client.get(f"{P}/{plant['id']}", headers=headers)).json()
    water = next(x for x in one["reminders"] if x["key"] == "water")
    assert water["days_left"] == 4 and one["summary"]["last_water"] == ago
    # Gedaan via de herinnering = een log water van vandaag
    await client.post(f"/api/v1/thuis/herinneringen/{water['id']}/gedaan", json={}, headers=headers)
    one = (await client.get(f"{P}/{plant['id']}", headers=headers)).json()
    assert one["summary"]["last_water"] == date.today().isoformat()
    assert next(x for x in one["reminders"] if x["key"] == "water")["days_left"] == 7
    r = await client.post(
        f"{P}/water", json={"ids": [plant["id"], str(uuid.uuid4())]}, headers=headers
    )
    assert r.json() == {"done": 1}
    # Map voor foto's: Thuis/Planten/Monstera
    f = (await client.post(f"{P}/{plant['id']}/map", headers=headers)).json()["folder_id"]
    again = (await client.post(f"{P}/{plant['id']}/map", headers=headers)).json()["folder_id"]
    assert f == again
    async with maker(settings)() as session:
        node = await session.get(Node, uuid.UUID(f))
        parent = await session.get(Node, node.parent_id)
        assert node.name == "Monstera" and parent.name == "Planten"


async def test_lubelogger_overnemen(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    seen_auth = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        path, q = request.url.path, dict(request.url.params)
        if path == "/api/vehicles":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 3,
                        "year": 2018,
                        "make": "Skoda",
                        "model": "Octavia",
                        "licensePlate": "1-ABC-123",
                        "isDiesel": True,
                        "tags": ["gezin"],
                    }
                ],
            )
        assert q.get("vehicleId") == "3"
        data = {
            "/api/vehicle/gasrecords": [
                {
                    "date": "1/12/2026",
                    "odometer": "100000",
                    "fuelConsumed": "45",
                    "cost": "80",
                    "isFillToFull": "True",
                    "missedFuelUp": "False",
                    "notes": "",
                },
                {
                    "date": "1/28/2026",
                    "odometer": "100800",
                    "fuelConsumed": "48",
                    "cost": "86",
                    "isFillToFull": "True",
                    "missedFuelUp": "False",
                    "notes": "",
                },
            ],
            "/api/vehicle/servicerecords": [
                {
                    "date": "2/3/2026",
                    "odometer": "101000",
                    "description": "Olie",
                    "cost": "180",
                    "notes": "5W30",
                }
            ],
            "/api/vehicle/repairrecords": [],
            "/api/vehicle/upgraderecords": [],
            "/api/vehicle/taxrecords": [
                {"date": "1/2/2026", "description": "Verkeersbelasting", "cost": "320", "notes": ""}
            ],
            "/api/vehicle/odometerrecords": [],
            "/api/vehicle/reminders": [
                {
                    "description": "Distributieriem",
                    "dueDate": "6/30/2027",
                    "dueOdometer": "160000",
                    "notes": "",
                    "metric": "Both",
                    "urgency": "NotUrgent",
                }
            ],
        }
        return httpx.Response(200, json=data.get(path, []))

    mock_client(monkeypatch, importeren, handler)
    body = {"url": "http://lube.lan:8080/", "username": "jonas", "password": "geheim"}
    r = await client.post(f"{V}/import/lubelogger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"vehicles": 1, "logs": 4, "reminders": 1, "skipped": 0}
    assert seen_auth[0].startswith("Basic ")
    # Nog eens: niets dubbel
    r = await client.post(f"{V}/import/lubelogger", json=body, headers=headers)
    assert r.json()["vehicles"] == 0 and r.json()["logs"] == 0 and r.json()["skipped"] == 4
    items = (await client.get(V, headers=headers)).json()["items"]
    assert len(items) == 1 and items[0]["title"] == "2018 Skoda Octavia"
    assert items[0]["data"]["brandstof"] == "diesel"
    s = items[0]["summary"]
    assert s["usage_last"] == 6.0 and s["other_cost"] == 500  # 48 l op 800 km
    one = (await client.get(f"{V}/{items[0]['id']}", headers=headers)).json()
    tank = [x for x in one["logs"] if x["kind"] == "tank"]
    assert tank[0]["at"].startswith("2026-01-28")  # m/d herkend
    assert [x["title"] for x in one["reminders"]] == ["Distributieriem"]

    # CSV (export van LubeLogger): Brandstof met ; en komma's
    csv_text = (
        "Date;Odometer;FuelConsumed;Cost;IsFillToFull;Notes\n15/02/2026;101600;40,5;72,90;True;\n"
    )
    r = await client.post(
        f"{V}/{items[0]['id']}/import/csv", json={"text": csv_text}, headers=headers
    )
    assert r.json() == {"logs": 1, "skipped": 0, "kind": "tank"}
    r = await client.post(
        f"{V}/{items[0]['id']}/import/csv", json={"text": csv_text}, headers=headers
    )
    assert r.json()["skipped"] == 1


async def test_plantit_overnemen(client, admin, settings, rt, monkeypatch):
    headers, _ = admin

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["key"] == "sleutel"
        path = request.url.path
        if path == "/api/plant":
            return httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "id": 7,
                            "info": {
                                "personalName": "Ficus",
                                "location": "Living",
                                "startDate": "2025-05-01T00:00:00.000+00:00",
                            },
                            "botanicalInfoSpecies": "Ficus lyrata",
                        }
                    ],
                    "totalPages": 1,
                },
            )
        if path == "/api/diary/entry":
            entries = [
                {
                    "id": 1,
                    "type": "WATERING",
                    "date": "2026-11-20T08:00:00.000+00:00",
                    "diaryTargetId": 7,
                },
                {
                    "id": 2,
                    "type": "WATERING",
                    "date": "2026-11-27T08:00:00.000+00:00",
                    "diaryTargetId": 7,
                },
                {
                    "id": 3,
                    "type": "WATERING",
                    "date": "2026-12-04T08:00:00.000+00:00",
                    "diaryTargetId": 7,
                },
                {
                    "id": 4,
                    "type": "FERTILIZING",
                    "note": "half",
                    "date": "2026-11-01T08:00:00.000+00:00",
                    "diaryTargetId": 7,
                },
                {
                    "id": 5,
                    "type": "SEEDING",
                    "date": "2026-10-01T08:00:00.000+00:00",
                    "diaryTargetId": 7,
                },
            ]
            return httpx.Response(200, json={"content": entries, "totalPages": 1})
        if path == "/api/image/entity/all/7":
            return httpx.Response(200, json=["abc"])
        if path == "/api/image/content/abc":
            return httpx.Response(
                200,
                content=b"\x89PNG\r\n\x1a\n" + b"0" * 100,
                headers={"content-type": "image/png"},
            )
        return httpx.Response(404)

    mock_client(monkeypatch, importeren, handler)
    body = {"url": "http://plantit.lan/", "api_key": "sleutel"}
    r = await client.post(f"{P}/import/plantit", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"plants": 1, "logs": 5, "photos": 1, "reminders": 0, "skipped": 0}
    items = (await client.get(P, headers=headers)).json()["items"]
    assert items[0]["title"] == "Ficus" and items[0]["data"]["water_dagen"] == 7
    assert items[0]["data"]["soort"] == "Ficus lyrata" and items[0]["data"]["foto"]
    one = (await client.get(f"{P}/{items[0]['id']}", headers=headers)).json()
    assert [f["name"] for f in one["files"]] == ["plantit-abc.png"]
    kinds = sorted(x["kind"] for x in one["logs"])
    assert kinds == ["bemest", "foto", "water", "water", "water", "zaai"]
    r = await client.post(f"{P}/import/plantit", json=body, headers=headers)
    assert r.json()["plants"] == 0 and r.json()["photos"] == 0


async def test_plantit_alles_overnemen(client, admin, settings, rt, monkeypatch):
    """Status, botanische info, herinneringen, fotodatum en avatar (Plant-it 0.9)."""
    headers, _ = admin
    plants = [
        {
            "id": 1,
            "info": {"personalName": "Monstera", "state": "ALIVE", "location": "Living"},
            "botanicalInfoId": 50,
            "botanicalInfoSpecies": "Monstera deliciosa",
            "avatarImageId": "b",
        },
        {
            "id": 2,
            "info": {
                "personalName": "Oude cactus",
                "state": "DEAD",
                "endDate": "2026-01-05T00:00:00.000+00:00",
            },
            "botanicalInfoSpecies": "Iets onbekends",
        },
    ]
    reminders = [
        {
            "id": 9,
            "targetId": 1,
            "action": "WATERING",
            "enabled": True,
            "frequency": {"quantity": 1, "unit": "WEEKS"},
        },
        {
            "id": 10,
            "targetId": 1,
            "action": "REPOTTING",
            "enabled": True,
            "frequency": {"quantity": 2, "unit": "YEARS"},
        },
        {
            "id": 11,
            "targetId": 1,
            "action": "PRUNING",
            "enabled": True,
            "start": "2026-03-01T00:00:00.000+00:00",
            "frequency": {"quantity": 6, "unit": "MONTHS"},
        },
        {
            "id": 12,
            "targetId": 1,
            "action": "MISTING",
            "enabled": False,
            "frequency": {"quantity": 2, "unit": "DAYS"},
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/plant":
            return httpx.Response(200, json={"content": plants, "totalPages": 1})
        if path == "/api/botanical-info/50":
            return httpx.Response(
                200,
                json={
                    "scientificName": "Monstera deliciosa",
                    "family": "Araceae",
                    "genus": "Monstera",
                    "synonyms": ["Philodendron pertusum"],
                    "plantCareInfo": {"light": 6, "humidity": 70, "minTemp": 12, "phMin": 5.5},
                },
            )
        if path == "/api/diary/entry":
            e = [
                {
                    "id": 1,
                    "type": "PROPAGATING",
                    "date": "2026-11-01T08:00:00.000+00:00",
                    "diaryTargetId": 1,
                },
                {
                    "id": 2,
                    "type": "WATER_CHANGING",
                    "date": "2026-11-02T08:00:00.000+00:00",
                    "diaryTargetId": 1,
                    "note": "vaas",
                },
            ]
            return httpx.Response(200, json={"content": e, "totalPages": 1})
        if path == "/api/reminder":
            return httpx.Response(200, json=reminders)
        if path == "/api/image/entity/all/1":
            return httpx.Response(200, json=["a", "b"])
        if path in ("/api/image/content/a", "/api/image/content/b"):
            return httpx.Response(200, content=b"\xff\xd8\xff" + b"0" * 50)
        if path == "/api/image/metadata/a":
            return httpx.Response(
                200,
                json={
                    "id": "a",
                    "createOn": "2025-06-01T10:00:00.000+00:00",
                    "description": "Eerste blad",
                },
            )
        return httpx.Response(404)

    mock_client(monkeypatch, importeren, handler)
    body = {"url": "http://plantit.lan", "api_key": "k"}
    r = await client.post(f"{P}/import/plantit", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"plants": 2, "logs": 2, "photos": 2, "reminders": 3, "skipped": 0}
    items = (await client.get(P, headers=headers)).json()["items"]
    assert [i["title"] for i in items] == ["Monstera"]
    m = items[0]
    d = m["data"]
    assert d["latijn"] == "Monstera deliciosa" and d["familie"] == "Araceae"
    assert d["synoniemen"] == ["Philodendron pertusum"] and d["vochtigheid"] == 70
    assert d["licht"] == "helder" and d["ph_min"] == 5.5 and d["status"] == "levend"
    # Uit de herinneringen: water om de 7 dagen, verpotten om de 24 maanden
    assert d["water_dagen"] == 7 and d["verpot_maanden"] == 24
    # Uit de plantengids: wat Plant-it niet had
    assert d["giftig"] == "ja" and d["gids"] == "monstera-deliciosa" and d["bemest_dagen"] == 14
    one = (await client.get(f"{P}/{m['id']}", headers=headers)).json()
    keys = {x["key"] for x in one["reminders"]}
    assert {"water", "bemest", "verpot", None} <= keys
    snoei = next(x for x in one["reminders"] if x["key"] is None)
    assert snoei["title"] == "Snoeien: Monstera" and snoei["every"] == 6
    assert snoei["unit"] == "month"
    assert sorted(x["kind"] for x in one["logs"] if x["kind"] != "foto") == [
        "stek",
        "water_ververs",
    ]
    photos = [x for x in one["logs"] if x["kind"] == "foto"]
    first = next(x for x in photos if x["data"].get("notitie") == "Eerste blad")
    assert first["at"].startswith("2025-06-01")
    # Avatar b = de hoofdfoto
    b = next(f for f in one["files"] if f["name"] == "plantit-b.jpg")
    assert d["foto"] == b["id"]
    assert one["summary"]["tip"]["nl"].startswith("Laat de bovenste")
    # De dode plant: gearchiveerd, status dood, geen herinneringen
    arch = (await client.get(f"{P}?archief=1", headers=headers)).json()["items"]
    dead = next(i for i in arch if i["title"] == "Oude cactus")
    assert dead["data"]["status"] == "dood" and dead["data"]["einddatum"] == "2026-01-05"
    assert dead["next"] is None
    # Nog eens: niets dubbel
    r = await client.post(f"{P}/import/plantit", json=body, headers=headers)
    assert r.json() == {"plants": 0, "logs": 0, "photos": 0, "reminders": 0, "skipped": 2}


async def test_planten_gids_dagboek_overzicht_export(client, admin, settings, rt):
    headers, _ = admin
    r = await client.get(f"{P}/gids", params={"q": "vrouwen"}, headers=headers)
    first = r.json()["items"][0]
    assert first["latijn"] == "Dracaena trifasciata" and first["giftig"] == "licht"
    r = await client.get(f"{P}/gids", params={"q": "sansevieria"}, headers=headers)
    assert r.json()["items"][0]["id"] == "dracaena-trifasciata"
    assert len((await client.get(f"{P}/gids", headers=headers)).json()["items"]) == 30
    a = (
        await client.post(P, json={"title": "A", "data": {"locatie": "Keuken"}}, headers=headers)
    ).json()
    b = (
        await client.post(
            P,
            json={"title": "B", "data": {"status": "geschonken", "water_dagen": 3}},
            headers=headers,
        )
    ).json()
    assert b["reminders"] == []
    for kind, at in (("water", "2026-12-01"), ("bemest", "2026-12-02"), ("meting", "2026-12-03")):
        data = {"hoogte": "42,5"} if kind == "meting" else {}
        r = await client.post(
            f"{P}/{a['id']}/log", json={"kind": kind, "at": at, "data": data}, headers=headers
        )
        assert r.status_code == 201, r.text
    await client.post(
        f"{P}/{b['id']}/log", json={"kind": "zaai", "at": "2026-11-01"}, headers=headers
    )
    all_ = (await client.get(f"{P}/dagboek", headers=headers)).json()["items"]
    assert [(x["plant"], x["kind"]) for x in all_] == [
        ("A", "meting"),
        ("A", "bemest"),
        ("A", "water"),
        ("B", "zaai"),
    ]
    only = (await client.get(f"{P}/dagboek", params={"soort": "water"}, headers=headers)).json()[
        "items"
    ]
    assert [x["kind"] for x in only] == ["water"]
    span = (
        await client.get(
            f"{P}/dagboek", params={"van": "2026-12-02", "tot": "2026-12-02"}, headers=headers
        )
    ).json()["items"]
    assert [x["kind"] for x in span] == ["bemest"]
    mine = (await client.get(f"{P}/dagboek", params={"plant": b["id"]}, headers=headers)).json()[
        "items"
    ]
    assert [x["kind"] for x in mine] == ["zaai"]
    one = (await client.get(f"{P}/{a['id']}", headers=headers)).json()
    assert one["summary"]["growth"] == [{"at": "2026-12-03", "cm": 42.5}]
    o = (await client.get(f"{P}/overzicht", headers=headers)).json()
    assert o["plants"] == 2 and o["states"] == {"levend": 1, "geschonken": 1}
    assert o["places"] == {"Keuken": 1} and o["logs"]["water"] == 1 and o["total_logs"] == 4
    # Bemesten in bulk
    r = await client.post(f"{P}/water", json={"ids": [a["id"]], "kind": "bemest"}, headers=headers)
    assert r.json() == {"done": 1}
    # Export en weer inlezen
    r = await client.get(f"{P}/export.csv", headers=headers)
    assert r.status_code == 200 and "planten.csv" in r.headers["content-disposition"]
    text = r.text
    assert text.splitlines()[0].lstrip("\ufeff").startswith("naam;soort;latijn")
    await client.delete(f"{P}/{b['id']}", headers=headers)
    r = await client.post(f"{P}/import/csv", json={"text": text}, headers=headers)
    assert r.json()["plants"] == 2
    again = (await client.get(P, headers=headers)).json()["items"]
    copy_b = next(i for i in again if i["title"] == "B")
    assert copy_b["data"]["status"] == "geschonken" and copy_b["data"]["water_dagen"] == 3


def test_planten_winterrust():
    t = date(2026, 12, 10)
    last = {"water": date(2026, 12, 8), "bemest": date(2026, 11, 20)}
    data = {"water_dagen": 7, "bemest_dagen": 14, "verpot_maanden": 12}
    plain = {a.key: a for a in K.autos("plant", "X", data, last, t)}
    assert plain["water"].due == date(2026, 12, 15) and plain["bemest"].due == date(2026, 12, 4)
    assert plain["verpot"].due == date(2027, 12, 10) and plain["verpot"].unit == "month"
    winter = {a.key: a for a in K.autos("plant", "X", {**data, "winterrust": True}, last, t)}
    assert winter["water"].due == date(2026, 12, 22) and winter["water"].every == 14
    assert winter["bemest"].due == date(2027, 3, 1)
    summer = {"water": date(2026, 6, 1)}
    s = {a.key: a for a in K.autos("plant", "X", {"water_dagen": 7, "winterrust": True}, summer, t)}
    assert s["water"].due == date(2026, 6, 8)
    assert K.autos("plant", "X", {**data, "status": "dood"}, last, t) == []


async def test_recepten_en_boodschappen(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    # De eenvoudige lijst van Thuis zelf; met de plugin boodschappen aan gaat een recept naar
    # diens lijst (tests/test_boodschappen.py)
    r = await client.post("/api/v1/admin/plugins/boodschappen/disable", headers=headers)
    assert r.status_code == 200, r.text
    page = """<html><head><script type="application/ld+json">{"@context":"https://schema.org",
    "@graph":[{"@type":"WebPage"},{"@type":"Recipe","name":"Pannenkoeken",
    "recipeYield":"4 personen", "prepTime":"PT10M","cookTime":"PT1H5M",
    "recipeIngredient":["250 g bloem","500 ml melk","2 eieren","snufje zout"],
    "recipeInstructions":[{"@type":"HowToStep","text":"Meng alles."},
    {"@type":"HowToStep","text":"Bak."}],
    "keywords":"ontbijt, zoet","image":["https://x.test/p.jpg"]}]}</script></head></html>"""

    async def fake_fetch(url, **_k):
        return url, page

    monkeypatch.setattr(web, "fetch", fake_fetch)
    r = await client.post(
        "/api/v1/thuis/recepten/import/url", json={"url": "https://x.test/p"}, headers=headers
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["title"] == "Pannenkoeken" and rec["data"]["porties"] == 4
    assert rec["data"]["bereiding_min"] == 65 and rec["data"]["stappen"] == "Meng alles.\nBak."
    assert rec["data"]["labels"] == ["ontbijt", "zoet"]
    s = (
        await client.get(f"/api/v1/thuis/recepten/{rec['id']}/geschaald?porties=6", headers=headers)
    ).json()
    assert s["ingredienten"][:3] == ["375 g bloem", "750 ml melk", "3 eieren"]
    r = await client.post(
        f"/api/v1/thuis/recepten/{rec['id']}/boodschappen", json={"porties": 2}, headers=headers
    )
    assert r.json() == {"added": 4}
    items = (await client.get("/api/v1/thuis/boodschappen", headers=headers)).json()["items"]
    by = {i["title"]: i["data"] for i in items}
    assert by["bloem"]["hoeveelheid"] == "125 g" and by["eieren"]["hoeveelheid"] == "1"
    assert by["snufje zout"].get("hoeveelheid") is None
    await client.post(
        "/api/v1/thuis/boodschappen/snel", json={"text": "- 1 kg appels\nbrood"}, headers=headers
    )
    bloem = next(i for i in items if i["title"] == "bloem")
    await client.patch(
        f"/api/v1/thuis/boodschappen/{bloem['id']}",
        json={"data": {"gekocht": True}},
        headers=headers,
    )
    assert (await client.post("/api/v1/thuis/boodschappen/opruimen", headers=headers)).json() == {
        "removed": 1
    }
    assert (
        len((await client.get("/api/v1/thuis/boodschappen", headers=headers)).json()["items"]) == 5
    )
    with pytest.raises(R.NoRecipe):
        R.parse("<html></html>")
    assert R.scale("1/2 tl zout", 3) == "1,5 tl zout"
    assert R.scale("½ ui", 2) == "1 ui"


async def test_kosten_inventaris_documenten(client, admin, settings, rt):
    headers, _ = admin
    nxt = (date.today() + timedelta(days=1)).isoformat()
    for title, data in (
        (
            "Netflix",
            {
                "bedrag": 13.99,
                "periode": "maand",
                "categorie": "Streaming",
                "volgende_betaling": nxt,
                "herinner": True,
            },
        ),
        ("Verzekering", {"bedrag": 600, "periode": "jaar", "categorie": "Verzekering"}),
        ("Oud", {"bedrag": 50, "periode": "maand", "actief": False}),
    ):
        assert (
            await client.post(
                "/api/v1/thuis/kosten", json={"title": title, "data": data}, headers=headers
            )
        ).status_code == 201
    t = (await client.get("/api/v1/thuis/kosten/totaal", headers=headers)).json()
    assert t["month"] == 63.99 and t["upcoming"][0]["title"] == "Netflix"
    assert (await client.get("/api/v1/thuis", headers=headers)).json()["costs"]["month"] == 63.99
    csv_text = (
        "HB.import_ref,HB.location,HB.labels,HB.quantity,HB.name,HB.serial_number,HB.manufacturer,"
        "HB.purchase_price,HB.purchase_time,HB.warranty_expires\n"
        ",Keuken,Elektro;Groot,1,Vaatwasser,SN1,Bosch,599.00,2024-03-01,2027-03-01\n"
    )
    r = await client.post(
        "/api/v1/thuis/inventaris/import/csv", json={"text": csv_text}, headers=headers
    )
    assert r.json() == {"items": 1, "skipped": 0}
    inv = (await client.get("/api/v1/thuis/inventaris", headers=headers)).json()["items"][0]
    assert inv["data"]["merk"] == "Bosch" and inv["data"]["garantie_tot"] == "2027-03-01"
    assert inv["next"]["key"] == "garantie"
    tot = (await client.get("/api/v1/thuis/inventaris/totaal", headers=headers)).json()
    assert tot["value"] == 599 and tot["locations"][0]["name"] == "Keuken"
    r = await client.post(
        "/api/v1/thuis/documenten",
        json={"title": "Paspoort", "data": {"vervalt": "2027-01-10", "herinner_dagen": 90}},
        headers=headers,
    )
    assert r.json()["reminders"][0]["lead_days"] == 90
    r = await client.post(
        "/api/v1/thuis/onderhoud",
        json={"title": "Ketel", "data": {"elke": 1, "eenheid": "jaar", "start": nxt}},
        headers=headers,
    )
    assert r.json()["reminders"][0]["due"] == nxt and r.json()["reminders"][0]["unit"] == "year"


async def test_verbruik_home_assistant(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    state = {"kwh": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok"
        path = request.url.path
        if path == "/api/states":
            return httpx.Response(
                200,
                json=[
                    {
                        "entity_id": "sensor.p1_import",
                        "state": "1000",
                        "attributes": {
                            "unit_of_measurement": "kWh",
                            "device_class": "energy",
                            "friendly_name": "P1 afname",
                        },
                    },
                    {
                        "entity_id": "sensor.temp",
                        "state": "20",
                        "attributes": {"unit_of_measurement": "°C"},
                    },
                ],
            )
        if path == "/api/states/sensor.p1_import":
            return httpx.Response(
                200, json={"state": str(state["kwh"]), "attributes": {"unit_of_measurement": "kWh"}}
            )
        if path.startswith("/api/history/period/"):
            return httpx.Response(
                200,
                json=[
                    [
                        {"state": "990", "last_changed": f"{dag(-3)}T10:00:00+00:00"},
                        {"state": "995", "last_changed": f"{dag(-2)}T10:00:00+00:00"},
                        {
                            "state": "unavailable",
                            "last_changed": f"{dag(-2)}T11:00:00+00:00",
                        },
                    ]
                ],
            )
        return httpx.Response(404)

    r = await client.get("/api/v1/thuis/verbruik/entiteiten", headers=headers)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "thuis_ha"
    r = await client.put(
        "/api/v1/admin/plugins/thuis-verbruik/options",
        json={"values": {"ha_url": "http://ha.lan:8123", "ha_token": "tok"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    monkeypatch.setattr(verbruik, "_transport", httpx.MockTransport(handler))
    ents = (await client.get("/api/v1/thuis/verbruik/entiteiten", headers=headers)).json()["items"]
    assert [e["entity_id"] for e in ents] == ["sensor.p1_import"]
    m = (
        await client.post(
            "/api/v1/thuis/verbruik/meters",
            json={
                "title": "Stroom",
                "data": {"entity_id": "sensor.p1_import", "soort": "stroom_afname", "tarief": 0.3},
            },
            headers=headers,
        )
    ).json()
    r = await client.post(
        f"/api/v1/thuis/verbruik/meters/{m['id']}/historiek", json={"dagen": 5}, headers=headers
    )
    assert r.json() == {"added": 2}
    assert (
        await client.post(f"/api/v1/thuis/verbruik/meters/{m['id']}/nu", headers=headers)
    ).json()["value"] == 1000
    state["kwh"] = 1004.0
    assert await verbruik.run_round(settings) == 1
    assert await verbruik.run_round(settings) == 0  # zelfde stand: niet opnieuw
    o = (
        await client.get("/api/v1/thuis/verbruik/overzicht?periode=dag&dagen=10", headers=headers)
    ).json()
    meter = o["meters"][0]
    assert meter["now"] == 1004 and meter["total"] == 14.0 and meter["cost"] == 4.2
    assert sum(p["value"] for p in meter["series"]) == 14.0


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    assert (await client.get(P, headers=headers)).status_code == 200
    r = await client.post("/api/v1/admin/plugins/thuis-planten/disable", headers=headers)
    assert r.status_code == 200
    assert (await client.get(P, headers=headers)).status_code == 404
    assert (await client.get(V, headers=headers)).status_code == 200
    # De basis uit: alle onderdelen weg (ze vragen thuis)
    await client.post("/api/v1/admin/plugins/thuis/disable", headers=headers)
    assert (await client.get(V, headers=headers)).status_code == 404
    assert (await client.get("/api/v1/thuis", headers=headers)).status_code == 404


def test_stage_of():
    r = HomeReminder(due=date(2026, 3, 1), lead_days=10, active=True, notified_for=None)
    assert H.stage_of(r, date(2026, 2, 18)) is None
    assert H.stage_of(r, date(2026, 2, 19)) == ("soon", date(2026, 2, 19))
    r.notified_for = date(2026, 2, 19)
    assert H.stage_of(r, date(2026, 2, 25)) is None
    assert H.stage_of(r, date(2026, 3, 1)) == ("today", date(2026, 3, 1))
    r.notified_for = None
    assert H.stage_of(r, date(2026, 3, 5)) == ("late", date(2026, 3, 1))


def test_json_dump_ok():
    assert json.dumps(store.item_out.__doc__ or "") is not None
