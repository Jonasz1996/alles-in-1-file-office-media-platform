"""Extra ondertitelbronnen (plugin `ondertitelbronnen`, bugfixronde 1 van 8/12, punt 3):
Podnapisi, Addic7ed via Gestdown en SubDL tegen nep-API's, de keuze over de bronnen heen
(`subsource.ranked`) en de ronde als OpenSubtitles op is."""

from __future__ import annotations

import io
import json
import zipfile
from urllib.parse import parse_qs

import httpx
import pytest

from app import plugins
from app.arr import settings as arr_settings
from app.arr import subs, subsource
from app.arr.bronnen import gestdown, podnapisi, subdl
from app.arr.bronnen import sources as plugin_sources
from app.arr.subsource import Candidate, Video
from app.models import ArrSubtitle, Node
from tests.arr.test_subs import SRT, FakeOS, maker, movie

pytestmark = pytest.mark.anyio

MOVIE = Video("movie", "Inception", 2010, None, None, None, None, None,
              "Inception.2010.1080p.BluRay.x264-SPARKS.mkv")  # fmt: skip
EPISODE = Video("episode", "Breaking Bad", 2008, 1, 2, "tt0903747", None, 81189,
                "Breaking.Bad.S01E02.720p.WEB-DL-GRP.mkv")  # fmt: skip


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --- de keuze ---------------------------------------------------------------------------------


def test_ranked_prefers_hash_then_release_then_free_source():
    c = [
        Candidate("opensubtitles", "1", "nl", "Inception.2010.720p.WEB-DL-XYZ", downloads=900),
        Candidate("podnapisi", "a", "nl", "Inception.2010.1080p.BluRay.x264-SPARKS"),
        Candidate("opensubtitles", "2", "nl", "iets", hash_match=True),
        Candidate("subdl", "/subtitle/1-2.zip", "nl", "x", machine=True),
        Candidate("subdl", "/subtitle/3-4.zip", "en", "Inception.2010.1080p.BluRay.x264-SPARKS"),
    ]
    order = [x.ref for x in subsource.ranked(c, "nl", MOVIE)]
    assert order == ["2", "a", "1"]  # hash, dan dezelfde release; nooit een machinevertaling
    tie = [
        Candidate("opensubtitles", "1", "nl", "Inception.2010.1080p.BluRay.x264-SPARKS"),
        Candidate("podnapisi", "b", "nl", "Inception.2010.1080p.BluRay.x264-SPARKS"),
    ]
    # Gelijk: eerst de bron zonder krappe daggrens
    assert [x.ref for x in subsource.ranked(tie, "nl", MOVIE)] == ["b", "1"]


def test_titles_and_episodes():
    assert subsource.same_title("The Office", "Office", None, None)
    assert subsource.same_title("Amélie", "Amelie", 2001, 2002)
    assert not subsource.same_title("Inception", "Inception", 1987, 2010)
    assert not subsource.same_title("Inception: The Cobol Job", "Inception", 2010, 2010)
    assert subsource.same_title("Doctor Who (2005)", "Doctor Who", None, None)
    assert subsource.episode_fits("Show.S01E02.srt", 1, 2)
    assert subsource.episode_fits("show 1x02.srt", 1, 2)
    assert subsource.episode_fits("ep2.srt", 1, 2)
    assert not subsource.episode_fits("Show.S01E12.srt", 1, 2)
    assert not subsource.episode_fits("Show.S02E02.srt", 1, 2)
    assert not subsource.episode_fits("Show.S01E100.srt", 1, 10)


def test_unzip_picks_episode_and_limits():
    pack = zipped(
        {
            "Breaking.Bad.S01E01.srt": b"1\n00:00:01,000 --> 00:00:02,000\nEen\n",
            "Breaking.Bad.S01E02.srt": b"1\n00:00:01,000 --> 00:00:02,000\nTwee\n",
            "__MACOSX/._x.srt": b"x",
        }
    )
    sub = subsource.unzip(pack, EPISODE, pack=True)
    assert sub is not None and b"Twee" in sub.data and sub.ext == "srt"
    # Geen bestand van deze aflevering: niets (niet het eerste het beste)
    other = zipped({"Breaking.Bad.S01E05.srt": b"1\n00:00:01,000 --> 00:00:02,000\nVijf\n"})
    assert subsource.unzip(other, EPISODE, pack=True) is None
    # Te groot uitgepakt: niets
    big = zipped({"film.srt": b"x" * (subsource.MAX_SUB_BYTES + 1)})
    assert subsource.unzip(big, MOVIE) is None
    # cp1252 wordt UTF-8
    latin = zipped({"film.srt": "1\n00:00:01,000 --> 00:00:02,000\nCafé\n".encode("cp1252")})
    assert "Café".encode() in subsource.unzip(latin, MOVIE).data
    assert subsource.as_sub(b"<html>op</html>", MOVIE) is None


