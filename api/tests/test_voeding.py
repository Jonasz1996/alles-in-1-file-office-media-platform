"""Plugin voeding (Jonas 13-12, het voedingsdeel van wger): voedingsmiddelen, Open Food Facts
(nep), plannen, dagboek, overzicht en overnemen uit wger (nep); migratie gelijk aan het model."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import get_engine
from app.main import app
from app.models import Base
from app.plugins import catalog, runtime
from app.voeding import off
from app.workouts import wger

pytestmark = pytest.mark.anyio
API = "/api/v1/voeding"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_manifest():
    p = catalog.by_id()["voeding"]
    assert p.builtin and p.default_on and p.migrations == ("0064",)
    assert p.routers == ("app.routers.voeding:router",)


def test_off_product():
    p = off.product(
        {
            "code": "5410000000001",
            "product_name_nl": "Volkorenbrood",
            "brands": "Bakker, Andere",
            "serving_quantity": 35,
            "serving_size": "1 snee (35 g)",
            "nutriments": {"energy_100g": 1046, "proteins_100g": 9, "fat_100g": "2.5"},
        }
    )
    assert p is not None
    assert (p["name"], p["brand"], p["kcal"], p["fat"]) == ("Volkorenbrood", "Bakker", 250, 2.5)
    assert p["unit_g"] == 35 and p["unit_name"] == "1 snee (35 g)"
    assert off.product({"product_name": "x", "nutriments": {}}) is None


async def test_migratie_gelijk_aan_het_model(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "food_" in repr(c)] == []


def _off_fake() -> httpx.MockTransport:
    prod = {
        "code": "8710000000002",
        "product_name": "Halfvolle melk",
        "nutriments": {"energy-kcal_100g": 46, "proteins_100g": 3.4, "carbohydrates_100g": 4.8,
                       "fat_100g": 1.5},
    }  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        assert "PlatformVoeding" in request.headers["User-Agent"]
        if request.url.path == "/cgi/search.pl":
            return httpx.Response(200, json={"products": [prod, {"product_name": "leeg"}]})
        if request.url.path == "/api/v2/product/8710000000002.json":
            return httpx.Response(200, json={"product": prod, "status": 1})
        return httpx.Response(404, json={"status": 0})

    return httpx.MockTransport(handler)


async def test_middelen_plan_dagboek(client, admin, rt, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(off, "transport", _off_fake)
    r = await client.get(f"{API}/zoeken?q=melk", headers=headers)
    assert r.status_code == 200 and [x["name"] for x in r.json()] == ["Halfvolle melk"]
    r = await client.get(f"{API}/barcode/8710000000002", headers=headers)
    assert r.status_code == 200 and r.json()["source"] == "off"
    melk = r.json()
    # Tweede keer: uit de eigen lijst, niet dubbel
    r = await client.get(f"{API}/barcode/8710000000002", headers=headers)
    assert r.json()["id"] == melk["id"]
    r = await client.get(f"{API}/barcode/1234567", headers=headers)
    assert r.status_code == 404

    r = await client.post(
        f"{API}/items",
        json={"name": "Havermout", "kcal": 370, "protein": 13, "carbs": 59, "fat": 7,
              "unit_name": "kom", "unit_g": 50},
        headers=headers,
    )  # fmt: skip
    assert r.status_code == 201
    haver = r.json()
    r = await client.patch(f"{API}/items/{haver['id']}", json={"favorite": True}, headers=headers)
    assert r.json()["favorite"] is True
    lst = (await client.get(f"{API}/items?q=haver", headers=headers)).json()
    assert [x["name"] for x in lst] == ["Havermout"]

    r = await client.post(
        f"{API}/plans",
        json={
            "name": "Bulk",
            "goal_kcal": 2800,
            "goal_protein": 160,
            "start": "2026-12-01",
            "meals": [
                {
                    "name": "Ontbijt",
                    "time": "07:30",
                    "items": [
                        {"item_id": haver["id"], "grams": 80},
                        {"item_id": melk["id"], "grams": 250},
                    ],
                }
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["meals"][0]["totals"]["kcal"] == pytest.approx(296 + 115)

    # Het ontbijt in het dagboek in één keer, plus een losse regel
    r = await client.post(
        f"{API}/dagboek/maaltijd",
        json={"day": "2026-12-10", "meal_id": plan["meals"][0]["id"]},
        headers=headers,
    )
    assert r.status_code == 201 and len(r.json()) == 2 and r.json()[0]["time"] == "07:30"
    r = await client.post(
        f"{API}/dagboek",
        json={"day": "2026-12-10", "time": "16:00", "item_id": haver["id"], "grams": 50},
        headers=headers,
    )
    assert r.status_code == 201
    extra = r.json()["id"]
    d = (await client.get(f"{API}/dagboek?day=2026-12-10", headers=headers)).json()
    assert len(d["entries"]) == 3 and d["goals"]["kcal"] == 2800
    assert d["totals"]["kcal"] == pytest.approx(296 + 115 + 185)
    assert d["plan"]["name"] == "Bulk"
    d0 = (await client.get(f"{API}/dagboek?day=2026-11-10", headers=headers)).json()
    assert d0["entries"] == [] and d0["goals"] is None  # vóór de start van het plan
    r = await client.patch(f"{API}/dagboek/{extra}", json={"grams": 100}, headers=headers)
    assert r.json()["totals"]["kcal"] == 370

    # In gebruik: niet zomaar weg
    r = await client.delete(f"{API}/items/{haver['id']}", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "voeding_in_use"
    r = await client.delete(f"{API}/dagboek/{extra}", headers=headers)
    assert r.status_code == 204
    ov = (await client.get(f"{API}/overzicht?days=366", headers=headers)).json()
    assert ov["days"][0]["day"] == "2026-12-10" and ov["days"][0]["kcal"] == pytest.approx(411)
    r = await client.delete(f"{API}/plans/{plan['id']}", headers=headers)
    assert r.status_code == 204
    r = await client.delete(f"{API}/items/{haver['id']}?force=true", headers=headers)
    assert r.status_code == 204


def _wger_fake() -> httpx.MockTransport:
    def page(rows):
        return {"count": len(rows), "next": None, "results": rows}

    data = {
        "/api/v2/nutritionplan/": page(
            [{"id": 4, "description": "Cut", "goal_energy": 2200, "goal_protein": "150",
              "only_logging": False, "creation_date": "2026-11-01"}]
        ),
        "/api/v2/meal/": page([{"id": 9, "plan": 4, "order": 1, "time": "08:00:00", "name": ""}]),
        "/api/v2/mealitem/": page(
            [{"id": 1, "meal": 9, "ingredient": 55, "amount": "2", "weight_unit": 3}]
        ),
        "/api/v2/nutritiondiary/": page(
            [
                {"id": 70, "plan": 4, "meal": 9, "ingredient": 55, "amount": "60",
                 "weight_unit": None, "datetime": "2026-11-03T08:10:00+01:00", "comment": "ok"},
                {"id": 71, "plan": 4, "ingredient": 404, "amount": "10",
                 "datetime": "2026-11-03T12:00:00+01:00"},
            ]
        ),
        "/api/v2/ingredient/55/": {
            "id": 55, "name": "Eieren", "energy": 143, "protein": "12.6", "carbohydrates": "0.7",
            "fat": "9.5", "sodium": "0.14", "code": "",
        },
        "/api/v2/ingredientweightunit/3/": {"id": 3, "gram": 60, "amount": "1.0"},
    }  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Token geheim"
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


async def test_overnemen_uit_wger(client, admin, rt, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(wger, "transport", _wger_fake)
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["plans"], out["meals"], out["items"], out["log"], out["skipped"]) == (1, 1, 1, 1, 1)
    assert out["source"] == {"plans": 1, "meals": 1, "log": 2}
    plans = (await client.get(f"{API}/plans", headers=headers)).json()
    assert plans[0]["name"] == "Cut" and plans[0]["goals"]["kcal"] == 2200
    meal = plans[0]["meals"][0]
    assert meal["name"] == "08:00" and meal["items"][0]["grams"] == 120  # 2 x 60 g
    assert meal["items"][0]["item"]["salt"] == pytest.approx(0.35)
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert [(e["time"], e["grams"], e["note"]) for e in d["entries"]] == [("08:10", 60, "ok")]
    # Opnieuw: niets dubbel
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["items"] == 0
    d = (await client.get(f"{API}/dagboek?day=2026-11-03", headers=headers)).json()
    assert len(d["entries"]) == 1
    assert len((await client.get(f"{API}/plans", headers=headers)).json()) == 1
    assert date.fromisoformat(plans[0]["start"]) == date(2026, 11, 1)
