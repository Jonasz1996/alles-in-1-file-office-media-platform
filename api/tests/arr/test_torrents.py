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


def _torrent(download_id: uuid.UUID, name: str, hash_: str) -> dict:
    return {
        "hash": hash_,
        "name": name,
        "state": "uploading",
        "progress": 1,
        "tags": torrents.tag_of(download_id),
        "category": "platform",
        "content_path": f"/downloads/{name}",
    }


async def test_one_broken_download_does_not_stop_the_rest(
    client, admin, settings, world, monkeypatch
):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "videos", "Video")
    found = (await client.get(f"{BASE}/zoek", params={"q": "video"}, headers=headers)).json()
    ids = []
    for n in (0, 1):
        take = {"token": found["token"], "n": n, "library_id": lib}
        r = await client.post(f"{BASE}/downloads", headers=headers, json=take)
        ids.append(uuid.UUID(r.json()["id"]))
    for i, name in enumerate(("vol", "goed")):
        folder = settings.data_dir / "import" / "torrents" / name
        folder.mkdir(parents=True)
        (folder / f"{name}.mkv").write_bytes(b"x")
        world.qbit.torrents.append(_torrent(ids[i], name, str(i) * 40))

    real = torrents.stage

    def stage(settings_, download, library, source):
        if source.name == "vol":
            raise OSError(28, "No space left on device")
        return real(settings_, download, library, source)

    monkeypatch.setattr(torrents, "stage", stage)
    await torrents.tick(settings)
    async with maker(settings)() as session:
        full = await session.get(TorrentDownload, ids[0])
        good = await session.get(TorrentDownload, ids[1])
    # De volle blijft staan (met de reden), zijn bestanden en torrent ook; de andere gaat door
    assert full.state == "downloading"
    assert full.reason == "klaarzetten mislukt: No space left on device"
    assert (settings.data_dir / "import" / "torrents" / "vol" / "vol.mkv").exists()
    assert [t["hash"] for t in world.qbit.torrents] == ["0" * 40]
    assert good.state == "imported"

    # Plaats vrij: de volgende ronde zet hem alsnog klaar
    monkeypatch.setattr(torrents, "stage", real)
    await torrents.tick(settings)
    async with maker(settings)() as session:
        full = await session.get(TorrentDownload, ids[0])
    assert (full.state, full.reason) == ("imported", None)


async def test_guests_and_other_family_members(client, admin, settings, world):
    headers, _ = admin
    guest, _ = await person(client, headers, "gast@example.nl", role="guest")
    for method, path in (("GET", ""), ("GET", "/downloads"), ("GET", "/verzoeken")):
        assert (await client.request(method, f"{BASE}{path}", headers=guest)).status_code == 403
    r = await client.post(f"{BASE}/verzoeken", json={"kind": "movie", "text": "Film"},
                          headers=guest)  # fmt: skip
    assert r.status_code == 403

    ines, _ = await person(client, headers, "ines@example.nl")
    jarno, _ = await person(client, headers, "jarno@example.nl")
    r = await client.post(f"{BASE}/verzoeken", json={"kind": "show", "text": "Serie van Ines"},
                          headers=ines)  # fmt: skip
    ask_id = r.json()["id"]
    # Jarno ziet het verzoek van Ines niet en kan het niet intrekken of weigeren
    assert (await client.get(f"{BASE}/verzoeken", headers=jarno)).json() == []
    assert (await client.delete(f"{BASE}/verzoeken/{ask_id}", headers=jarno)).status_code == 404
    r = await client.post(f"{BASE}/verzoeken/{ask_id}/decline", json={}, headers=jarno)
    assert r.status_code == 403

    # De beheerder weigert; daarna kan Ines het niet meer intrekken, wel nog zien
    r = await client.post(f"{BASE}/verzoeken/{ask_id}/decline", json={"reason": "Niet te vinden"},
                          headers=headers)  # fmt: skip
    assert r.json()["state"] == "declined"
    mine = (await client.get(f"{BASE}/verzoeken", headers=ines)).json()
    assert [(a["state"], a["reason"]) for a in mine] == [("declined", "Niet te vinden")]
    r = await client.delete(f"{BASE}/verzoeken/{ask_id}", headers=ines)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "arr_request_decided"


