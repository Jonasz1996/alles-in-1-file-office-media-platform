"""De pagina Torrents: zoeken over alle torrentsites van Prowlarr, downloaden via qBittorrent,
de voortgang volgen en vanzelf importeren (app/arr/torrents.py). Gezinsleden doen een verzoek in
eigen woorden; beheerders zoeken vrij.

GET    /api/v1/arr/torrents                        → Status
GET    /api/v1/arr/torrents/zoek?q=&kind=&site=    → SearchOut (beheerder) | 409 arr_torrents_off
                                                   | 503 arr_link_unreachable | 422 arr_link_auth
POST   /api/v1/arr/torrents/handmatig              multipart url= of file= → SearchOut met één
                                                   resultaat (beheerder) | 422 invalid_input
POST   /api/v1/arr/torrents/downloads              DownloadIn → 201 DownloadOut (beheerder)
                                                   | 410 arr_torrent_expired | 422 invalid_input
GET    /api/v1/arr/torrents/downloads              → [DownloadOut] (beheerder: alles; anders die
                                                   van je eigen verzoeken)
DELETE /api/v1/arr/torrents/downloads/{id}         → 204 (beheerder; stopt hem en haalt de
                                                   download weg; een klare blijft in de bibliotheek)
GET    /api/v1/arr/torrents/verzoeken              → [AskOut] (eigen; beheerder: ook die van
                                                   anderen die nog open staan)
POST   /api/v1/arr/torrents/verzoeken              AskIn → 201 AskOut | 409 arr_request_limit
POST   /api/v1/arr/torrents/verzoeken/{id}/decline DeclineIn → AskOut (beheerder)
DELETE /api/v1/arr/torrents/verzoeken/{id}         → 204 (eigen wachtend verzoek, of beheerder)

Niet voor gasten. Wie vraagt, krijgt een live melding (`torrents.request`) bij elke stap; de
beheerders krijgen er een bij elk nieuw verzoek. De browser ziet nooit een downloadadres of
sleutel: een gekozen release is een token van de zoekopdracht en een volgnummer.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app import events, plugins, vertaal
from app.arr import prowlarr, qbit, torrentfile, torrents
from app.arr import settings as arr_settings
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import MediaLibrary, Node, TorrentDownload, TorrentRequest, User
from app.routers.admin_arr import _link_error
from app.security import AdminUser, CurrentUser

router = APIRouter(
    prefix="/api/v1/arr/torrents", tags=["mediabeheer"], dependencies=[Depends(vertaal.taal)]
)
Config = Annotated[Settings, Depends(get_settings)]
AskKind = Literal["movie", "show", "music", "other"]
SearchKind = Literal["all", "movie", "show", "music", "game", "book", "audiobook"]
MAX_OPEN = 20
LIST_DAYS = 30


class Site(BaseModel):
    id: int
    name: str


class Status(BaseModel):
    ready: bool  # Prowlarr en qBittorrent zijn ingesteld
    admin: bool
    sites: list[Site]


class HitOut(BaseModel):
    n: int
    title: str
    indexer: str
    size: int
    seeders: int
    leechers: int
    published: str | None
    categories: list[str]
    quality: str | None
    magnet: bool


class SearchOut(BaseModel):
    token: str
    results: list[HitOut]


class DownloadIn(BaseModel):
    token: str = Field(min_length=8, max_length=64)
    n: int = Field(ge=0)
    # Waar het komt: een bibliotheek, of een gewone map in Bestanden (een van jou)
    library_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None
    request_id: uuid.UUID | None = None


class DownloadOut(BaseModel):
    id: uuid.UUID
    release: str
    indexer: str
    size: int
    library: str | None
    # De map in Bestanden waar het komt (de map zelf, of de hoofdmap van de bibliotheek)
    target_id: uuid.UUID | None = None
    state: str
    reason: str | None
    progress: float
    # Live uit qBittorrent (alleen tijdens het downloaden)
    stage: str | None = None
    speed: int | None = None
    eta: int | None = None
    seeds: int | None = None
    request_id: uuid.UUID | None
    request_text: str | None = None
    created_at: dt.datetime
    done_at: dt.datetime | None


class AskIn(BaseModel):
    kind: AskKind
    text: str = Field(min_length=2, max_length=300)
    note: str | None = Field(default=None, max_length=500)


class AskOut(BaseModel):
    id: uuid.UUID
    kind: AskKind
    text: str
    note: str | None
    state: str
    reason: str | None
    user_id: uuid.UUID
    user_name: str
    created_at: dt.datetime


class DeclineIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise fail(403, "forbidden", "Een gast kan dit niet")


async def _confs(session, settings: Settings):
    p = await arr_settings.load_prowlarr(session, settings)
    q = await arr_settings.load_qbit(session, settings)
    return p, q


def _off():
    return fail(
        409,
        "arr_torrents_off",
        "Stel eerst Prowlarr en qBittorrent in op /beheer → Downloaden",
    )


async def _extras(session) -> list[torrents.Extra]:
    """De zoekbronnen van plugins die aan staan (haak torrent_search, bv. The Pirate Bay)."""
    state = await plugins.read(session)
    return [
        torrents.Extra(plugin_id, source, plugins.options_of(state, plugin_id))
        for plugin_id, source in plugins.hooks(state, "torrent_search")
    ]


@router.get("", response_model=Status)
async def status(user: CurrentUser, session: Session, settings: Config):
    _no_guest(user)
    p, q = await _confs(session, settings)
    extras = await _extras(session)
    admin = user.role == "admin"
    sites: list[Site] = []
    if admin and p is not None:
        try:
            async with arr_settings.http_client() as client:
                found = await prowlarr.indexers(client, p.url, p.key)
            sites = [Site(id=s.id, name=s.name) for s in found]
        except prowlarr.ProwlarrError:
            sites = []
    if admin:
        # De bronnen van plugins (The Pirate Bay) bovenaan, vóór de sites van Prowlarr
        sites = [Site(id=e.source.site_id, name=e.source.name) for e in extras] + sites
    ready = q is not None and (p is not None or bool(extras))
    return Status(ready=ready, admin=admin, sites=sites)


@router.get("/zoek", response_model=SearchOut)
async def search(
    admin: AdminUser,
    session: Session,
    settings: Config,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    kind: SearchKind = "all",
    site: Annotated[list[int] | None, Query(max_length=50)] = None,
):
    p, _ = await _confs(session, settings)
    extras = await _extras(session)
    if p is None and not extras:
        raise _off()
    try:
        async with arr_settings.http_client() as client:
            hits = await torrents.search(client, p, q.strip(), kind, site or [], extras)
    except prowlarr.ProwlarrError as exc:
        raise _link_error(exc) from None
    token = torrents.remember(admin.id, hits)
    return SearchOut(
        token=token,
        results=[
            HitOut(
                n=h.n,
                title=h.title,
                indexer=h.indexer,
                size=h.size,
                seeders=h.seeders,
                leechers=h.leechers,
                published=h.published,
                categories=list(h.categories),
                quality=h.quality,
                magnet=h.magnet,
            )
            for h in hits
        ],
    )


@router.post("/handmatig", response_model=SearchOut)
async def manual(
    admin: AdminUser,
    url: Annotated[str | None, Form(max_length=4000)] = None,
    file: Annotated[UploadFile | None, File()] = None,
):
    """Zelf een torrent geven in plaats van zoeken: een magnet- of torrent-adres, of een
    .torrent-bestand. Geeft een token met één resultaat (n=0); daarna gaat het net als een
    zoekresultaat via POST /downloads (zelfde keuze voor bibliotheek of map)."""
    if (file is None) == (not (url or "").strip()):
        raise fail(422, "invalid_input", "Geef een adres of een .torrent-bestand", field="url")
    if file is not None:
        data = await file.read(torrentfile.MAX_FILE + 1)
        try:
            name, size = torrentfile.read(data)
        except torrentfile.NotATorrent:
            raise fail(422, "invalid_input", "Dit is geen geldig .torrent-bestand",
                       field="file") from None  # fmt: skip
        fallback = (file.filename or "torrent").rsplit("/", 1)[-1].removesuffix(".torrent")
        hit = torrents.Hit(
            n=0, title=(name or fallback)[:500], indexer="Zelf toegevoegd", size=size,
            seeders=0, leechers=0, published=None, categories=(), quality=None,
            magnet=False, torrent_file=data,
        )  # fmt: skip
    else:
        clean = torrentfile.check_url(url or "")
        if clean is None:
            raise fail(422, "invalid_input", "Geef een magnet-link of een http(s)-adres",
                       field="url")  # fmt: skip
        is_magnet = clean.lower().startswith("magnet:")
        hit = torrents.Hit(
            n=0, title=torrentfile.url_name(clean)[:500], indexer="Zelf toegevoegd", size=0,
            seeders=0, leechers=0, published=None, categories=(), quality=None,
            magnet=is_magnet, link=None if is_magnet else clean,
            magnet_url=clean if is_magnet else None,
        )  # fmt: skip
    token = torrents.remember(admin.id, [hit])
    return SearchOut(
        token=token,
        results=[
            HitOut(
                n=0,
                title=hit.title,
                indexer=hit.indexer,
                size=hit.size,
                seeders=0,
                leechers=0,
                published=None,
                categories=[],
                quality=None,
                magnet=hit.magnet,
            )  # fmt: skip
        ],
    )


async def _download_out(session, row: TorrentDownload, live=None) -> DownloadOut:
    library = await session.get(MediaLibrary, row.library_id) if row.library_id else None
    folder = await session.get(Node, row.folder_id) if row.folder_id else None
    request = await session.get(TorrentRequest, row.request_id) if row.request_id else None
    out = DownloadOut(
        id=row.id,
        release=row.release,
        indexer=row.indexer,
        size=row.size,
        library=library.name if library is not None else folder.name if folder else None,
        target_id=library.root_id if library is not None else folder.id if folder else None,
        state=row.state,
        reason=vertaal.here(row.reason),
        progress=row.progress,
        request_id=row.request_id,
        request_text=request.text if request is not None else None,
        created_at=row.created_at,
        done_at=row.done_at,
    )
    if live is not None and row.state == "downloading":
        out.stage = live.stage
        out.progress = max(row.progress, live.progress)
        out.eta = live.eta if 0 <= live.eta < 8640000 else None
        out.seeds = live.seeds
        out.speed = live.speed
    return out


@router.post("/downloads", status_code=201, response_model=DownloadOut)
async def download(body: DownloadIn, admin: AdminUser, session: Session, settings: Config):
    _, q = await _confs(session, settings)
    if q is None:
        raise _off()
    hit = torrents.recall(admin.id, body.token, body.n)
    if hit is None:
        raise fail(410, "arr_torrent_expired", "Dit zoekresultaat is verlopen; zoek opnieuw")
    library = folder = None
    if body.folder_id is not None:
        folder = await session.get(Node, body.folder_id)
        if (
            folder is None
            or folder.kind != "dir"
            or folder.deleted_at is not None
            or folder.owner_id != admin.id
        ):
            raise fail(422, "invalid_input", "Kies een map van jou", field="folder_id")
    else:
        library = await session.get(MediaLibrary, body.library_id) if body.library_id else None
        if library is None:
            raise fail(422, "invalid_input", "Kies een bibliotheek of map", field="library_id")
    request = None
    if body.request_id is not None:
        request = await session.get(TorrentRequest, body.request_id)
        if request is None or request.state in ("done", "declined"):
            raise fail(422, "invalid_input", "Dit verzoek staat niet meer open", field="request_id")
    try:
        async with arr_settings.http_client() as client:
            qb = qbit.QBit(client, q.url, q.username, q.password)
            row = await torrents.start(session, qb, q, hit, library, admin.id, request, folder)
    except qbit.QBitError as exc:
        raise _link_error(exc) from None
    return await _download_out(session, row)


@router.get("/downloads", response_model=list[DownloadOut])
async def downloads(user: CurrentUser, session: Session, settings: Config):
    _no_guest(user)
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=LIST_DAYS)
    stmt = (
        select(TorrentDownload)
        .where(
            or_(
                TorrentDownload.state.in_(torrents.ACTIVE),
                TorrentDownload.created_at >= since,
            )
        )
        .order_by(TorrentDownload.created_at.desc())
        .limit(200)
    )
    if user.role != "admin":
        mine = select(TorrentRequest.id).where(TorrentRequest.user_id == user.id)
        stmt = stmt.where(TorrentDownload.request_id.in_(mine))
    rows = list(await session.scalars(stmt))
    active = [r.id for r in rows if r.state == "downloading"]
    live: dict = {}
    if active:
        _, q = await _confs(session, settings)
        if q is not None:
            live = await torrents.live(q, active)
    return [await _download_out(session, r, live.get(r.id)) for r in rows]


@router.delete("/downloads/{download_id}", status_code=204)
async def stop(download_id: uuid.UUID, admin: AdminUser, session: Session, settings: Config):
    row = await session.get(TorrentDownload, download_id)
    if row is None:
        raise fail(404, "not_found", "Download niet gevonden")
    if row.state == "downloading":
        _, q = await _confs(session, settings)
        if q is not None:
            try:
                await torrents.stop(q, row.id)
            except qbit.QBitError as exc:
                raise _link_error(exc) from None
        row.state = "stopped"
        row.reason = "gestopt"
        row.done_at = row.updated_at = dt.datetime.now(dt.UTC)
        if row.request_id is not None:
            request = await session.get(TorrentRequest, row.request_id)
            if request is not None and request.state == "downloading":
                request.state = "pending"
                await session.commit()
                torrents.tell_request(request)
        await session.commit()
    elif row.state != "importing":
        await session.delete(row)  # uit de lijst; wat geïmporteerd is, blijft staan
        await session.commit()
    return Response(status_code=204)


# --- verzoeken ------------------------------------------------------------------------------


async def _ask_out(session, row: TorrentRequest) -> AskOut:
    user = await session.get(User, row.user_id)
    return AskOut(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        text=row.text,
        note=row.note,
        state=row.state,
        reason=row.reason,
        user_id=row.user_id,
        user_name=(user.display_name or user.email) if user is not None else "?",
        created_at=row.created_at,
    )


@router.get("/verzoeken", response_model=list[AskOut])
async def asks(user: CurrentUser, session: Session):
    _no_guest(user)
    stmt = select(TorrentRequest).order_by(TorrentRequest.created_at.desc()).limit(300)
    if user.role == "admin":
        stmt = stmt.where(
            or_(
                TorrentRequest.user_id == user.id,
                TorrentRequest.state.in_(("pending", "downloading")),
            )
        )
    else:
        stmt = stmt.where(TorrentRequest.user_id == user.id)
    return [await _ask_out(session, r) for r in await session.scalars(stmt)]


@router.post("/verzoeken", status_code=201, response_model=AskOut)
async def ask(body: AskIn, user: CurrentUser, session: Session):
    _no_guest(user)
    open_rows = list(
        await session.scalars(
            select(TorrentRequest.id).where(
                TorrentRequest.user_id == user.id, TorrentRequest.state == "pending"
            )
        )
    )
    if len(open_rows) >= MAX_OPEN:
        raise fail(409, "arr_request_limit", "Je hebt al veel verzoeken die wachten")
    row = TorrentRequest(
        id=uuid.uuid4(),
        user_id=user.id,
        kind=body.kind,
        text=body.text.strip()[:300],
        note=(body.note or "").strip()[:500] or None,
        state="pending",
    )
    session.add(row)
    await session.commit()
    admins = list(await session.scalars(select(User.id).where(User.role == "admin")))
    events.publish(
        [a for a in admins if a != user.id],
        "torrents.request",
        {"id": str(row.id), "state": "new", "text": row.text},
    )
    return await _ask_out(session, row)


@router.post("/verzoeken/{request_id}/decline", response_model=AskOut)
async def decline(request_id: uuid.UUID, body: DeclineIn, admin: AdminUser, session: Session):
    row = await session.get(TorrentRequest, request_id)
    if row is None:
        raise fail(404, "not_found", "Verzoek niet gevonden")
    if row.state != "pending":
        raise fail(409, "arr_request_decided", "Over dit verzoek is al beslist")
    row.state = "declined"
    row.reason = (body.reason or "").strip()[:500] or None
    row.decided_at = dt.datetime.now(dt.UTC)
    await session.commit()
    torrents.tell_request(row)
    return await _ask_out(session, row)


@router.delete("/verzoeken/{request_id}", status_code=204)
async def withdraw(request_id: uuid.UUID, user: CurrentUser, session: Session):
    _no_guest(user)
    row = await session.get(TorrentRequest, request_id)
    if row is None or (row.user_id != user.id and user.role != "admin"):
        raise fail(404, "not_found", "Verzoek niet gevonden")
    if user.role != "admin" and row.state != "pending":
        raise fail(409, "arr_request_decided", "Over dit verzoek is al beslist")
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)
