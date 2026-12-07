"""Muziek per map en profielen (plugin muziekmappen, docs/muziekmappen.md)."""

from __future__ import annotations

import pytest

from app import muziekmappen, plugins
from app.main import app
from app.plugins import catalog, runtime
from tests.test_files import mkdir
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import make, people  # noqa: F401
from tests.test_media_scanner import scan, upload, world  # noqa: F401
from tests.test_media_sessions import maker
from tests.test_shares import share_with

pytestmark = pytest.mark.anyio
API = "/api/v1/muziekmappen"
JPG = b"\xff\xd8\xff" + b"j" * 50


def test_manifest_en_namen():
    p = catalog.by_id()["muziekmappen"]
    assert p.builtin and p.default_on and not p.migrations and not p.tasks
    assert muziekmappen._is_cover("Cover.JPG") and muziekmappen._is_cover("folder.png")
    assert not muziekmappen._is_cover("cover.txt") and not muziekmappen._is_cover("x.jpg")


@pytest.fixture
async def rt(people, client):  # noqa: F811
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _bib(client, p):
    lib = await mkdir(client, p["jonas"], p["top"], "Muziek")
    rock = await mkdir(client, p["jonas"], lib, "Rock")
    await upload(client, p["jonas"], rock, "cover.jpg", JPG)
    await upload(client, p["jonas"], rock, "b.mp3", None)
    await upload(client, p["jonas"], rock, "a.mp3", None)
    await upload(client, p["jonas"], rock, "notes.txt", b"tekst")
    await mkdir(client, p["jonas"], lib, "Jazz")
    r = await make(client, p["jonas"], lib, kind="music")
    assert r.status_code == 201, r.text
    return r.json()["id"], lib, rock


async def test_mappen_afbeelding_en_instellingen(people, client, rt):  # noqa: F811
    p = people
    lib_id, lib, rock = await _bib(client, p)
    r = await client.get(f"{API}/libraries/{lib_id}/folders/root", headers=p["jonas"])
    assert r.status_code == 200, r.text
    root = r.json()
    assert root["folder"]["id"] == lib and root["can_edit"] and root["path"] == []
    cards = {c["name"]: c for c in root["folders"]}
    assert set(cards) == {"Rock", "Jazz"}
    assert cards["Rock"]["image_id"] and cards["Jazz"]["image_id"] is None

    view = (await client.get(f"{API}/libraries/{lib_id}/folders/{rock}", headers=p["jonas"])).json()
    assert [t["title"] for t in view["tracks"]] == ["a", "b"]  # op naam, zonder notes.txt
    assert [x["name"] for x in view["path"]] == [lib_name(root)]
    assert [x["name"] for x in view["images"]] == ["cover.jpg"]

    # Eigen naam en volgorde; een afbeelding van buiten de map mag niet
    url = f"{API}/libraries/{lib_id}/folders/{rock}/settings"
    r = await client.put(url, json={"title": "Rock!", "sort": "added"}, headers=p["jonas"])
    assert r.status_code == 200, r.text
    r = await client.put(url, json={"image_id": lib}, headers=p["jonas"])
    assert r.status_code == 422
    view = (await client.get(f"{API}/libraries/{lib_id}/folders/{rock}", headers=p["jonas"])).json()
    assert view["folder"]["title"] == "Rock!" and view["settings"]["sort"] == "added"
    assert [t["title"] for t in view["tracks"]] == ["a", "b"]  # a kwam als laatste

    # Bas: niets tot gedeeld, dan lezen maar niet wijzigen
    r = await client.get(f"{API}/libraries/{lib_id}/folders/root", headers=p["bas"])
    assert r.status_code == 404
    await share_with(client, p["jonas"], lib, user_id=p["bas_id"], permission="read")
    view = (await client.get(f"{API}/libraries/{lib_id}/folders/{rock}", headers=p["bas"])).json()
    assert len(view["tracks"]) == 2 and not view["can_edit"]
    r = await client.put(url, json={"title": "x"}, headers=p["bas"])
    assert r.status_code == 403
    # Een map buiten de bibliotheek: 404
    r = await client.get(f"{API}/libraries/{lib_id}/folders/{p['top']}", headers=p["jonas"])
    assert r.status_code == 404


def lib_name(root: dict) -> str:
    return root["folder"]["name"]


