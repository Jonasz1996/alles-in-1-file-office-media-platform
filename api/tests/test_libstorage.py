"""Opslag per bibliotheek (bugfixronde 1 van 8/12, punt 4: "bij bestanden iedere aparte
bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"), app/libstorage.py:
/beheer → Opslag (alle bibliotheken, GET /api/v1/admin/storage/libraries) en Bestanden (je
eigen, plugin blobinfo, GET /api/v1/blobinfo/libraries)."""

from __future__ import annotations

import uuid

import pytest

from app import libstorage, plugins
from app.main import app
from app.models import MediaLibrary, NasMap
from app.plugins import runtime
from tests.factories import maker
from tests.test_files import mkdir, new_user, put, root

pytestmark = pytest.mark.anyio
ADMIN_API = "/api/v1/admin/storage/libraries"
OWN_API = "/api/v1/blobinfo/libraries"


@pytest.fixture
async def rt(settings):
    plugins.reset_cache()
    libstorage.forget()
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins
    plugins.reset_cache()
    libstorage.forget()


async def library(settings, owner_id, root_id, name, kind="movies", copies=None) -> uuid.UUID:
    async with maker(settings)() as session:
        lib = MediaLibrary(owner_id=owner_id, root_id=uuid.UUID(root_id), kind=kind, name=name)
        lib.copies = copies
        session.add(lib)
        await session.commit()
        return lib.id


async def me(client, headers) -> uuid.UUID:
    return uuid.UUID((await client.get("/api/v1/auth/me", headers=headers)).json()["id"])


