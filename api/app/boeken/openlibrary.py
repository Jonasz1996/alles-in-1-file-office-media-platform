"""Open Library (openlibrary.org): schrijvers, boeken (works), edities en hoezen, zonder sleutel.

- `search_authors(q)`: `/search/authors.json`;
- `search_books(q)`: `/search.json` (een ISBN zoekt op isbn);
- `author(key)`: `/authors/<key>.json` (naam, bio, foto's);
- `works_of(key)`: de boeken van een schrijver via `/search.json?q=author_key:<key>` (met het jaar,
  de talen en het aantal edities); lukt dat niet, dan `/authors/<key>/works.json`;
- `work(key)`: `/works/<key>.json` (beschrijving, hoezen, reeks);
- `editions(key)`: `/works/<key>/editions.json` (titels per taal, ISBN, pagina's);
- `cover_url(id)`: `https://covers.openlibrary.org/b/id/<id>-L.jpg?default=false` (op id is er
  geen limiet; zonder hoes een 404 in plaats van een grijs plaatje).

Alleen deze twee hosts, alleen https, een eigen User-Agent zonder gegevens van de gebruiker.
Fouten zijn `OpenLibraryError` met een vaste reden (nooit de tekst van httpx).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app import __version__

BASE = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org"
USER_AGENT = f"alles-in-1-platform/{__version__} (boeken)"
TIMEOUT = httpx.Timeout(20.0, connect=8.0)
MAX_BODY = 8 * 1024 * 1024
MAX_WORKS = 500
AUTHOR_KEY = re.compile(r"^OL\d{1,12}A$")
WORK_KEY = re.compile(r"^OL\d{1,12}W$")
ISBN = re.compile(r"^(97[89])?\d{9}[\dX]$")
SEARCH_FIELDS = (
    "key,title,subtitle,author_name,author_key,first_publish_year,cover_i,edition_count,"
    "language,number_of_pages_median,isbn"
)


class OpenLibraryError(Exception):
    """Een vaste reden: niet bereikbaar, te traag, een kapot antwoord."""


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie (een MockTransport)."""
    return None


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=True,
        transport=transport(),
    )


async def _json(http: httpx.AsyncClient, path: str, **params: Any) -> Any:
    try:
        resp = await http.get(BASE + path, params={k: v for k, v in params.items() if v != ""})
    except httpx.TimeoutException as exc:
        raise OpenLibraryError("Open Library antwoordt niet op tijd") from exc
    except httpx.HTTPError as exc:
        raise OpenLibraryError("Open Library is niet bereikbaar") from exc
    if resp.status_code == 404:
        return None
    if resp.status_code >= 300:
        raise OpenLibraryError(f"Open Library antwoordt {resp.status_code}")
    if len(resp.content) > MAX_BODY:
        raise OpenLibraryError("antwoord van Open Library te groot")
    try:
        return resp.json()
    except ValueError as exc:
        raise OpenLibraryError("Open Library geeft geen geldige JSON") from exc


def _text(value: Any) -> str | None:
    """Een tekstveld van Open Library: een string of {"type": "/type/text", "value": …}."""
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, str) and value.strip():
        return value.strip()[:20000]
    return None


def _key(value: Any, kind: str) -> str | None:
    """ "/works/OL45804W" of "OL45804W" → "OL45804W" (alleen een geldige sleutel)."""
    if not isinstance(value, str):
        return None
    key = value.rsplit("/", 1)[-1]
    rx = AUTHOR_KEY if kind == "A" else WORK_KEY
    return key if rx.match(key) else None


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _year(value: Any) -> int | None:
    if isinstance(value, int) and 0 < value < 3000:
        return value
    if isinstance(value, str):
        m = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", value)
        if m:
            return int(m.group(1))
    return None


def _strings(value: Any, limit: int = 30) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v)[:100] for v in value if isinstance(v, str | int)][:limit]


@dataclass
class AuthorHit:
    key: str
    name: str
    birth_date: str | None = None
    death_date: str | None = None
    top_work: str | None = None
    work_count: int = 0


@dataclass
class WorkHit:
    key: str
    title: str
    subtitle: str | None = None
    authors: list[tuple[str, str]] = field(default_factory=list)  # (sleutel, naam)
    year: int | None = None
    cover_id: int | None = None
    editions: int = 0
    languages: list[str] = field(default_factory=list)  # MARC: eng, dut, …
    pages: int | None = None
    isbn: str | None = None


@dataclass
class Author:
    key: str
    name: str
    bio: str | None = None
    photo_id: int | None = None
    birth_date: str | None = None
    death_date: str | None = None


@dataclass
class Work:
    key: str
    title: str
    subtitle: str | None = None
    description: str | None = None
    cover_id: int | None = None
    year: int | None = None
    series: str | None = None
    series_pos: str | None = None
    subjects: list[str] = field(default_factory=list)
    author_keys: list[str] = field(default_factory=list)


