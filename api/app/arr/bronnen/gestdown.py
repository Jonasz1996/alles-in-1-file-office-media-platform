"""Addic7ed via Gestdown (api.gestdown.info): ondertitels voor series, zonder sleutel. Addic7ed
zelf heeft geen API en blokkeert snel; Gestdown is er een openbare API voor (zoals subliminal).

    GET /shows/external/tvdb/<tvdb-id> of /shows/search/<naam> → {"shows": [{"id", "name"}]}
    GET /subtitles/get/<show>/<seizoen>/<aflevering>/<taal, 3 letters> →
        {"episode": {...}, "matchingSubtitles": [{"downloadUri", "version",
        "hearingImpaired", "completed", "downloadCount"}]}
    GET <downloadUri> → de ondertitel (text/html = de grens is op)

Alleen afleveringen. Een onvolledige vertaling (completed false) telt niet mee. Het id van een
serie onthoudt het proces een dag.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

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
from app.media.subtitles import lang_code

BASE = "https://api.gestdown.info"
NAME = "gestdown"
SHOW_TTL = 24 * 3600.0
# sleutel (tvdb:<id> of name:<titel>) → (id of None, tijdstip)
_shows: dict[str, tuple[str | None, float]] = {}


def reset() -> None:
    _shows.clear()


def _check(got: Any, what: str) -> None:
    if got.status == 429:
        raise SourceQuota("Gestdown vraagt even te wachten")
    if got.status >= 500:
        raise SourceError(f"Gestdown antwoordt {got.status}")


class Gestdown:
    name = NAME
    scarce = False

    async def _show_id(self, client: httpx.AsyncClient, video: Video) -> str | None:
        key = f"tvdb:{video.tvdb}" if video.tvdb else f"name:{video.title.lower()}"
        hit = _shows.get(key)
        if hit is not None and time.monotonic() - hit[1] < SHOW_TTL:
            return hit[0]
        if video.tvdb:
            url = f"{BASE}/shows/external/tvdb/{int(video.tvdb)}"
        else:
            url = f"{BASE}/shows/search/{quote(video.title, safe='')}"
        got = await fetch(client, url, headers={"Accept": "application/json"}, what="Gestdown")
        _check(got, "Gestdown")
        found: str | None = None
        data = got.json() if got.status == 200 else None
        shows = data.get("shows") if isinstance(data, dict) else None
        for show in shows if isinstance(shows, list) else []:
            if not isinstance(show, dict) or not show.get("id"):
                continue
            if video.tvdb or same_title(show.get("name"), video.title, None, None):
                found = str(show["id"])
                break
        _shows[key] = (found, time.monotonic())
        return found

    async def search(
        self, client: httpx.AsyncClient, video: Video, langs: list[str]
    ) -> list[Candidate]:
        if video.kind != "episode" or video.season is None or video.episode is None:
            return []
        if not video.title and not video.tvdb:
            return []
        show = await self._show_id(client, video)
        if show is None:
            return []
        out: list[Candidate] = []
        for lang in langs:
            code = lang_code(lang.split("-")[0])
            if code is None:
                continue
            url = (
                f"{BASE}/subtitles/get/{quote(show, safe='')}/{int(video.season)}/"
                f"{int(video.episode)}/{code}"
            )
            got = await fetch(client, url, headers={"Accept": "application/json"}, what="Gestdown")
            _check(got, "Gestdown")
            data = got.json() if got.status == 200 else None
            rows = data.get("matchingSubtitles") if isinstance(data, dict) else None
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or row.get("completed") is False:
                    continue
                uri = row.get("downloadUri")
                if not isinstance(uri, str) or not uri.startswith("/subtitles/download/"):
                    continue
                out.append(
                    Candidate(
                        source=NAME,
                        ref=uri,
                        lang=lang,
                        release=str(row.get("version") or "")[:200],
                        hearing_impaired=bool(row.get("hearingImpaired")),
                        downloads=int(row.get("downloadCount") or 0)
                        if isinstance(row.get("downloadCount"), int)
                        else 0,
                    )
                )
        return out

    async def download(
        self, client: httpx.AsyncClient, cand: Candidate, video: Video
    ) -> Sub | None:
        if not cand.ref.startswith("/subtitles/download/"):
            return None
        got = await fetch(client, BASE + cand.ref, what="Gestdown")
        _check(got, "Gestdown")
        if got.content_type == "text/html":
            raise SourceQuota("de downloads van Addic7ed zijn even op")
        if got.status != 200:
            raise SourceError(f"de download bij Gestdown antwoordt {got.status}")
        return as_sub(got.content, video)
