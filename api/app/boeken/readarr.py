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

Met "ook de instellingen" (13-12) komen ook het metadataprofiel (pagina's, ISBN, datum, bundels,
tussendelen, talen, woorden om te negeren), het kwaliteitsprofiel (welke formaten, de beste
eerst, upgraden en "verbeteren tot"), de releaseprofielen (moet bevatten, mag niet bevatten,
voorkeur) en de naamgeving mee (`settings_from`). De titels van de edities worden andere titels
van het boek (om op te zoeken en te herkennen).

**Vergelijken** (`compare`, schrijft niets): hoeveel schrijvers, boeken en boeken met bestanden
Readarr heeft, hoeveel daarvan hier staan, en welke nog ontbreken. Zo zie je vóór het uitzetten
van Readarr dat alles over is.

Opnieuw overnemen maakt niets dubbel (de sleutels van Readarr staan in `ids`) en zet gevolgd en
de map opnieuw. De bestanden zelf kopieer je naar de map van de bibliotheek (Bestanden, de NAS of
de importmap); de ronde scant de bibliotheek en koppelt ze. Fouten zijn `ReadarrError` met een
vaste reden; de sleutel komt nooit in een fout of log.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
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
    settings: dict[str, Any] = field(default_factory=dict)  # wat uit de profielen van Readarr kwam


@dataclass
class Compare:
    """Readarr naast deze bibliotheek (vergelijken; er verandert niets)."""

    version: str = ""
    authors: int = 0
    books: int = 0
    monitored: int = 0
    with_files: int = 0
    files: int = 0
    here_authors: int = 0
    here_books: int = 0
    here_monitored: int = 0
    here_with_files: int = 0
    here_files: int = 0
    missing_authors: list[str] = field(default_factory=list)
    missing_books: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)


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
    *,
    with_settings: bool = False,
) -> Summary:
    own = client is None
    http = client or httpx.AsyncClient(transport=transport(), trust_env=False)
    try:
        api = Readarr(http, base, key)
        summary = await _take_over(session, lib, api, by)
        if with_settings:
            from app.boeken import settings as book_settings

            raw_authors = await api.get("/api/v1/author")
            changes = await settings_from(api, raw_authors if isinstance(raw_authors, list) else [])
            if changes:
                current = await book_settings.load(session)
                await book_settings.store(
                    session, book_settings.clean({**current.view(), **changes})
                )
            summary.settings = changes
        return summary
    finally:
        if own:
            await http.aclose()


async def compare(
    session: AsyncSession,
    lib: MediaLibrary,
    base: str,
    key: str,
    client: httpx.AsyncClient | None = None,
) -> Compare:
    own = client is None
    http = client or httpx.AsyncClient(transport=transport(), trust_env=False)
    try:
        return await _compare(session, lib, Readarr(http, base, key))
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
        # De titels van de edities (bv. de Nederlandse) als andere titels
        main = formats.squash(book.title)
        alts = [t for t in book.alt_titles or [] if isinstance(t, str)]
        for e in editions:
            t = _str(e.get("title"), 500)
            if (
                t
                and formats.squash(t) != main
                and formats.squash(t) not in map(formats.squash, alts)
            ):
                alts.append(t)
        book.alt_titles = alts[:10]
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


# --- vergelijken -------------------------------------------------------------------------------

SAMPLE = 50