@dataclass
class Edition:
    key: str
    title: str
    language: str | None
    isbn: str | None
    year: int | None
    pages: int | None
    cover_id: int | None
    publisher: str | None


def parse_author_hits(data: Any) -> list[AuthorHit]:
    out = []
    docs = data.get("docs") if isinstance(data, dict) else None
    for doc in docs or []:
        if not isinstance(doc, dict):
            continue
        key = _key(doc.get("key"), "A")
        name = _text(doc.get("name"))
        if key and name:
            out.append(
                AuthorHit(
                    key=key,
                    name=name[:300],
                    birth_date=_text(doc.get("birth_date")),
                    death_date=_text(doc.get("death_date")),
                    top_work=(_text(doc.get("top_work")) or "")[:300] or None,
                    work_count=_int(doc.get("work_count")) or 0,
                )
            )
    return out


def parse_work_hits(data: Any) -> list[WorkHit]:
    out = []
    docs = data.get("docs") if isinstance(data, dict) else None
    for doc in docs or []:
        if not isinstance(doc, dict):
            continue
        key = _key(doc.get("key"), "W")
        title = _text(doc.get("title"))
        if not key or not title:
            continue
        names = _strings(doc.get("author_name"))
        keys = _strings(doc.get("author_key"))
        authors = [(k, n) for k, n in zip(keys, names, strict=False) if AUTHOR_KEY.match(k)]
        isbns = [i for i in _strings(doc.get("isbn"), 200) if ISBN.match(i)]
        out.append(
            WorkHit(
                key=key,
                title=title[:500],
                subtitle=(_text(doc.get("subtitle")) or "")[:300] or None,
                authors=authors,
                year=_year(doc.get("first_publish_year")),
                cover_id=_int(doc.get("cover_i")),
                editions=_int(doc.get("edition_count")) or 0,
                languages=_strings(doc.get("language")),
                pages=_int(doc.get("number_of_pages_median")),
                isbn=next((i for i in isbns if len(i) == 13), isbns[0] if isbns else None),
            )
        )
    return out


def parse_author(key: str, data: Any) -> Author | None:
    if not isinstance(data, dict):
        return None
    name = _text(data.get("name")) or _text(data.get("personal_name"))
    if not name:
        return None
    photos = [p for p in (data.get("photos") or []) if isinstance(p, int) and p > 0]
    return Author(
        key=key,
        name=name[:300],
        bio=_text(data.get("bio")),
        photo_id=photos[0] if photos else None,
        birth_date=_text(data.get("birth_date")),
        death_date=_text(data.get("death_date")),
    )


SERIES_POS = re.compile(
    r"^(.*?)[\s,;]*(?:#|nr\.?|no\.?|deel|book|boek|vol\.?)\s*([\d.]+)\s*$", re.I
)


def split_series(text: str | None) -> tuple[str | None, str | None]:
    """ "Discworld #8" of "Discworld, Book 8" → ("Discworld", "8"); zonder nummer (naam, None)."""
    if not text:
        return None, None
    text = text.strip().strip("()").strip()
    m = SERIES_POS.match(text)
    if m and m.group(1).strip():
        return m.group(1).strip()[:300], m.group(2)[:20]
    return text[:300] or None, None


def parse_work(key: str, data: Any) -> Work | None:
    if not isinstance(data, dict):
        return None
    title = _text(data.get("title"))
    if not title:
        return None
    covers = [c for c in (data.get("covers") or []) if isinstance(c, int) and c > 0]
    series_raw = data.get("series")
    series_text = None
    if isinstance(series_raw, list) and series_raw:
        series_text = _text(series_raw[0]) if not isinstance(series_raw[0], dict) else None
    elif isinstance(series_raw, str):
        series_text = series_raw
    series, pos = split_series(series_text)
    authors = []
    for entry in data.get("authors") or []:
        if isinstance(entry, dict):
            ref = entry.get("author")
            key_a = _key(ref.get("key") if isinstance(ref, dict) else ref, "A")
            if key_a:
                authors.append(key_a)
    return Work(
        key=key,
        title=title[:500],
        subtitle=(_text(data.get("subtitle")) or "")[:300] or None,
        description=_text(data.get("description")),
        cover_id=covers[0] if covers else None,
        year=_year(data.get("first_publish_date")),
        series=series,
        series_pos=pos,
        subjects=_strings(data.get("subjects"), 20),
        author_keys=authors,
    )


