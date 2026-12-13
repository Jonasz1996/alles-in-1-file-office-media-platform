"""Downloader (plugin downloader, app/downloader, docs/downloader.md). Niet voor gasten.

    GET    /api/v1/downloader                        → {packages, caps}
    POST   /api/v1/downloader/pakketten              PackageIn → 201 package
    POST   /api/v1/downloader/pakketten/{id}/pauze   → package (alles van het pakket)
    POST   /api/v1/downloader/pakketten/{id}/hervat  → package
    DELETE /api/v1/downloader/pakketten/{id}         → 204 (met de delen en de bestanden voor de
                                                       pc; wat al in Bestanden staat, blijft)
    POST   /api/v1/downloader/items/{id}/pauze       → package
    POST   /api/v1/downloader/items/{id}/hervat      → package (ook: opnieuw na een fout)
    DELETE /api/v1/downloader/items/{id}             → 204
    POST   /api/v1/downloader/items/{id}/link        → {url}: kortlevende link (doel pc)
    GET    /api/v1/downloader/bestand/{id}?token=    → het bestand, als download
    POST   /api/v1/downloader/klaar-wissen           → 204 (pakketten waarvan alles klaar is)

Links: http(s), ftp(s), videosites (via de YouTube-helper met yt-dlp) en torrents (magnet of
.torrent-adres; via Media → Torrents, alleen voor een beheerder met mediabeheer aan, en alleen
naar een map in Bestanden).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from app import plugins, security
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment
from app.downloader import links
from app.downloader import service as svc
from app.errors import fail
from app.models import DlItem, DlPackage, Node, TorrentDownload, User
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/downloader", tags=["downloader"])
Cfg = Annotated[Settings, Depends(get_settings)]
MAX_OPEN_ITEMS = 2000
TOKEN_TYP = "downloader"


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


class PackageIn(BaseModel):
    links: str = Field(min_length=4, max_length=500_000)
    name: str = Field("", max_length=200)
    target: Literal["cloud", "pc"] = "cloud"
    folder_id: uuid.UUID | None = None
    scan: bool = False
    extract: bool = False
    # Video's: de video zelf of alleen het geluid (mp3)
    video_mode: Literal["video", "audio"] = "video"


class ItemOut(BaseModel):
    id: uuid.UUID
    url: str
    kind: str
    mode: str
    name: str
    size: int | None
    done_bytes: int
    speed: int
    parts: int
    state: str
    error: str | None
    virus: str | None
    attempts: int
    node_id: uuid.UUID | None
    torrent_id: uuid.UUID | None
    file: bool
    created_at: datetime
    done_at: datetime | None


class PackageOut(BaseModel):
    id: uuid.UUID
    name: str
    target: str
    folder_id: uuid.UUID | None
    folder_name: str | None
    scan: bool
    extract: bool
    created_at: datetime
    items: list[ItemOut]


class Caps(BaseModel):
    scan: bool  # plugin virusscan staat aan
    video: bool  # de YouTube-helper is ingesteld
    torrent: bool  # mediabeheer aan en jij bent beheerder
    extract: bool  # plugin tools staat aan
    keep_days: int


class StateOut(BaseModel):
    packages: list[PackageOut]
    caps: Caps


_TORRENT_STATE = {
    "downloading": "active",
    "importing": "active",
    "imported": "done",
    "failed": "failed",
}


async def _out(session, settings: Settings, pkg: DlPackage) -> PackageOut:
    rows = (
        await session.scalars(
            select(DlItem).where(DlItem.package_id == pkg.id).order_by(DlItem.position)
        )
    ).all()
    folder = await session.get(Node, pkg.folder_id) if pkg.folder_id else None
    items = []
    for r in rows:
        state, done, size, error = r.state, r.done_bytes, r.size, r.error
        if r.kind == "torrent" and r.torrent_id is not None:
            td = await session.get(TorrentDownload, r.torrent_id)
            if td is not None:
                state = _TORRENT_STATE.get(td.state, "active")
                size = td.size or None
                done = int((td.size or 0) * (td.progress or 0))
                error = td.reason if td.state == "failed" else None
        items.append(
            ItemOut(
                id=r.id,
                url=r.url,
                kind=r.kind,
                mode=r.mode,
                name=r.name or links.name_from_url(r.url),
                size=size,
                done_bytes=done,
                speed=r.speed if state == "active" else 0,
                parts=r.parts,
                state=state,
                error=error,
                virus=r.virus,
                attempts=r.attempts,
                node_id=r.node_id,
                torrent_id=r.torrent_id,
                file=bool(r.path) and svc.pc_file(settings, r.path) is not None,
                created_at=r.created_at,
                done_at=r.done_at,
            )
        )
    return PackageOut(
        id=pkg.id,
        name=pkg.name,
        target=pkg.target,
        folder_id=pkg.folder_id,
        folder_name=folder.name if folder is not None and folder.deleted_at is None else None,
        scan=pkg.scan,
        extract=pkg.extract,
        created_at=pkg.created_at,
        items=items,
    )


async def _caps(session, settings: Settings, user: User) -> Caps:
    state = await plugins.read(session)
    return Caps(
        scan=plugins.is_on(state, "virusscan"),
        video=svc.video_ready(settings),
        torrent=user.role == "admin" and plugins.is_on(state, "mediabeheer"),
        extract=plugins.is_on(state, "tools"),
        keep_days=svc.opts(state)["keep_days"],
    )


@router.get("", response_model=StateOut)
async def overview(user: Me, session: Session, settings: Cfg):
    pkgs = (
        await session.scalars(
            select(DlPackage)
            .where(DlPackage.user_id == user.id)
            .order_by(DlPackage.created_at.desc())
            .limit(200)
        )
    ).all()
    return StateOut(
        packages=[await _out(session, settings, p) for p in pkgs],
        caps=await _caps(session, settings, user),
    )


async def _start_torrent(
    session, settings: Settings, user: User, url: str, folder: Node
) -> uuid.UUID | str:
    """Via Media → Torrents (qBittorrent van mediabeheer): het id van de TorrentDownload, of de
    reden waarom het niet kan."""
    from app.arr import qbit, torrentfile, torrents
    from app.arr import settings as arr_settings

    clean = torrentfile.check_url(url)
    if clean is None:
        return "torrent_url"
    conf = await arr_settings.load_qbit(session, settings)
    if conf is None:
        return "torrent_off"
    is_magnet = clean.lower().startswith("magnet:")
    hit = torrents.Hit(
        n=0, title=torrentfile.url_name(clean)[:500], indexer="Downloader", size=0,
        seeders=0, leechers=0, published=None, categories=(), quality=None,
        magnet=is_magnet, link=None if is_magnet else clean,
        magnet_url=clean if is_magnet else None,
    )  # fmt: skip
    try:
        async with arr_settings.http_client() as client:
            q = qbit.QBit(client, conf.url, conf.username, conf.password)
            row = await torrents.start(session, q, conf, hit, None, user.id, None, folder)
    except qbit.QBitError as exc:
        return f"torrent: {str(exc)[:150]}"
    return row.id


@router.post("/pakketten", status_code=201, response_model=PackageOut)
async def add(body: PackageIn, user: Me, session: Session, settings: Cfg):
    found = links.find(body.links)
    if not found:
        raise fail(422, "downloader_no_links", "Geen links gevonden", field="links")
    caps = await _caps(session, settings, user)
    folder: Node | None = None
    if body.target == "cloud":
        if body.folder_id is None:
            raise fail(422, "invalid_input", "Kies een map", field="folder_id")
        from app.routers.office_new import target_folder

        target = await target_folder(session, user, body.folder_id)
        folder = target.parent
    if body.scan and not caps.scan:
        raise fail(409, "downloader_scan_off", "De virusscan staat uit (Beheer → Plugins)")
    open_items = len(
        (
            await session.scalars(
                select(DlItem.id).where(
                    DlItem.user_id == user.id, DlItem.state.in_(("queued", "active", "paused"))
                )
            )
        ).all()
    )
    if open_items + len(found) > MAX_OPEN_ITEMS:
        raise fail(409, "downloader_too_many", "Te veel downloads tegelijk in de wachtrij")
    name = body.name.strip() or (
        links.name_from_url(found[0]) if len(found) == 1 else f"{len(found)} links"
    )
    pkg = DlPackage(
        id=uuid.uuid4(),
        user_id=user.id,
        name=name[:200],
        target=body.target,
        folder_id=folder.id if folder is not None else None,
        scan=body.scan,
        extract=body.extract and caps.extract,
    )
    session.add(pkg)
    await session.flush()
    torrents: list[DlItem] = []
    for pos, url in enumerate(found):
        kind = links.kind_of(url) or "http"
        item = DlItem(
            id=uuid.uuid4(),
            package_id=pkg.id,
            user_id=user.id,
            position=pos,
            url=url,
            kind=kind,
            mode=body.video_mode,
            name="" if kind != "torrent" else links.name_from_url(url)[:255],
            state="queued",
        )
        if kind == "torrent":
            if not caps.torrent:
                item.state, item.error = "failed", "torrent_admin"
            elif body.target != "cloud":
                item.state, item.error = "failed", "torrent_pc"
            else:
                torrents.append(item)
        elif kind == "video" and not caps.video:
            item.state, item.error = "failed", "video_off"
        session.add(item)
    await session.commit()
    for item in torrents:
        got = await _start_torrent(session, settings, user, item.url, folder)
        if isinstance(got, uuid.UUID):
            item.torrent_id, item.state = got, "active"
        else:
            item.state, item.error = "failed", got
        await session.commit()
    return await _out(session, settings, pkg)


async def _own_package(session, user: User, package_id: uuid.UUID) -> DlPackage:
    pkg = await session.get(DlPackage, package_id)
    if pkg is None or pkg.user_id != user.id:
        raise fail(404, "not_found", "Niet gevonden")
    return pkg


async def _own_item(session, user: User, item_id: uuid.UUID) -> DlItem:
    item = await session.get(DlItem, item_id)
    if item is None or item.user_id != user.id:
        raise fail(404, "not_found", "Niet gevonden")
    return item


_PAUSABLE = ("queued", "active")
_RESUMABLE = ("paused", "failed")


async def _set_state(session, where, frm: tuple[str, ...], **values: Any) -> None:
    await session.execute(
        update(DlItem)
        .where(where, DlItem.state.in_(frm), DlItem.kind != "torrent")
        .values(**values)
    )
    await session.commit()


@router.post("/pakketten/{package_id}/pauze", response_model=PackageOut)
async def pause_package(package_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    pkg = await _own_package(session, user, package_id)
    await _set_state(session, DlItem.package_id == pkg.id, _PAUSABLE, state="paused", speed=0)
    return await _out(session, settings, pkg)


@router.post("/pakketten/{package_id}/hervat", response_model=PackageOut)
async def resume_package(package_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    pkg = await _own_package(session, user, package_id)
    await _resume(session, settings, user, DlItem.package_id == pkg.id)
    return await _out(session, settings, pkg)


async def _resume(session, settings: Settings, user: User, where) -> None:
    """Gepauzeerd of mislukt: terug in de wachtrij (een mislukte opnieuw van 0 pogingen). Een
    video die mislukte omdat de helper uit stond, of een torrent, blijft zoals hij is."""
    caps = await _caps(session, settings, user)
    blocked = DlItem.kind == "video" if not caps.video else DlItem.kind == "__geen__"
    await session.execute(
        update(DlItem)
        .where(where, DlItem.state.in_(_RESUMABLE), DlItem.kind != "torrent", ~blocked)
        .values(state="queued", attempts=0, next_try_at=None, error=None, speed=0)
    )
    await session.commit()


@router.delete("/pakketten/{package_id}", status_code=204)
async def remove_package(package_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    pkg = await _own_package(session, user, package_id)
    ids = (await session.scalars(select(DlItem.id).where(DlItem.package_id == pkg.id))).all()
    await session.execute(delete(DlItem).where(DlItem.package_id == pkg.id))
    await session.delete(pkg)
    await session.commit()
    await asyncio.gather(*(_drop_files(settings, i) for i in ids))
    return Response(status_code=204)


async def _drop_files(settings: Settings, item_id: uuid.UUID) -> None:
    """De delen en het bestand voor de pc. Loopt hij nog (op deze of een andere node), dan ruimt
    de wachtrij de werkmap op zodra ze ziet dat het item weg is."""
    await asyncio.to_thread(svc._rm, svc.root(settings) / "pc" / str(item_id))
    await asyncio.to_thread(svc._rm, svc.work_dir(settings, item_id))


@router.post("/items/{item_id}/pauze", response_model=PackageOut)
async def pause_item(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    item = await _own_item(session, user, item_id)
    await _set_state(session, DlItem.id == item.id, _PAUSABLE, state="paused", speed=0)
    return await _out(session, settings, await session.get(DlPackage, item.package_id))


@router.post("/items/{item_id}/hervat", response_model=PackageOut)
async def resume_item(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    item = await _own_item(session, user, item_id)
    await _resume(session, settings, user, DlItem.id == item.id)
    return await _out(session, settings, await session.get(DlPackage, item.package_id))


@router.delete("/items/{item_id}", status_code=204)
async def remove_item(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    item = await _own_item(session, user, item_id)
    pkg_id = item.package_id
    await session.delete(item)
    await session.flush()
    left = (await session.scalars(select(DlItem.id).where(DlItem.package_id == pkg_id))).first()
    if left is None:
        await session.execute(delete(DlPackage).where(DlPackage.id == pkg_id))
    await session.commit()
    await _drop_files(settings, item_id)
    return Response(status_code=204)


class LinkOut(BaseModel):
    url: str


@router.post("/items/{item_id}/link", response_model=LinkOut)
async def file_link(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg):
    """Een kortlevende link voor de browser (doel pc): een <a download> kan geen header
    meesturen. Zoals /files/{id}/download-link, met een eigen soort token."""
    item = await _own_item(session, user, item_id)
    if not item.path or svc.pc_file(settings, item.path) is None:
        raise fail(404, "not_found", "Dit bestand is er niet (meer)")
    claims = {"sub": str(user.id), "item": str(item.id), "typ": TOKEN_TYP}
    token = security._encode(settings, claims, settings.download_token_minutes)
    return LinkOut(url=f"{router.prefix}/bestand/{item.id}?token={token}")


@router.get("/bestand/{item_id}")
async def download_file(item_id: uuid.UUID, token: str, session: Session, settings: Cfg):
    claims = security._decode(settings, token, TOKEN_TYP)
    if claims.get("item") != str(item_id):
        raise fail(401, "wrong_token_type", "Verkeerd soort token")
    item = await session.get(DlItem, item_id)
    if item is None or str(item.user_id) != claims.get("sub"):
        raise fail(404, "not_found", "Niet gevonden")
    user = await session.get(User, item.user_id)
    path = svc.pc_file(settings, item.path) if item.path else None
    if path is None or user is None or user.disabled_at is not None:
        raise fail(404, "not_found", "Dit bestand is er niet (meer)")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        headers={"Content-Disposition": attachment(path.name)},
    )


@router.post("/klaar-wissen", status_code=204)
async def clear_done(user: Me, session: Session, settings: Cfg):
    pkgs = (await session.scalars(select(DlPackage).where(DlPackage.user_id == user.id))).all()
    for pkg in pkgs:
        out = await _out(session, settings, pkg)
        if out.items and all(i.state in ("done", "failed", "infected") for i in out.items):
            for i in out.items:
                await _drop_files(settings, i.id)
            await session.execute(delete(DlItem).where(DlItem.package_id == pkg.id))
            await session.delete(pkg)
    await session.commit()
    return Response(status_code=204)
