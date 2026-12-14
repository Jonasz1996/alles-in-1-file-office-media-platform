"""OPDS-catalogus van Boeken (plugin boeken, deel 2 van Readarr uitzetten, 13-12; docs/boeken.md).

Voor e-reader-apps (KOReader, Moon+ Reader, Thorium, Librera, …): bladeren, zoeken en downloaden
(OPDS 1.2, Atom). Inloggen met HTTP Basic: je e-mailadres en een app-wachtwoord (Account →
Apparaten en app-wachtwoorden), zoals WebDAV; het gewone wachtwoord werkt hier niet (2FA). Je
ziet wat je in Boeken ziet: de bibliotheken die van jou zijn of met je gedeeld.

GET /api/v1/boeken/opds                                 navigatie: per bibliotheek (bij één: die)
GET /api/v1/boeken/opds/opensearch.xml                  OpenSearch (zoeken in alle bibliotheken)
GET /api/v1/boeken/opds/zoeken?q=&pagina=               acquisitie: titel, reeks of schrijver
GET /api/v1/boeken/opds/bibliotheek/{id}                navigatie: nieuw, schrijvers, alles, Mijn
                                                        boeken
GET /api/v1/boeken/opds/bibliotheek/{id}/nieuw          acquisitie: de nieuwste boeken
GET /api/v1/boeken/opds/bibliotheek/{id}/alles?pagina=  acquisitie: op titel
GET /api/v1/boeken/opds/bibliotheek/{id}/schrijvers?pagina=  navigatie: schrijvers met e-books
GET /api/v1/boeken/opds/bibliotheek/{id}/schrijver/{a}  acquisitie: zijn boeken (reeks, deel)
GET /api/v1/boeken/opds/bibliotheek/{id}/mijn/{status}  acquisitie: aan het lezen of wil lezen
GET /api/v1/boeken/opds/bestand/{node}                  het e-book (Range), als je het mag lezen

Alleen e-books (luisterboeken horen in de muziekspeler). Een boek zonder e-book staat er niet in.
Hoezen via de ondertekende adressen van Boeken (zonder login).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlencode
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select

from app.boeken import formats, library
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.media import library as media_library
from app.models import Book, BookAuthor, BookRead, MediaLibrary, User
from app.nc.auth import DavUser
from app.routers import files
from app.routers.boeken import _Covers, _state
from app.routers.media_progress import readable

router = APIRouter(prefix="/api/v1/boeken/opds", tags=["boeken"])
Config = Annotated[Settings, Depends(get_settings)]

ROOT = "/api/v1/boeken/opds"
ATOM = "http://www.w3.org/2005/Atom"
NS = {
    "": ATOM,
    "dc": "http://purl.org/dc/terms/",
    "opds": "http://opds-spec.org/2010/catalog",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
}
NAV = "application/atom+xml;profile=opds-catalog;kind=navigation"
ACQ = "application/atom+xml;profile=opds-catalog;kind=acquisition"
SEARCH = "application/opensearchdescription+xml"
PAGE = 50
MAX_QUERY = 200
TYPES = {
    "epub": "application/epub+zip",
    "pdf": "application/pdf",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "azw": "application/vnd.amazon.ebook",
    "fb2": "application/x-fictionbook+xml",
    "cbz": "application/vnd.comicbook+zip",
    "cbr": "application/vnd.comicbook-rar",
    "djvu": "image/vnd.djvu",
    "txt": "text/plain",
    "rtf": "application/rtf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class X:
    """Een XML-element om als tekst te schrijven (geen globale namespaces van ElementTree:
    readers als KOReader willen de Atom-tags zonder voorvoegsel)."""

    def __init__(self, tag: str, text: str | None = None, **attrs: str | None):
        self.tag = tag
        self.text = text
        self.attrs = {k: v for k, v in attrs.items() if v is not None}
        self.children: list[X] = []

    def add(self, tag: str, text: str | None = None, **attrs: str | None) -> X:
        child = X(tag, text, **attrs)
        self.children.append(child)
        return child

    def render(self, out: list[str]) -> None:
        attrs = "".join(f" {k}={quoteattr(v)}" for k, v in self.attrs.items())
        if self.text is None and not self.children:
            out.append(f"<{self.tag}{attrs}/>")
            return
        out.append(f"<{self.tag}{attrs}>")
        if self.text is not None:
            out.append(escape(self.text))
        for child in self.children:
            child.render(out)
        out.append(f"</{self.tag}>")

    def xml(self) -> bytes:
        out = ['<?xml version="1.0" encoding="UTF-8"?>\n']
        self.render(out)
        return "".join(out).encode()


def _iso(value: datetime | None) -> str:
    when = value or datetime.now(UTC)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Feed:
    """Eén Atom-feed van OPDS."""

    def __init__(self, fid: str, title: str, self_href: str, kind: str):
        self.kind = kind
        self.root = X(
            "feed",
            xmlns=NS[""],
            **{f"xmlns:{k}": v for k, v in NS.items() if k},  # type: ignore[arg-type]
        )
        self.root.add("id", fid)
        self.root.add("title", title)
        self.root.add("updated", _iso(None))
        self.root.add("author").add("name", "Boeken")
        self.link("self", self_href, kind)
        self.link("start", ROOT, NAV)
        self.link("search", f"{ROOT}/opensearch.xml", SEARCH)

    def link(self, rel: str, href: str, kind: str) -> None:
        self.root.add("link", rel=rel, href=href, type=kind)

    def nav(self, eid: str, title: str, href: str, content: str = "", kind: str = ACQ) -> None:
        entry = self.root.add("entry")
        entry.add("title", title)
        entry.add("id", eid)
        entry.add("updated", _iso(None))
        if content:
            entry.add("content", content, type="text")
        entry.add("link", rel="subsection", href=href, type=kind)

    def response(self) -> Response:
        return Response(
            self.root.xml(), media_type=self.kind, headers={"Cache-Control": "no-store"}
        )


async def _libraries(session, user: User) -> list[MediaLibrary]:
    seen = await media_library.seen(session, user)
    return [s.library for s in seen if s.library.kind == "books"]


async def _library(session, user: User, library_id: uuid.UUID) -> MediaLibrary:
    for lib in await _libraries(session, user):
        if lib.id == library_id:
            return lib
    raise fail(404, "not_found", "Niet gevonden")


class Shelf:
    """De boeken van een bibliotheek met hun e-books (en hoezen) voor de feeds."""

    def __init__(self, settings: Settings):
        self.pics = _Covers(settings)
        self.books: list[Book] = []
        self.authors: dict[uuid.UUID, BookAuthor] = {}
        self.present: dict[uuid.UUID, library.Present] = {}

    async def load(self, session, libs: list[MediaLibrary]) -> Shelf:
        for lib in libs:
            _tree, authors, books, _m, present = await _state(session, lib)
            self.authors.update({a.id: a for a in authors})
            self.present.update(present)
            self.books += [b for b in books if self.ebooks(b)]
        await self.pics.load(session, {b.id: self.present[b.id] for b in self.books})
        return self

    def ebooks(self, book: Book) -> list[library.BookFile]:
        here = self.present.get(book.id)
        return [f for f in (here.files if here else []) if f.kind == "ebook"]

    def author_name(self, book: Book) -> str:
        a = self.authors.get(book.author_id)
        return a.name if a else ""

    def entry(self, feed: Feed, book: Book) -> None:
        entry = feed.root.add("entry")
        title = book.title
        if book.series:
            part = f" #{book.series_pos}" if book.series_pos else ""
            title = f"{book.title} ({book.series}{part})"
        entry.add("title", title)
        entry.add("id", f"urn:uuid:{book.id}")
        entry.add("updated", _iso(book.created_at))
        entry.add("author").add("name", self.author_name(book))
        if book.language:
            entry.add("dc:language", book.language)
        if book.year:
            entry.add("dc:issued", str(book.year))
        if book.isbn:
            entry.add("dc:identifier", f"urn:isbn:{book.isbn}")
        if book.description:
            entry.add("summary", book.description[:4000], type="text")
        here = self.present.get(book.id)
        for rel, size in (("image", "w512"), ("image/thumbnail", "w256")):
            href = self.pics.book(book, here, size)
            if href:
                entry.add("link", rel=f"http://opds-spec.org/{rel}", href=href, type="image/webp")
        for f in self.ebooks(book):
            entry.add(
                "link",
                rel="http://opds-spec.org/acquisition",
                href=f"{ROOT}/bestand/{f.id}",
                type=TYPES.get(f.format, "application/octet-stream"),
                title=f"{f.format.upper()} · {f.name}",
                length=str(f.size),
            )


def _page_links(feed: Feed, href: str, page: int, total: int) -> None:
    sep = "&" if "?" in href else "?"
    if page > 1:
        feed.link("previous", f"{href}{sep}pagina={page - 1}", feed.kind)
    if page * PAGE < total:
        feed.link("next", f"{href}{sep}pagina={page + 1}", feed.kind)


def _by_title(books: list[Book]) -> list[Book]:
    return sorted(books, key=lambda b: formats.squash(b.title))


@router.get("")
async def start(user: DavUser, session: Session):
    libs = await _libraries(session, user)
    if len(libs) == 1:
        return await _library_nav(session, user, libs[0])
    feed = Feed(f"urn:boeken:{user.id}", "Boeken", ROOT, NAV)
    for lib in libs:
        feed.nav(f"urn:uuid:{lib.id}", lib.name, f"{ROOT}/bibliotheek/{lib.id}", kind=NAV)
    return feed.response()


async def _library_nav(session, user: User, lib: MediaLibrary) -> Response:
    base = f"{ROOT}/bibliotheek/{lib.id}"
    feed = Feed(f"urn:uuid:{lib.id}", lib.name, base, NAV)
    feed.nav(f"urn:boeken:{lib.id}:nieuw", "Nieuw · New", f"{base}/nieuw")
    feed.nav(
        f"urn:boeken:{lib.id}:schrijvers", "Schrijvers · Authors", f"{base}/schrijvers", "", NAV
    )
    feed.nav(f"urn:boeken:{lib.id}:alles", "Alle boeken · All books", f"{base}/alles")
    feed.nav(f"urn:boeken:{lib.id}:reading", "Aan het lezen · Reading", f"{base}/mijn/reading")
    feed.nav(f"urn:boeken:{lib.id}:want", "Wil ik lezen · Want to read", f"{base}/mijn/want")
    return feed.response()


@router.get("/opensearch.xml")
async def opensearch(user: DavUser):
    root = X("OpenSearchDescription", xmlns=NS["opensearch"])
    root.add("ShortName", "Boeken")
    root.add("Description", "Zoeken in Boeken · Search Books")
    root.add("InputEncoding", "UTF-8")
    root.add("Url", type=ACQ, template=f"{ROOT}/zoeken?q={{searchTerms}}")
    return Response(root.xml(), media_type=SEARCH)


@router.get("/zoeken")
async def search(
    user: DavUser,
    session: Session,
    settings: Config,
    q: Annotated[str, Query(max_length=MAX_QUERY)] = "",
    pagina: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    shelf = await Shelf(settings).load(session, await _libraries(session, user))
    words = [w for w in (formats.squash(x) for x in q.split()) if w]
    hits = []
    for b in shelf.books:
        alt = [t for t in b.alt_titles or [] if isinstance(t, str)]
        hay = formats.squash(" ".join([b.title, b.series or "", shelf.author_name(b), *alt]))
        if words and all(w in hay for w in words):
            hits.append(b)
    href = f"{ROOT}/zoeken?{urlencode({'q': q})}"
    feed = Feed(f"urn:boeken:zoeken:{q}", f"Zoeken · Search: {q}", href, ACQ)
    hits = _by_title(hits)
    _page_links(feed, href, pagina, len(hits))
    for b in hits[(pagina - 1) * PAGE : pagina * PAGE]:
        shelf.entry(feed, b)
    return feed.response()


@router.get("/bibliotheek/{library_id}")
async def library_nav(library_id: uuid.UUID, user: DavUser, session: Session):
    return await _library_nav(session, user, await _library(session, user, library_id))


@router.get("/bibliotheek/{library_id}/nieuw")
async def newest(library_id: uuid.UUID, user: DavUser, session: Session, settings: Config):
    lib = await _library(session, user, library_id)
    shelf = await Shelf(settings).load(session, [lib])
    feed = Feed(
        f"urn:boeken:{lib.id}:nieuw", "Nieuw · New", f"{ROOT}/bibliotheek/{lib.id}/nieuw", ACQ
    )
    for b in sorted(shelf.books, key=lambda b: b.created_at, reverse=True)[:PAGE]:
        shelf.entry(feed, b)
    return feed.response()


@router.get("/bibliotheek/{library_id}/alles")
async def everything(
    library_id: uuid.UUID,
    user: DavUser,
    session: Session,
    settings: Config,
    pagina: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    lib = await _library(session, user, library_id)
    shelf = await Shelf(settings).load(session, [lib])
    href = f"{ROOT}/bibliotheek/{lib.id}/alles"
    feed = Feed(f"urn:boeken:{lib.id}:alles", "Alle boeken · All books", href, ACQ)
    books = _by_title(shelf.books)
    _page_links(feed, href, pagina, len(books))
    for b in books[(pagina - 1) * PAGE : pagina * PAGE]:
        shelf.entry(feed, b)
    return feed.response()


@router.get("/bibliotheek/{library_id}/schrijvers")
async def authors(
    library_id: uuid.UUID,
    user: DavUser,
    session: Session,
    settings: Config,
    pagina: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    lib = await _library(session, user, library_id)
    shelf = await Shelf(settings).load(session, [lib])
    count: dict[uuid.UUID, int] = {}
    for b in shelf.books:
        count[b.author_id] = count.get(b.author_id, 0) + 1
    people = sorted(
        (a for a in shelf.authors.values() if a.id in count),
        key=lambda a: formats.squash(a.sort_name or a.name),
    )
    href = f"{ROOT}/bibliotheek/{lib.id}/schrijvers"
    feed = Feed(f"urn:boeken:{lib.id}:schrijvers", "Schrijvers · Authors", href, NAV)
    _page_links(feed, href, pagina, len(people))
    for a in people[(pagina - 1) * PAGE : pagina * PAGE]:
        feed.nav(
            f"urn:uuid:{a.id}",
            a.name,
            f"{ROOT}/bibliotheek/{lib.id}/schrijver/{a.id}",
            f"{count[a.id]} e-books",
        )
    return feed.response()


def _series_key(book: Book) -> tuple:
    try:
        pos = float(book.series_pos or "")
    except ValueError:
        pos = float("inf")
    return (formats.squash(book.series or "~"), pos, book.year or 0, formats.squash(book.title))


@router.get("/bibliotheek/{library_id}/schrijver/{author_id}")
async def author_books(
    library_id: uuid.UUID,
    author_id: uuid.UUID,
    user: DavUser,
    session: Session,
    settings: Config,
):
    lib = await _library(session, user, library_id)
    shelf = await Shelf(settings).load(session, [lib])
    author = shelf.authors.get(author_id)
    if author is None:
        raise fail(404, "not_found", "Niet gevonden")
    href = f"{ROOT}/bibliotheek/{lib.id}/schrijver/{author.id}"
    feed = Feed(f"urn:uuid:{author.id}", author.name, href, ACQ)
    for b in sorted((b for b in shelf.books if b.author_id == author.id), key=_series_key):
        shelf.entry(feed, b)
    return feed.response()


@router.get("/bibliotheek/{library_id}/mijn/{status}")
async def mine(
    library_id: uuid.UUID,
    status: Literal["reading", "want", "read", "stopped"],
    user: DavUser,
    session: Session,
    settings: Config,
):
    lib = await _library(session, user, library_id)
    ids = set(
        await session.scalars(
            select(BookRead.book_id).where(BookRead.user_id == user.id, BookRead.status == status)
        )
    )
    shelf = await Shelf(settings).load(session, [lib])
    href = f"{ROOT}/bibliotheek/{lib.id}/mijn/{status}"
    feed = Feed(f"urn:boeken:{lib.id}:{status}", lib.name, href, ACQ)
    for b in _by_title([b for b in shelf.books if b.id in ids]):
        shelf.entry(feed, b)
    return feed.response()


@router.get("/bestand/{node_id}")
async def download(
    node_id: uuid.UUID,
    user: DavUser,
    session: Session,
    settings: Config,
    if_none_match: Annotated[str | None, Header()] = None,
):
    node = await readable(session, user, node_id)  # 404 als hij het niet mag lezen
    await session.commit()
    return await files.send_file(node, settings, if_none_match, inline=False)
