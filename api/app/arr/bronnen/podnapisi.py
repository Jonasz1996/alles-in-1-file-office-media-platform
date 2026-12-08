"""Podnapisi (www.podnapisi.net): zoeken op titel, jaar, seizoen en aflevering, zonder sleutel.

    GET /subtitles/search/advanced?keywords=..&language=nl&movie_type=movie&year=2010
        (Accept: application/json; serie: movie_type=tv-series en mini-series, seasons,
        episodes) → {"data": [{"id", "language", "flags", "releases", "custom_releases",
        "movie": {"title", "type", "year", "episode_info": {"season", "episode"}}}],
        "page", "all_pages"}
    GET /subtitles/<id>/download?container=zip → een zip met één ondertitel

Podnapisi zoekt op woorden: een treffer telt alleen als titel en jaar kloppen (`same_title`), bij
een aflevering ook seizoen en aflevering. De server wil een oudere TLS-instelling
(SECLEVEL=1, zoals subliminal); het certificaat wordt gewoon gecontroleerd.
"""

from __future__ import annotations

import re
import ssl
from typing import Any

import httpx

from app.arr.subsource import (
    Candidate,
    SourceError,
    SourceQuota,
    Sub,
    Video,
    as_sub,
    fetch,
    same_title,
)

BASE = "https://www.podnapisi.net/subtitles"
MAX_PAGES = 2
NAME = "podnapisi"


def make_client() -> httpx.AsyncClient:
    """Een eigen client (tests vervangen deze functie)."""
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT@SECLEVEL=1")
    return httpx.AsyncClient(trust_env=False, verify=ctx)


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class Podnapisi:
    name = NAME
    scarce = False

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = make_client()
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def search(
        self, client: httpx.AsyncClient, video: Video, langs: list[str]
    ) -> list[Candidate]:
        if not video.title:
            return []
        out: list[Candidate] = []
        for lang in langs:
            out += await self._search(video, lang)
        return out

    async def _search(self, video: Video, lang: str) -> list[Candidate]:
        params: list[tuple[str, str]] = [("keywords", video.title), ("language", lang)]
        if video.kind == "episode":
            if video.season is None or video.episode is None:
                return []
            params += [
                ("seasons", str(video.season)),
                ("episodes", str(video.episode)),
                ("movie_type", "tv-series"),
                ("movie_type", "mini-series"),
            ]
        else:
            params.append(("movie_type", "movie"))
            if video.year:
                params.append(("year", str(video.year)))
        out: list[Candidate] = []
        seen: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            query = params + ([("page", str(page))] if page > 1 else [])
            got = await fetch(
                self.client(),
                f"{BASE}/search/advanced",
                params=query,
                headers={"Accept": "application/json"},
                what="Podnapisi",
                limit=4 * 1024 * 1024,
            )
            if got.status == 429:
                raise SourceQuota("Podnapisi vraagt even te wachten")
            if got.status == 404:
                return out
            if got.status >= 400:
                raise SourceError(f"Podnapisi antwoordt {got.status}")
            data = got.json()
            if not isinstance(data, dict):
                raise SourceError("Podnapisi gaf geen JSON")
            for row in data.get("data") or []:
                c = self._candidate(row, video, lang)
                if c is not None and c.ref not in seen:
                    seen.add(c.ref)
                    out.append(c)
            if (_int(data.get("page")) or 1) >= (_int(data.get("all_pages")) or 1):
                break
        return out

    def _candidate(self, row: Any, video: Video, lang: str) -> Candidate | None:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str | int):
            return None
        movie = row.get("movie") if isinstance(row.get("movie"), dict) else {}
        kind = str(movie.get("type") or "")
        if video.kind == "episode":
            info = movie.get("episode_info") if isinstance(movie.get("episode_info"), dict) else {}
            if kind == "movie" or not same_title(movie.get("title"), video.title, None, None):
                return None
            if _int(info.get("season")) != video.season or _int(info.get("episode")) != (
                video.episode
            ):
                return None
        elif kind not in ("", "movie") or not same_title(
            movie.get("title"), video.title, _int(movie.get("year")), video.year
        ):
            return None
        got_lang = str(row.get("language") or "").lower()
        if got_lang and got_lang != lang.lower():
            return None
        pid = str(row["id"])
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pid):
            return None
        releases = [
            str(r)
            for r in (row.get("releases") or []) + (row.get("custom_releases") or [])
            if isinstance(r, str)
        ]
        flags = row.get("flags") if isinstance(row.get("flags"), list) else []
        return Candidate(
            source=NAME,
            ref=pid,
            lang=lang,
            release=" ".join(releases)[:200],
            hearing_impaired="hearing_impaired" in flags,
            downloads=_int(row.get("downloads")) or 0,
        )

    async def download(
        self, client: httpx.AsyncClient, cand: Candidate, video: Video
    ) -> Sub | None:
        got = await fetch(
            self.client(),
            f"{BASE}/{cand.ref}/download",
            params={"container": "zip"},
            what="Podnapisi",
        )
        if got.status == 429:
            raise SourceQuota("Podnapisi vraagt even te wachten")
        if got.status >= 400:
            raise SourceError(f"de download bij Podnapisi antwoordt {got.status}")
        return as_sub(got.content, video)