def parse_editions(data: Any) -> list[Edition]:
    out = []
    entries = data.get("entries") if isinstance(data, dict) else None
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        title = _text(e.get("title"))
        key = e.get("key")
        if not title or not isinstance(key, str):
            continue
        langs = [
            str(lang.get("key", "")).rsplit("/", 1)[-1]
            for lang in e.get("languages") or []
            if isinstance(lang, dict)
        ]
        isbns = _strings(e.get("isbn_13")) + _strings(e.get("isbn_10"))
        covers = [c for c in (e.get("covers") or []) if isinstance(c, int) and c > 0]
        publishers = _strings(e.get("publishers"))
        out.append(
            Edition(
                key=key.rsplit("/", 1)[-1][:20],
                title=title[:500],
                language=(langs[0][:8] if langs and langs[0] else None),
                isbn=next((i for i in isbns if ISBN.match(i)), None),
                year=_year(e.get("publish_date")),
                pages=_int(e.get("number_of_pages")),
                cover_id=covers[0] if covers else None,
                publisher=publishers[0][:200] if publishers else None,
            )
        )
    return out


def work_hit(work: Work, editions: list[Edition]) -> WorkHit:
    """Een work met zijn edities als zoekresultaat (een boek los toevoegen): de talen, het aantal
    edities en het oudste jaar komen uit de edities."""
    languages = list(dict.fromkeys(e.language for e in editions if e.language))
    years = [e.year for e in editions if e.year]
    return WorkHit(
        key=work.key,
        title=work.title,
        subtitle=work.subtitle,
        year=work.year or (min(years) if years else None),
        cover_id=work.cover_id or next((e.cover_id for e in editions if e.cover_id), None),
        editions=len(editions),
        languages=languages,
        pages=next((e.pages for e in editions if e.pages), None),
        isbn=next((e.isbn for e in editions if e.isbn), None),
    )


# --- de oproepen ------------------------------------------------------------------------------


async def search_authors(http: httpx.AsyncClient, q: str, limit: int = 20) -> list[AuthorHit]:
    return parse_author_hits(await _json(http, "/search/authors.json", q=q, limit=limit))


async def search_books(
    http: httpx.AsyncClient, q: str, limit: int = 20, author: str = ""
) -> list[WorkHit]:
    """Op titel (en schrijver), of op ISBN als q er een is."""
    clean = q.replace("-", "").replace(" ", "").upper()
    if ISBN.match(clean):
        data = await _json(http, "/search.json", isbn=clean, fields=SEARCH_FIELDS, limit=limit)
    elif author:
        data = await _json(
            http, "/search.json", title=q, author=author, fields=SEARCH_FIELDS, limit=limit
        )
    else:
        data = await _json(http, "/search.json", q=q, fields=SEARCH_FIELDS, limit=limit)
    return parse_work_hits(data)


async def author(http: httpx.AsyncClient, key: str) -> Author | None:
    if not AUTHOR_KEY.match(key):
        return None
    return parse_author(key, await _json(http, f"/authors/{key}.json"))


async def works_of(http: httpx.AsyncClient, key: str) -> list[WorkHit]:
    """De boeken van een schrijver, met jaar, talen en edities (via de zoekindex). Valt die weg,
    dan de lijst van de schrijver zelf (zonder talen en edities)."""
    if not AUTHOR_KEY.match(key):
        return []
    try:
        data = await _json(
            http,
            "/search.json",
            q=f"author_key:{key}",
            fields=SEARCH_FIELDS,
            limit=MAX_WORKS,
            sort="old",
        )
        hits = parse_work_hits(data)
        if hits:
            return hits
    except OpenLibraryError:
        pass
    data = await _json(http, f"/authors/{key}/works.json", limit=MAX_WORKS)
    out = []
    entries = data.get("entries") if isinstance(data, dict) else None
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        wkey = _key(entry.get("key"), "W")
        title = _text(entry.get("title"))
        if not wkey or not title:
            continue
        covers = [c for c in (entry.get("covers") or []) if isinstance(c, int) and c > 0]
        out.append(
            WorkHit(
                key=wkey,
                title=title[:500],
                authors=[(key, "")],
                year=_year(entry.get("first_publish_date")),
                cover_id=covers[0] if covers else None,
                editions=1,
            )
        )
    return out


async def work(http: httpx.AsyncClient, key: str) -> Work | None:
    if not WORK_KEY.match(key):
        return None
    return parse_work(key, await _json(http, f"/works/{key}.json"))


async def editions(http: httpx.AsyncClient, key: str, limit: int = 100) -> list[Edition]:
    if not WORK_KEY.match(key):
        return []
    return parse_editions(await _json(http, f"/works/{key}/editions.json", limit=limit))


def cover_url(cover_id: int, size: str = "L") -> str:
    return f"{COVERS}/b/id/{int(cover_id)}-{size}.jpg?default=false"


def photo_url(photo_id: int, size: str = "L") -> str:
    return f"{COVERS}/a/id/{int(photo_id)}-{size}.jpg?default=false"