# --- Podnapisi ---------------------------------------------------------------------------------


async def test_podnapisi(monkeypatch):
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search/advanced"):
            assert request.headers["Accept"] == "application/json"
            seen.append(parse_qs(request.url.query.decode()))
            film = {"title": "Inception", "type": "movie", "year": 2010}
            rows = [
                {
                    "id": "AbC1",
                    "language": "nl",
                    "flags": [],
                    "releases": ["Inception.2010.1080p.BluRay-SPARKS"],
                    "custom_releases": [],
                    "movie": film,
                },
                {
                    "id": "zzz",
                    "language": "nl",
                    "flags": ["hearing_impaired"],
                    "releases": [],
                    "custom_releases": [],
                    "movie": {**film, "title": "Inception 2"},
                },
            ]
            return httpx.Response(200, json={"data": rows, "page": 1, "all_pages": 1})
        if request.url.path == "/subtitles/AbC1/download":
            assert request.url.params["container"] == "zip"
            return httpx.Response(200, content=zipped({"Inception.nl.srt": SRT}))
        return httpx.Response(404)

    monkeypatch.setattr(podnapisi, "make_client", lambda: client_for(handler))
    src = podnapisi.Podnapisi()
    async with client_for(handler) as shared:
        found = await src.search(shared, MOVIE, ["nl"])
        assert [c.ref for c in found] == ["AbC1"]  # een andere titel telt niet
        assert seen[0]["keywords"] == ["Inception"] and seen[0]["movie_type"] == ["movie"]
        assert seen[0]["year"] == ["2010"] and seen[0]["language"] == ["nl"]
        sub = await src.download(shared, found[0], MOVIE)
        assert sub is not None and sub.data == SRT
        found = await src.search(shared, EPISODE, ["nl"])
        assert seen[-1]["movie_type"] == ["tv-series", "mini-series"]
        assert seen[-1]["seasons"] == ["1"] and seen[-1]["episodes"] == ["2"]
    await src.aclose()


# --- Gestdown (Addic7ed) -----------------------------------------------------------------------


