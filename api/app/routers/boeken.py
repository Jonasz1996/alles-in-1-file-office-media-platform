"""Boeken (plugin boeken, vervangt Readarr; docs/boeken.md).

Lezen (wie de bibliotheek ziet, ook een gast met een deling):

GET    /api/v1/boeken                            → Overview: bibliotheken, of het downloaden kan
GET    /api/v1/boeken/bibliotheek/{id}           → LibraryOut: schrijvers en boeken, met wat er
                                                   op schijf staat
GET    /api/v1/boeken/schrijvers/{id}            → AuthorDetail (met de bio)
GET    /api/v1/boeken/boeken/{id}                → BookDetail: bestanden, mappen, downloads

Beheren (alleen een beheerder, zoals films en series):

GET    /api/v1/boeken/zoeken?q=&soort=schrijver|boek&library=  → [Lookup] van Open Library
POST   /api/v1/boeken/schrijvers                 AuthorIn → 201 AuthorDetail (met zijn boeken)
PATCH  /api/v1/boeken/schrijvers/{id}            AuthorPatch → AuthorDetail
DELETE /api/v1/boeken/schrijvers/{id}?bestanden=&uitsluiten=  → 204 (13-12: met bestanden=1 ook
                                                   de map naar de prullenbak; uitsluiten=1: niet
                                                   terug via een lijst)
POST   /api/v1/boeken/schrijvers/{id}/vernieuwen → AuthorDetail (nieuwe boeken van Open Library)
POST   /api/v1/boeken/boeken                     BookIn → 201 BookDetail (de schrijver erbij)
PATCH  /api/v1/boeken/boeken/{id}                BookPatch → BookDetail
DELETE /api/v1/boeken/boeken/{id}?bestanden=&uitsluiten=  → 204 (bestanden=1: naar de prullenbak;
                                                   uitsluiten=1: komt niet terug bij vernieuwen)
GET    /api/v1/boeken/boeken/{id}/edities        → [EditionOut] van Open Library
POST   /api/v1/boeken/boeken/{id}/zoeken         → 202 (de ronde zoekt binnen een minuut)
GET    /api/v1/boeken/boeken/{id}/releases?format= → ReleasesOut (zelf kiezen)
POST   /api/v1/boeken/boeken/{id}/releases       PickIn → 201 GrabOut
POST   /api/v1/boeken/zoek-alles?library=&soort=ontbrekend|beter → {books}: alle ontbrekende
                                                   gevolgde boeken, of alle die beter kunnen
GET    /api/v1/boeken/activiteit                 → ActivityOut: wachtrij en geschiedenis
DELETE /api/v1/boeken/activiteit/{id}            → 204: stoppen (en op de zwarte lijst), of uit
                                                   de geschiedenis (en van de zwarte lijst)
GET    /api/v1/boeken/instellingen               → SettingsOut
PUT    /api/v1/boeken/instellingen               SettingsIn → SettingsOut
POST   /api/v1/boeken/scannen?library=           → ScanOut
POST   /api/v1/boeken/overnemen/readarr          ReadarrIn → ReadarrOut (settings=true: ook de
                                                   profielen en de naamgeving)
POST   /api/v1/boeken/overnemen/readarr/vergelijken  ReadarrIn → CompareOut (schrijft niets)

Meer (13-12, routers/boeken_meer.py): lijsten, uitsluitingen, bulk, samenvoegen, ordenen, usenet,
status, RSS nu, en het iCal-adres van de kalender.

Plaatjes (zonder login, ondertekend: een <img> stuurt geen kop):

GET    /api/v1/boeken/hoes/{sha}/{maat}.webp?sig=
GET    /api/v1/boeken/ol/{b|a}/{id}.webp?sig=     een hoes of foto van Open Library (zoeken)
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import uuid
from types import SimpleNamespace
from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import previews, vertaal
from app.arr import prowlarr, qbit, torrents
from app.arr import settings as arr_settings
from app.boeken import (
    covers,
    engine,
    formats,
    library,
    lists,
    manage,
    openlibrary,
    readarr,
    reading,
    usenet,
)
from app.boeken import settings as book_settings
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.media import library as media_library
from app.models import Blob, Book, BookAuthor, BookGrab, BookRead, MediaLibrary, User
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/boeken", tags=["boeken"], dependencies=[Depends(vertaal.taal)])
covers_router = APIRouter(prefix="/api/v1/boeken", tags=["boeken"])
Config = Annotated[Settings, Depends(get_settings)]
Format = Literal["ebook", "audiobook"]
Want = Literal["ebook", "audiobook", "both"]
Monitor = Literal["all", "future", "missing", "existing", "first", "latest", "none"]


# --- vormen -----------------------------------------------------------------------------------


class LibraryRef(BaseModel):
    id: uuid.UUID
    name: str
    root_id: uuid.UUID
    mine: bool
    can_edit: bool
    copies: int | None
    authors: int
    books: int


class Overview(BaseModel):
    admin: bool
    # Downloaden kan: qBittorrent en Prowlarr (of een zoekbron van een plugin) zijn ingesteld
    ready: bool
    libraries: list[LibraryRef]
    # Kopieën in het cluster (alleen voor een beheerder): de standaard en of het aan staat
    default_copies: int | None = None
    split: bool = False


class AuthorOut(BaseModel):
    id: uuid.UUID
    name: str
    sort_name: str
    photo: str | None
    monitored: bool
    monitor_new: str
    want: str
    path: str | None
    folder_id: uuid.UUID | None
    source: str
    ol_key: str | None
    books: int
    have: int
    size: int


class GrabState(BaseModel):
    id: uuid.UUID
    format: str
    state: str
    progress: float


class BookOut(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID
    title: str
    year: int | None
    release_date: dt.date | None
    series: str | None
    series_pos: str | None
    language: str | None
    monitored: bool
    want: str
    have: list[str]
    missing: list[str]
    size: int
    cover: str | None
    source: str
    added: dt.datetime
    grab: GrabState | None
    # De soorten die er zijn maar beter kunnen (upgraden aan, onder "verbeteren tot")
    upgrade: list[str] = []


class LibraryOut(BaseModel):
    id: uuid.UUID
    name: str
    root_id: uuid.UUID
    can_edit: bool
    authors: list[AuthorOut]
    books: list[BookOut]
    # Niet gekoppeld (komt alleen voor tussen twee scans in)
    unmatched: int
    truncated: bool


class AuthorDetail(AuthorOut):
    library_id: uuid.UUID
    bio: str | None
    ids: dict
    refreshed_at: dt.datetime | None


class FileOut(BaseModel):
    id: uuid.UUID
    name: str
    size: int
    kind: str
    format: str
    folder_id: uuid.UUID | None = None


class EntryOut(BaseModel):
    node_id: uuid.UUID
    folder_id: uuid.UUID | None
    path: str
    dir: bool


class GrabOut(BaseModel):
    id: uuid.UUID
    book_id: uuid.UUID
    book: str
    author: str
    format: str
    release: str
    indexer: str
    size: int
    quality: str
    state: str
    progress: float
    reason: str | None
    created_at: dt.datetime
    done_at: dt.datetime | None
    protocol: str = "torrent"  # torrent | usenet
    # Live uit qBittorrent (alleen tijdens het downloaden)
    stage: str | None = None
    speed: int | None = None
    eta: int | None = None
    seeds: int | None = None


class MineOut(BaseModel):
    """Mijn boeken (routers/boeken_lezen.py): wat de vrager zelf met het boek doet."""

    status: Literal["want", "reading", "read", "stopped"]
    stars: int | None
    started_on: dt.date | None
    finished_on: dt.date | None
    percent: float
    note: str | None
    place: dict | None
    updated_at: dt.datetime


def mine_out(row: BookRead | None) -> MineOut | None:
    if row is None:
        return None
    return MineOut(
        status=row.status if row.status in reading.STATUSES else "want",
        stars=row.stars,
        started_on=row.started_on,
        finished_on=row.finished_on,
        percent=round(row.percent or 0.0, 1),
        note=row.note,
        place=reading.clean_place(row.place),
        updated_at=row.updated_at,
    )


class BookDetail(BookOut):
    library_id: uuid.UUID
    author: str
    alt_titles: list[str]
    isbn: str | None
    pages: int | None
    description: str | None
    ol_key: str | None
    path: str | None
    files: list[FileOut]
    entries: list[EntryOut]
    grabs: list[GrabOut]
    can_edit: bool
    # Mijn boeken van de vrager (null: niets bijgehouden)
    mine: MineOut | None = None


class Lookup(BaseModel):
    key: str
    kind: Literal["author", "book"]
    title: str
    subtitle: str | None = None
    authors: list[str] = []
    author_key: str | None = None
    year: int | None = None
    editions: int = 0
    languages: list[str] = []
    cover: str | None = None
    detail: str | None = None  # bv. "1948 – 2015 · Guards! Guards!"
    added: uuid.UUID | None = None  # al in de bibliotheek (het id)


class AuthorIn(BaseModel):
    library_id: uuid.UUID
    ol_key: str = Field(pattern=r"^OL\d{1,12}A$")
    # Welke boeken gevolgd worden (Monitor van Readarr)
    monitor: Monitor = "all"
    # Wat er met nieuwe boeken gebeurt; zonder: "none" bij monitor none, anders "all"
    monitor_new: Literal["all", "none"] | None = None
    want: Want = "ebook"
    search: bool = True


class AuthorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    monitored: bool | None = None
    monitor_new: Literal["all", "none"] | None = None
    want: Want | None = None
    # Alle boeken van de schrijver tegelijk volgen of niet
    books_monitored: bool | None = None


class BookIn(BaseModel):
    library_id: uuid.UUID
    ol_key: str = Field(pattern=r"^OL\d{1,12}W$")
    want: Want = "ebook"
    search: bool = True


class BookPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    alt_titles: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=10
    )
    year: int | None = Field(default=None, ge=0, le=2999)
    release_date: dt.date | None = None
    series: str | None = Field(default=None, max_length=300)
    series_pos: str | None = Field(default=None, max_length=20)
    isbn: str | None = Field(default=None, max_length=20)
    language: str | None = Field(default=None, pattern=r"^[a-z]{3}$")
    monitored: bool | None = None
    want: Want | None = None
    # Een editie van Open Library kiezen: de hoes ervan (de rest zet de web-app zelf)
    cover_id: int | None = Field(default=None, ge=1)


class EditionOut(BaseModel):
    key: str
    title: str
    language: str | None
    isbn: str | None
    year: int | None
    pages: int | None
    publisher: str | None
    cover_id: int | None
    cover: str | None


class ReleaseOut(BaseModel):
    n: int
    title: str
    indexer: str
    size: int
    seeders: int
    leechers: int
    published: str | None
    protocol: str = "torrent"  # torrent | usenet
    format: str | None
    languages: list[str]
    score: int
    reasons: list[str]
    ok: bool


class ReleasesOut(BaseModel):
    token: str
    results: list[ReleaseOut]


class PickIn(BaseModel):
    token: str = Field(min_length=8, max_length=64)
    n: int = Field(ge=0)
    format: Format


class ActivityOut(BaseModel):
    queue: list[GrabOut]
    history: list[GrabOut]


Term = Annotated[str, Field(min_length=1, max_length=100)]
Template = Annotated[str, Field(min_length=1, max_length=120)]


class SettingsBody(BaseModel):
    languages: list[Literal["nl", "en", "de", "fr", "es", "it"]] = Field(max_length=6)
    ebook_formats: list[str] = Field(max_length=20)
    audio_formats: list[str] = Field(max_length=20)
    min_seeders: int = Field(ge=0, le=1000)
    min_editions: int = Field(ge=0, le=1000)
    skip_no_year: bool
    skip_sets: bool
    rename: bool
    # 13-12: alles van Readarr (zonder: de standaard, zodat een oude web-app blijft werken)
    upgrade: bool = False
    ebook_cutoff: str = Field(default="epub", max_length=10)
    audio_cutoff: str = Field(default="m4b", max_length=10)
    min_pages: int = Field(default=0, ge=0, le=5000)
    skip_no_isbn: bool = False
    skip_secondary: bool = False
    unknown_language: bool = True
    ignore_terms: list[Term] = Field(default=[], max_length=30)
    must_contain: list[Term] = Field(default=[], max_length=30)
    must_not_contain: list[Term] = Field(default=[], max_length=30)
    preferred: list[Term] = Field(default=[], max_length=30)
    max_ebook_mb: int = Field(default=400, ge=1, le=10_000)
    max_audio_mb: int = Field(default=12 * 1024, ge=10, le=100_000)
    rss: bool = True
    prefer_usenet: bool = False
    author_folder: Template = "{Schrijver}"
    book_folder: Template = "{Titel} ({Jaar})"
    file_name: Template = "{Titel} - {Schrijver}"


class SettingsOut(SettingsBody):
    all_ebook_formats: list[str]
    all_audio_formats: list[str]


class ScanOut(BaseModel):
    books: int
    new_authors: int
    new_books: int
    unmatched: int


class ReadarrIn(BaseModel):
    library_id: uuid.UUID
    url: str = Field(min_length=8, max_length=500)
    key: str = Field(min_length=8, max_length=200)
    # Ook de profielen (metadata, kwaliteit, release) en de naamgeving overnemen
    settings: bool = False


class ReadarrOut(BaseModel):
    version: str
    authors: int
    new_authors: int
    books: int
    new_books: int
    with_files: int
    # Welke instellingen uit Readarr kwamen (leeg zonder settings)
    settings: list[str] = []


class CompareOut(BaseModel):
    version: str
    authors: int
    books: int
    monitored: int
    with_files: int
    files: int
    here_authors: int
    here_books: int
    here_monitored: int
    here_with_files: int
    here_files: int
    missing_authors: list[str]
    missing_books: list[str]
    missing_files: list[str]


# --- hulp -------------------------------------------------------------------------------------


def _off() -> Exception:
    return fail(
        409, "boeken_download_off", "Stel eerst qBittorrent (of usenet) en Prowlarr in (Beheer)"
    )


def _not_found() -> Exception:
    return fail(404, "not_found", "Niet gevonden")


def _ol_error(exc: openlibrary.OpenLibraryError) -> Exception:
    return fail(503, "boeken_openlibrary", f"Open Library: {exc}")


async def _seen(session, user: User, library_id: uuid.UUID) -> media_library.Seen:
    for seen in await media_library.seen(session, user):
        if seen.library.id == library_id and seen.library.kind == "books":
            return seen
    raise _not_found()


async def _library(session, library_id: uuid.UUID) -> MediaLibrary:
    lib = await session.get(MediaLibrary, library_id)
    if lib is None or lib.kind != "books":
        raise fail(404, "boeken_library", "Deze bibliotheek Boeken bestaat niet (meer)")
    return lib


async def _book(session, book_id: uuid.UUID) -> Book:
    book = await session.get(Book, book_id)
    if book is None:
        raise _not_found()
    return book


async def _author(session, author_id: uuid.UUID) -> BookAuthor:
    author = await session.get(BookAuthor, author_id)
    if author is None:
        raise _not_found()
    return author


class _Covers:
    """De adressen van hoezen in één antwoord: de eigen hoes, cover.jpg in de map of het e-book
    zelf (zijn voorbeeld), anders de hoes van Open Library."""

    def __init__(self, settings: Settings):
        self.key = covers.url_key(settings)
        self.secret = previews.url_key(settings)
        self.exp = previews.expiry(period=previews.url_period(settings))
        self.blobs: dict[str, Blob] = {}

    async def load(self, session, present: dict[uuid.UUID, library.Present]) -> None:
        shas = {p.cover_blob for p in present.values() if p.cover_blob} | {
            p.first_ebook_blob for p in present.values() if p.first_ebook_blob
        }
        shas.discard(None)
        if shas:
            rows = await session.scalars(select(Blob).where(Blob.sha256.in_(list(shas))))
            self.blobs = {b.sha256: b for b in rows}

    def book(self, book: Book, present: library.Present | None, size: str = "w256") -> str | None:
        if present is not None:
            for sha in (present.cover_blob, present.first_ebook_blob):
                blob = self.blobs.get(sha) if sha else None
                if blob is not None:
                    thumb = previews.info(self.secret, blob, self.exp)["thumb"]
                    if thumb:
                        return thumb
        return covers.url(self.key, book.cover, size)

    def author(self, author: BookAuthor) -> str | None:
        return covers.url(self.key, author.photo)


async def _grabs_of(session, book_ids: list[uuid.UUID]) -> dict[uuid.UUID, BookGrab]:
    """Per boek de lopende download (de nieuwste)."""
    if not book_ids:
        return {}
    rows = await session.scalars(
        select(BookGrab)
        .where(BookGrab.book_id.in_(book_ids), BookGrab.state.in_(engine.ACTIVE))
        .order_by(BookGrab.created_at)
    )
    return {g.book_id: g for g in rows}


def _book_out(
    book: Book,
    present: library.Present | None,
    cover: str | None,
    grab: BookGrab | None,
    conf: book_settings.BookSettings | None = None,
) -> dict:
    return {
        "id": book.id,
        "author_id": book.author_id,
        "title": book.title,
        "year": book.year,
        "release_date": book.release_date,
        "series": book.series,
        "series_pos": book.series_pos,
        "language": book.language,
        "monitored": book.monitored,
        "want": book.want,
        "have": present.formats if present else [],
        "missing": library.missing(book, present),
        "size": present.size if present else 0,
        "cover": cover,
        "source": book.source,
        "added": book.created_at,
        "grab": GrabState(id=grab.id, format=grab.format, state=grab.state, progress=grab.progress)
        if grab is not None
        else None,
        "upgrade": sorted(library.upgrades(book, present, conf)) if conf is not None else [],
    }


async def _state(session, lib: MediaLibrary):
    tree = await library.read_tree(session, lib)
    authors = list(await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id)))
    books = list(await session.scalars(select(Book).where(Book.library_id == lib.id)))
    matched = library.match(tree, authors, books)
    return tree, authors, books, matched, library.presence(matched)


def _grab_out(g: BookGrab, book: Book | None, author: BookAuthor | None, live=None) -> GrabOut:
    out = GrabOut(
        id=g.id,
        book_id=g.book_id,
        book=book.title if book else "",
        author=author.name if author else "",
        format=g.format,
        release=g.release,
        indexer=g.indexer,
        size=g.size,
        quality=g.quality,
        state=g.state,
        progress=g.progress,
        reason=vertaal.here(g.reason),
        created_at=g.created_at,
        done_at=g.done_at,
        protocol="usenet" if engine.is_usenet(g) else "torrent",
    )
    if live is not None and g.state == "downloading":
        out.stage, out.speed, out.eta, out.seeds = live.stage, live.speed, live.eta, live.seeds
        out.progress = max(out.progress, live.progress)
    return out


async def _live(session, settings: Settings, rows: list[BookGrab]) -> dict:
    """De stand bij de downloader (qBittorrent, SABnzbd of NZBGet) van deze downloads; leeg als
    hij niet antwoordt."""
    out: dict = {}
    torrent = [g.id for g in rows if not engine.is_usenet(g)]
    nzb = [g.id for g in rows if engine.is_usenet(g)]
    conf = await arr_settings.load_qbit(session, settings) if torrent else None
    if conf is not None:
        async with engine.http_client() as client:
            q = qbit.QBit(client, conf.url, conf.username, conf.password)
            try:
                found = await q.torrents(category=conf.category)
            except qbit.QBitError:
                found = []
        wanted = {engine.tag_of(i): i for i in torrent}
        out.update({wanted[tag]: t for t in found for tag in t.tags if tag in wanted})
    uconf = await usenet.load(session, settings) if nzb else None
    if uconf is not None:
        async with usenet.http_client() as http:
            try:
                jobs = {j.name: j for j in await usenet.downloader(http, uconf).jobs()}
            except usenet.UsenetError:
                jobs = {}
        for i in nzb:
            job = jobs.get(usenet.name_of(i))
            if job is not None:
                out[i] = SimpleNamespace(
                    stage="downloaden" if job.state == "downloading" else "klaar",
                    speed=job.speed, eta=job.eta, seeds=None, progress=job.progress,
                )  # fmt: skip
    return out


# --- lezen ------------------------------------------------------------------------------------


@router.get("", response_model=Overview)
async def overview(user: CurrentUser, session: Session, settings: Config):
    admin = user.role == "admin"
    refs: list[LibraryRef] = []
    for seen in await media_library.seen(session, user):
        lib = seen.library
        if lib.kind != "books":
            continue
        authors = len(
            list(
                await session.scalars(select(BookAuthor.id).where(BookAuthor.library_id == lib.id))
            )
        )
        books = len(list(await session.scalars(select(Book.id).where(Book.library_id == lib.id))))
        refs.append(
            LibraryRef(
                id=lib.id,
                name=lib.name,
                root_id=lib.root_id,
                mine=seen.mine,
                can_edit=seen.can_edit,
                copies=lib.copies,
                authors=authors,
                books=books,
            )
        )
    ready = False
    if admin:
        q = await arr_settings.load_qbit(session, settings)
        u = await usenet.load(session, settings)
        p = await arr_settings.load_prowlarr(session, settings)
        # De zoekbronnen van plugins geven alleen torrents
        ready = (q is not None or u is not None) and (
            p is not None or (q is not None and bool(await engine.extras(session)))
        )
    return Overview(
        admin=admin,
        ready=ready,
        libraries=refs,
        default_copies=settings.blob_default_copies if admin else None,
        split=settings.blob_split if admin else False,
    )


@router.get("/bibliotheek/{library_id}", response_model=LibraryOut)
async def library_view(
    library_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
):
    seen = await _seen(session, user, library_id)
    lib = seen.library
    tree, authors, books, matched, present = await _state(session, lib)
    pics = _Covers(settings)
    await pics.load(session, present)
    grabs = await _grabs_of(session, [b.id for b in books])
    conf = await book_settings.load(session)
    per_author: dict[uuid.UUID, list[Book]] = {}
    for b in books:
        per_author.setdefault(b.author_id, []).append(b)
    author_out = []
    for a in authors:
        mine = per_author.get(a.id, [])
        author_out.append(
            AuthorOut(
                id=a.id,
                name=a.name,
                sort_name=a.sort_name or a.name,
                photo=pics.author(a),
                monitored=a.monitored,
                monitor_new=a.monitor_new,
                want=a.want,
                path=a.path,
                folder_id=tree.authors.get(a.path) if a.path else None,
                source=a.source,
                ol_key=a.ol_key,
                books=len(mine),
                have=sum(1 for b in mine if present.get(b.id)),
                size=sum(present[b.id].size for b in mine if b.id in present),
            )
        )
    return LibraryOut(
        id=lib.id,
        name=lib.name,
        root_id=lib.root_id,
        can_edit=seen.can_edit,
        authors=author_out,
        books=[
            BookOut(
                **_book_out(
                    b, present.get(b.id), pics.book(b, present.get(b.id)), grabs.get(b.id), conf
                )
            )
            for b in books
        ],
        unmatched=len(matched.unmatched),
        truncated=tree.truncated,
    )


async def _author_detail(session, author: BookAuthor, settings: Settings) -> AuthorDetail:
    lib = await session.get(MediaLibrary, author.library_id)
    tree, _authors, books, _m, present = await _state(session, lib)
    mine = [b for b in books if b.author_id == author.id]
    return AuthorDetail(
        id=author.id,
        library_id=author.library_id,
        name=author.name,
        sort_name=author.sort_name or author.name,
        photo=covers.url(covers.url_key(settings), author.photo),
        monitored=author.monitored,
        monitor_new=author.monitor_new,
        want=author.want,
        path=author.path,
        folder_id=tree.authors.get(author.path) if author.path else None,
        source=author.source,
        ol_key=author.ol_key,
        books=len(mine),
        have=sum(1 for b in mine if present.get(b.id)),
        size=sum(present[b.id].size for b in mine if b.id in present),
        bio=author.bio,
        ids={k: v for k, v in (author.ids or {}).items() if k in ("readarr", "foreign")},
        refreshed_at=author.refreshed_at,
    )


@router.get("/schrijvers/{author_id}", response_model=AuthorDetail)
async def author_view(author_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config):
    author = await _author(session, author_id)
    await _seen(session, user, author.library_id)
    return await _author_detail(session, author, settings)


async def _book_detail(
    session,
    book: Book,
    settings: Settings,
    can_edit: bool,
    live: bool = True,
    user_id: uuid.UUID | None = None,
) -> BookDetail:
    lib = await session.get(MediaLibrary, book.library_id)
    _tree, _authors, _books, _m, present = await _state(session, lib)
    here = present.get(book.id)
    pics = _Covers(settings)
    await pics.load(session, {book.id: here} if here else {})
    author = await session.get(BookAuthor, book.author_id)
    grabs = list(
        await session.scalars(
            select(BookGrab).where(BookGrab.book_id == book.id).order_by(BookGrab.created_at.desc())
        )
    )
    active = next((g for g in grabs if g.state in engine.ACTIVE), None)
    states = (
        await _live(session, settings, [g for g in grabs if g.state == "downloading"])
        if live
        else {}
    )
    conf = await book_settings.load(session)
    data = _book_out(book, here, pics.book(book, here, "w512"), active, conf)
    return BookDetail(
        **data,
        library_id=book.library_id,
        author=author.name if author else "",
        alt_titles=[t for t in book.alt_titles or [] if isinstance(t, str)],
        isbn=book.isbn,
        pages=book.pages,
        description=book.description,
        ol_key=book.ol_key,
        path=book.path,
        files=[
            FileOut(
                id=f.id,
                name=f.name,
                size=f.size,
                kind=f.kind,
                format=f.format,
                folder_id=f.folder_id,
            )
            for f in (here.files if here else [])
        ],
        entries=[
            EntryOut(node_id=e.node_id, folder_id=e.folder_id, path=e.path, dir=e.dir)
            for e in (here.entries if here else [])
        ],
        grabs=[_grab_out(g, book, author, states.get(g.id)) for g in grabs[:50]],
        can_edit=can_edit,
        mine=mine_out(await reading.get(session, user_id, book.id)) if user_id else None,
    )


@router.get("/boeken/{book_id}", response_model=BookDetail)
async def book_view(book_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config):
    book = await _book(session, book_id)
    seen = await _seen(session, user, book.library_id)
    return await _book_detail(
        session, book, settings, seen.can_edit, live=user.role == "admin", user_id=user.id
    )


# --- zoeken en toevoegen (beheerder) -------------------------------------------------------------


def _ol_sig(settings: Settings, kind: str, cover_id: int) -> str:
    key = covers.url_key(settings)
    mac = hmac.new(key, f"ol/{kind}/{cover_id}".encode(), hashlib.sha256).hexdigest()
    return mac[:32]


def _ol_url(settings: Settings, kind: str, cover_id: int | None) -> str | None:
    if not cover_id:
        return None
    return f"/api/v1/boeken/ol/{kind}/{cover_id}.webp?sig={_ol_sig(settings, kind, cover_id)}"


@router.get("/zoeken", response_model=list[Lookup])
async def lookup(
    admin: AdminUser,
    session: Session,
    settings: Config,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    soort: Literal["schrijver", "boek"] = "boek",
    library_id: Annotated[uuid.UUID | None, Query(alias="library")] = None,
):
    try:
        async with openlibrary.client() as http:
            if soort == "schrijver":
                hits = await openlibrary.search_authors(http, q.strip())
            else:
                works = await openlibrary.search_books(http, q.strip())
    except openlibrary.OpenLibraryError as exc:
        raise _ol_error(exc) from None
    known: dict[str, uuid.UUID] = {}
    if library_id is not None:
        model = BookAuthor if soort == "schrijver" else Book
        rows = await session.execute(
            select(model.ol_key, model.id).where(
                model.library_id == library_id, model.ol_key.is_not(None)
            )
        )
        known = {k: i for k, i in rows.all()}
    if soort == "schrijver":
        out = []
        for h in hits:
            life = " – ".join(x for x in (h.birth_date, h.death_date) if x)
            detail = " · ".join(x for x in (life, h.top_work) if x) or None
            out.append(
                Lookup(
                    key=h.key,
                    kind="author",
                    title=h.name,
                    editions=h.work_count,
                    detail=detail,
                    cover=f"/api/v1/boeken/ol/a/{h.key}.webp?sig={_ol_sig_key(settings, h.key)}",
                    added=known.get(h.key),
                )
            )
        return out
    return [
        Lookup(
            key=w.key,
            kind="book",
            title=w.title,
            subtitle=w.subtitle,
            authors=[n for _, n in w.authors],
            author_key=w.authors[0][0] if w.authors else None,
            year=w.year,
            editions=w.editions,
            languages=w.languages[:8],
            cover=_ol_url(settings, "b", w.cover_id),
            added=known.get(w.key),
        )
        for w in works
    ]


def _ol_sig_key(settings: Settings, key: str) -> str:
    """De foto van een schrijver op zijn sleutel (OL…A): Open Library heeft daar een adres voor
    (covers.openlibrary.org/a/olid/…), zodat zoeken geen extra oproep per schrijver kost."""
    k = covers.url_key(settings)
    return hmac.new(k, f"ol/a/{key}".encode(), hashlib.sha256).hexdigest()[:32]


@router.post("/schrijvers", response_model=AuthorDetail, status_code=201)
async def add_author(body: AuthorIn, admin: AdminUser, session: Session, settings: Config):
    lib = await _library(session, body.library_id)
    exists = await session.scalar(
        select(BookAuthor).where(BookAuthor.library_id == lib.id, BookAuthor.ol_key == body.ol_key)
    )
    if exists is not None:
        raise fail(409, "boeken_author_exists", "Deze schrijver staat al in de bibliotheek")
    conf = await book_settings.load(session)
    try:
        async with openlibrary.client() as http:
            info = await openlibrary.author(http, body.ol_key)
            if info is None:
                raise _not_found()
            hits = await openlibrary.works_of(http, body.ol_key)
    except openlibrary.OpenLibraryError as exc:
        raise _ol_error(exc) from None
    # Dezelfde naam zonder sleutel (lokaal of uit Readarr): die krijgt nu de sleutel
    same = next(
        (
            a
            for a in await session.scalars(
                select(BookAuthor).where(
                    BookAuthor.library_id == lib.id, BookAuthor.ol_key.is_(None)
                )
            )
            if formats.squash(a.name) == formats.squash(info.name)
        ),
        None,
    )
    author = same or BookAuthor(
        id=uuid.uuid4(),
        library_id=lib.id,
        name=info.name,
        sort_name=library.sort_name(info.name),
        source="openlibrary",
        ids={},
        added_by=admin.id,
    )
    if same is None:
        session.add(author)
    author.ol_key = body.ol_key
    author.bio = author.bio or info.bio
    author.photo_id = author.photo_id or info.photo_id
    author.monitored = body.monitor != "none"
    author.monitor_new = body.monitor_new or ("none" if body.monitor == "none" else "all")
    author.want = body.want
    author.refreshed_at = engine._now()
    await session.flush()
    added = await engine.add_works(
        session, author, hits, conf, monitored=body.monitor == "all", by=admin.id
    )
    await session.flush()
    # Wat er gevolgd wordt (Monitor van Readarr): alles, toekomstige, ontbrekende, bestaande,
    # het eerste of het nieuwste boek, of niets
    mine = list(await session.scalars(select(Book).where(Book.author_id == author.id)))
    present: dict[uuid.UUID, library.Present] = {}
    if body.monitor in ("missing", "existing"):
        _tree, present = await manage.presence_of(session, lib)
    if body.monitor != "all" or same is not None:
        manage.apply_monitor(mine, body.monitor, present, dt.date.today())
    if not body.search:
        for b in added:
            b.searched_at = engine._now()  # niet meteen zoeken: pas bij de volgende beurt
    await session.commit()
    await lists.include_author(session, lib.id, body.ol_key)  # zelf toegevoegd: niet uitgesloten
    await engine.tell(session, [b.id for b in added])
    return await _author_detail(session, author, settings)


@router.patch("/schrijvers/{author_id}", response_model=AuthorDetail)
async def change_author(
    author_id: uuid.UUID, body: AuthorPatch, admin: AdminUser, session: Session, settings: Config
):
    author = await _author(session, author_id)
    if body.name is not None:
        author.name = body.name.strip()
        author.sort_name = library.sort_name(author.name)
    if body.monitored is not None:
        author.monitored = body.monitored
    if body.monitor_new is not None:
        author.monitor_new = body.monitor_new
    books = list(await session.scalars(select(Book).where(Book.author_id == author.id)))
    if body.want is not None:
        author.want = body.want
        for b in books:
            b.want = body.want
            b.searched_at = None
    if body.books_monitored is not None:
        for b in books:
            b.monitored = body.books_monitored
            if body.books_monitored:
                b.searched_at = None
    await session.commit()
    await engine.tell(session)
    return await _author_detail(session, author, settings)


@router.delete("/schrijvers/{author_id}", status_code=204)
async def remove_author(
    author_id: uuid.UUID,
    admin: AdminUser,
    session: Session,
    settings: Config,
    bestanden: bool = False,
    uitsluiten: bool = False,
):
    author = await _author(session, author_id)
    await manage.remove_authors(session, settings, [author], files=bestanden, exclude=uitsluiten)
    await engine.tell(session)
    return Response(status_code=204)


@router.post("/schrijvers/{author_id}/vernieuwen", response_model=AuthorDetail)
async def refresh_author(
    author_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config
):
    author = await _author(session, author_id)
    if author.ol_key is None:
        raise fail(409, "boeken_no_key", "Deze schrijver komt niet van Open Library")
    try:
        async with openlibrary.client() as http:
            added = await engine.refresh_author(session, http, author)
    except openlibrary.OpenLibraryError as exc:
        raise _ol_error(exc) from None
    await engine.tell(session, [b.id for b in added])
    return await _author_detail(session, author, settings)


@router.post("/boeken", response_model=BookDetail, status_code=201)
async def add_book(body: BookIn, admin: AdminUser, session: Session, settings: Config):
    lib = await _library(session, body.library_id)
    try:
        async with openlibrary.client() as http:
            book = await manage.add_work(
                session, http, lib, body.ol_key, want=body.want, monitored=True,
                search=body.search, by=admin.id, manual=True,
            )  # fmt: skip
    except openlibrary.OpenLibraryError as exc:
        raise _ol_error(exc) from None
    except manage.ManageError:
        raise fail(409, "boeken_book_exists", "Dit boek staat al in de bibliotheek") from None
    if book is None:
        raise _not_found()
    await engine.tell(session, [book.id])
    return await _book_detail(session, book, settings, True, user_id=admin.id)


@router.patch("/boeken/{book_id}", response_model=BookDetail)
async def change_book(
    book_id: uuid.UUID, body: BookPatch, admin: AdminUser, session: Session, settings: Config
):
    book = await _book(session, book_id)
    fields = body.model_dump(exclude_unset=True)
    for name in ("title", "year", "release_date", "series", "series_pos", "isbn", "language"):
        if name in fields:
            value = fields[name]
            setattr(book, name, value.strip() if isinstance(value, str) else value)
    if "alt_titles" in fields:
        book.alt_titles = list(dict.fromkeys(t.strip() for t in body.alt_titles or [] if t.strip()))
    if body.monitored is not None:
        book.monitored = body.monitored
        if body.monitored:
            book.searched_at = None
            author = await session.get(BookAuthor, book.author_id)
            if author is not None and not author.monitored:
                author.monitored = True
    if body.want is not None:
        book.want = body.want
        book.searched_at = None
    if body.cover_id is not None:
        book.cover_id = body.cover_id
        book.cover = None
    await session.commit()
    await engine.tell(session, [book.id])
    return await _book_detail(session, book, settings, True, user_id=admin.id)


async def _stop_grabs(session, settings: Settings, book_ids: list[uuid.UUID]) -> None:
    await manage.stop_grabs(session, settings, book_ids)


@router.delete("/boeken/{book_id}", status_code=204)
async def remove_book(
    book_id: uuid.UUID,
    admin: AdminUser,
    session: Session,
    settings: Config,
    bestanden: bool = False,
    uitsluiten: bool = False,
):
    book = await _book(session, book_id)
    await manage.remove_books(session, settings, [book], files=bestanden, exclude=uitsluiten)
    await engine.tell(session)
    return Response(status_code=204)


@router.get("/boeken/{book_id}/edities", response_model=list[EditionOut])
async def editions(book_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config):
    book = await _book(session, book_id)
    if book.ol_key is None:
        return []
    try:
        async with openlibrary.client() as http:
            found = await openlibrary.editions(http, book.ol_key)
    except openlibrary.OpenLibraryError as exc:
        raise _ol_error(exc) from None
    conf = await book_settings.load(session)
    marc = conf.marc()
    # De gekozen talen eerst, dan de rest
    found.sort(key=lambda e: (e.language not in marc, e.language or "~", -(e.year or 0)))
    return [
        EditionOut(
            key=e.key,
            title=e.title,
            language=e.language,
            isbn=e.isbn,
            year=e.year,
            pages=e.pages,
            publisher=e.publisher,
            cover_id=e.cover_id,
            cover=_ol_url(settings, "b", e.cover_id),
        )
        for e in found[:100]
    ]


@router.post("/boeken/{book_id}/zoeken", status_code=202)
async def search_now(book_id: uuid.UUID, admin: AdminUser, session: Session):
    book = await _book(session, book_id)
    book.searched_at = None
    if not book.monitored:
        book.monitored = True
    author = await session.get(BookAuthor, book.author_id)
    if author is not None and not author.monitored:
        author.monitored = True
    await session.commit()
    return Response(status_code=202)


@router.post("/zoek-alles")
async def search_all(
    admin: AdminUser,
    session: Session,
    library_id: Annotated[uuid.UUID, Query(alias="library")],
    soort: Literal["ontbrekend", "beter"] = "ontbrekend",
) -> dict[str, int]:
    """Alle ontbrekende gevolgde boeken (Search All Missing van Readarr), of alle die een beter
    formaat kunnen krijgen (Search All Cutoff Unmet)."""
    lib = await _library(session, library_id)
    _tree, _authors, books, _m, present = await _state(session, lib)
    conf = await book_settings.load(session)
    monitored_authors = set(
        await session.scalars(
            select(BookAuthor.id).where(
                BookAuthor.library_id == lib.id, BookAuthor.monitored.is_(True)
            )
        )
    )
    n = 0
    for b in books:
        if not b.monitored or b.author_id not in monitored_authors:
            continue
        here = present.get(b.id)
        gap = library.missing(b, here) if soort == "ontbrekend" else library.upgrades(b, here, conf)
        if gap:
            b.searched_at = None
            n += 1
    await session.commit()
    return {"books": n}


@router.get("/boeken/{book_id}/releases", response_model=ReleasesOut)
async def interactive(
    book_id: uuid.UUID,
    admin: AdminUser,
    session: Session,
    settings: Config,
    format: Format = "ebook",  # noqa: A002 - de naam in de API
):
    book = await _book(session, book_id)
    author = await _author(session, book.author_id)
    pconf = await arr_settings.load_prowlarr(session, settings)
    sources = await engine.extras(session)
    if pconf is None and not sources:
        raise _off()
    conf = await book_settings.load(session)
    prefs = conf.prefs()
    blocked = await engine.blocked_of(session, book.id)
    protocols = ("torrent",)
    if await usenet.load(session, settings) is not None and pconf is not None:
        has_q = await arr_settings.load_qbit(session, settings) is not None
        protocols = ("torrent", "usenet") if has_q else ("usenet",)
    try:
        async with engine.http_client() as client:
            hits, verdicts = await engine.releases(
                client, pconf, sources, book, author, format, prefs, blocked,
                all_queries=True, protocols=protocols,
            )  # fmt: skip
    except prowlarr.ProwlarrError as exc:
        raise fail(503, "boeken_search", f"Zoeken mislukt: {exc}") from None
    token = torrents.remember(admin.id, hits)
    return ReleasesOut(
        token=token,
        results=[
            ReleaseOut(
                n=i,
                title=h.title,
                indexer=h.indexer,
                size=h.size,
                seeders=h.seeders,
                leechers=h.leechers,
                published=h.published,
                protocol=h.protocol,
                format=v.release.format,
                languages=sorted(v.release.languages),
                score=v.score,
                reasons=v.reasons,
                ok=v.ok,
            )
            for i, (h, v) in enumerate(zip(hits, verdicts, strict=True))
        ][:150],
    )


@router.post("/boeken/{book_id}/releases", response_model=GrabOut, status_code=201)
async def pick(
    book_id: uuid.UUID, body: PickIn, admin: AdminUser, session: Session, settings: Config
):
    book = await _book(session, book_id)
    author = await _author(session, book.author_id)
    hit = torrents.recall(admin.id, body.token, body.n)
    if hit is None:
        raise fail(410, "arr_torrent_expired", "Deze zoekopdracht is verlopen; zoek opnieuw")
    conf = await book_settings.load(session)
    verdict = formats.judge(
        engine.want_of(book, author, body.format), engine.candidate(hit), conf.prefs()
    )
    present = (await manage.presence_of(session, await _library(session, book.library_id)))[1]
    # Er staat al een bestand van deze soort: het nieuwe vervangt de slechtere (zoals Readarr)
    better = library.best_rank(present.get(book.id), body.format, conf.order(body.format))
    try:
        async with engine.http_client() as client, usenet.http_client() as nzb_http:
            box = await engine.clients(session, settings, client, nzb_http)
            if (hit.protocol == "usenet" and box.nzb is None) or (
                hit.protocol != "usenet" and box.q is None
            ):
                raise _off()
            row = await engine.grab(
                session, box, None, book, body.format, hit, verdict, admin.id,
                upgrade=better is not None,
            )  # fmt: skip
    except qbit.QBitError as exc:
        raise fail(503, "boeken_qbit", f"qBittorrent: {exc}") from None
    except usenet.UsenetError as exc:
        raise fail(503, "boeken_usenet", f"Usenet: {exc}") from None
    await engine.tell(session, [book.id])
    return _grab_out(row, book, author)


@router.get("/activiteit", response_model=ActivityOut)
async def activity(admin: AdminUser, session: Session, settings: Config):
    rows = list(
        await session.scalars(select(BookGrab).order_by(BookGrab.created_at.desc()).limit(300))
    )
    books = {
        b.id: b
        for b in await session.scalars(select(Book).where(Book.id.in_({g.book_id for g in rows})))
    } if rows else {}  # fmt: skip
    authors = {
        a.id: a
        for a in await session.scalars(
            select(BookAuthor).where(BookAuthor.id.in_({b.author_id for b in books.values()}))
        )
    } if books else {}  # fmt: skip
    live = await _live(session, settings, [g for g in rows if g.state == "downloading"])

    def out(g: BookGrab) -> GrabOut:
        book = books.get(g.book_id)
        return _grab_out(g, book, authors.get(book.author_id) if book else None, live.get(g.id))

    return ActivityOut(
        queue=[out(g) for g in rows if g.state in engine.ACTIVE],
        history=[out(g) for g in rows if g.state not in engine.ACTIVE][:200],
    )


@router.delete("/activiteit/{grab_id}", status_code=204)
async def stop_or_forget(grab_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config):
    row = await session.get(BookGrab, grab_id)
    if row is None:
        raise _not_found()
    if row.state == "downloading":
        await _stop_grabs(session, settings, [row.book_id])
        row.state = "failed"
        row.reason = "gestopt"
        row.updated_at = row.done_at = engine._now()
    elif row.state == "importing":
        raise fail(409, "boeken_importing", "Dit wordt nu geïmporteerd; even geduld")
    else:
        await session.delete(row)
    await session.commit()
    await engine.tell(session, [row.book_id])
    return Response(status_code=204)


@router.get("/instellingen", response_model=SettingsOut)
async def get_settings_view(admin: AdminUser, session: Session):
    conf = await book_settings.load(session)
    return SettingsOut(
        **conf.view(),
        all_ebook_formats=list(formats.EBOOK),
        all_audio_formats=list(formats.AUDIO),
    )


@router.put("/instellingen", response_model=SettingsOut)
async def put_settings(body: SettingsBody, admin: AdminUser, session: Session):
    conf = book_settings.clean(body.model_dump())
    await book_settings.store(session, conf)
    return SettingsOut(
        **conf.view(),
        all_ebook_formats=list(formats.EBOOK),
        all_audio_formats=list(formats.AUDIO),
    )


@router.post("/scannen", response_model=ScanOut)
async def scan_now(
    admin: AdminUser,
    session: Session,
    library_id: Annotated[uuid.UUID, Query(alias="library")],
):
    lib = await _library(session, library_id)
    result = await library.sync(session, lib)
    if result.new_books:
        await engine.tell(session)
    return ScanOut(
        books=len(result.matched.books),
        new_authors=result.new_authors,
        new_books=result.new_books,
        unmatched=0,
    )


@router.post("/overnemen/readarr", response_model=ReadarrOut)
async def take_over(body: ReadarrIn, admin: AdminUser, session: Session):
    lib = await _library(session, body.library_id)
    try:
        summary = await readarr.take_over(
            session, lib, body.url, body.key.strip(), admin.id, with_settings=body.settings
        )
    except readarr.ReadarrError as exc:
        await session.rollback()
        raise fail(422, "boeken_readarr", f"Readarr: {exc}") from None
    engine._last_scan.pop(lib.id, None)
    await engine.tell(session)
    return ReadarrOut(
        version=summary.version,
        authors=summary.authors,
        new_authors=summary.new_authors,
        books=summary.books,
        new_books=summary.new_books,
        with_files=summary.with_files,
        settings=sorted(summary.settings),
    )


@router.post("/overnemen/readarr/vergelijken", response_model=CompareOut)
async def compare_readarr(body: ReadarrIn, admin: AdminUser, session: Session):
    """Readarr naast deze bibliotheek: hoeveel er is, hoeveel hier staat en wat nog ontbreekt.
    Verandert niets (de stap vóór Readarr uitzetten)."""
    lib = await _library(session, body.library_id)
    try:
        out = await readarr.compare(session, lib, body.url, body.key.strip())
    except readarr.ReadarrError as exc:
        raise fail(422, "boeken_readarr", f"Readarr: {exc}") from None
    return CompareOut(**out.__dict__)


# --- plaatjes ---------------------------------------------------------------------------------


@covers_router.get("/hoes/{sha}/{size}.webp")
async def cover_file(
    settings: Config,
    sha: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
    size: Annotated[str, Path(pattern=r"^w[0-9]{3,4}$")],
    sig: Annotated[str, Query(max_length=200)] = "",
):
    if size not in covers.SIZES or not covers.valid(covers.url_key(settings), sha, size, sig):
        raise _not_found()
    path = await anyio.to_thread.run_sync(covers.find, settings, sha, size)
    if path is None:
        raise _not_found()
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"},
    )


# Een hoes van Open Library voor de zoekresultaten: één keer ophalen en omzetten, dan uit de
# eigen opslag (de opruimronde haalt hem weg als er geen boek naar verwijst)
_ol_cache: dict[str, str] = {}
OL_CACHE_MAX = 2000


@covers_router.get("/ol/{kind}/{ident}.webp")
async def ol_cover(
    settings: Config,
    kind: Literal["a", "b"],
    ident: Annotated[str, Path(pattern=r"^(\d{1,12}|OL\d{1,12}A)$")],
    sig: Annotated[str, Query(max_length=64)] = "",
):
    if ident.startswith("OL"):
        expected = _ol_sig_key(settings, ident) if kind == "a" else ""
        address = f"{openlibrary.COVERS}/a/olid/{ident}-M.jpg?default=false"
    else:
        expected = _ol_sig(settings, kind, int(ident))
        cover_id = int(ident)
        address = (
            openlibrary.cover_url(cover_id, "M")
            if kind == "b"
            else openlibrary.photo_url(cover_id, "M")
        )
    if not expected or not hmac.compare_digest(expected, sig):
        raise _not_found()
    cache_key = f"{kind}/{ident}"
    sha = _ol_cache.get(cache_key)
    path = covers.find(settings, sha, "w256") if sha else None
    if path is None:
        try:
            (sha,) = await covers.fetch(settings, [address])
        except covers.Unavailable:
            raise fail(503, "boeken_openlibrary", "Open Library is even niet bereikbaar") from None
        if sha is None:
            raise _not_found()
        while len(_ol_cache) >= OL_CACHE_MAX:
            _ol_cache.pop(next(iter(_ol_cache)))
        _ol_cache[cache_key] = sha
        path = covers.find(settings, sha, "w256")
        if path is None:
            raise _not_found()
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )
