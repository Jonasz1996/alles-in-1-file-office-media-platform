"""Muziek → YouTube → Artiesten (Jonas 7-12): een artiest zoeken, zijn albums en afspeellijsten
kiezen en in één keer downloaden als <map>/<artiest>/<lijst>/ (routers/youtube.py,
youtube/service.py run_list). De helper is nep (httpx.MockTransport)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.models import Job, Node
from app.youtube import service
from tests.test_files import mkdir, root
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/youtube"
UC = "UC" + "a" * 22
PL1, PL2 = "PL" + "1" * 30, "OLAK5uy_" + "2" * 33


def _helper(request: httpx.Request) -> httpx.Response:
    path, q = request.url.path, request.url.params
    if path == "/artiesten":
        assert q["q"] == "eminem"
        return httpx.Response(200, json=[{"id": UC, "title": "Eminem", "handle": "@eminem"}])
    if path == "/kanaal":
        assert q["c"] == "@nightlovell" and q["n"] == "1"
        return httpx.Response(200, json={"id": UC, "title": "Night Lovell", "videos": []})
    if path == "/lijsten":
        assert q["c"] == UC
        return httpx.Response(200, json=[
            {"id": PL2, "title": "The Eminem Show", "kind": "album", "count": 2,
             "thumb": "https://i.ytimg.com/vi/bbbbbbbbbbb/hqdefault.jpg"},
            {"id": PL1, "title": "Hits/Best", "kind": "playlist", "count": 1,
             "thumb": "https://elders.example/x.jpg"},
        ])  # fmt: skip
    if path == "/lijst":
        videos = {
            PL1: [("aaaaaaaaaaa", "Lose Yourself")],
            PL2: [("bbbbbbbbbbb", "Without Me"), ("ccccccccccc", "Sing")],
        }[q["p"]]
        items = [{"id": i, "title": t} for i, t in videos]
        return httpx.Response(200, json={"id": q["p"], "title": "x", "channel": "Eminem",
                                         "channel_id": UC, "videos": items})  # fmt: skip
    return httpx.Response(404, json={"detail": "?"})


@pytest.fixture
def helper(settings, monkeypatch):
    settings.youtube_url = "http://helper.test"
    monkeypatch.setattr(
        service, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_helper))
    )


async def test_artiest_zoeken_en_alles_downloaden(client, admin, settings, helper):
    headers, _ = admin
    r = await client.get(f"{API}/artiesten", params={"q": "eminem"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()[0]["id"] == UC
    r = await client.get(f"{API}/artiesten/{UC}/lijsten", headers=headers)
    assert [x["kind"] for x in r.json()] == ["album", "playlist"]
    # Een miniatuur alleen van i.ytimg.com (de CSP)
    assert [x["thumb"] for x in r.json()] == [
        "https://i.ytimg.com/vi/bbbbbbbbbbb/hqdefault.jpg",
        None,
    ]
    assert (await client.get(f"{API}/artiesten/nee/lijsten", headers=headers)).status_code == 422

    top = (await root(client, headers))["folder"]["id"]
    muziek = await mkdir(client, headers, top, "muziek")
    await mkdir(client, headers, muziek, "Eminem")  # bestaat al: wordt hergebruikt
    lists = [{"id": PL2, "title": "The Eminem Show"}, {"id": PL1, "title": "Hits/Best"}]
    body = {"artist": "Eminem", "lists": lists, "folder": muziek, "kind": "mp3"}
    r = await client.post(f"{API}/artiesten/download", json=body, headers=headers)
    assert r.status_code == 202, r.text
    assert r.json()["lists"] == 2

    async with maker(settings)() as session:
        dirs = {n.name: n for n in (await session.scalars(select(Node).where(Node.kind == "dir")))}
        assert dirs["Eminem"].parent_id == dirs["muziek"].id
        assert dirs["The Eminem Show"].parent_id == dirs["Eminem"].id
        assert dirs["Hits Best"].parent_id == dirs["Eminem"].id  # geen / in een mapnaam
        assert len([n for n in dirs.values() if n.name == "Eminem"]) == 1
        target = {str(dirs["The Eminem Show"].id): 2, str(dirs["Hits Best"].id): 1}

    # De lijst-taken zetten per video een mp3-taak in de juiste submap
    lijst = [j for j in await _jobs(settings) if j.type == service.LIST_TYPE]
    assert len(lijst) == 2
    # job.key is String(128): het album-id (41 tekens) met gebruiker en map past niet, PostgreSQL
    # weigerde dat (SQLite niet); dan een sha256 (service.job_key)
    assert all(j.key and len(j.key) <= 128 for j in lijst), [j.key for j in lijst]
    for job in lijst:
        await service.run_list(settings, job.payload)
    mp3 = [j for j in await _jobs(settings) if j.type == service.TYPE]
    per_map: dict[str, int] = {}
    for j in mp3:
        per_map[j.payload["folder"]] = per_map.get(j.payload["folder"], 0) + 1
    assert per_map == target
    assert {j.payload["title"] for j in mp3} == {"Lose Yourself", "Without Me", "Sing"}


async def test_kanaal_en_lijst_uit_een_link(client, admin, helper):
    """Jonas 8-12: op de kanaalnaam klikken of een link plakken. Een link naar een kanaal of een
    @naam geeft meteen dat kanaal; een link met list=… geeft die ene afspeellijst."""
    headers, _ = admin
    for q in ("https://www.youtube.com/@nightlovell", "@nightlovell"):
        r = await client.get(f"{API}/artiesten", params={"q": q}, headers=headers)
        assert r.status_code == 200, r.text
        assert r.json() == [{"id": UC, "title": "Night Lovell", "handle": "@nightlovell"}]
    link = f"https://www.youtube.com/watch?v=bbbbbbbbbbb&list={PL2}&index=2"
    for u in (link, f"https://youtube.com/playlist?list={PL2}", PL2):
        r = await client.get(f"{API}/lijst", params={"u": u}, headers=headers)
        assert r.status_code == 200, r.text
        assert r.json() == {"id": PL2, "title": "x", "channel": "Eminem", "channel_id": UC,
                            "thumb": None, "count": 2}  # fmt: skip
    r = await client.get(
        f"{API}/lijst", params={"u": "https://www.youtube.com/watch?v=x"}, headers=headers
    )
    assert r.status_code == 422


async def _jobs(settings) -> list[Job]:
    async with maker(settings)() as session:
        return list((await session.scalars(select(Job))).all())


def test_helper_artiesten_en_lijsten(monkeypatch):
    """De helper leest wat yt-dlp (extract_flat) geeft; een tab die er niet is, telt niet."""
    from app.youtube import helper

    def flat(url: str, n: int) -> dict:
        if "/results?" in url:
            assert "sp=EgIQAg%253D%253D" in url and "search_query=pop+smoke" in url
            return {"entries": [
                {"id": UC, "title": "Pop Smoke", "uploader_id": "@popsmoke"},
                {"id": UC, "title": "dubbel"},
                {"id": "geen-kanaal", "title": "x"},
            ]}  # fmt: skip
        if url.endswith("/releases"):
            raise RuntimeError("geen tab")
        if url.endswith("/playlists"):
            thumbs = [
                {"url": "https://i.ytimg.com/vi/a/default.jpg", "width": 120, "height": 90},
                {"url": "https://i.ytimg.com/vi/a/hqdefault.jpg", "width": 480, "height": 360},
                {"url": "https://yt3.ggpht.com/avatar.jpg", "width": 900, "height": 900},
            ]
            return {"entries": [{"id": PL1, "title": "Alles", "playlist_count": 9,
                                 "thumbnails": thumbs},
                                {"id": "aaaaaaaaaaa", "title": "een video"}]}  # fmt: skip
        live = {"id": "bbbbbbbbbbb", "live_status": "is_live"}
        return {"title": "Alles", "channel": "Pop Smoke", "channel_id": UC,
                "entries": [{"id": "aaaaaaaaaaa", "title": "A"}, live]}  # fmt: skip

    monkeypatch.setattr(helper, "_flat", flat)
    assert helper.artists("pop smoke", 12) == [
        {"id": UC, "title": "Pop Smoke", "handle": "@popsmoke"}
    ]
    assert helper.playlists(UC) == [
        {"id": PL1, "title": "Alles", "kind": "playlist", "count": 9,
         "thumb": "https://i.ytimg.com/vi/a/hqdefault.jpg"}
    ]  # fmt: skip
    one = helper.playlist(PL1, 500)
    assert one["videos"] == [{"id": "aaaaaaaaaaa", "title": "A"}]
    assert (one["channel"], one["channel_id"]) == ("Pop Smoke", UC)
    assert one["thumb"] == "https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg"
