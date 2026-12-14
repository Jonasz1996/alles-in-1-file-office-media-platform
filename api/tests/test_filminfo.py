"""Film- en serie-info (plugin filminfo, docs/filminfo.md): TMDB-antwoord verdedigend lezen,
foto's via art (nooit een adres van TMDB naar de browser), cache, en uit = geen route."""

from __future__ import annotations

import pytest
from sqlalchemy import update

from app import filminfo, plugins
from app.main import app
from app.media.providers import art, http, secrets, tmdb
from app.models import MediaItem
from app.plugins import catalog, runtime
from tests.test_files import mkdir
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import make, people  # noqa: F401
from tests.test_media_scanner import items, scan, upload, world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio

MOVIE = {
    "tagline": "Een zin",
    "status": "Released",
    "genres": [{"name": "Actie"}, {"name": "Actie"}, {"name": 3}],
    "vote_average": 8.2,
    "vote_count": 1200,
    "original_language": "en",
    "production_countries": [{"iso_3166_1": "US"}],
    "production_companies": [{"name": "Studio A"}],
    "release_date": "1999-03-31",
    "runtime": 136,
    "budget": 63000000,
    "imdb_id": "tt0133093",
    "credits": {
        "cast": [
            {"name": "Acteur Een", "character": "Neo", "profile_path": "/a1.jpg"},
            {"name": "Acteur Twee", "character": None, "profile_path": "https://evil/x.jpg"},
            {"name": None},
        ],
        "crew": [
            {"name": "Regisseur", "job": "Director"},
            {"name": "Regisseur", "job": "Director"},
            {"name": "Schrijver", "job": "Screenplay"},
            {"name": "Iemand", "job": "Catering"},
        ],
    },
    "videos": {
        "results": [
            {"site": "Vimeo", "type": "Trailer", "key": "abcdefgh"},
            {"site": "YouTube", "type": "Teaser", "key": "teaser123", "official": True},
            {"site": "YouTube", "type": "Trailer", "key": "trailer12", "official": False},
            {"site": "YouTube", "type": "Trailer", "key": "officiel1", "official": True},
            {"site": "YouTube", "type": "Trailer", "key": "<script>"},
        ]
    },
}


def test_manifest_en_lezen():
    p = catalog.by_id()["filminfo"]
    assert p.builtin and p.default_on and not p.migrations and not p.tasks
    out = tmdb.extras_of(MOVIE, "movie")
    assert out["genres"] == ["Actie"]
    assert out["directors"] == ["Regisseur"] and out["writers"] == ["Schrijver"]
    assert [c["name"] for c in out["cast"]] == ["Acteur Een", "Acteur Twee"]
    assert out["cast"][0]["photo"] == "/a1.jpg" and out["cast"][1]["photo"] is None
    assert out["trailer"] == "officiel1"
    assert (out["imdb"], out["released"], out["runtime"]) == ("tt0133093", "1999-03-31", 136)
    # Rommel geeft lege velden, nooit een fout
    junk = tmdb.extras_of({"credits": "x", "videos": [1], "genres": None, "runtime": "lang"}, "tv")
    assert junk["cast"] == [] and junk["trailer"] is None and junk["seasons"] is None


class FakeTmdb(tmdb.Tmdb):
    calls = 0

    async def extras(self, kind, number, lang="nl-NL"):
        FakeTmdb.calls += 1
        assert (kind, number, lang) == ("movie", 603, "nl-NL")
        return tmdb.extras_of(MOVIE, kind)


@pytest.fixture
async def rt(people, client):  # noqa: F811
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_info_bij_een_film(people, client, rt, monkeypatch):  # noqa: F811
    p = people
    filminfo.clear()
    FakeTmdb.calls = 0
    settings = p["settings"]
    lib = await mkdir(client, p["jonas"], p["top"], "Bioscoop")
    await upload(client, p["jonas"], lib, "The Matrix (1999).mkv")
    r = await make(client, p["jonas"], lib, kind="movies", online=True)
    assert r.status_code == 201, r.text
    await scan(settings)
    item = (await items(settings, r.json()["id"]))["The Matrix (1999).mkv"]
    url = f"/api/v1/filminfo/items/{item.node_id}"

    async def no_load(session, s):
        return None

    monkeypatch.setattr(secrets, "load", no_load)
    monkeypatch.setattr(secrets, "usable", lambda: True)
    monkeypatch.setattr(tmdb, "provider", lambda: FakeTmdb(settings, "k"))
    fetched = []

    async def get_image(provider, address):
        fetched.append(address)
        return type("F", (), {"body": b"img"})()

    async def store(s, bodies, *, tmp=False):
        assert tmp is True
        return ["a" * 64 for _ in bodies]

    monkeypatch.setattr(http, "get_image", get_image)
    monkeypatch.setattr(art, "store", store)

    # Niet gekoppeld: null
    r = await client.get(url, headers=p["jonas"])
    assert r.status_code == 200 and r.json() is None
    async with maker(settings)() as session:
        await session.execute(
            update(MediaItem)
            .where(MediaItem.node_id == item.node_id)
            .values(ids={"tmdb": "603"}, match_state="matched")
        )
        await session.commit()
    r = await client.get(url, headers=p["jonas"])
    body = r.json()
    assert body["tagline"] == "Een zin" and body["trailer"] == "officiel1"
    assert body["cast"][0]["photo"].startswith("/api/v1/media/art/" + "a" * 64 + "/w256.webp?exp=")
    assert body["cast"][1]["photo"] is None
    assert len(fetched) == 1 and fetched[0].endswith("/w185/a1.jpg")
    # Uit de cache: geen tweede vraag naar TMDB
    await client.get(url, headers=p["jonas"])
    assert FakeTmdb.calls == 1
    # Bas ziet de bibliotheek niet: 404
    assert (await client.get(url, headers=p["bas"])).status_code == 404

    async with maker(settings)() as session:
        await plugins.store(session, "filminfo", enabled=False)
        await session.commit()
    await rt.refresh()
    assert (await client.get(url, headers=p["jonas"])).status_code == 404
