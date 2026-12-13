"""Boeken: lezen, luisteren en Mijn boeken (plugin boeken, deel 2 van Readarr uitzetten, 13-12;
docs/boeken.md). Voor iedereen die een bibliotheek Boeken ziet, elk voor zichzelf.

GET    /api/v1/boeken/mijn                     → MyBooksOut: jouw boeken met status, en gelezen per
                                               jaar
PUT    /api/v1/boeken/boeken/{id}/mijn         MineIn → MineOut (status null: weg uit Mijn boeken,
                                               204)
PUT    /api/v1/boeken/boeken/{id}/plek         PlaceIn → MineOut: de lezer bewaart je plek
POST   /api/v1/boeken/mijn/import              ImportIn {csv} → ImportOut: Goodreads of The
                                               StoryGraph (status, sterren, data, recensie)
GET    /api/v1/boeken/boeken/{id}/luisteren    → ListenOut: de bestanden van het luisterboek op
                                               volgorde, met de voortgang (die van de
                                               muziekspeler) en waar het verder gaat
GET    /api/v1/boeken/ereader                  → EreaderOut: het adres van je e-reader en je
                                               mailaccounts (plugin mail)
PUT    /api/v1/boeken/ereader                  EreaderIn → EreaderOut
POST   /api/v1/boeken/boeken/{id}/naar-ereader SendIn {node} → 204: het e-book als bijlage naar
                                               je e-reader (Kindle, PocketBook, …), via je eigen
                                               mailaccount

Luisteren leest de voortgang van het profiel van de vraag (X-Media-Profile, zoals Media).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from email.utils import getaddresses
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import mail, plugins
from app.boeken import library, reading
from app.boeken.lists import ListError
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.media import library as media_library
from app.media import progress as media_progress
from app.media import viewer as media_viewer
from app.models import Book, BookAuthor, BookRead, MediaLibrary, PlaybackState, Setting, User
from app.routers.boeken import MineOut, _book, _Covers, _seen, _state, mine_out
from app.security import CurrentUser
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/boeken", tags=["boeken"])
Config = Annotated[Settings, Depends(get_settings)]
Status = Literal["want", "reading", "read", "stopped"]
EREADER_SETTING = "boeken_ereader"
# Kindle neemt tot 50 MB per mail; meer laat de mailserver meestal ook niet door
MAIL_MAX = 50 * 1024 * 1024
MAIL_TYPES = {
    "epub": ("application", "epub+zip"),
    "pdf": ("application", "pdf"),
    "mobi": ("application", "x-mobipocket-ebook"),
    "azw3": ("application", "vnd.amazon.ebook"),
    "fb2": ("application", "x-fictionbook+xml"),
    "txt": ("text", "plain"),
    "rtf": ("application", "rtf"),
    "docx": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "cbz": ("application", "vnd.comicbook+zip"),
}


# --- Mijn boeken -------------------------------------------------------------------------------


class MineIn(BaseModel):
    status: Status | None
    stars: int | None = Field(default=None, ge=1, le=5)
    started_on: date | None = None
    finished_on: date | None = None
    percent: float | None = Field(default=None, ge=0, le=100)
    note: str | None = Field(default=None, max_length=reading.MAX_NOTE)


class PlaceIn(BaseModel):
    node: uuid.UUID
    chapter: int = Field(ge=0, le=reading.MAX_CHAPTER)
    fraction: float = Field(ge=0, le=1)
    percent: float = Field(ge=0, le=100)


class MyBookOut(BaseModel):
    book_id: uuid.UUID
    library_id: uuid.UUID
    title: str
    author: str
    author_id: uuid.UUID
    year: int | None
    series: str | None
    series_pos: str | None
    pages: int | None
    cover: str | None
    have: list[str]
    mine: MineOut


class YearOut(BaseModel):
    year: int
    books: int
    pages: int


class MyBooksOut(BaseModel):
    books: list[MyBookOut]
    counts: dict[str, int]
    years: list[YearOut]


async def _libraries(session, user: User) -> dict[uuid.UUID, MediaLibrary]:
    """De bibliotheken Boeken die deze gebruiker ziet."""
    seen = await media_library.seen(session, user)
    return {s.library.id: s.library for s in seen if s.library.kind == "books"}


async def _visible_book(session, user: User, book_id: uuid.UUID) -> Book:
    book = await _book(session, book_id)
    await _seen(session, user, book.library_id)  # 404 als hij de bibliotheek niet ziet
    return book


@router.get("/mijn", response_model=MyBooksOut)
async def my_books(user: CurrentUser, session: Session, settings: Config):
    rows = list(await session.scalars(select(BookRead).where(BookRead.user_id == user.id)))
    query = select(Book).where(Book.id.in_([r.book_id for r in rows]))
    books = {b.id: b for b in await session.scalars(query)} if rows else {}
    visible = await _libraries(session, user)
    rows = [r for r in rows if r.book_id in books and books[r.book_id].library_id in visible]
    query = select(BookAuthor).where(BookAuthor.id.in_({books[r.book_id].author_id for r in rows}))
    authors = {a.id: a for a in await session.scalars(query)} if rows else {}
    pics = _Covers(settings)
    present: dict[uuid.UUID, library.Present] = {}
    for lib_id in {books[r.book_id].library_id for r in rows}:
        *_rest, here = await _state(session, visible[lib_id])
        present.update(here)
    await pics.load(session, present)
    out = []
    for r in sorted(rows, key=lambda r: r.updated_at, reverse=True):
        b = books[r.book_id]
        a = authors.get(b.author_id)
        here = present.get(b.id)
        out.append(
            MyBookOut(
                book_id=b.id,
                library_id=b.library_id,
                title=b.title,
                author=a.name if a else "",
                author_id=b.author_id,
                year=b.year,
                series=b.series,
                series_pos=b.series_pos,
                pages=b.pages,
                cover=pics.book(b, here),
                have=here.formats if here else [],
                mine=mine_out(r),
            )
        )
    pages = {b.id: b.pages for b in books.values()}
    return MyBooksOut(
        books=out,
        counts=reading.counts(rows),
        years=[
            YearOut(year=y.year, books=y.books, pages=y.pages) for y in reading.years(rows, pages)
        ],
    )


@router.put("/boeken/{book_id}/mijn", response_model=MineOut | None)
async def set_mine(book_id: uuid.UUID, body: MineIn, user: CurrentUser, session: Session):
    book = await _visible_book(session, user, book_id)
    row = await reading.get(session, user.id, book.id)
    if body.status is None:
        if row is not None:
            await session.delete(row)
            await session.commit()
        return Response(status_code=204)
    if row is None:
        row = BookRead(user_id=user.id, book_id=book.id, percent=0.0)
        session.add(row)
    # Alleen wat meekomt verandert (de status kiezen wist de sterren of notitie niet)
    sent = body.model_fields_set

    def pick(name: str) -> Any:
        return getattr(body, name) if name in sent else getattr(row, name)

    reading.apply(
        row,
        status=body.status,
        stars=pick("stars"),
        started_on=pick("started_on"),
        finished_on=pick("finished_on"),
        percent=body.percent if "percent" in sent else None,
        note=pick("note"),
        on=reading.today(),
    )
    await session.commit()
    return mine_out(row)


@router.put("/boeken/{book_id}/plek", response_model=MineOut)
async def set_place(book_id: uuid.UUID, body: PlaceIn, user: CurrentUser, session: Session):
    book = await _visible_book(session, user, book_id)
    place = {"node": str(body.node), "chapter": body.chapter, "fraction": body.fraction}
    row = await reading.set_place(session, user.id, book.id, place, body.percent)
    await session.commit()
    return mine_out(row)


class ImportIn(BaseModel):
    csv: str = Field(min_length=1, max_length=4 * 1024 * 1024)


class ImportOut(BaseModel):
    rows: int
    matched: int
    updated: int
    unmatched: list[str]


@router.post("/mijn/import", response_model=ImportOut)
async def import_csv(body: ImportIn, user: CurrentUser, session: Session):
    try:
        entries = reading.parse_csv(body.csv)
    except (ListError, ValueError) as exc:
        raise fail(
            422, "boeken_import", "Dit is geen export van Goodreads of The StoryGraph"
        ) from exc
    libs = list(await _libraries(session, user))
    books: list[Book] = []
    authors: dict[uuid.UUID, BookAuthor] = {}
    if libs:
        books = list(await session.scalars(select(Book).where(Book.library_id.in_(libs))))
        query = select(BookAuthor).where(BookAuthor.library_id.in_(libs))
        authors = {a.id: a for a in await session.scalars(query)}
    index = reading.Index.of(books, authors)
    mine = {
        r.book_id: r
        for r in await session.scalars(select(BookRead).where(BookRead.user_id == user.id))
    }
    matched = updated = 0
    unmatched: list[str] = []
    for e in entries:
        book = index.find(e)
        if book is None:
            if len(unmatched) < reading.MAX_UNMATCHED:
                unmatched.append(f"{e.title} ({e.author})" if e.author else e.title)
            continue
        matched += 1
        row = mine.get(book.id)
        new = row is None
        if row is None:
            if not e.status:
                continue
            row = BookRead(user_id=user.id, book_id=book.id, status=e.status, percent=0.0)
            row.updated_at = reading.now()
            session.add(row)
            mine[book.id] = row
        if reading.take(row, e) or new:
            updated += 1
    await session.commit()
    return ImportOut(rows=len(entries), matched=matched, updated=updated, unmatched=unmatched)


# --- luisteren ---------------------------------------------------------------------------------


class TrackOut(BaseModel):
    node_id: uuid.UUID
    name: str
    size: int
    format: str
    position_ms: int
    duration_ms: int
    watched: bool


class ListenOut(BaseModel):
    title: str
    author: str
    cover: str | None
    tracks: list[TrackOut]
    index: int
    position_ms: int


@router.get(
    "/boeken/{book_id}/luisteren",
    response_model=ListenOut,
    dependencies=[Depends(media_viewer.resolve)],
)
async def listen(book_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config):
    book = await _visible_book(session, user, book_id)
    lib = await session.get(MediaLibrary, book.library_id)
    *_rest, present = await _state(session, lib)
    here = present.get(book.id)
    files = sorted(
        (f for f in (here.files if here else []) if f.kind == "audiobook"),
        key=lambda f: reading.natural(f.rel or f.name),
    )
    if not files:
        raise fail(404, "boeken_no_audio", "Van dit boek staat er geen luisterboek")
    who = media_progress.Who(user.id, media_viewer.current().profile)
    ids = [f.id for f in files]
    views: dict[uuid.UUID, media_progress.View] = {
        r.node_id: media_progress.View.of(r)
        for r in await session.scalars(
            select(PlaybackState).where(
                PlaybackState.user_id == who.user_id,
                PlaybackState.profile == who.profile,
                PlaybackState.node_id.in_(ids),
            )
        )
    }
    live = media_progress.current()
    if live is not None:
        views.update({k: v for k, v in live.snapshot(who).items() if k in set(ids)})
    tracks = [
        reading.Track(
            node_id=f.id,
            position_ms=views[f.id].position_ms if f.id in views else 0,
            duration_ms=views[f.id].duration_ms if f.id in views else 0,
            watched=views[f.id].watched if f.id in views else False,
            updated_at=views[f.id].updated_at if f.id in views else None,
        )
        for f in files
    ]
    index, position = reading.resume(tracks)
    author = await session.get(BookAuthor, book.author_id)
    pics = _Covers(settings)
    await pics.load(session, {book.id: here} if here else {})
    return ListenOut(
        title=book.title,
        author=author.name if author else "",
        cover=pics.book(book, here),
        tracks=[
            TrackOut(
                node_id=f.id,
                name=f.name,
                size=f.size,
                format=f.format,
                position_ms=t.position_ms,
                duration_ms=t.duration_ms,
                watched=t.watched,
            )
            for f, t in zip(files, tracks, strict=True)
        ],
        index=index,
        position_ms=position,
    )


# --- naar je e-reader --------------------------------------------------------------------------


class AccountOut(BaseModel):
    id: str
    name: str
    email: str


class EreaderOut(BaseModel):
    # De plugin mail staat aan (anders kan versturen niet)
    mail: bool
    address: str
    account: str | None
    accounts: list[AccountOut]


class EreaderIn(BaseModel):
    address: str = Field(default="", max_length=254)
    account: str | None = Field(default=None, max_length=64)


def _address(value: str) -> str:
    """Eén e-mailadres, of "" (leeg = weg)."""
    found = [a for _n, a in getaddresses([value.strip()]) if "@" in a]
    if value.strip() and (len(found) != 1 or " " in found[0]):
        raise fail(422, "invalid_input", "Ongeldig e-mailadres", field="address")
    return found[0] if found else ""


async def _ereader_conf(session, user: User) -> dict[str, Any]:
    row = await session.get(Setting, f"{EREADER_SETTING}:{user.id}")
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return {"address": str(value.get("address") or ""), "account": value.get("account")}


async def _accounts(session, settings: Settings, user: User) -> list[mail.Account]:
    if not plugins.on("mail"):
        return []
    return await mail.accounts(session, settings, user.id)


async def _ereader_out(session, settings: Settings, user: User) -> EreaderOut:
    conf = await _ereader_conf(session, user)
    accounts = await _accounts(session, settings, user)
    ids = [a.id for a in accounts]
    return EreaderOut(
        mail=plugins.on("mail"),
        address=conf["address"],
        account=conf["account"] if conf["account"] in ids else (ids[0] if ids else None),
        accounts=[AccountOut(id=a.id, name=a.name, email=a.email) for a in accounts],
    )


@router.get("/ereader", response_model=EreaderOut)
async def get_ereader(user: CurrentUser, session: Session, settings: Config):
    return await _ereader_out(session, settings, user)


@router.put("/ereader", response_model=EreaderOut)
async def put_ereader(body: EreaderIn, user: CurrentUser, session: Session, settings: Config):
    key = f"{EREADER_SETTING}:{user.id}"
    value = {"address": _address(body.address), "account": body.account}
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
    await session.commit()
    return await _ereader_out(session, settings, user)


class SendIn(BaseModel):
    node: uuid.UUID


def _read(path: Path) -> bytes:
    return path.read_bytes()


@router.post("/boeken/{book_id}/naar-ereader", status_code=204)
async def send_to_ereader(
    book_id: uuid.UUID, body: SendIn, user: CurrentUser, session: Session, settings: Config
):
    book = await _visible_book(session, user, book_id)
    conf = await _ereader_conf(session, user)
    accounts = await _accounts(session, settings, user)
    if not accounts:
        raise fail(409, "boeken_mail_off", "Zet de plugin Mail aan en voeg een mailaccount toe")
    if not conf["address"]:
        raise fail(409, "boeken_ereader", "Vul eerst het adres van je e-reader in")
    account = next((a for a in accounts if a.id == conf["account"]), accounts[0])
    lib = await session.get(MediaLibrary, book.library_id)
    *_rest, present = await _state(session, lib)
    here = present.get(book.id)
    file = next((f for f in (here.files if here else []) if f.id == body.node), None)
    if file is None or file.kind != "ebook" or not file.blob_id:
        raise fail(422, "boeken_not_ebook", "Alleen een e-book van dit boek kan naar je e-reader")
    if file.size > MAIL_MAX:
        raise fail(413, "boeken_too_big", "Dit bestand is te groot om te mailen (hooguit 50 MB)")
    author = await session.get(BookAuthor, book.author_id)
    await session.commit()
    data = await anyio.to_thread.run_sync(_read, BlobStore(settings.blob_dir).path(file.blob_id))
    subject = f"{book.title} - {author.name}" if author else book.title
    msg = mail.build(account, conf["address"], "", subject, book.title)
    maintype, subtype = MAIL_TYPES.get(file.format, ("application", "octet-stream"))
    msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=file.name)
    try:
        await asyncio.to_thread(mail.send, account, msg)
    except mail.MailError as exc:
        raise fail(
            502, "boeken_ereader_send", "Versturen mislukt: kijk je mailaccount na (Mail)"
        ) from exc
    return Response(status_code=204)