async def test_a_failed_download_puts_the_request_back(client, admin, settings, world):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "movies", "Films")
    user, _ = await person(client, headers, "gezin@example.nl")
    r = await client.post(f"{BASE}/verzoeken", json={"kind": "movie", "text": "Inception"},
                          headers=user)  # fmt: skip
    ask_id = r.json()["id"]
    found = (await client.get(f"{BASE}/zoek", params={"q": "inception"}, headers=headers)).json()
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": found["token"], "n": 0, "library_id": lib,
                                "request_id": ask_id})  # fmt: skip
    download_id = uuid.UUID(r.json()["id"])
    world.qbit.torrents.append(_torrent(download_id, "kapot", "e" * 40) | {"state": "error"})
    await torrents.tick(settings)
    async with maker(settings)() as session:
        row = await session.get(TorrentDownload, download_id)
    assert (row.state, row.reason) == ("failed", "qBittorrent meldt een fout")
    assert world.qbit.torrents == []
    mine = (await client.get(f"{BASE}/verzoeken", headers=user)).json()
    assert mine[0]["state"] == "pending"  # de beheerder kan een andere release kiezen
    # Het belletje van wie de download startte (meldingencentrum, UX 1-12)
    notes = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    [note] = [n for n in notes if n["kind"] == "download"]
    assert note["params"]["state"] == "failed" and note["link"] == "/media/torrents"


async def test_naar_een_gewone_map(client, admin, settings, world, monkeypatch):
    """Niet alleen een bibliotheek: elke map van jou in Bestanden (de mappen van de torrent
    blijven), en een map van iemand anders kan niet."""
    from tests.test_files import mkdir, root

    headers, _ = admin
    home = (await root(client, headers))["folder"]["id"]
    target = await mkdir(client, headers, home, "Downloads")
    folder_imports: list[tuple[str, str]] = []

    async def start_import_folder(source, folder_id, owner_id):
        folder_imports.append((source, str(folder_id)))

    monkeypatch.setattr(engine, "start_import_folder", start_import_folder)
    found = (await client.get(f"{BASE}/zoek", params={"q": "album"}, headers=headers)).json()
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": found["token"], "n": 0, "folder_id": target})  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["library"] == "Downloads" and r.json()["target_id"] == target
    first = uuid.UUID(r.json()["id"])

    other, _ = await person(client, headers, "ander@example.com")
    theirs = await mkdir(client, other, (await root(client, other))["folder"]["id"], "Van mij")
    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": found["token"], "n": 0, "folder_id": theirs})  # fmt: skip
    assert r.status_code == 422 and "folder_id" in r.text

    name = "Iets (2020)"
    src = settings.data_dir / "import" / "torrents" / name
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "a.txt").write_bytes(b"x")
    world.qbit.torrents.append(
        {
            "hash": "e" * 40,
            "name": name,
            "state": "uploading",
            "progress": 1,
            "tags": torrents.tag_of(first),
            "category": "platform",
            "content_path": f"/downloads/{name}",
        }
    )
    await torrents.tick(settings)
    top = settings.data_dir / "import" / "arr" / str(first) / name
    assert [str(p.relative_to(top)) for p in top.rglob("*") if p.is_file()] == ["sub/a.txt"]
    assert [f for _, f in folder_imports] == [target] and world.imports == []
    async with maker(settings)() as session:
        row = await session.get(TorrentDownload, first)
    assert row is not None and row.state == "imported"
    notes = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    [note] = [n for n in notes if n["kind"] == "download"]
    assert note["params"] | {"release": ""} == {
        "release": "",
        "state": "done",
        "where": "Downloads",
    }
    assert note["link"] == f"/map/{target}"


