"""De pagina Torrents: zoeken via Prowlarr, een release kiezen, downloaden, importeren, verzoeken
van gezinsleden, en de torrentsites beheren op /beheer, tegen een nep-Prowlarr en
nep-qBittorrent."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.arr import engine, indexers, torrents
from app.arr import settings as arr_settings
from app.models import TorrentDownload
from tests.arr.test_engine import KEY, maker
from tests.arr.test_qbit import FakeQBit
from tests.arr.test_wanted import make_library
from tests.test_shares import person

pytestmark = pytest.mark.anyio

BASE = "/api/v1/arr/torrents"
ADMIN = "/api/v1/admin/arr/indexers"
SECRET_LINK = f"http://prowlarr:9696/1/download?apikey={KEY}&link=abc"
SCHEMA = [
    {
        "definitionName": "goedesite",
        "implementation": "Cardigann",
        "name": "GoedeSite",
        "protocol": "torrent",
        "privacy": "private",
        "description": "Een site met account",
        "fields": [
            {"name": "definitionFile", "type": "textbox", "hidden": "hidden", "value": "goed"},
            {"name": "username", "label": "Gebruiker", "type": "textbox", "value": ""},
            {
                "name": "password",
                "label": "Wachtwoord",
                "type": "password",
                "privacy": "password",
                "value": "",
            },  # fmt: skip
            {
                "name": "sort",
                "label": "Sorteren",
                "type": "select",
                "value": 0,
                "selectOptions": [{"value": 0, "name": "datum"}, {"value": 1, "name": "seeders"}],
            },  # fmt: skip
        ],
    },
    {"definitionName": "nzb", "name": "Usenet", "protocol": "usenet", "fields": []},
]


class Prowlarr:
    def __init__(self) -> None:
        self.qbit = FakeQBit(password="pw")
        self.sites: dict[int, dict] = {}
        self.posted: list[dict] = []
        self.searches: list[httpx.QueryParams] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "qbittorrent":
            return self.qbit(request)
        if request.headers.get("x-api-key") != KEY:
            return httpx.Response(401)
        path, method = request.url.path, request.method
        if path == "/api/v1/search":
            self.searches.append(request.url.params)
            return httpx.Response(
                200,
                text=json.dumps(
                    [
                        {
                            "guid": "a",
                            "title": "Inception.2010.1080p.WEB-DL.x264-GOED",
                            "size": 4_000_000_000,
                            "seeders": 50,
                            "leechers": 3,
                            "indexer": "Site",
                            "protocol": "torrent",
                            "downloadUrl": SECRET_LINK,
                            "categories": [{"id": 2000, "name": "Movies"}],
                        },  # fmt: skip
                        {
                            "guid": "b",
                            "title": "Inception.2010.720p",
                            "size": 1,
                            "seeders": 900,
                            "protocol": "torrent",
                            "magnetUrl": "magnet:?xt=urn:btih:" + "a" * 40,
                        },  # fmt: skip
                        {"guid": "c", "title": "Usenet", "protocol": "usenet", "downloadUrl": "x"},
                    ]
                ),
            )
        if path == "/api/v1/indexer/schema":
            return httpx.Response(200, text=json.dumps(SCHEMA))
        if path == "/api/v1/appprofile":
            return httpx.Response(200, text=json.dumps([{"id": 7}]))
        if path == "/api/v1/indexerstatus":
            return httpx.Response(200, text="[]")
        if path == "/api/v1/indexer" and method == "GET":
            return httpx.Response(200, text=json.dumps(list(self.sites.values())))
        if path == "/api/v1/indexer" and method == "POST":
            body = json.loads(request.content)
            self.posted.append(body)
            pw = next(f for f in body["fields"] if f["name"] == "password")["value"]
            if pw != "geheim":
                return httpx.Response(
                    400, text=json.dumps([{"errorMessage": "Inloggen bij de site mislukt"}])
                )
            body["id"] = len(self.sites) + 1
            self.sites[body["id"]] = body
            return httpx.Response(201, text=json.dumps(body))
        if path.startswith("/api/v1/indexer/") and path.rsplit("/", 1)[-1].isdigit():
            site_id = int(path.rsplit("/", 1)[-1])
            if site_id not in self.sites:
                return httpx.Response(404)
            if method == "GET":
                return httpx.Response(200, text=json.dumps(self.sites[site_id]))
            if method == "PUT":
                self.sites[site_id] = json.loads(request.content)
                return httpx.Response(202, text=json.dumps(self.sites[site_id]))
            if method == "DELETE":
                del self.sites[site_id]
                return httpx.Response(200)
        if path == "/api/v1/indexer/test":
            body = json.loads(request.content)
            if not body.get("enable"):
                return httpx.Response(400, text=json.dumps([{"errorMessage": "Uit"}]))
            return httpx.Response(200)
        return httpx.Response(404)


@pytest.fixture
async def world(client, admin, settings, monkeypatch):
    w = Prowlarr()
    monkeypatch.setattr(
        arr_settings, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(w))
    )
    imports: list[tuple[str, str]] = []

    async def start_import(source, library):
        imports.append((source, str(library.id)))

    monkeypatch.setattr(engine, "start_import", start_import)
    w.imports = imports
    indexers._schema_cache.clear()
    async with maker(settings)() as session:
        await arr_settings.store_prowlarr(
            session, settings, arr_settings.ProwlarrConf("http://prowlarr:9696", KEY)
        )
        await arr_settings.store_qbit(
            session, settings, arr_settings.QBitConf("http://qbittorrent:8080", "admin", "pw")
        )
    return w


async def test_family_asks_admin_searches_downloads_and_imports(client, admin, settings, world):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "movies", "Films")
    user, _ = await person(client, headers, "gezin@example.nl")

    # Een gezinslid mag niet zoeken, wel vragen
    r = await client.get(f"{BASE}/zoek", params={"q": "inception"}, headers=user)
    assert r.status_code == 403
    r = await client.post(f"{BASE}/verzoeken", json={"kind": "movie", "text": "Inception 2010"},
                          headers=user)  # fmt: skip
    assert r.status_code == 201, r.text
    ask_id = r.json()["id"]
    open_ = (await client.get(f"{BASE}/verzoeken", headers=headers)).json()
    assert [a["text"] for a in open_] == ["Inception 2010"]

    # De beheerder zoekt: geen downloadadres of sleutel naar de browser, geen usenet
    r = await client.get(f"{BASE}/zoek", params={"q": "inception", "kind": "movie"},
                         headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    assert KEY not in r.text and "download" not in r.text.lower().replace("downloads", "")
    found = r.json()
    assert [h["seeders"] for h in found["results"]] == [900, 50]
    assert world.searches[0].get_list("categories") == ["2000"]
    best = next(h for h in found["results"] if h["seeders"] == 50)
    assert best["quality"] == "webdl-1080p"

    # Een ander kan het token niet gebruiken
    take = {"token": found["token"], "n": best["n"], "library_id": lib}
    r = await client.post(f"{BASE}/downloads", headers=user, json=take)
    assert r.status_code == 403
    r = await client.post(
        f"{BASE}/downloads",
        headers=headers,
        json={"token": found["token"], "n": best["n"], "library_id": lib, "request_id": ask_id},
    )
    assert r.status_code == 201, r.text
    download_id = uuid.UUID(r.json()["id"])
    assert world.qbit.added[0]["urls"] == SECRET_LINK
    assert world.qbit.added[0]["tags"] == torrents.tag_of(download_id)
    mine = (await client.get(f"{BASE}/verzoeken", headers=user)).json()
    assert mine[0]["state"] == "downloading"

    # Het gezinslid ziet de download van zijn verzoek, met de live voortgang
    name = "Inception.2010.1080p.WEB-DL.x264-GOED"
    world.qbit.torrents.append(
        {
            "hash": "b" * 40,
            "name": name,
            "state": "downloading",
            "progress": 0.5,
            "dlspeed": 1000,
            "eta": 120,
            "tags": torrents.tag_of(download_id),
            "category": "platform",
            "content_path": f"/downloads/{name}",
        }  # fmt: skip
    )
    seen = (await client.get(f"{BASE}/downloads", headers=user)).json()
    assert [(d["progress"], d["speed"], d["eta"]) for d in seen] == [(0.5, 1000, 120)]

    # Klaar: klaarzetten, de torrent weg, importeren, het verzoek is er
    folder = settings.data_dir / "import" / "torrents" / name
    folder.mkdir(parents=True)
    (folder / "Inception.2010.1080p.mkv").write_bytes(b"film" * 100)
    world.qbit.torrents[0].update(state="stalledUP", progress=1)
    await torrents.tick(settings)
    async with maker(settings)() as session:
        row = await session.get(TorrentDownload, download_id)
        assert row.state == "imported", row.reason
    assert world.imports == [(f"arr/{download_id}", lib)]
    staged = settings.data_dir / "import" / "arr" / str(download_id) / "Inception (2010)"
    assert [p.name for p in staged.iterdir()] == ["Inception (2010).mkv"]
    assert world.qbit.torrents == []
    mine = (await client.get(f"{BASE}/verzoeken", headers=user)).json()
    assert mine[0]["state"] == "done"


async def test_music_keeps_folders_and_stop(client, admin, settings, world):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "music", "Muziek")
    found = (await client.get(f"{BASE}/zoek", params={"q": "album"}, headers=headers)).json()
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": found["token"], "n": 1, "library_id": lib})  # fmt: skip
    first = uuid.UUID(r.json()["id"])
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": found["token"], "n": 0, "library_id": lib})  # fmt: skip
    second = uuid.UUID(r.json()["id"])

    name = "Artiest - Album (2020)"
    folder = settings.data_dir / "import" / "torrents" / name
    (folder / "CD1").mkdir(parents=True)
    (folder / "CD1" / "01 Nummer.flac").write_bytes(b"x")
    (folder / "cover.jpg").write_bytes(b"y")
    world.qbit.torrents.append(
        {
            "hash": "c" * 40,
            "name": name,
            "state": "uploading",
            "progress": 1,
            "tags": torrents.tag_of(first),
            "category": "platform",
            "content_path": f"/downloads/{name}",
        }  # fmt: skip
    )
    world.qbit.torrents.append(
        {
            "hash": "d" * 40,
            "name": "x",
            "state": "downloading",
            "progress": 0.1,
            "tags": torrents.tag_of(second),
            "category": "platform",
            "content_path": "/downloads/x",
        }
    )
    await torrents.tick(settings)
    top = settings.data_dir / "import" / "arr" / str(first) / name
    assert sorted(str(p.relative_to(top)) for p in top.rglob("*") if p.is_file()) == [
        "CD1/01 Nummer.flac",
        "cover.jpg",
    ]
    # De tweede stoppen: weg uit qBittorrent, de staat is gestopt
    r = await client.delete(f"{BASE}/downloads/{second}", headers=headers)
    assert r.status_code == 204
    assert world.qbit.torrents == []
    async with maker(settings)() as session:
        rows = {r.id: r.state for r in await session.scalars(select(TorrentDownload))}
    assert rows == {first: "imported", second: "stopped"}


async def test_expired_token(client, admin, settings, world):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "movies", "Films")
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": "x" * 22, "n": 0, "library_id": lib})  # fmt: skip
    assert r.status_code == 410 and r.json()["detail"]["code"] == "arr_torrent_expired"


async def test_manage_sites(client, admin, settings, world):
    headers, _ = admin
    user, _ = await person(client, headers, "gezin@example.nl")
    assert (await client.get(ADMIN, headers=user)).status_code == 403
    assert (await client.get(ADMIN, headers=headers)).json() == []

    catalog = (await client.get(f"{ADMIN}/catalog", params={"q": "goed"}, headers=headers)).json()
    assert [d["key"] for d in catalog] == ["goedesite"]  # geen usenet
    fields = (await client.get(f"{ADMIN}/catalog/goedesite/fields", headers=headers)).json()
    assert [f["name"] for f in fields] == ["username", "password", "sort"]  # verborgen niet

    body = {"definition": "goedesite", "fields": {"username": "jonas", "password": "fout",
                                                  "sort": "1", "onbekend": "x"}}  # fmt: skip
    r = await client.post(ADMIN, json=body, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "arr_indexer_invalid"
    assert "Inloggen bij de site mislukt" in r.json()["detail"]["message"]

    body["fields"]["password"] = "geheim"
    r = await client.post(ADMIN, json=body, headers=headers)
    assert r.status_code == 201, r.text
    site = r.json()
    posted = world.posted[-1]
    assert posted["appProfileId"] == 7 and posted["enable"] is True
    assert {f["name"]: f["value"] for f in posted["fields"]}["sort"] == 1

    # Het wachtwoord komt nooit terug; leeg laten bij bewaren houdt het
    fields = (await client.get(f"{ADMIN}/{site['id']}/fields", headers=headers)).json()
    pw = next(f for f in fields if f["name"] == "password")
    assert pw["value"] is None and pw["is_set"] is True and "geheim" not in json.dumps(fields)
    r = await client.put(f"{ADMIN}/{site['id']}", headers=headers,
                         json={"fields": {"password": "", "username": "ines"}})  # fmt: skip
    assert r.status_code == 204
    stored = {f["name"]: f["value"] for f in world.sites[site["id"]]["fields"]}
    assert stored["password"] == "geheim" and stored["username"] == "ines"

    r = await client.post(f"{ADMIN}/{site['id']}/test", headers=headers)
    assert r.json() == {"id": site["id"], "ok": True, "reasons": []}
    r = await client.put(f"{ADMIN}/{site['id']}", json={"enable": False}, headers=headers)
    assert r.status_code == 204
    r = await client.post(f"{ADMIN}/{site['id']}/test", headers=headers)
    assert r.json() == {"id": site["id"], "ok": False, "reasons": ["Uit"]}
    assert (await client.delete(f"{ADMIN}/{site['id']}", headers=headers)).status_code == 204
    assert world.sites == {}


async def test_leftovers_are_imported_again(client, admin, settings, world):
    import datetime as dt

    headers, _ = admin
    lib = await make_library(client, headers, settings, "videos", "Video")
    old = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    async with maker(settings)() as session:
        row = TorrentDownload(release="x", indexer="Site", size=1, library_id=uuid.UUID(lib),
                              state="imported", staged="arr/rest", progress=1.0,
                              created_at=old, updated_at=old, done_at=old)  # fmt: skip
        session.add(row)
        await session.commit()
        row.staged = f"arr/{row.id}"
        await session.commit()
        row_id = row.id
    folder = settings.data_dir / "import" / "arr" / str(row_id) / "x"
    folder.mkdir(parents=True)
    (folder / "rest.mkv").write_bytes(b"x")
    await torrents.tick(settings)
    assert world.imports == [(f"arr/{row_id}", lib)]
    await torrents.tick(settings)  # niet meteen nog eens
    assert len(world.imports) == 1