async def test_profielen(people, client, rt):  # noqa: F811
    p = people
    _, lib, rock = await _bib(client, p)
    await scan(p["settings"])
    listing = (await client.get(f"/api/v1/files/{rock}/children", headers=p["jonas"])).json()
    tracks = [n["id"] for n in listing["children"] if n["name"].endswith(".mp3")]
    pl = (
        await client.post("/api/v1/media/playlists", json={"name": "Favo"}, headers=p["jonas"])
    ).json()
    r = await client.post(
        f"/api/v1/media/playlists/{pl['id']}/items", json={"node_ids": tracks}, headers=p["jonas"]
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/profiles", headers=p["bas"])).json() == []
    # Bas mag de lijst van Jonas niet op zijn profiel zetten
    r = await client.put(f"{API}/public/{pl['id']}", json={"public": True}, headers=p["bas"])
    assert r.status_code == 404
    r = await client.put(f"{API}/public/{pl['id']}", json={"public": True}, headers=p["jonas"])
    assert r.json() == [pl["id"]]
    cards = (await client.get(f"{API}/profiles", headers=p["bas"])).json()
    assert len(cards) == 1 and cards[0]["playlists"] == 1 and not cards[0]["me"]
    jonas_id = cards[0]["user_id"]
    prof = (await client.get(f"{API}/profiles/{jonas_id}", headers=p["bas"])).json()
    assert prof["playlists"][0]["item_count"] == 0  # Bas mag de nummers (nog) niet lezen
    await share_with(client, p["jonas"], lib, user_id=p["bas_id"], permission="read")
    detail = await client.get(f"{API}/profiles/{jonas_id}/playlists/{pl['id']}", headers=p["bas"])
    assert detail.status_code == 200 and len(detail.json()["items"]) == 2
    # Gast: niet; van het profiel af: weg
    assert (await client.get(f"{API}/profiles", headers=p["gijs"])).status_code == 403
    await client.put(f"{API}/public/{pl['id']}", json={"public": False}, headers=p["jonas"])
    r = await client.get(f"{API}/profiles/{jonas_id}/playlists/{pl['id']}", headers=p["bas"])
    assert r.status_code == 404


async def test_uit(people, client, rt):  # noqa: F811
    p = people
    async with maker(p["settings"])() as session:
        await plugins.store(session, "muziekmappen", enabled=False)
    await rt.refresh()
    assert (await client.get(f"{API}/profiles", headers=p["jonas"])).status_code == 404


def test_albums_per_map_puur():
    """Albums per map (Jonas 7-12): elke map één album, wat de tags ook zeggen; een map CD2
    telt als de map erboven; de naam uit Instellen gaat voor; los in de bibliotheek: de tags."""
    import uuid

    from app.media import music

    a, cd, b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def t(dirs, name, **tags):
        return music.TrackIn(node_id=uuid.uuid4(), name=name, dirs=dirs, tags=tags)

    tracks = [
        t([(a, "eminem")], "Eminem - Venom.mp3", album="Kamikaze", artist="Eminem"),
        t([(a, "eminem")], "Eminem - Stan.mp3", album="The Marshall Mathers LP", artist="Eminem"),
        t([(a, "eminem"), (cd, "CD2")], "x.mp3", artist="Eminem"),
        t([(b, "rap trap")], "y.mp3"),
        t([], "los.mp3", album="Los", album_artist="Iemand"),
    ]
    tag_mode = music.group(tracks)
    assert len(tag_mode) == 5
    out = {x.title: x for x in music.group(tracks, {b: "Rap & Trap"})}
    assert set(out) == {"eminem", "Rap & Trap", "Los"}
    assert len(out["eminem"].tracks) == 3 and out["eminem"].album_artist == "Eminem"
    assert out["eminem"].key == f"f|{a}" and out["Los"].key.startswith("a|")


async def test_albums_volgen_de_mappen(people, client, rt):  # noqa: F811
    import uuid

    from app.media import music

    p = people
    lib_id, lib, rock = await _bib(client, p)
    await scan(p["settings"])
    url = f"{API}/libraries/{lib_id}/folders/{rock}/settings"
    r = await client.put(url, json={"title": "Rock!"}, headers=p["jonas"])
    assert r.status_code == 200, r.text
    await music.regroup(p["settings"], uuid.UUID(lib_id))
    r = await client.get(f"/api/v1/media/libraries/{lib_id}/albums", headers=p["jonas"])
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [a["title"] for a in items] == ["Rock!"]
    assert items[0]["track_count"] == 2

    # Een gekozen afbeelding (uit de map) wordt de hoes van het album
    from sqlalchemy import select

    from app.models import MediaAlbum

    view = (await client.get(f"{API}/libraries/{lib_id}/folders/{rock}", headers=p["jonas"])).json()
    auto = view["images"][0]["id"]
    pic = await upload(client, p["jonas"], rock, "eigen.png", JPG)
    r = await client.put(url, json={"title": "Rock!", "image_id": pic}, headers=p["jonas"])
    assert r.status_code == 200, r.text
    await music.regroup(p["settings"], uuid.UUID(lib_id))
    async with maker(p["settings"])() as session:
        album = (await session.scalars(select(MediaAlbum))).one()
        assert album.art["cover"]["node"] == pic != auto
