"""Overnemen uit Readarr (via zijn API v1, met de API-sleutel; alleen een beheerder).

Wat er meekomt, in één bibliotheek Boeken:

- **schrijvers** (`/api/v1/author`): naam, sorteernaam, bio, gevolgd, wat er met nieuwe boeken
  gebeurt (monitorNewItems), de map (de laatste naam van `path`), en het formaat uit het
  kwaliteitsprofiel (`/api/v1/qualityprofile`: "Spoken", "Audio…" of "Luister…" is een
  luisterboek, de rest een e-book);
- **boeken** (`/api/v1/book`): titel, verschijningsdatum, gevolgd, beschrijving, pagina's, de
  reeks (seriesTitle "Reeks #3"), het ISBN en de taal van de editie, en het adres van de hoes;
- **waar ze staan** (`/api/v1/bookfile?bookId=…`, per 100): de map van het boek onder die van de
  schrijver, zodat de bestanden herkend worden zodra ze in de bibliotheek staan.

Opnieuw overnemen maakt niets dubbel (de sleutels van Readarr staan in `ids`) en zet gevolgd en
de map opnieuw. De bestanden zelf kopieer je naar de map van de bibliotheek (Bestanden, de NAS of
de importmap); de ronde scant de bibliotheek en koppelt ze. Fouten zijn `ReadarrError` met een
vaste reden; de sleutel komt nooit in een fout of log.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken import covers, formats, library, openlibrary
from app.models import Book, BookAuthor, MediaLibrary

TIMEOUT = httpx.Timeout(60.0, connect=8.0)
MAX_BODY = 64 * 1024 * 1024
FILE_BATCH = 100
AUDIO_PROFILE = re.compile(r"(?i)spoken|audio|luister|h[oö]r|m4b|mp3")
MONITOR_NEW = {"all": "all", "new": "all", "none": "none"}


class ReadarrError(Exception):
    """Een vaste reden, nooit de sleutel."""


def check_base(base: str) -> str:
    parts = urlsplit(base.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise ReadarrError("ongeldig adres van Readarr")
    return base.strip().rstrip("/")


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


class Readarr:
    def __init__(self, client: httpx.AsyncClient, base: str, key: str):
        self._client = client
        self._base = check_base(base)
        self._key = key

    async def get(self, path: str, **params: Any) -> Any:
        try:
            resp = await self._client.get(
                self._base + path,
                params=params,
                headers={"X-Api-Key": self._key, "Accept": "application/json"},
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.TimeoutException as exc:
            raise ReadarrError("Readarr antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise ReadarrError("Readarr is niet bereikbaar") from exc
        if resp.status_code in (401, 403):
            raise ReadarrError("Readarr weigert de API-sleutel")
        if resp.status_code >= 300:
            raise ReadarrError(f"Readarr antwoordt {resp.status_code}")
        if len(resp.content) > MAX_BODY:
            raise ReadarrError("antwoord van Readarr te groot")
        try:
            return resp.json()
        except ValueError as exc:
            raise ReadarrError("Readarr geeft geen geldige JSON") from exc


@dataclass
class Summary:
    authors: int = 0
    new_authors: int = 0
    books: int = 0
    new_books: int = 0
    with_files: int = 0
    version: str = ""
    roots: list[str] = field(default_factory=list)


def _str(value: Any, limit: int) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:limit]
    return None


def _date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None
    return d if 1000 <= d.year <= 2999 else None


def _last(path: Any) -> str | None:
    if not isinstance(path, str) or not path.strip():
        return None
    parts = [p for p in re.split(r"[\\/]+", path.strip()) if p]
    return parts[-1][:255] if parts else None


def _cover(images: Any, remote: Any) -> str | None:
    """Een hoes van elders (Goodreads, Amazon, Hardcover), alleen van de toegestane hosts."""
    urls: list[str] = []
    if isinstance(remote, str):
        urls.append(remote)
    for img in images if isinstance(images, list) else []:
        if isinstance(img, dict) and str(img.get("coverType", "")).lower() in ("cover", "poster"):
            for k in ("remoteUrl", "url"):
                if isinstance(img.get(k), str):
                    urls.append(img[k])
    return next((u[:1000] for u in urls if covers.allowed(u)), None)


def relative(path: str, roots: list[str]) -> str | None:
    """Een pad van Readarr ("/books/Schrijver/Titel (1989)/titel.epub") relatief aan zijn
    hoofdmap ("Schrijver/Titel (1989)/titel.epub")."""
    clean = path.replace("\\", "/")
    for root in sorted(roots, key=len, reverse=True):
        r = root.replace("\\", "/").rstrip("/") + "/"
        if clean.startswith(r):
            return clean[len(r) :]
    return None


def book_path(file_path: str, roots: list[str], author_path: str | None) -> str | None:
    """De map van het boek onder de hoofdmap: "Schrijver/Titel (1989)", of het bestand zelf als
    het los in de map van de schrijver staat."""
    rel = relative(file_path, roots)
    if rel is None and author_path:
        base = author_path.replace("\\", "/").rstrip("/")
        clean = file_path.replace("\\", "/")
        if clean.startswith(base + "/"):
            rel = _last(base) + "/" + clean[len(base) + 1 :]
    if rel is None:
        return None
    parts = [p for p in rel.split("/") if p]
    if len(parts) < 2:
        return parts[0] if parts else None
    if len(parts) == 2:
        return "/".join(parts)  # Schrijver/bestand.epub
    # Schrijver/Titel/… (ook Schrijver/Titel/CD1/…): de map van het boek
    return "/".join(parts[:2])


async def take_over(
    session: AsyncSession,
    lib: MediaLibrary,
    base: str,
    key: str,
    by: uuid.UUID | None,
    client: httpx.AsyncClient | None = None,
) -> Summary:
    own = client is None
    http = client or httpx.AsyncClient(transport=transport(), trust_env=False)
    try:
        return await _take_over(session, lib, Readarr(http, base, key), by)
    finally:
        if own:
            await http.aclose()


async def _take_over(
    session: AsyncSession, lib: MediaLibrary, api: Readarr, by: uuid.UUID | None
) -> Summary:
    status = await api.get("/api/v1/system/status")
    if not isinstance(status, dict) or str(status.get("appName", "")).lower() != "readarr":
        raise ReadarrError("dit is geen Readarr")
    summary = Summary(version=str(status.get("version", ""))[:40])
    roots_raw = await api.get("/api/v1/rootfolder")
    roots = [
        str(r["path"])
        for r in roots_raw or []
        if isinstance(r, dict) and isinstance(r.get("path"), str)
    ]
    summary.roots = roots
    profiles = {
        p.get("id"): str(p.get("name", ""))
        for p in await api.get("/api/v1/qualityprofile") or []
        if isinstance(p, dict)
    }
    raw_authors = await api.get("/api/v1/author")
    raw_books = await api.get("/api/v1/book")
    if not isinstance(raw_authors, list) or not isinstance(raw_books, list):
        raise ReadarrError("Readarr geeft geen geldige lijst")

    # Herkennen op de sleutel van de metadata (foreignAuthorId/foreignBookId: dezelfde in een
    # tweede instantie van Readarr, bv. een voor luisterboeken), anders op naam of titel
    existing_authors = list(
        await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id))
    )
    by_foreign = {
        str(a.ids.get("foreign")): a for a in existing_authors if (a.ids or {}).get("foreign")
    }
    by_name = {formats.squash(a.name): a for a in existing_authors}
    authors: dict[Any, BookAuthor] = {}
    paths: dict[Any, str | None] = {}
    wants: dict[Any, str] = {}  # het formaat in deze instantie van Readarr
    for item in raw_authors:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        name = _str(item.get("authorName"), 300)
        if not name:
            continue
        profile = profiles.get(item.get("qualityProfileId"), "")
        want = "audiobook" if AUDIO_PROFILE.search(profile) else "ebook"
        foreign = _str(item.get("foreignAuthorId"), 100) or ""
        author = (by_foreign.get(foreign) if foreign else None) or by_name.get(formats.squash(name))
        if author is None:
            author = BookAuthor(
                id=uuid.uuid4(),
                library_id=lib.id,
                name=name,
                want=want,
                source="readarr",
                ids={},
                added_by=by,
            )
            session.add(author)
            by_name[formats.squash(name)] = author
            if foreign:
                by_foreign[foreign] = author
            summary.new_authors += 1
        elif author.want != want:
            author.want = "both"  # e-book én luisterboek (twee instanties van Readarr)
        author.sort_name = _str(item.get("sortName"), 300) or library.sort_name(name)
        author.bio = author.bio or _str(item.get("overview"), 20000)
        author.monitored = bool(item.get("monitored", True))
        author.monitor_new = MONITOR_NEW.get(str(item.get("monitorNewItems", "all")), "all")
        author.path = _last(item.get("path")) or author.path
        author.ids = {**(author.ids or {}), "readarr": str(item["id"]), "foreign": foreign}
        authors[item["id"]] = author
        wants[item["id"]] = want
        paths[item["id"]] = item.get("path") if isinstance(item.get("path"), str) else None
        summary.authors += 1
    await session.flush()

    existing_books = list(await session.scalars(select(Book).where(Book.library_id == lib.id)))
    books_by_foreign = {
        str(b.ids.get("foreign")): b for b in existing_books if (b.ids or {}).get("foreign")
    }
    books_by_title = {(b.author_id, formats.squash(b.title)): b for b in existing_books}
    with_files: dict[int, Book] = {}
    for item in raw_books:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        author = authors.get(item.get("authorId"))
        title = _str(item.get("title"), 500)
        if author is None or not title:
            continue
        released = _date(item.get("releaseDate"))
        editions = [e for e in item.get("editions") or [] if isinstance(e, dict)]
        edition = next((e for e in editions if e.get("monitored")), editions[0] if editions else {})
        series, pos = openlibrary.split_series(
            (_str(item.get("seriesTitle"), 300) or "").split(";")[0] or None
        )
        foreign = _str(item.get("foreignBookId"), 100) or ""
        book = (books_by_foreign.get(foreign) if foreign else None) or books_by_title.get(
            (author.id, formats.squash(title))
        )
        if book is None:
            book = Book(
                id=uuid.uuid4(),
                library_id=lib.id,
                author_id=author.id,
                title=title,
                alt_titles=[],
                want=wants[item.get("authorId")],
                source="readarr",
                ids={},
                added_by=by,
            )
            session.add(book)
            books_by_title[(author.id, formats.squash(title))] = book
            if foreign:
                books_by_foreign[foreign] = book
            summary.new_books += 1
        elif book.want != wants[item.get("authorId")]:
            book.want = "both"
        book.author_id = author.id
        book.title = title
        book.release_date = released or book.release_date
        book.year = released.year if released else book.year
        book.monitored = bool(item.get("monitored", True))
        book.description = book.description or _str(item.get("overview"), 20000)
        pages = item.get("pageCount")
        book.pages = book.pages or (pages if isinstance(pages, int) and pages > 0 else None)
        book.series = book.series or series
        book.series_pos = book.series_pos or pos
        if isinstance(edition, dict):
            book.isbn = book.isbn or _str(edition.get("isbn13"), 20)
            book.language = book.language or _marc(_str(edition.get("language"), 20))
        if book.cover is None:
            book.cover_url = book.cover_url or _cover(item.get("images"), item.get("remoteCover"))
        book.ids = {**(book.ids or {}), "readarr": str(item["id"]), "foreign": foreign}
        stats = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}
        if int(stats.get("bookFileCount") or 0) > 0 and isinstance(item["id"], int):
            with_files[item["id"]] = book
        summary.books += 1

    # Waar de boeken staan (de bestanden van Readarr), per FILE_BATCH boeken
    ids = list(with_files)
    placed: set[uuid.UUID] = set()
    for i in range(0, len(ids), FILE_BATCH):
        chunk = ids[i : i + FILE_BATCH]
        files = await api.get("/api/v1/bookfile", bookId=chunk)
        for f in files if isinstance(files, list) else []:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str):
                continue
            book = with_files.get(f.get("bookId"))
            if book is None:
                continue
            author_path = next(
                (paths[rid] for rid, a in authors.items() if a.id == book.author_id), None
            )
            where = book_path(f["path"], roots, author_path)
            if where:
                book.path = where[:1000]
                placed.add(book.id)
    summary.with_files = len(placed)
    await session.commit()
    return summary


def _marc(lang: str | None) -> str | None:
    """De taal van een editie in Readarr ("eng", "dut", "English") als code van MARC."""
    if not lang:
        return None
    low = lang.lower()
    named = {"english": "eng", "dutch": "dut", "nederlands": "dut", "german": "ger",
             "french": "fre", "spanish": "spa", "italian": "ita"}  # fmt: skip
    if low in named:
        return named[low]
    return low[:3] if re.fullmatch(r"[a-z]{3}", low) else None