def _bencode(value) -> bytes:
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, str):
        value = value.encode()
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, list):
        return b"l" + b"".join(_bencode(v) for v in value) + b"e"
    return b"d" + b"".join(_bencode(k) + _bencode(v) for k, v in sorted(value.items())) + b"e"


async def test_zelf_toevoegen_magnet_adres_en_bestand(client, admin, settings, world):
    """Torrents → Zelf toevoegen: een magnet, een torrent-adres of een .torrent-bestand geeft
    een token met één resultaat, en dat gaat via dezelfde downloaddialoog naar qBittorrent."""
    from app.arr import torrentfile

    headers, _ = admin
    library = await make_library(client, headers, settings, "movies", "Films")

    def pick(token: str) -> dict:
        return {"token": token, "n": 0, "library_id": library}

    magnet = "magnet:?xt=urn:btih:" + "b" * 40 + "&dn=Mijn.Film.2020"
    r = await client.post(f"{BASE}/handmatig", data={"url": magnet}, headers=headers)
    assert r.status_code == 200, r.text
    [hit] = r.json()["results"]
    assert hit["title"] == "Mijn.Film.2020" and hit["magnet"] is True
    r = await client.post(f"{BASE}/downloads", headers=headers, json=pick(r.json()["token"]))
    assert r.status_code == 201, r.text
    assert world.qbit.added[-1]["urls"] == magnet

    r = await client.post(f"{BASE}/handmatig", data={"url": "https://site.example/x/Game.torrent"},
                          headers=headers)  # fmt: skip
    assert r.json()["results"][0]["title"] == "Game"

    meta = {"announce": "http://t", "info": {"name": "Spel", "piece length": 16,
            "pieces": b"x" * 20, "files": [{"length": 5, "path": ["a"]},
                                           {"length": 7, "path": ["b"]}]}}  # fmt: skip
    data = _bencode(meta)
    assert torrentfile.read(data) == ("Spel", 12)
    upload = {"file": ("spel.torrent", data, "application/x-bittorrent")}
    r = await client.post(f"{BASE}/handmatig", headers=headers, files=upload)
    assert r.status_code == 200, r.text
    assert r.json()["results"][0]["title"] == "Spel" and r.json()["results"][0]["size"] == 12
    r = await client.post(f"{BASE}/downloads", headers=headers, json=pick(r.json()["token"]))
    assert r.status_code == 201, r.text
    assert world.qbit.added[-1]["file"] is True and data in world.qbit.added[-1]["body"]

    # Fout: niets, allebei, rommel als bestand, een ander soort adres; geen gezinslid
    for kwargs in (
        {"data": {}},
        {"data": {"url": "javascript:alert(1)"}},
        {"data": {"url": "magnet:?dn=zonder-hash"}},
        {"files": {"file": ("x.torrent", b"geen torrent", "application/x-bittorrent")}},
        {"data": {"url": magnet}, "files": {"file": ("x.torrent", data, "a/b")}},
    ):
        r = await client.post(f"{BASE}/handmatig", headers=headers, **kwargs)
        assert r.status_code == 422, (kwargs, r.text)
    user, _ = await person(client, headers, "gezin@example.com")
    r = await client.post(f"{BASE}/handmatig", data={"url": magnet}, headers=user)
    assert r.status_code == 403


async def test_sites_zonder_prowlarr_is_een_lege_lijst(client, admin):
    """Installatietest 14/12: een verse installatie zonder Prowlarr gaf op Beheer → Downloaden
    een 409 voor de lijst. Nu een lege lijst; schrijven vraagt nog steeds eerst Prowlarr."""
    headers, _ = admin
    r = await client.get(ADMIN, headers=headers)
    assert r.status_code == 200 and r.json() == []
    r = await client.get(f"{ADMIN}/catalog", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "arr_torrents_off"