async def test_per_bibliotheek_grootte_en_kopieen(client, admin, settings, rt):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    films = await mkdir(client, headers, top, "Films")
    sub = await mkdir(client, headers, films, "Een Film (2020)")
    await put(client, headers, sub, "een.mkv", b"film een")
    await put(client, headers, films, "kopie.mkv", b"film een")  # dezelfde inhoud: één blob
    await put(client, headers, films, "twee.mkv", b"film twee")
    weg = (await put(client, headers, films, "weg.mkv", b"in de prullenbak")).json()["id"]
    assert (await client.delete(f"/api/v1/files/{weg}", headers=headers)).status_code == 204
    await put(client, headers, top, "los.txt", b"buiten")
    owner = await me(client, headers)
    lib = await library(settings, owner, films, "Films")

    r = await client.get(ADMIN_API, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    [row] = out["libraries"]
    assert row["id"] == str(lib) and row["name"] == "Films" and row["kind"] == "movies"
    assert row["root_id"] == films and row["owner"]
    assert (row["files"], row["logical"], row["unique"]) == (3, 8 + 8 + 9, 8 + 9)
    # één server: één kopie
    assert (row["copies"], row["source"], row["nas"], row["stored"]) == (1, "single", False, 17)
    assert (out["outside_files"], out["outside_bytes"]) == (1, len(b"buiten"))
    assert out["split"] is False and out["default_copies"] is None

    # Vijf minuten in het geheugen; fresh telt opnieuw
    await put(client, headers, films, "drie.mkv", b"drie")
    assert (await client.get(ADMIN_API, headers=headers)).json()["libraries"][0]["files"] == 3
    again = (await client.get(ADMIN_API, params={"fresh": True}, headers=headers)).json()
    assert again["libraries"][0]["files"] == 4 and again["libraries"][0]["unique"] == 21

    # Met PLATFORM_BLOB_SPLIT: de eigen keuze van de bibliotheek of de standaard van het cluster
    settings.blob_split, settings.blob_default_copies = True, 3
    try:
        row = (await client.get(ADMIN_API, headers=headers)).json()["libraries"][0]
        assert (row["copies"], row["source"], row["stored"]) == (3, "default", 21 * 3)
        async with maker(settings)() as session:
            (await session.get(MediaLibrary, lib)).copies = 2
            await session.commit()
        out = (await client.get(ADMIN_API, headers=headers)).json()
        assert out["default_copies"] == 3 and out["split"] is True
        row = out["libraries"][0]
        assert (row["copies"], row["source"], row["stored"]) == (2, "library", 21 * 2)
        # Op de NAS: één kopie, daar
        async with maker(settings)() as session:
            session.add(NasMap(library_id=lib, folder="media/Films", enabled=True))
            await session.commit()
        row = (await client.get(ADMIN_API, headers=headers)).json()["libraries"][0]
        assert (row["copies"], row["source"], row["nas"], row["stored"]) == (1, "nas", True, 21)
    finally:
        settings.blob_split = False

    # Cluster zonder split: de opslag beslist
    settings.mode = "cluster"
    try:
        async with maker(settings)() as session:
            await session.delete(await session.get(NasMap, lib))
            await session.commit()
        row = (await client.get(ADMIN_API, headers=headers)).json()["libraries"][0]
        assert (row["copies"], row["source"], row["stored"]) == (None, "storage", None)
    finally:
        settings.mode = "standalone"


async def test_eigen_bibliotheken_in_bestanden(client, admin, settings, rt):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    mine = await mkdir(client, headers, top, "Muziek")
    await put(client, headers, mine, "nummer.flac", b"muziek")
    await library(settings, await me(client, headers), mine, "Muziek", kind="music")

    other = await new_user(client, headers, "ander@example.com")
    their_top = (await root(client, other))["folder"]["id"]
    theirs = await mkdir(client, other, their_top, "Series")
    await put(client, other, theirs, "aflevering.mkv", b"serie!")
    await put(client, other, their_top, "notities.txt", b"los")
    await library(settings, await me(client, other), theirs, "Series", kind="shows")

    # Elk ziet alleen zijn eigen bibliotheken, en wat buiten die van hem valt
    out = (await client.get(OWN_API, headers=other)).json()
    assert [(x["name"], x["files"], x["logical"]) for x in out["libraries"]] == [("Series", 1, 6)]
    assert "owner" not in out["libraries"][0]
    assert (out["outside_files"], out["outside_bytes"]) == (1, 3)
    mine_out = (await client.get(OWN_API, headers=headers)).json()
    assert [x["name"] for x in mine_out["libraries"]] == ["Muziek"]
    # De beheerder ziet ze allemaal, met de eigenaar
    everything = (await client.get(ADMIN_API, headers=headers)).json()
    assert sorted(x["name"] for x in everything["libraries"]) == ["Muziek", "Series"]
    assert (await client.get(ADMIN_API, headers=other)).status_code == 403

    # Plugin uit: de route bestaat niet
    async with maker(settings)() as session:
        await plugins.store(session, "blobinfo", installed=True, enabled=False)
    await rt.refresh()
    assert (await client.get(OWN_API, headers=other)).status_code == 404


async def test_blokken_met_mappen_totaal_en_volgorde(client, admin, settings, rt):
    """Jonas 8-12: bovenaan een totaalregel (grootte, bestanden, vrij), dan elke bibliotheek
    (ook Bestanden, wat erbuiten valt) als blok met haar mappen; volgorde en dichtgeklapte blokken
    per gebruiker."""
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    series = await mkdir(client, headers, top, "Series")
    show_b = await mkdir(client, headers, series, "B-serie")
    show_a = await mkdir(client, headers, series, "A-serie")
    await put(client, headers, show_a, "s01e01.mkv", b"aflevering")
    await put(client, headers, series, "los.nfo", b"nfo")
    weg = await mkdir(client, headers, series, "Weg")
    assert (await client.delete(f"/api/v1/files/{weg}", headers=headers)).status_code == 204
    werk = await mkdir(client, headers, top, "Werk")
    await put(client, headers, werk, "plan.txt", b"plan")
    await put(client, headers, top, "notitie.txt", b"notitie")
    await put(client, headers, top, "kopie.mkv", b"aflevering")  # zelfde inhoud als in Series
    lib = await library(settings, await me(client, headers), series, "Series", kind="shows")

    out = (await client.get(OWN_API, headers=headers)).json()
    [row] = out["libraries"]
    assert [f["name"] for f in row["folders"]] == ["A-serie", "B-serie"]
    assert row["folders"][0]["id"] == show_a and row["folders"][1]["id"] == show_b
    assert (row["more_folders"], row["loose_files"]) == (0, 1)
    # Bestanden: je eigen hoofdmap zonder de hoofdmap van de bibliotheek
    outside = out["outside"]
    assert [f["name"] for f in outside["folders"]] == ["Werk"]
    assert outside["root_id"] == top and outside["loose_files"] == 2
    assert (out["outside_files"], out["outside_bytes"]) == (3, 4 + 7 + 10)
    # Ontdubbeld: de kopie van de aflevering neemt buiten de bibliotheek niets extra in
    assert (outside["unique"], outside["copies"], outside["source"]) == (4 + 7, 1, "single")
    assert outside["stored"] == 11
    assert (out["total_files"], out["total_bytes"]) == (5, 10 + 3 + 4 + 7 + 10)
    assert out["free_bytes"] > 0 and out["quota_bytes"] is None
    assert out["layout"] == {"order": [], "closed": []}

    # Volgorde en dichtgeklapt: per gebruiker bewaard
    layout = {"order": [str(lib), "outside", str(lib)], "closed": ["outside"]}
    r = await client.put("/api/v1/blobinfo/layout", json=layout, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"order": [str(lib), "outside"], "closed": ["outside"]}
    again = (await client.get(OWN_API, headers=headers)).json()
    assert again["layout"] == {"order": [str(lib), "outside"], "closed": ["outside"]}
    bad = {"order": ["<script>"], "closed": []}
    assert (
        await client.put("/api/v1/blobinfo/layout", json=bad, headers=headers)
    ).status_code == 422
    other = await new_user(client, headers, "ander@example.com")
    assert (await client.get(OWN_API, headers=other)).json()["layout"]["order"] == []

    # Met een quotum: wat er nog bij kan
    async with maker(settings)() as session:
        from app.models import User

        u = await session.get(User, await me(client, headers))
        u.quota_bytes = 1000
        await session.commit()
    capped = (await client.get(OWN_API, headers=headers)).json()
    assert capped["quota_bytes"] == 1000 and 0 < capped["free_bytes"] <= 1000 - 34


async def test_secties_snel_zonder_tellen(client, admin, settings, rt):
    """Jonas 8-12 (de lijst per bibliotheek): /sections geeft meteen je bibliotheken met hun
    hoofdmap en je volgorde, zonder te tellen; een bibliotheek in de prullenbak en die van
    iemand anders niet."""
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    games = await mkdir(client, headers, top, "Games")
    boeken = await mkdir(client, headers, top, "boeken")
    oud = await mkdir(client, headers, top, "Oud")
    mine = await me(client, headers)
    lib_games = await library(settings, mine, games, "Games", kind="games")
    lib_boeken = await library(settings, mine, boeken, "boeken", kind="books")
    await library(settings, mine, oud, "Oud")
    assert (await client.delete(f"/api/v1/files/{oud}", headers=headers)).status_code == 204
    other = await new_user(client, headers, "ander2@example.com")
    zijn = await mkdir(client, other, (await root(client, other))["folder"]["id"], "Films")
    await library(settings, await me(client, other), zijn, "Films")

    called = []
    real = libstorage.overview

    async def counting(*a, **k):
        called.append(1)
        return await real(*a, **k)

    libstorage.overview = counting
    try:
        out = (await client.get("/api/v1/blobinfo/sections", headers=headers)).json()
    finally:
        libstorage.overview = real
    assert not called  # niets geteld
    assert out["root_id"] == top
    assert [(s["name"], s["kind"], s["root_id"]) for s in out["sections"]] == [
        ("boeken", "books", boeken),
        ("Games", "games", games),
    ]
    assert {s["id"] for s in out["sections"]} == {str(lib_games), str(lib_boeken)}
    assert out["layout"] == {"order": [], "closed": []}
    layout = {"order": [str(lib_games), "outside"], "closed": [str(lib_boeken)]}
    assert (
        await client.put("/api/v1/blobinfo/layout", json=layout, headers=headers)
    ).status_code == 200
    again = (await client.get("/api/v1/blobinfo/sections", headers=headers)).json()
    assert again["layout"] == layout
    assert (await client.get("/api/v1/blobinfo/sections", headers=other)).json()["layout"] == {
        "order": [],
        "closed": [],
    }
