"""Boeken, deel 2 (plugin boeken, 13-12: alles van Readarr; docs/boeken.md).

Beheren (alleen een beheerder):

GET    /api/v1/boeken/lijsten                  → [ListOut]: Goodreads, Open Library, CSV
POST   /api/v1/boeken/lijsten                  ListIn → 201 ListOut
PATCH  /api/v1/boeken/lijsten/{id}             ListPatch → ListOut
DELETE /api/v1/boeken/lijsten/{id}             → 204 (de boeken blijven)
POST   /api/v1/boeken/lijsten/{id}/nu          → ListOut (de ronde haalt hem binnen een minuut op)
GET    /api/v1/boeken/uitsluitingen?library=   → ExclusionsOut: uitgesloten schrijvers en boeken
DELETE /api/v1/boeken/uitsluitingen?library=&key=  → 204
POST   /api/v1/boeken/bulk                     BulkIn → {changed}: veel boeken of schrijvers
POST   /api/v1/boeken/samenvoegen              MergeIn → {id}: twee boeken of twee schrijvers
POST   /api/v1/boeken/ordenen                  OrganizeIn → OrganizeOut: hernoemen volgens de
                                               sjablonen (apply=false: alleen het voorbeeld)
GET    /api/v1/boeken/usenet                   → UsenetOut (zonder sleutel of wachtwoord)
PUT    /api/v1/boeken/usenet                   UsenetIn → UsenetOut
POST   /api/v1/boeken/usenet/test              UsenetIn → {version}
GET    /api/v1/boeken/status                   → StatusOut: wat werkt en wat niet (Health)
POST   /api/v1/boeken/rss                      → {releases, chosen}: nu de nieuwste releases

Iedereen die een bibliotheek Boeken ziet:

GET    /api/v1/boeken/kalender                 → FeedOut {path}: het iCal-adres, of path null (de
                                               sleutel staat versleuteld, met een hash om te
                                               controleren)
POST   /api/v1/boeken/kalender                 → FeedOut: een nieuwe sleutel (de oude werkt niet
                                               meer)
DELETE /api/v1/boeken/kalender                 → 204
GET    /api/v1/boeken/kalender.ics?key=&verleden=30&toekomst=365&ongevolgd=0
                                               → de verschijningsdata als iCalendar, zonder
                                               login (de sleutel; in de log gemaskeerd)
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import ical, vertaal
from app.arr import settings as arr_settings
from app.boeken import engine, lists, manage, usenet
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.media import library as media_library
from app.media.providers.secrets import seal, unseal
from app.models import Book, BookAuthor, MediaLibrary, Node, Setting, User
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/boeken", tags=["boeken"], dependencies=[Depends(vertaal.taal)])
Config = Annotated[Settings, Depends(get_settings)]
Want = Literal["ebook", "audiobook", "both"]
FEED_SETTING = "boeken_kalender"


async def _library(session, library_id: uuid.UUID) -> MediaLibrary:
    lib = await session.get(MediaLibrary, library_id)
    if lib is None or lib.kind != "books":
        raise fail(404, "boeken_library", "Deze bibliotheek Boeken bestaat niet (meer)")
    return lib


# --- lijsten ------------------------------------------------------------------------------------


class ListOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    source: str
    library_id: uuid.UUID
    monitor: bool
    want: str
    search: bool
    enabled: bool
    shelf: str
    synced_at: str | None
    error: str | None
    added: int
    missed: int
    waiting: int
    seen: int


class ListIn(BaseModel):
    kind: Literal["goodreads", "ol_shelf", "ol_list", "csv"]
    name: str = Field(min_length=1, max_length=120)
    source: str = Field(default="", max_length=1000)
    library_id: uuid.UUID
    monitor: bool = True
    want: Want = "ebook"
    search: bool = True
    # csv: de inhoud van het bestand, en eventueel alleen één plank (to-read, read, …)
    csv: str | None = Field(default=None, max_length=lists.MAX_CSV)
    shelf: str = Field(default="", max_length=40)


class ListPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    monitor: bool | None = None
    want: Want | None = None
    search: bool | None = None
    enabled: bool | None = None


def _list_error(exc: lists.ListError) -> Exception:
    return fail(422, "boeken_list", f"Lijst: {exc}")


@router.get("/lijsten", response_model=list[ListOut])
async def get_lists(admin: AdminUser, session: Session):
    data = await lists.load(session)
    return [ListOut(**lists.view(e)) for e in data["lists"]]


@router.post("/lijsten", response_model=ListOut, status_code=201)
async def new_list(body: ListIn, admin: AdminUser, session: Session):
    await _library(session, body.library_id)
    data = await lists.load(session)
    if len(data["lists"]) >= lists.MAX_LISTS:
        raise fail(409, "boeken_list_full", f"Hooguit {lists.MAX_LISTS} lijsten")
    try:
        source = lists.check_source(body.kind, body.source)
        pending: list[list[Any]] = []
        if body.kind == "csv":
            if not body.csv:
                raise lists.ListError("geen bestand")
            pending = [i.row() for i in lists.parse_csv(body.csv, body.shelf.strip())]
            if not pending:
                raise lists.ListError("geen boeken in dit bestand (of niet op deze plank)")
    except lists.ListError as exc:
        raise _list_error(exc) from None
    entry = lists._clean_entry(
        {
            "id": str(uuid.uuid4()),
            "kind": body.kind,
            "name": body.name.strip(),
            "source": source,
            "library_id": str(body.library_id),
            "monitor": body.monitor,
            "want": body.want,
            "search": body.search,
            "enabled": True,
            "shelf": body.shelf.strip(),
            "pending": pending,
        }
    )
    assert entry is not None
    data["lists"].append(entry)
    await lists.save(session, data)
    return ListOut(**lists.view(entry))


async def _entry(session, list_id: uuid.UUID) -> tuple[dict, dict]:
    data = await lists.load(session)
    entry = next((e for e in data["lists"] if e["id"] == str(list_id)), None)
    if entry is None:
        raise fail(404, "not_found", "Niet gevonden")
    return data, entry


@router.patch("/lijsten/{list_id}", response_model=ListOut)
async def change_list(list_id: uuid.UUID, body: ListPatch, admin: AdminUser, session: Session):
    data, entry = await _entry(session, list_id)
    for name, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            entry[name] = value.strip() if isinstance(value, str) else value
    await lists.save(session, data)
    return ListOut(**lists.view(entry))


@router.delete("/lijsten/{list_id}", status_code=204)
async def remove_list(list_id: uuid.UUID, admin: AdminUser, session: Session):
    data, entry = await _entry(session, list_id)
    data["lists"] = [e for e in data["lists"] if e is not entry]
    await lists.save(session, data)
    return Response(status_code=204)


@router.post("/lijsten/{list_id}/nu", response_model=ListOut)
async def sync_list_now(list_id: uuid.UUID, admin: AdminUser, session: Session):
    data, entry = await _entry(session, list_id)
    entry["synced_at"] = None
    entry["enabled"] = True
    await lists.save(session, data)
    return ListOut(**lists.view(entry))


# --- uitsluitingen ------------------------------------------------------------------------------


class ExcludedAuthor(BaseModel):
    key: str
    name: str


class ExcludedBook(BaseModel):
    key: str
    title: str
    author_id: uuid.UUID
    author: str


class ExclusionsOut(BaseModel):
    authors: list[ExcludedAuthor]
    books: list[ExcludedBook]


@router.get("/uitsluitingen", response_model=ExclusionsOut)
async def exclusions(
    admin: AdminUser,
    session: Session,
    library_id: Annotated[uuid.UUID, Query(alias="library")],
):
    lib = await _library(session, library_id)
    data = await lists.load(session)
    names = data["skip_authors"].get(str(lib.id), {})
    books: list[ExcludedBook] = []
    for a in await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id)):
        titles = (a.ids or {}).get("skip_titles")
        titles = titles if isinstance(titles, dict) else {}
        for key in engine.skipped(a):
            books.append(ExcludedBook(key=key, title=str(titles.get(key) or key), author_id=a.id,
                                      author=a.name))  # fmt: skip
    books.sort(key=lambda b: (b.author.casefold(), b.title.casefold()))
    return ExclusionsOut(
        authors=sorted(
            (ExcludedAuthor(key=k, name=v) for k, v in names.items()),
            key=lambda a: a.name.casefold(),
        ),
        books=books[:5000],
    )


@router.delete("/uitsluitingen", status_code=204)
async def remove_exclusion(
    admin: AdminUser,
    session: Session,
    library_id: Annotated[uuid.UUID, Query(alias="library")],
    key: Annotated[str, Query(pattern=r"^OL\d{1,12}[AW]$")],
):
    lib = await _library(session, library_id)
    if key.endswith("A"):
        if not await lists.include_author(session, lib.id, key):
            raise fail(404, "not_found", "Niet gevonden")
        return Response(status_code=204)
    found = False
    for a in await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id)):
        if key in engine.skipped(a):
            engine.skip(a, [key], add=False)
            a.refreshed_at = None  # bij de volgende beurt komt het boek terug
            found = True
    if not found:
        raise fail(404, "not_found", "Niet gevonden")
    await session.commit()
    return Response(status_code=204)


# --- bulk, samenvoegen, ordenen ------------------------------------------------------------------


class BulkIn(BaseModel):
    library_id: uuid.UUID
    target: Literal["books", "authors"]
    ids: list[uuid.UUID] = Field(min_length=1, max_length=manage.MAX_BULK)
    action: Literal["monitor", "unmonitor", "monitor_new", "want", "search", "refresh", "delete"]
    want: Want | None = None
    monitor_new: Literal["all", "none"] | None = None
    files: bool = False
    exclude: bool = False


@router.post("/bulk")
async def bulk(body: BulkIn, admin: AdminUser, session: Session, settings: Config) -> dict:
    lib = await _library(session, body.library_id)
    allowed = manage.BOOK_ACTIONS if body.target == "books" else manage.AUTHOR_ACTIONS
    if body.action not in allowed:
        raise fail(422, "boeken_bulk_action", "Deze actie kan hier niet")
    if body.action == "want" and body.want is None:
        raise fail(422, "boeken_bulk_action", "Kies een formaat")
    op = manage.Bulk(body.action, body.want, body.monitor_new, body.files, body.exclude)
    fn = manage.bulk_books if body.target == "books" else manage.bulk_authors
    changed = await fn(session, settings, lib, list(body.ids), op)
    await engine.tell(session)
    return {"changed": changed}


class MergeIn(BaseModel):
    kind: Literal["book", "author"]
    keep: uuid.UUID
    gone: uuid.UUID


@router.post("/samenvoegen")
async def merge(body: MergeIn, admin: AdminUser, session: Session) -> dict:
    model = Book if body.kind == "book" else BookAuthor
    keep = await session.get(model, body.keep)
    gone = await session.get(model, body.gone)
    if keep is None or gone is None:
        raise fail(404, "not_found", "Niet gevonden")
    try:
        if body.kind == "book":
            out = await manage.merge_books(session, keep, gone)
        else:
            out = await manage.merge_authors(session, keep, gone)
    except manage.ManageError as exc:
        await session.rollback()
        raise fail(422, "boeken_merge", f"Samenvoegen kan niet: {exc}") from None
    await engine.tell(session)
    return {"id": str(out.id)}


class OrganizeIn(BaseModel):
    library_id: uuid.UUID
    book_ids: list[uuid.UUID] | None = Field(default=None, max_length=manage.MAX_BULK)
    author_ids: list[uuid.UUID] | None = Field(default=None, max_length=manage.MAX_BULK)
    apply: bool = False


class MoveOut(BaseModel):
    book_id: uuid.UUID
    book: str
    old: str
    new: str
    dir: bool


class FailedOut(BaseModel):
    path: str
    reason: str


class OrganizeOut(BaseModel):
    moves: list[MoveOut]
    done: int
    failed: list[FailedOut]
    truncated: bool


@router.post("/ordenen", response_model=OrganizeOut)
async def organize(body: OrganizeIn, admin: AdminUser, session: Session, settings: Config):
    lib = await _library(session, body.library_id)
    plan = await manage.organize_plan(
        session, lib, book_ids=body.book_ids, author_ids=body.author_ids
    )
    if body.apply and plan.steps:
        plan = await manage.organize_apply(session, settings, lib, plan)
        await engine.tell(session)
    return OrganizeOut(
        moves=[
            MoveOut(book_id=s.book_id, book=s.book, old=s.move.old, new=s.move.new, dir=s.move.dir)
            for s in plan.steps
        ],
        done=plan.done,
        failed=[FailedOut(path=p, reason=vertaal.here(r) or r) for p, r in plan.failed],
        truncated=plan.truncated,
    )


# --- usenet -------------------------------------------------------------------------------------


class UsenetOut(BaseModel):
    client: Literal["sabnzbd", "nzbget"] | None
    url: str
    username: str
    category: str
    remote_path: str
    key_set: bool
    password_set: bool
    # Waar het platform de map van de downloader moet zien (een gedeelde map, zoals bij
    # qBittorrent)
    local_path: str


class UsenetIn(BaseModel):
    client: Literal["sabnzbd", "nzbget"] | None
    url: str = Field(default="", max_length=500)
    # None: de bewaarde houden; "": wissen
    key: str | None = Field(default=None, max_length=200)
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=200)
    category: str = Field(default="boeken", max_length=60)
    remote_path: str = Field(default="", max_length=500)


async def _usenet_out(session, settings: Settings) -> UsenetOut:
    return UsenetOut(
        **await usenet.view(session, settings), local_path=str(usenet.staging_root(settings))
    )


@router.get("/usenet", response_model=UsenetOut)
async def get_usenet(admin: AdminUser, session: Session, settings: Config):
    return await _usenet_out(session, settings)


@router.put("/usenet", response_model=UsenetOut)
async def put_usenet(body: UsenetIn, admin: AdminUser, session: Session, settings: Config):
    try:
        await usenet.store(
            session, settings, client=body.client, url=body.url, key=body.key,
            username=body.username, password=body.password, category=body.category,
            remote_path=body.remote_path,
        )  # fmt: skip
    except usenet.UsenetError as exc:
        raise fail(422, "boeken_usenet", f"Usenet: {exc}") from None
    if body.client is not None and await usenet.load(session, settings) is None:
        raise fail(422, "boeken_usenet", "Usenet: SABnzbd heeft een API-sleutel nodig")
    return await _usenet_out(session, settings)


@router.post("/usenet/test")
async def test_usenet(body: UsenetIn, admin: AdminUser, session: Session, settings: Config):
    """Verbinden met wat in het formulier staat (een lege sleutel of leeg wachtwoord: het
    bewaarde); bewaart niets."""
    if body.client is None:
        raise fail(422, "boeken_usenet", "Usenet: kies SABnzbd of NZBGet")
    saved = await usenet.load(session, settings)
    conf = usenet.UsenetConf(
        client=body.client,
        url=body.url,
        key=body.key or (saved.key if saved else ""),
        username=body.username,
        password=body.password or (saved.password if saved else ""),
        category=body.category or "boeken",
        remote_path=body.remote_path,
    )
    try:
        usenet.check_base(conf.url)
        async with usenet.http_client() as http:
            version = await usenet.downloader(http, conf).version()
    except usenet.UsenetError as exc:
        raise fail(422, "boeken_usenet", f"Usenet: {exc}") from None
    return {"version": version}


# --- status en RSS ------------------------------------------------------------------------------


class Check(BaseModel):
    name: str  # torrents | usenet | prowlarr | openlibrary | rss | search | lists | library
    ok: bool
    configured: bool = True
    detail: str | None = None
    at: str | None = None


class StatusOut(BaseModel):
    checks: list[Check]
    rss_minutes: int
    search_hours: int


@router.get("/status", response_model=StatusOut)
async def status(admin: AdminUser, session: Session, settings: Config):
    """Wat werkt (Health van Readarr): de downloaders en zoekbronnen die ingesteld zijn, en hoe
    de stappen van de ronde het laatst gingen."""
    saved = await engine.load_status(session)
    q = await arr_settings.load_qbit(session, settings)
    u = await usenet.load(session, settings)
    p = await arr_settings.load_prowlarr(session, settings)

    def step(name: str, key: str, configured: bool = True) -> Check:
        last = saved.get(key) or {}
        return Check(
            name=name,
            ok=bool(last.get("ok", True)) and configured,
            configured=configured,
            detail=last.get("reason"),
            at=last.get("at"),
        )

    checks = [
        step("torrents", "download", q is not None),
        step("usenet", "usenet", u is not None),
        step("prowlarr", "search", p is not None),
        step("rss", "rss", p is not None),
        step("openlibrary", "openlibrary"),
    ]
    if q is None and u is not None:
        checks[0] = Check(name="torrents", ok=True, configured=False)
    if u is None:
        checks[1] = Check(name="usenet", ok=True, configured=False)
    data = await lists.load(session)
    bad = [e for e in data["lists"] if e["enabled"] and e["error"]]
    checks.append(
        Check(
            name="lists",
            ok=not bad,
            configured=bool(data["lists"]),
            detail="; ".join(f"{e['name']}: {e['error']}" for e in bad)[:300] or None,
        )
    )
    missing = []
    for lib in await session.scalars(select(MediaLibrary).where(MediaLibrary.kind == "books")):
        root = await session.get(Node, lib.root_id)
        if root is None or root.deleted_at is not None:
            missing.append(lib.name)
    checks.append(Check(name="library", ok=not missing, detail=", ".join(missing) or None))
    return StatusOut(
        checks=checks, rss_minutes=engine.RSS_MINUTES, search_hours=engine.SEARCH_HOURS
    )


@router.post("/rss")
async def rss_now(admin: AdminUser, session: Session, settings: Config) -> dict:
    """Nu de nieuwste releases bekijken (RSS Sync van Readarr). Alleen als de ronde niet net
    bezig is (anders 409: zo kiezen ze nooit samen dezelfde release)."""
    from app import singleton

    pconf = await arr_settings.load_prowlarr(session, settings)
    if pconf is None:
        raise fail(409, "boeken_download_off", "Stel eerst Prowlarr in (Beheer)")
    async with singleton.once(settings, "boeken") as mine:
        if not mine:
            raise fail(409, "boeken_busy", "De ronde van Boeken is nu bezig; probeer zo opnieuw")
        async with engine.http_client() as client, usenet.http_client() as nzb_http:
            box = await engine.clients(session, settings, client, nzb_http)
            if not box.any:
                raise fail(409, "boeken_download_off", "Stel eerst qBittorrent of usenet in")
            chosen = await engine.rss_round(session, client, pconf, box, force=True)
    last = engine.status.get("rss") or {}
    return {"releases": int(last.get("releases") or 0), "chosen": chosen}


# --- kalender (iCal) ----------------------------------------------------------------------------


class FeedOut(BaseModel):
    # Het pad met de sleutel (de web-app zet het adres van de server ervoor), of null
    path: str | None


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def _feeds(session) -> dict[str, Any]:
    """Per gebruiker {"hash": sha256 van de sleutel, "key": de sleutel versleuteld}."""
    row = await session.get(Setting, FEED_SETTING)
    raw = row.value if row is not None and isinstance(row.value, dict) else {}
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


async def _store_feeds(session, value: dict[str, Any]) -> None:
    row = await session.get(Setting, FEED_SETTING)
    if row is None:
        session.add(Setting(key=FEED_SETTING, value=value))
    else:
        row.value = value
    await session.commit()


def _path(key: str) -> str:
    return f"/api/v1/boeken/kalender.ics?key={key}"


@router.get("/kalender", response_model=FeedOut)
async def get_feed(user: CurrentUser, session: Session, settings: Config):
    mine = (await _feeds(session)).get(str(user.id))
    key = unseal(settings, "boeken.kalender", mine.get("key")) if mine else None
    return FeedOut(path=_path(key) if key else None)


@router.post("/kalender", response_model=FeedOut)
async def new_feed(user: CurrentUser, session: Session, settings: Config):
    """Een nieuwe sleutel; een vorige werkt meteen niet meer."""
    key = f"{user.id.hex}.{secrets.token_urlsafe(24)}"
    feeds = await _feeds(session)
    feeds[str(user.id)] = {"hash": _hash(key), "key": seal(settings, "boeken.kalender", key)}
    await _store_feeds(session, feeds)
    return FeedOut(path=_path(key))


@router.delete("/kalender", status_code=204)
async def stop_feed(user: CurrentUser, session: Session):
    feeds = await _feeds(session)
    if feeds.pop(str(user.id), None) is not None:
        await _store_feeds(session, feeds)
    return Response(status_code=204)


def _missing() -> Response:
    return Response("Niet gevonden\n", status_code=404, media_type="text/plain; charset=utf-8")


def calendar(
    books: list[tuple[Book, str]], start: date, end: date, now: datetime | None = None
) -> str:
    """De boeken met een verschijningsdatum (of alleen een jaar: 1 januari) tussen start en end
    als hele dagen."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Platform//Boeken//NL",
        "X-WR-CALNAME:Boeken",
        "CALSCALE:GREGORIAN",
    ]
    for book, author in books:
        day = book.release_date
        if day is None or not (start <= day <= end):
            continue
        summary = f"{author} – {book.title}" if author else book.title
        if book.series:
            summary += f" ({book.series}{' #' + book.series_pos if book.series_pos else ''})"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{book.id}@boeken",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{ical.escape(summary)}",
        ]
        if book.description:
            lines.append(f"DESCRIPTION:{ical.escape(book.description[:2000])}")
        lines += ["TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(ical.fold(line) for line in lines) + "\r\n"


@router.api_route("/kalender.ics", methods=["GET", "HEAD"], include_in_schema=False)
async def feed(
    session: Session,
    key: str = "",
    verleden: Annotated[int, Query(ge=0, le=365)] = 30,
    toekomst: Annotated[int, Query(ge=0, le=730)] = 365,
    ongevolgd: bool = False,
):
    owner_hex = key.split(".", 1)[0]
    try:
        owner_id = uuid.UUID(hex=owner_hex)
    except ValueError:
        return _missing()
    mine = (await _feeds(session)).get(str(owner_id)) or {}
    expected = mine.get("hash")
    if not isinstance(expected, str) or not hmac.compare_digest(expected, _hash(key)):
        return _missing()
    user = await session.get(User, owner_id)
    if user is None or user.disabled_at is not None:
        return _missing()
    ids = [
        s.library.id for s in await media_library.seen(session, user) if s.library.kind == "books"
    ]
    today = datetime.now(UTC).date()
    start, end = today - timedelta(days=verleden), today + timedelta(days=toekomst)
    rows: list[tuple[Book, str]] = []
    if ids:
        query = (
            select(Book, BookAuthor.name)
            .join(BookAuthor, BookAuthor.id == Book.author_id)
            .where(
                Book.library_id.in_(ids),
                Book.release_date.is_not(None),
                Book.release_date >= start,
                Book.release_date <= end,
            )
            .order_by(Book.release_date)
            .limit(5000)
        )
        if not ongevolgd:
            query = query.where(Book.monitored.is_(True), BookAuthor.monitored.is_(True))
        rows = [(b, name) for b, name in (await session.execute(query)).all()]
    return Response(
        calendar(rows, start, end),
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "private, max-age=900"},
    )
