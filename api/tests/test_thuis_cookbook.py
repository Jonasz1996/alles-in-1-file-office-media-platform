"""Recepten als vervanger van Nextcloud Cookbook (plugin thuis-recepten; app/thuis/cookbook.py,
docs/thuis.md): overnemen uit de map Recipes in Bestanden en via de API van Cookbook
(nagebootst met httpx.MockTransport), microdata, het overzicht en exporteren."""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest

from app.main import app
from app.plugins import runtime
from app.thuis import cookbook
from app.thuis import herinneringen as H
from app.thuis import recepten as R

pytestmark = pytest.mark.anyio
REC = "/api/v1/thuis/recepten"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"

COOKBOOK = {
    "id": "4711",
    "name": "Stoofvlees met friet",
    "description": "Zoals bij oma.",
    "url": "https://koken.test/stoofvlees",
    "image": "https://koken.test/stoofvlees.jpg",
    "prepTime": "PT0H20M",
    "cookTime": "PT2H30M",
    "totalTime": "PT2H50M",
    "recipeCategory": "Hoofdgerecht",
    "keywords": "vlees,Belgisch,winter",
    "dateCreated": "2023-01-01T10:00:00+0000",
    "recipeYield": 4,
    "tool": ["Gietijzeren pot"],
    "recipeIngredient": ["1 kg runderstoofvlees", "2 uien", "33 cl bruin bier"],
    "recipeInstructions": ["Vlees aanbraden.", "Uien erbij.", "Bier erbij en 2,5 uur stoven."],
    "nutrition": {
        "@type": "NutritionInformation",
        "calories": "650 kcal",
        "proteinContent": "45 g",
    },
}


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


