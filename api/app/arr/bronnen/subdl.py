"""SubDL (subdl.com): ondertitels voor films en series, met een gratis API-sleutel (2000
aanvragen per dag; een account op subdl.com, dan API).

    GET https://api.subdl.com/api/v1/subtitles?api_key=..&type=movie|tv&imdb_id=tt..
        (of tmdb_id, of film_name met year) &season_number&episode_number&languages=NL,EN
        &subs_per_page=30&hi=1&unpack=1
        → {"status": true, "results": [{"name", "year", ...}], "subtitles": [{"release_name",
        "language": "NL", "url": "/subtitle/<n>-<m>.zip", "hi", "season", "episode",
        "full_season", "episode_from", "episode_end", "unpack_files": [{"url", "season",
        "episode", "name", ...}]}]}
        of {"status": false, "error": "..."}
    GET https://dl.subdl.com<url> → een zip (of één bestand uit een pakket)

De sleutel staat nooit in een log of fout; van een link uit het antwoord houdt de app alleen
het pad (een link kan de sleutel als parameter dragen). Een seizoenspakket: alleen het bestand
van de aflevering, anders niets.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.arr.subsource import (
    Candidate,
    SourceAuth,
    SourceError,
    SourceQuota,
    Sub,
    Video,
    as_sub,
    episode_fits,
    fetch,
    same_title,
)

API = "https://api.subdl.com/api/v1/subtitles"
DL = "https://dl.subdl.com"
NAME = "subdl"
_PATH = re.compile(r"^/subtitle/[A-Za-z0-9._/-]{1,200}$")


def code_of(lang: str) -> str:
    """nl → NL, pt-br → BR_PT (de codes van SubDL)."""
    lang = lang.lower()
    return "BR_PT" if lang == "pt-br" else lang.split("-")[0].upper()


def lang_of(code: Any) -> str:
    code = str(code or "").upper()
    return "pt-br" if code == "BR_PT" else code.lower()


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _path(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    path = urlsplit(url).path if url.startswith("http") else url.split("?", 1)[0]
    return path if _PATH.fullmatch(path) and ".." not in path else None


class SubDL:
    name = NAME
    scarce = False

    def __init__(self, key: str) -> None:
        self.key = key

    async def search(
        self, client: httpx.AsyncClient, video: Video, langs: list[str]
    ) -> list[Candidate]:
        params = {
            "api_key": self.key,
            "type": "tv" if video.kind == "episode" else "movie",
            "languages": ",".join(dict.fromkeys(code_of(x) for x in langs)),
            "subs_per_page": "30",
            "hi": "1",
            "unpack": "1",
        }
        by_name = False
        if video.imdb:
            params["imdb_id"] = video.imdb
        elif video.tmdb:
            params["tmdb_id"] = str(video.tmdb)
        elif video.title:
            params["film_name"] = video.title
            by_name = True
            if video.year and video.kind != "episode":
                params["year"] = str(video.year)
        else:
            return []
        if video.kind == "episode":
            if video.season is None or video.episode is None:
                return []
            params["season_number"] = str(video.season)
            params["episode_number"] = str(video.episode)
        got = await fetch(client, API, params=params, what="SubDL", limit=4 * 1024 * 1024)
        if got.status in (401, 403):
            raise SourceAuth("SubDL weigert de sleutel")
        if got.status == 429:
            raise SourceQuota("de grens van SubDL is bereikt")
        if got.status >= 400 and got.status != 404:
            raise SourceError(f"SubDL antwoordt {got.status}")
        data = got.json()
        if not isinstance(data, dict):
            return []
        if data.get("status") is not True:
            error = str(data.get("error") or "").lower()
            if "limit" in error:
                raise SourceQuota("de grens van SubDL is bereikt")
            if "key" in error or "token" in error:
                raise SourceAuth("SubDL weigert de sleutel")
            return []  # niets gevonden
        if by_name:
            results = data.get("results") if isinstance(data.get("results"), list) else []
            first = results[0] if results and isinstance(results[0], dict) else {}
            year = _int(first.get("year"))
            want_year = video.year if video.kind != "episode" else None
            if not same_title(first.get("name"), video.title, year, want_year):
                return []
        wanted = {x.lower() for x in langs}
        out: list[Candidate] = []
        for row in data.get("subtitles") or []:
            c = self._candidate(row, video, wanted)
            if c is not None:
                out.append(c)
        return out

    def _candidate(self, row: Any, video: Video, wanted: set[str]) -> Candidate | None:
        if not isinstance(row, dict):
            return None
        lang = lang_of(row.get("language"))
        if lang not in wanted:
            return None
        release = str(row.get("release_name") or row.get("name") or "")[:200]
        hi = bool(row.get("hi"))
        if video.kind != "episode":
            path = _path(row.get("url"))
            return Candidate(NAME, path, lang, release, hearing_impaired=hi) if path else None
        season = _int(row.get("season"))
        if season is not None and season != video.season:
            return None
        start, end = _int(row.get("episode_from")), _int(row.get("episode_end"))
        pack = bool(row.get("full_season")) or (
            start is not None and end is not None and start != end
        )
        if pack:
            if start is not None and end is not None and not start <= (video.episode or 0) <= end:
                return None
            for f in row.get("unpack_files") or []:
                if not isinstance(f, dict):
                    continue
                fits = _int(f.get("episode")) == video.episode and _int(f.get("season")) in (
                    None,
                    video.season,
                )
                if fits or episode_fits(str(f.get("name") or ""), video.season, video.episode):
                    path = _path(f.get("url"))
                    if path:
                        return Candidate(NAME, path, lang, release, hearing_impaired=hi)
            path = _path(row.get("url"))
            return (
                Candidate(NAME, path, lang, release, hearing_impaired=hi, pack=True)
                if path
                else None
            )
        episode = _int(row.get("episode"))
        if episode is not None and episode != video.episode:
            return None
        path = _path(row.get("url"))
        return Candidate(NAME, path, lang, release, hearing_impaired=hi) if path else None

    async def download(
        self, client: httpx.AsyncClient, cand: Candidate, video: Video
    ) -> Sub | None:
        if not _PATH.fullmatch(cand.ref):
            return None
        got = await fetch(client, DL + cand.ref, what="SubDL")
        if got.status == 429:
            raise SourceQuota("de downloads van SubDL zijn even op")
        if got.status != 200:
            raise SourceError(f"de download bij SubDL antwoordt {got.status}")
        return as_sub(got.content, video, pack=cand.pack)
