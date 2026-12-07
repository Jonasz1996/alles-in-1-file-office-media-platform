"""Boodschappen (plugin boodschappen, routers/boodschappen.py, app/boodschappen.py): lijsten,
delen, afdelingen, samenvoegen, suggesties, overnemen uit Thuis, recepten via de haak; uit = 404."""

from __future__ import annotations

import uuid

import pytest

from app import boodschappen as B
from app import events
from app.main import app
from app.models import HomeItem
from app.plugins import catalog, runtime
from app.routers import boodschappen as R
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/boodschappen"


def test_manifest():
    p = catalog.by_id()["boodschappen"]
    assert p.builtin and p.default_on and p.migrations == ("0052",)
    assert ("shopping_add", "app.routers.boodschappen:hook_add") in p.hooks


@pytest.mark.parametrize(
    ("line", "amount", "name"),
    [
        ("2 kg appels", "2 kg", "appels"),
        ("- 500 g gehakt", "500 g", "gehakt"),
        ("melk x3", "x3", "melk"),
        ("1/2 l room", "1/2 l", "room"),
        ("6 blikjes cola", "6 blikjes", "cola"),
        ("7up", "", "7up"),
        ("brood", "", "brood"),
    ],
)
def test_hoeveelheid(line, amount, name):
    assert B.split_amount(line) == (amount, name)


@pytest.mark.parametrize(
    ("name", "cat"),
    [
        ("Appels", "groenten-fruit"),
        ("appelsap", "dranken"),
        ("kippenbouillon", "conserven-sauzen"),
        ("kipfilet", "vlees-vis"),
        ("Volle melk", "zuivel"),
        ("wc-papier", "huishouden"),
        ("kattenvoer", "dieren"),
        ("Pindakaas", "ontbijt"),
        ("iets onbekends", "overig"),
    ],
)
def test_afdeling_raden(name, cat):
    assert B.guess(name) == cat
    assert cat in B.CATEGORIES


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def other(client, settings, email="ines@example.com") -> tuple[dict, str]:
    async with maker(settings)() as session:
        u = await create_user(session, email, display_name="Ines")
        await session.commit()
        uid = str(u.id)
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, uid


async def test_lijst_items_samenvoegen_afvinken(client, admin, settings, rt):
    headers, _ = admin
    assert (await client.get(API, headers=headers)).json() == []
    r = await client.post(API, json={"name": "Week"}, headers=headers)
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    r = await client.post(
        f"{API}/{lid}/items", json={"text": "2 kg appels\nmelk\n\n- brood"}, headers=headers
    )
    assert r.json()["added"] == 3
    # Nog eens appels: geen tweede regel, de hoeveelheid komt erbij
    r = await client.post(f"{API}/{lid}/items", json={"text": "1 kg Appels"}, headers=headers)
    assert r.json()["added"] == 1
    d = (await client.get(f"{API}/{lid}", headers=headers)).json()
    by = {i["name"]: i for i in d["items"]}
    assert len(d["items"]) == 3 and by["appels"]["amount"] == "2 kg + 1 kg"
    assert by["appels"]["category"] == "groenten-fruit" and by["melk"]["category"] == "zuivel"
    assert d["categories"][0] == "groenten-fruit" and d["list"]["owner"] is True

    # Zelf een afdeling kiezen: die onthoudt de lijst voor de volgende keer
    r = await client.patch(
        f"{API}/{lid}/items/{by['brood']['id']}", json={"category": "diepvries"}, headers=headers
    )
    assert r.json()["category"] == "diepvries"
    r = await client.patch(
        f"{API}/{lid}/items/{by['brood']['id']}", json={"category": "nergens"}, headers=headers
    )
    assert r.status_code == 422
    r = await client.patch(
        f"{API}/{lid}/items/{by['melk']['id']}", json={"checked": True}, headers=headers
    )
    assert r.json()["checked"] is True and r.json()["checked_at"]
    assert (await client.get(API, headers=headers)).json()[0]["open"] == 2
    r = await client.post(f"{API}/{lid}/opruimen", headers=headers)
    assert r.json() == {"removed": 1}
    # Suggesties: melk (gekocht, niet meer op de lijst); appels staat er nog op
    s = (await client.get(f"{API}/{lid}/suggesties", headers=headers)).json()
    assert [x["name"] for x in s] == ["melk"] and s[0]["times"] == 1
    assert (await client.get(f"{API}/{lid}/suggesties?q=app", headers=headers)).json() == []
    await client.delete(f"{API}/{lid}/items/{by['brood']['id']}", headers=headers)
    r = await client.post(f"{API}/{lid}/items", json={"text": "brood"}, headers=headers)
    assert r.json()["items"][0]["category"] == "diepvries"


async def test_delen_en_live(client, admin, settings, rt):
    headers, _ = admin
    ines, ines_id = await other(client, settings)
    lid = (await client.post(API, json={"name": "Samen"}, headers=headers)).json()["id"]
    assert (await client.get(f"{API}/{lid}", headers=ines)).status_code == 404
    r = await client.post(f"{API}/{lid}/leden", json={"user_ids": [ines_id]}, headers=ines)
    assert r.status_code == 404  # ziet de lijst nog niet
    seen = []
    events.taps.append(lambda t, d: seen.append((t, d)))
    try:
        r = await client.post(f"{API}/{lid}/leden", json={"user_ids": [ines_id]}, headers=headers)
        assert r.json() == {"added": 1}
        r = await client.post(f"{API}/{lid}/items", json={"text": "kaas"}, headers=ines)
        assert r.json()["added"] == 1
    finally:
        events.taps.pop()
    assert ("boodschappen.changed", {"list_id": lid}) in seen
    lists = (await client.get(API, headers=ines)).json()
    assert lists[0]["shared"] and not lists[0]["owner"]
    # Een lid hernoemt of verwijdert niet; het kan wel weggaan
    assert (await client.patch(f"{API}/{lid}", json={"name": "x"}, headers=ines)).status_code == 403
    assert (await client.delete(f"{API}/{lid}", headers=ines)).status_code == 204
    assert (await client.get(API, headers=ines)).json() == []
    assert (await client.get(f"{API}/{lid}", headers=headers)).json()["items"][0]["name"] == "kaas"


async def test_oude_lijst_van_thuis_en_recepten(client, admin, settings, rt):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    async with maker(settings)() as session:
        session.add(
            HomeItem(
                user_id=uuid.UUID(me["id"]),
                kind="grocery",
                title="bloem",
                data={"hoeveelheid": "1 kg", "gekocht": False},
            )
        )
        await session.commit()
    lists = (await client.get(API, headers=headers)).json()
    assert [x["name"] for x in lists] == ["Boodschappen"] and lists[0]["open"] == 1
    lid = lists[0]["id"]
    items = (await client.get(f"{API}/{lid}", headers=headers)).json()["items"]
    assert items[0]["name"] == "bloem" and items[0]["amount"] == "1 kg"
    # De haak: een recept op de lijst zet het hier
    async with maker(settings)() as session:
        n = await R.hook_add(
            session, uuid.UUID(me["id"]), [("2", "eieren"), ("", "bloem")], "Pannenkoeken"
        )
    assert n == 2
    items = (await client.get(f"{API}/{lid}", headers=headers)).json()["items"]
    assert {i["name"]: i["recipe"] for i in items} == {"bloem": "", "eieren": "Pannenkoeken"}


async def test_uit_is_404(client, admin, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/boodschappen/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(API, headers=headers)).status_code == 404