async def mkdir(client, headers, parent, name) -> str:
    r = await client.post(f"/api/v1/files/{parent}/folders", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def put(client, headers, parent, name, data: bytes) -> str:
    r = await client.put(
        f"/api/v1/files/{parent}/upload", params={"name": name}, content=data, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_cookbook_json_wordt_een_recept():
    found = R.recipe_data(COOKBOOK)
    d = found["data"]
    assert found["title"] == "Stoofvlees met friet"
    assert d["porties"] == 4 and d["voorbereiding_min"] == 20 and d["bereiding_min"] == 150
    assert "totaal_min" not in d  # 20 + 150 = 170 = totalTime: niets extra
    assert d["gereedschap"] == ["Gietijzeren pot"]
    assert d["voeding"] == ["Energie: 650 kcal", "Eiwit: 45 g"]
    assert d["labels"] == ["vlees", "Belgisch", "winter"] and d["categorie"] == "Hoofdgerecht"
    assert d["bron"] == "https://koken.test/stoofvlees" and d["notities"] == "Zoals bij oma."
    assert d["stappen"].split("\n")[2] == "Bier erbij en 2,5 uur stoven."
    # En terug: schema.org zoals Cookbook het bewaart
    back = R.to_schema(found["title"], d)
    assert back["prepTime"] == "PT0H20M" and back["cookTime"] == "PT2H30M"
    assert back["totalTime"] == "PT2H50M" and back["recipeYield"] == 4
    assert back["keywords"] == "vlees,Belgisch,winter" and back["tool"] == ["Gietijzeren pot"]
    assert back["nutrition"]["calories"] == "650 kcal"
    assert back["recipeInstructions"][0] == "Vlees aanbraden."
    assert R.recipe_data(back)["data"] == d


def test_microdata_zonder_json_ld():
    page = """<html><body><div itemscope itemtype="https://schema.org/Recipe">
      <h1 itemprop="name">Wafels</h1>
      <span itemprop="author" itemscope itemtype="https://schema.org/Person">
        <span itemprop="name">Oma</span></span>
      <meta itemprop="prepTime" content="PT15M">
      <img itemprop="image" src="https://x.test/w.jpg">
      <span itemprop="recipeYield">8 stuks</span>
      <ul><li itemprop="recipeIngredient">500 g bloem</li>
          <li itemprop="recipeIngredient">4 <b>eieren</b></li></ul>
      <div itemprop="nutrition" itemscope itemtype="https://schema.org/NutritionInformation">
        <span itemprop="calories">300 kcal</span></div>
      <ol><li itemprop="recipeInstructions">Beslag maken.</li>
          <li itemprop="recipeInstructions">Bakken.</li></ol>
    </div></body></html>"""
    found = R.parse(page, "https://x.test/wafels")
    d = found["data"]
    assert found["title"] == "Wafels"  # niet "Oma": dat is de naam van de auteur
    assert d["ingredienten"] == ["500 g bloem", "4 eieren"] and d["porties"] == 8
    assert d["stappen"] == "Beslag maken.\nBakken." and d["voorbereiding_min"] == 15
    assert d["foto_url"] == "https://x.test/w.jpg" and d["voeding"] == ["Energie: 300 kcal"]
    with pytest.raises(R.NoRecipe):
        R.parse('<div itemscope itemtype="https://schema.org/Recipe"><b itemprop="name">x</b>')


async def test_overnemen_uit_de_map_recipes(client, admin, settings, rt):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    recipes = await mkdir(client, headers, me["root_id"], "Recipes")
    one = await mkdir(client, headers, recipes, "Stoofvlees met friet")
    await put(client, headers, one, "recipe.json", json.dumps(COOKBOOK).encode())
    await put(client, headers, one, "full.jpg", JPEG)
    await put(client, headers, one, "thumb.jpg", JPEG[:-2])
    two = await mkdir(client, headers, recipes, "Soep")
    soep = {"name": "Soep", "recipeIngredient": ["1 l water"], "recipeInstructions": "Koken"}
    await put(client, headers, two, "recipe.json", json.dumps(soep).encode())
    await mkdir(client, headers, recipes, "Leeg")  # geen recipe.json: telt niet

    r = await client.post(f"{REC}/import/cookbook", json={"folder_id": recipes}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"recipes": 2, "photos": 1, "skipped": 0}
    items = {i["title"]: i for i in (await client.get(REC, headers=headers)).json()["items"]}
    stoof = (
        await client.get(f"{REC}/{items['Stoofvlees met friet']['id']}", headers=headers)
    ).json()
    assert stoof["source"] == "cookbook:4711" and stoof["data"]["gereedschap"] == [
        "Gietijzeren pot"
    ]
    assert [f["name"] for f in stoof["files"]] == ["foto.jpg"]
    assert stoof["data"]["foto"] == stoof["files"][0]["id"]
    # Opnieuw: niets dubbel
    r = await client.post(f"{REC}/import/cookbook", json={"folder_id": recipes}, headers=headers)
    assert r.json() == {"recipes": 0, "photos": 0, "skipped": 2}
    # Eén receptmap rechtstreeks kiezen kan ook
    r = await client.post(f"{REC}/import/cookbook", json={"folder_id": one}, headers=headers)
    assert r.json()["skipped"] == 1
    # Overzicht voor de filter op categorie en labels
    o = (await client.get(f"{REC}/overzicht", headers=headers)).json()
    assert o["categories"] == [{"name": "Hoofdgerecht", "n": 1}] and o["uncategorized"] == 1
    assert {"name": "winter", "n": 1} in o["labels"]
    # Exporteren in de vorm van Cookbook
    r = await client.get(f"{REC}/export", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == [
        "Soep/recipe.json",
        "Stoofvlees met friet/full.jpg",
        "Stoofvlees met friet/recipe.json",
    ]
    doc = json.loads(z.read("Stoofvlees met friet/recipe.json"))
    assert doc["name"] == "Stoofvlees met friet" and doc["image"] == "full.jpg"
    assert doc["recipeIngredient"] == COOKBOOK["recipeIngredient"]
    assert z.read("Stoofvlees met friet/full.jpg") == JPEG
    one_json = (
        await client.get(f"{REC}/{items['Soep']['id']}/recipe.json", headers=headers)
    ).json()
    assert one_json["@type"] == "Recipe" and one_json["recipeInstructions"] == ["Koken"]


async def test_map_van_een_ander_kan_niet(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post(
        f"{REC}/import/cookbook",
        json={"folder_id": "00000000-0000-0000-0000-000000000001"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "thuis_import", r.text


async def test_overnemen_via_de_api_van_cookbook(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization", "")))
        path = request.url.path
        if path.endswith("/api/v1/recipes"):
            return httpx.Response(200, json=[{"recipe_id": 4711, "name": "Stoofvlees met friet"}])
        if path.endswith("/api/v1/recipes/4711"):
            return httpx.Response(200, json=COOKBOOK)
        if path.endswith("/api/v1/recipes/4711/image"):
            assert request.url.params["size"] == "full"
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    real = httpx.AsyncClient

    def fake(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(cookbook.httpx, "AsyncClient", fake)
    body = {
        "url": "https://cloud.test/index.php/apps/cookbook",
        "username": "jonas",
        "password": "app",
    }
    r = await client.post(f"{REC}/import/nextcloud", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"recipes": 1, "photos": 1, "skipped": 0}
    assert seen[0][0] == "/index.php/apps/cookbook/api/v1/recipes"
    assert seen[0][1].startswith("Basic ")
    # Dezelfde id als uit de map: niets dubbel, ook niet tussen beide manieren
    r = await client.post(f"{REC}/import/nextcloud", json=body, headers=headers)
    assert r.json() == {"recipes": 0, "photos": 0, "skipped": 1}