async def test_gestdown():
    gestdown.reset()
    calls: list[str] = []
    limit = {"on": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/shows/external/tvdb/81189":
            return httpx.Response(200, json={"shows": [{"id": "show-1", "name": "Breaking Bad"}]})
        if request.url.path == "/subtitles/get/show-1/1/2/nld":
            subs_ = [
                {
                    "downloadUri": "/subtitles/download/aaa",
                    "version": "WEB-DL-GRP",
                    "hearingImpaired": False,
                    "completed": True,
                    "downloadCount": 12,
                },
                {"downloadUri": "/subtitles/download/bbb", "version": "x", "completed": False},
            ]
            return httpx.Response(200, json={"episode": {"season": 1, "number": 2},
                                             "matchingSubtitles": subs_})  # fmt: skip
        if request.url.path == "/subtitles/download/aaa":
            if limit["on"]:
                return httpx.Response(
                    200, text="<html></html>", headers={"content-type": "text/html"}
                )
            return httpx.Response(200, content=SRT, headers={"content-type": "text/srt"})
        return httpx.Response(404)

    src = gestdown.Gestdown()
    async with client_for(handler) as client:
        assert await src.search(client, MOVIE, ["nl"]) == []  # alleen series
        found = await src.search(client, EPISODE, ["nl"])
        assert [c.ref for c in found] == ["/subtitles/download/aaa"]  # onvolledig telt niet
        assert found[0].release == "WEB-DL-GRP" and found[0].downloads == 12
        assert (await src.download(client, found[0], EPISODE)).data == SRT
        # Het id van de serie blijft onthouden
        await src.search(client, EPISODE, ["nl"])
        assert calls.count("/shows/external/tvdb/81189") == 1
        limit["on"] = True
        with pytest.raises(subsource.SourceQuota):
            await src.download(client, found[0], EPISODE)


# --- SubDL -------------------------------------------------------------------------------------


async def test_subdl_pack_and_errors():
    state = {"reply": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.subdl.com":
            q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
            assert q["api_key"] == "geheim" and q["type"] == "tv"
            assert q["languages"] in ("NL,EN", "NL") and q["imdb_id"] == "tt0903747"
            assert q["season_number"] == "1" and q["episode_number"] == "2"
            if state["reply"] is not None:
                return httpx.Response(200, json=state["reply"])
            items = [
                {"release_name": "Breaking.Bad.S01.720p.WEB-DL-GRP", "language": "NL", "hi": False,
                 "season": 1, "full_season": True, "url": "/subtitle/10-20.zip?api_key=geheim",
                 "unpack_files": [{"season": 1, "episode": 1, "url": "/subtitle/10/1"},
                                  {"season": 1, "episode": 2, "url": "/subtitle/10/2"}]},
                {"release_name": "x", "language": "NL", "season": 1, "episode": 3,
                 "url": "/subtitle/30-40.zip"},
                {"release_name": "y", "language": "FR", "season": 1, "episode": 2,
                 "url": "/subtitle/50-60.zip"},
            ]  # fmt: skip
            return httpx.Response(200, json={"status": True, "results": [], "subtitles": items})
        if request.url.path == "/subtitle/10/2":
            return httpx.Response(200, content=SRT)
        return httpx.Response(404)

    src = subdl.SubDL("geheim")
    async with client_for(handler) as client:
        found = await src.search(client, EPISODE, ["nl", "en"])
        # Het bestand van de aflevering uit het pakket, zonder de sleutel uit de link
        assert [c.ref for c in found] == ["/subtitle/10/2"]
        assert (await src.download(client, found[0], EPISODE)).data == SRT
        state["reply"] = {"status": False, "error": "Daily limit reached"}
        with pytest.raises(subsource.SourceQuota) as exc:
            await src.search(client, EPISODE, ["nl"])
        assert "geheim" not in str(exc.value)
        state["reply"] = {"status": False, "error": "can't find movie or tv"}
        assert await src.search(client, EPISODE, ["nl"]) == []


async def test_subdl_by_name_checks_title():
    def handler(request: httpx.Request) -> httpx.Response:
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        assert q["film_name"] == "Inception" and q["year"] == "2010" and q["type"] == "movie"
        results = [{"name": json.loads('"Inception"'), "year": 2010}]
        items = [{"release_name": "Inception.2010", "language": "NL", "url": "/subtitle/1-2.zip"}]
        return httpx.Response(200, json={"status": True, "results": results, "subtitles": items})

    async with client_for(handler) as client:
        found = await subdl.SubDL("k").search(client, MOVIE, ["nl"])
        assert [c.ref for c in found] == ["/subtitle/1-2.zip"]


def test_plugin_sources_follow_options():
    assert [s.name for s in plugin_sources({})] == ["podnapisi", "gestdown"]
    names = [s.name for s in plugin_sources({"podnapisi": False, "subdl_key": "k"})]
    assert names == ["gestdown", "subdl"]


# --- de ronde ----------------------------------------------------------------------------------


async def test_round_uses_other_source_when_opensubtitles_is_out(
    client, admin, settings, monkeypatch
):
    """OpenSubtitles is op voor vandaag: Podnapisi levert de Nederlandse ondertitel."""
    headers, _ = admin
    fake = FakeOS()
    fake.quota = True

    def pod(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search/advanced"):
            lang = request.url.params["language"]
            rows = (
                [{"id": "P1", "language": "nl", "flags": [], "releases": ["Inception.2010"],
                  "custom_releases": [], "movie": {"title": "Inception", "type": "movie",
                                                   "year": 2010}}]
                if lang == "nl" else []
            )  # fmt: skip
            return httpx.Response(200, json={"data": rows, "page": 1, "all_pages": 1})
        if request.url.path == "/subtitles/P1/download":
            return httpx.Response(200, content=zipped({"x.srt": SRT}))
        return httpx.Response(404)

    def router(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.gestdown.info":
            return httpx.Response(404)
        return fake(request)

    monkeypatch.setattr(arr_settings, "http_client", lambda: client_for(router))
    monkeypatch.setattr(podnapisi, "make_client", lambda: client_for(pod))
    monkeypatch.setattr(subs, "STATE", subs._State())
    async with maker(settings)() as session:
        await plugins.store(session, "ondertitelbronnen", enabled=True, installed=True)
        await arr_settings.store_opensubs(
            session,
            settings,
            arr_settings.OpenSubsConf("sleutel", "jonas", "geheim", ("nl", "en")),
        )
    node_id = await movie(client, headers, settings)
    await subs.tick(settings, force=True)

    assert subs.STATE.paused["opensubtitles"].year == 2030
    async with maker(settings)() as session:
        row = await session.get(ArrSubtitle, (node_id, "nl"))
        assert row.state == "found" and row.release.startswith("podnapisi:")
        sub = await session.get(Node, row.sub_node_id)
        assert sub.name == "Inception (2010).nl.srt"
    status = {s["name"]: s for s in subs.status(["opensubtitles", "podnapisi"])}
    assert status["podnapisi"]["found_today"] == 1
    assert status["opensubtitles"]["paused_until"] is not None