async def _compare(session: AsyncSession, lib: MediaLibrary, api: Readarr) -> Compare:
    status = await api.get("/api/v1/system/status")
    if not isinstance(status, dict) or str(status.get("appName", "")).lower() != "readarr":
        raise ReadarrError("dit is geen Readarr")
    out = Compare(version=str(status.get("version", ""))[:40])
    raw_authors = await api.get("/api/v1/author")
    raw_books = await api.get("/api/v1/book")
    if not isinstance(raw_authors, list) or not isinstance(raw_books, list):
        raise ReadarrError("Readarr geeft geen geldige lijst")
    tree = await library.read_tree(session, lib)
    authors = list(await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id)))
    books = list(await session.scalars(select(Book).where(Book.library_id == lib.id)))
    present = library.presence(library.match(tree, authors, books))
    out.here_files = sum(len(p.files) for p in present.values())
    a_foreign = {
        str((a.ids or {}).get("foreign")): a for a in authors if (a.ids or {}).get("foreign")
    }
    a_name = {formats.squash(a.name): a for a in authors}
    b_foreign = {
        str((b.ids or {}).get("foreign")): b for b in books if (b.ids or {}).get("foreign")
    }
    b_title: dict[tuple[uuid.UUID, str], Book] = {}
    for b in books:
        for t in [b.title, *(b.alt_titles or [])]:
            if isinstance(t, str):
                b_title.setdefault((b.author_id, formats.squash(t)), b)
    found_authors: dict[Any, BookAuthor] = {}
    names: dict[Any, str] = {}
    for item in raw_authors:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        name = _str(item.get("authorName"), 300) or "?"
        names[item["id"]] = name
        out.authors += 1
        foreign = _str(item.get("foreignAuthorId"), 100) or ""
        here = (a_foreign.get(foreign) if foreign else None) or a_name.get(formats.squash(name))
        if here is None:
            if len(out.missing_authors) < SAMPLE:
                out.missing_authors.append(name)
            continue
        found_authors[item["id"]] = here
        out.here_authors += 1
    for item in raw_books:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        title = _str(item.get("title"), 500) or "?"
        label = f"{names.get(item.get('authorId'), '?')} – {title}"
        stats = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}
        n_files = int(stats.get("bookFileCount") or 0)
        watched = item.get("monitored") is True
        out.books += 1
        out.files += n_files
        out.monitored += watched
        if n_files:
            out.with_files += 1
        foreign = _str(item.get("foreignBookId"), 100) or ""
        author = found_authors.get(item.get("authorId"))
        here = (b_foreign.get(foreign) if foreign else None) or (
            b_title.get((author.id, formats.squash(title))) if author is not None else None
        )
        if here is None:
            if len(out.missing_books) < SAMPLE:
                out.missing_books.append(label)
            continue
        out.here_books += 1
        # Gevolgd in Readarr en hier ook (anders zoekt Boeken het na het uitzetten niet meer)
        out.here_monitored += watched and here.monitored
        if n_files:
            if present.get(here.id) is not None:
                out.here_with_files += 1
            elif len(out.missing_files) < SAMPLE:
                out.missing_files.append(label)
    return out


# --- instellingen uit de profielen ---------------------------------------------------------------

# De stukjes van de naamgeving van Readarr → de onze
NAMING = {
    "authorname": "Schrijver", "authorsortname": "Schrijver", "authorcleanname": "Schrijver",
    "authornamethe": "Schrijver", "booktitle": "Titel", "bookcleantitle": "Titel",
    "booktitlethe": "Titel", "releaseyear": "Jaar", "editionyear": "Jaar",
    "bookseries": "Reeks", "bookseriestitle": "Reeks", "bookseriesposition": "Deel",
}  # fmt: skip
QUALITY = {"epub": "epub", "azw3": "azw3", "mobi": "mobi", "pdf": "pdf", "mp3": "mp3",
           "m4b": "m4b", "flac": "flac"}  # fmt: skip
META_FLAGS = (
    ("skip_no_isbn", "skipMissingIsbn"),
    ("skip_no_year", "skipMissingDate"),
    ("skip_sets", "skipPartsAndSets"),
    ("skip_secondary", "skipSeriesSecondary"),
)
LANG = {"dut": "nl", "nld": "nl", "eng": "en", "ger": "de", "deu": "de", "fre": "fr",
        "fra": "fr", "spa": "es", "ita": "it"}  # fmt: skip


def naming_template(text: Any) -> str | None:
    """Een sjabloon van Readarr ("{Author Name}", "{Book Title} ({Release Year})") in onze
    stukjes; wat we niet kennen ("{ (PartNumber)}", "{Quality Title}") valt weg."""
    if not isinstance(text, str) or not text.strip():
        return None

    def one(m: re.Match[str]) -> str:
        ours = NAMING.get(re.sub(r"[^a-z]", "", m.group(1).lower()))
        return "{" + ours + "}" if ours else ""

    out = re.sub(r"\{([^{}]*)\}", one, text)
    out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
    out = " ".join(out.split()).strip(" -")
    return out or None


