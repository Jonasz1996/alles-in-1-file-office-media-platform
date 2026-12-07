"""TMDB (Keuze 40): elke installatie brengt haar eigen sleutel.

- De sleutel (het "API Read Access Token") gaat alleen als `Authorization: Bearer` naar de API
  van TMDB; nooit in een adres, nooit naar de plaatjeshost (`secrets.py`).
- Eindpunten: `/3/configuration` (de test), `/3/search/movie`, `/3/search/tv`,
  `/3/movie/{id}?append_to_response=external_ids`, `/3/tv/{id}?append_to_response=external_ids`,
  `/3/tv/{id}/season/{n}`, `/3/find/{imdb_id}?external_source=imdb_id`. De taal komt van de
  bibliotheek (`nl-NL`); een lege samenvatting haalt de client nog één keer in `en-US`.
- Plaatjes: poster `w500`, achtergrond `w1280`, still `w300`, van de plaatjeshost uit de
  instellingen. Nooit `original`.
- Id's naar buiten: `movie:<n>` en `tv:<n>`.
- Elk antwoord wordt verdedigend gelezen (`_text`, `_int`, …): een veld van het verkeerde soort
  telt als leeg, nooit als fout. Niets van het JSON van TMDB komt buiten deze module (alleen de
  dataclasses van base.py). Een fuzztest met een vaste seed (test_media_providers_contract.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.media.providers import http, secrets
from app.media.providers.base import (
    Candidate,
    Details,
    EpisodeDetails,
    ImageRef,
    MetadataProvider,
    ProviderUnavailable,
)

NAME = "tmdb"
FALLBACK_LANG = "en-US"
SIZES = {
    "poster": "w500",
    "backdrop": "w1280",
    "still": "w300",
    "logo": "w500",
    "cover": "w500",
    "profile": "w185",
}
IMAGE_PATH = re.compile(r"^/[A-Za-z0-9_-]{1,100}\.(jpg|jpeg|png|webp)$")
ID = re.compile(r"^(movie|tv):([1-9][0-9]{0,9})$")
IMDB = re.compile(r"^tt[0-9]{7,10}$")
DATE = re.compile(r"^(\d{4})-\d{2}-\d{2}")
LANG = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")
MAX_RESULTS = 20
OVERVIEW_CHARS = 10_000


# --- verdedigend lezen ------------------------------------------------------------------------


def _text(value: Any, limit: int = 500) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(http.printable(value).split())[:limit]
    return text or None


def _overview(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = http.printable(value, lines=True).strip()[:OVERVIEW_CHARS]
    return text or None


def _int(value: Any, low: int = 0, high: int = 10**9) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    value = float(value)
    return value if value == value and abs(value) < 1e12 else None


def _year(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    m = DATE.match(value)
    if m is None:
        return None
    year = int(m.group(1))
    return year if 1800 <= year <= 2200 else None


def _date(value: Any) -> str | None:
    if isinstance(value, str) and DATE.match(value) and len(value) == 10:
        return value
    return None


def _image(value: Any) -> str | None:
    return value if isinstance(value, str) and IMAGE_PATH.match(value) else None


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_id(value: str) -> tuple[str, int]:
    """`movie:603` → ("movie", 603); anders ValueError."""
    m = ID.match(value or "")
    if m is None:
        raise ValueError("geen id van TMDB")
    return m.group(1), int(m.group(2))


def kind_of(kind: str) -> str:
    """De soort van ons (movie, show, episode) naar die van TMDB (movie, tv)."""
    return "movie" if kind == "movie" else "tv"


def candidate(result: Any, kind: str) -> Candidate | None:
    """Een zoekresultaat (of een resultaat van find) als Candidate; None als het niet klopt."""
    result = _dict(result)
    tmdb_id = _int(result.get("id"), 1)
    if tmdb_id is None:
        return None
    if kind == "movie":
        title = _text(result.get("title")) or _text(result.get("original_title"))
        original = _text(result.get("original_title"))
        year = _year(result.get("release_date"))
    else:
        title = _text(result.get("name")) or _text(result.get("original_name"))
        original = _text(result.get("original_name"))
        year = _year(result.get("first_air_date"))
    if title is None:
        return None
    overview = _overview(result.get("overview"))
    return Candidate(
        provider=NAME,
        id=f"{kind}:{tmdb_id}",
        kind="movie" if kind == "movie" else "show",
        title=title,
        year=year,
        original_title=original,
        overview=overview[:300] if overview else None,
        poster=_image(result.get("poster_path")),
        popularity=_float(result.get("popularity")),
    )


def details_of(data: dict[str, Any], kind: str) -> Details:
    """De details van een film of serie (met external_ids). ProviderUnavailable als het geen
    film of serie is."""
    tmdb_id = _int(data.get("id"), 1)
    if kind == "movie":
        title = _text(data.get("title")) or _text(data.get("original_title"))
        original = _text(data.get("original_title"))
        year = _year(data.get("release_date"))
        runtime = _int(data.get("runtime"), 1, 100_000)
        seasons = None
    else:
        title = _text(data.get("name")) or _text(data.get("original_name"))
        original = _text(data.get("original_name"))
        year = _year(data.get("first_air_date"))
        runtimes = [_int(v, 1, 100_000) for v in _list(data.get("episode_run_time"))[:10]]
        runtime = next((r for r in runtimes if r), None)
        seasons = _int(data.get("number_of_seasons"), 0, 10_000)
    if tmdb_id is None or title is None:
        raise ProviderUnavailable("tmdb: onverwacht antwoord")
    external = _dict(data.get("external_ids"))
    ids = {"tmdb": str(tmdb_id)}  # zoals de naam en de NFO het zeggen: alleen het getal
    imdb = external.get("imdb_id") or data.get("imdb_id")
    if isinstance(imdb, str) and IMDB.match(imdb):
        ids["imdb"] = imdb
    tvdb = _int(external.get("tvdb_id"), 1)
    if tvdb is not None:
        ids["tvdb"] = str(tvdb)
    images = []
    for role, key in (("poster", "poster_path"), ("backdrop", "backdrop_path")):
        path = _image(data.get(key))
        if path:
            images.append(ImageRef(provider=NAME, kind=role, path=path))  # type: ignore[arg-type]
    genres = [
        name
        for g in _list(data.get("genres"))[:20]
        if (name := _text(_dict(g).get("name"), 64)) is not None
    ]
    return Details(
        provider=NAME,
        id=f"{kind}:{tmdb_id}",
        kind="movie" if kind == "movie" else "show",
        title=title,
        original_title=original,
        year=year,
        overview=_overview(data.get("overview")),
        genres=genres,
        runtime_min=runtime,
        rating=_float(data.get("vote_average")),
        ids=ids,
        images=images,
        seasons=seasons,
    )


# --- collectie en kijkwijzer (fase 11, stap 7) ----------------------------------------------

# De kijkwijzer: NL eerst; zonder NL de Amerikaanse (MPAA en TV Parental Guidelines) of de
# Duitse (FSK), omgezet naar de leeftijd die er het dichtst bij ligt
AGES: dict[str, dict[str, int]] = {
    "NL": {"AL": 0, "6": 6, "9": 9, "12": 12, "14": 14, "16": 16, "18": 18},
    "US": {
        "G": 0, "PG": 9, "PG-13": 12, "R": 16, "NC-17": 18,
        "TV-Y": 0, "TV-Y7": 6, "TV-G": 0, "TV-PG": 9, "TV-14": 14, "TV-MA": 16,
    },
    "DE": {"0": 0, "6": 6, "12": 12, "16": 16, "18": 18},
}  # fmt: skip


@dataclass
class Facts:
    collection_id: int | None = None
    collection_name: str | None = None
    age: int | None = None


def _ratings(data: dict[str, Any], kind: str) -> dict[str, list[str]]:
    """Per land de certificeringen (film: release_dates, serie: content_ratings)."""
    out: dict[str, list[str]] = {}
    if kind == "movie":
        for country in _list(_dict(data.get("release_dates")).get("results"))[:300]:
            country = _dict(country)
            code = str(country.get("iso_3166_1") or "")
            for release in _list(country.get("release_dates"))[:50]:
                value = _text(_dict(release).get("certification"), 16)
                if value:
                    out.setdefault(code, []).append(value)
    else:
        for row in _list(_dict(data.get("content_ratings")).get("results"))[:300]:
            row = _dict(row)
            value = _text(row.get("rating"), 16)
            if value:
                out.setdefault(str(row.get("iso_3166_1") or ""), []).append(value)
    return out


def age_of(data: dict[str, Any], kind: str) -> int | None:
    """De minimumleeftijd uit de kijkwijzer, of None als TMDB het niet weet. Bij meer
    uitgaven in één land telt de strengste."""
    ratings = _ratings(data, kind)
    for country, table in AGES.items():
        ages = [table[v.upper()] for v in ratings.get(country, []) if v.upper() in table]
        if ages:
            return max(ages)
    return None


def facts_of(data: dict[str, Any], kind: str) -> Facts:
    collection = _dict(data.get("belongs_to_collection")) if kind == "movie" else {}
    return Facts(
        collection_id=_int(collection.get("id"), 1),
        collection_name=_text(collection.get("name"), 255),
        age=age_of(data, kind),
    )


# --- extra info (plugin filminfo): makers, acteurs, trailer ------------------------------------

CAST_MAX = 20
CREW_JOBS = {"Director": "director", "Screenplay": "writer", "Writer": "writer", "Novel": "writer"}
VIDEO_KEY = re.compile(r"^[A-Za-z0-9_-]{6,20}$")


def _names(rows: Any, limit: int = 5) -> list[str]:
    out: list[str] = []
    for row in _list(rows)[:200]:
        name = _text(_dict(row).get("name"), 120)
        if name and name not in out:
            out.append(name)
        if len(out) >= limit:
            break
    return out


def _trailer(data: dict[str, Any]) -> str | None:
    """De YouTube-sleutel van de beste trailer: officieel, dan Trailer, dan Teaser."""
    best: tuple[int, str] | None = None
    for video in _list(_dict(data.get("videos")).get("results"))[:100]:
        video = _dict(video)
        key = str(video.get("key") or "")
        if video.get("site") != "YouTube" or not VIDEO_KEY.match(key):
            continue
        kind = video.get("type")
        if kind not in ("Trailer", "Teaser"):
            continue
        rank = (0 if kind == "Trailer" else 2) + (0 if video.get("official") is True else 1)
        if best is None or rank < best[0]:
            best = (rank, key)
    return best[1] if best else None


def extras_of(data: dict[str, Any], kind: str) -> dict[str, Any]:
    """Wat de plugin filminfo toont, verdedigend gelezen. Acteurs: naam, rol en het pad van de
    foto (nooit een volledig adres)."""
    credits_key = "credits" if kind == "movie" else "aggregate_credits"
    credits = _dict(data.get(credits_key))
    cast: list[dict[str, Any]] = []
    for row in _list(credits.get("cast"))[:200]:
        row = _dict(row)
        name = _text(row.get("name"), 120)
        if not name:
            continue
        role = _text(row.get("character"), 120)
        if role is None and kind != "movie":
            roles = _list(row.get("roles"))
            role = _text(_dict(roles[0]).get("character"), 120) if roles else None
        cast.append({"name": name, "role": role, "photo": _image(row.get("profile_path"))})
        if len(cast) >= CAST_MAX:
            break
    crew: dict[str, list[str]] = {"director": [], "writer": []}
    for row in _list(credits.get("crew"))[:500]:
        row = _dict(row)
        jobs = [_dict(j).get("job") for j in _list(row.get("jobs"))] or [row.get("job")]
        name = _text(row.get("name"), 120)
        for job in jobs:
            role = CREW_JOBS.get(str(job))
            if name and role and name not in crew[role] and len(crew[role]) < 5:
                crew[role].append(name)
    out: dict[str, Any] = {
        "tagline": _text(data.get("tagline"), 300),
        "status": _text(data.get("status"), 40),
        "genres": _names(data.get("genres"), 8),
        "rating": _float(data.get("vote_average")),
        "votes": _int(data.get("vote_count")),
        "language": _text(data.get("original_language"), 8),
        "countries": [
            c
            for c in (
                _text(_dict(r).get("iso_3166_1"), 4)
                for r in _list(data.get("production_countries"))
            )
            if c
        ][:5],
        "studios": _names(data.get("production_companies"), 4),
        "directors": crew["director"],
        "writers": crew["writer"],
        "creators": _names(data.get("created_by"), 4) if kind == "tv" else [],
        "networks": _names(data.get("networks"), 4) if kind == "tv" else [],
        "cast": cast,
        "trailer": _trailer(data),
        "imdb": None,
    }
    imdb = _text(data.get("imdb_id") or _dict(data.get("external_ids")).get("imdb_id"), 16)
    out["imdb"] = imdb if imdb and IMDB.match(imdb) else None
    if kind == "movie":
        out["released"] = _date(data.get("release_date"))
        out["runtime"] = _int(data.get("runtime"), 0, 2000)
        out["budget"] = _int(data.get("budget"))
        out["revenue"] = _int(data.get("revenue"))
    else:
        out["released"] = _date(data.get("first_air_date"))
        out["ended"] = _date(data.get("last_air_date"))
        out["seasons"] = _int(data.get("number_of_seasons"), 0, 1000)
        out["episodes"] = _int(data.get("number_of_episodes"), 0, 100_000)
    return out


def episodes_of(data: dict[str, Any], show_id: str, n: int) -> list[EpisodeDetails]:
    out = []
    seen: set[int] = set()
    for raw in _list(data.get("episodes"))[:1000]:
        raw = _dict(raw)
        number = _int(raw.get("episode_number"), 0, 100_000)
        if number is None or number in seen:
            continue
        seen.add(number)
        out.append(
            EpisodeDetails(
                provider=NAME,
                show_id=show_id,
                season=n,
                episode=number,
                title=_text(raw.get("name")),
                overview=_overview(raw.get("overview")),
                aired=_date(raw.get("air_date")),
                still=_image(raw.get("still_path")),
                runtime_min=_int(raw.get("runtime"), 1, 100_000),
            )
        )
    return out


# --- de provider ------------------------------------------------------------------------------


class Tmdb:
    """De provider TMDB met één sleutel (MetadataProvider)."""

    name = NAME

    def __init__(self, settings: Settings, key: str) -> None:
        self.settings = settings
        self._key = key
        self.base = settings.media_tmdb_url.rstrip("/") + "/3"
        self.image_base = settings.media_tmdb_image_url.rstrip("/") + "/t/p"

    def __repr__(self) -> str:  # nooit de sleutel
        return "Tmdb()"

    @property
    def used_key(self) -> str:
        """De sleutel van deze provider (voor secrets.mark_tmdb na een 401; nooit in een log)."""
        return self._key

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._key}"}
        return await http.get_json(NAME, self.base + path, params=params, headers=headers)

    @staticmethod
    def _lang(lang: str) -> str:
        return lang if LANG.match(lang or "") else FALLBACK_LANG

    async def check(self) -> None:
        data = await self._get("/configuration")
        if not isinstance(data.get("images"), dict):
            raise ProviderUnavailable("tmdb: onverwacht antwoord")

    async def search(self, kind: str, title: str, year: int | None, lang: str) -> list[Candidate]:
        tmdb_kind = kind_of(kind)
        query = " ".join(title.split())[:200]
        if not query:
            return []
        params: dict[str, Any] = {
            "query": query,
            "language": self._lang(lang),
            "include_adult": "false",
            "page": 1,
        }
        if year is not None:
            params["primary_release_year" if tmdb_kind == "movie" else "first_air_date_year"] = year
        data = await self._get(f"/search/{tmdb_kind}", params)
        out = []
        for result in _list(data.get("results"))[:MAX_RESULTS]:
            c = candidate(result, tmdb_kind)
            if c is not None:
                out.append(c)
        return out

    async def find(self, imdb_id: str, kind: str, lang: str) -> list[Candidate]:
        """Een film of serie op zijn IMDb-id (`/3/find`)."""
        if not IMDB.match(imdb_id or ""):
            return []
        params = {"external_source": "imdb_id", "language": self._lang(lang)}
        data = await self._get(f"/find/{imdb_id}", params)
        tmdb_kind = kind_of(kind)
        key = "movie_results" if tmdb_kind == "movie" else "tv_results"
        out = []
        for result in _list(data.get(key))[:MAX_RESULTS]:
            c = candidate(result, tmdb_kind)
            if c is not None:
                out.append(c)
        return out

    async def details(self, kind: str, id: str, lang: str) -> Details:
        tmdb_kind, number = parse_id(id)
        lang = self._lang(lang)
        params = {"language": lang, "append_to_response": "external_ids"}
        data = await self._get(f"/{tmdb_kind}/{number}", params)
        result = details_of(data, tmdb_kind)
        if not result.overview and lang != FALLBACK_LANG:
            fallback = await self._get(f"/{tmdb_kind}/{number}", {"language": FALLBACK_LANG})
            result.overview = _overview(fallback.get("overview"))
        return result

    async def facts(self, kind: str, number: int, lang: str = "nl-NL") -> Facts:
        """Collectie en kijkwijzer van een film (kind movie) of serie (kind tv)."""
        extra = "release_dates" if kind == "movie" else "content_ratings"
        params = {"language": self._lang(lang), "append_to_response": extra}
        return facts_of(await self._get(f"/{kind}/{number}", params), kind)

    async def extras(self, kind: str, number: int, lang: str = "nl-NL") -> dict[str, Any]:
        """Makers, acteurs, trailer en meer van een film (movie) of serie (tv), voor de plugin
        filminfo. Trailer: eerst in de taal, anders Engels."""
        credits = "credits" if kind == "movie" else "aggregate_credits"
        lang = self._lang(lang)
        params = {
            "language": lang,
            "append_to_response": f"{credits},videos,external_ids",
            "include_video_language": f"{lang.split('-')[0]},en,null",
        }
        data = await self._get(f"/{kind}/{int(number)}", params)
        out = extras_of(data, kind)
        if not out["tagline"] and lang != FALLBACK_LANG:
            fallback = await self._get(f"/{kind}/{int(number)}", {"language": FALLBACK_LANG})
            out["tagline"] = _text(fallback.get("tagline"), 300)
        return out

    async def season(self, show_id: str, n: int, lang: str) -> list[EpisodeDetails]:
        tmdb_kind, number = parse_id(show_id)
        if tmdb_kind != "tv":
            raise ValueError("geen serie")
        lang = self._lang(lang)
        data = await self._get(f"/tv/{number}/season/{int(n)}", {"language": lang})
        episodes = episodes_of(data, show_id, int(n))
        if lang != FALLBACK_LANG and any(not e.overview for e in episodes):
            fallback = await self._get(f"/tv/{number}/season/{int(n)}", {"language": FALLBACK_LANG})
            other = {e.episode: e for e in episodes_of(fallback, show_id, int(n))}
            for e in episodes:
                if not e.overview and e.episode in other:
                    e.overview = other[e.episode].overview
                if not e.title and e.episode in other:
                    e.title = other[e.episode].title
        return episodes

    async def images(self, kind: str, id: str) -> list[ImageRef]:
        return (await self.details(kind, id, FALLBACK_LANG)).images

    def image_url(self, kind: str, path: str) -> str | None:
        return image_url(self.settings, kind, path)


def image_url(settings: Settings, kind: str, path: str) -> str | None:
    """Het adres van een plaatje op de plaatjeshost (de maat van Keuze 40; nooit original). Er
    gaat geen sleutel naar de plaatjeshost."""
    if not IMAGE_PATH.match(path or ""):
        return None
    base = settings.media_tmdb_image_url.rstrip("/") + "/t/p"
    return f"{base}/{SIZES.get(kind, 'w500')}{path}"


def provider() -> MetadataProvider | None:
    """De provider als er een werkende sleutel is (zoals de laatste `secrets.load` las), anders
    None (alleen lokale metadata)."""
    if not secrets.usable():
        return None
    from app.media import runtime

    return Tmdb(runtime.settings(), secrets.tmdb_key() or "")


async def check_key(key: str, settings: Settings | None = None) -> None:
    """Werkt deze sleutel? (`GET /3/configuration`; voor secrets.save_tmdb)."""
    from app.media import runtime

    await Tmdb(settings or runtime.settings(), key).check()