def _terms(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def _flat(items: Any) -> list[dict]:
    """De kwaliteiten van een profiel, groepen platgeslagen, in de volgorde van de API."""
    out: list[dict] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        if isinstance(it.get("items"), list) and it["items"]:
            allowed = bool(it.get("allowed"))
            out += [
                {**sub, "allowed": allowed and sub.get("allowed", True)}
                for sub in _flat(it["items"])
            ]
        elif isinstance(it.get("quality"), dict):
            out.append(it)
    return out


def _most_used(raw_authors: list, field_name: str) -> Any:
    counts = Counter(a.get(field_name) for a in raw_authors if isinstance(a, dict))
    counts.pop(None, None)
    return counts.most_common(1)[0][0] if counts else None


async def settings_from(api: Readarr, raw_authors: list) -> dict[str, Any]:
    """Wat Readarr ingesteld heeft, in onze instellingen (alleen wat er is)."""
    changes: dict[str, Any] = {}
    metas = [m for m in await api.get("/api/v1/metadataprofile") or [] if isinstance(m, dict)]
    meta_id = _most_used(raw_authors, "metadataProfileId")
    meta = next((m for m in metas if m.get("id") == meta_id), metas[0] if metas else None)
    if meta is not None:
        pages = meta.get("minPages")
        if isinstance(pages, int) and pages >= 0:
            changes["min_pages"] = pages
        for ours, theirs in META_FLAGS:
            if isinstance(meta.get(theirs), bool):
                changes[ours] = meta[theirs]
        langs = [x.lower() for x in _terms(meta.get("allowedLanguages"))]
        mapped = list(dict.fromkeys(LANG[x] for x in langs if x in LANG))
        if mapped:
            changes["languages"] = mapped
        if langs:
            changes["unknown_language"] = "null" in langs
        ignored = _terms(meta.get("ignored"))
        if ignored:
            changes["ignore_terms"] = ignored
    profiles = [p for p in await api.get("/api/v1/qualityprofile") or [] if isinstance(p, dict)]
    prof_id = _most_used(raw_authors, "qualityProfileId")
    prof = next((p for p in profiles if p.get("id") == prof_id), profiles[0] if profiles else None)
    if prof is not None:
        flat = _flat(prof.get("items"))
        # De API geeft de slechtste eerst; wij de beste eerst
        best_first = [
            QUALITY[str(q["quality"].get("name", "")).lower()]
            for q in reversed(flat)
            if q.get("allowed") and str(q["quality"].get("name", "")).lower() in QUALITY
        ]
        cutoff_name = next(
            (str(q["quality"].get("name", "")).lower() for q in flat
             if q["quality"].get("id") == prof.get("cutoff")),
            None,
        )  # fmt: skip
        ebooks = [f for f in best_first if f in formats.EBOOK]
        audio = [f for f in best_first if f in formats.AUDIO]
        if ebooks:
            changes["ebook_formats"] = ebooks
            if cutoff_name in QUALITY and QUALITY[cutoff_name] in ebooks:
                changes["ebook_cutoff"] = QUALITY[cutoff_name]
        if audio:
            changes["audio_formats"] = audio
            if cutoff_name in QUALITY and QUALITY[cutoff_name] in audio:
                changes["audio_cutoff"] = QUALITY[cutoff_name]
        if isinstance(prof.get("upgradeAllowed"), bool):
            changes["upgrade"] = prof["upgradeAllowed"]
    must: list[str] = []
    must_not: list[str] = []
    preferred: list[tuple[int, str]] = []
    for rp in await api.get("/api/v1/releaseprofile") or []:
        if not isinstance(rp, dict) or rp.get("enabled") is False:
            continue
        must += _terms(rp.get("required"))
        must_not += _terms(rp.get("ignored"))
        for pref in rp.get("preferred") or []:
            if isinstance(pref, dict) and isinstance(pref.get("key"), str):
                score = pref.get("value") if isinstance(pref.get("value"), int) else 0
                if score > 0:
                    preferred.append((score, pref["key"].strip()))
    if must:
        changes["must_contain"] = list(dict.fromkeys(must))
    if must_not:
        changes["must_not_contain"] = list(dict.fromkeys(must_not))
    if preferred:
        changes["preferred"] = list(dict.fromkeys(t for _, t in sorted(preferred, reverse=True)))
    naming = await api.get("/api/v1/config/naming")
    if isinstance(naming, dict):
        if isinstance(naming.get("renameBooks"), bool):
            changes["rename"] = naming["renameBooks"]
        folder = naming_template(naming.get("authorFolderFormat"))
        if folder:
            changes["author_folder"] = folder
        standard = naming.get("standardBookFormat")
        if isinstance(standard, str) and standard.strip():
            parts = [p for p in re.split(r"[\\/]", standard) if p.strip()]
            if len(parts) >= 2:
                book_dir = naming_template(parts[0])
                if book_dir:
                    changes["book_folder"] = book_dir
            name = naming_template(parts[-1]) if parts else None
            if name:
                changes["file_name"] = name
    return changes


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
