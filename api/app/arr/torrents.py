"""De pagina Torrents: zelf zoeken over alle torrentsites van Prowlarr, een release kiezen,
downloaden via qBittorrent, de voortgang volgen en daarna vanzelf importeren.

- `search(...)` vraagt Prowlarr zelf (`/api/v1/search`): Prowlarr zoekt bij alle sites tegelijk.
  De resultaten blijven `RESULT_TTL_S` in het geheugen onder een willekeurig token van wie zocht;
  de browser krijgt alleen titel, grootte, seeders en zo, nooit een downloadadres (daar staat de
  API-sleutel van Prowlarr in).
- `start(...)` geeft de gekozen release aan qBittorrent, in de categorie van het platform, met de
  tag `hand-<id>` (de keten van gevolgde titels gebruikt `platform-<id>`).
- `tick(settings)` volgt de lopende downloads (elke minuut, vanuit de lus van `engine`). Is een
  download klaar, dan zet hij hem met harde links klaar in `import/arr/<id>/`, haalt de torrent en
  de download weg (er wordt niet geseed, zoals in de keten) en start de import van fase 5
  (verplaatsen) naar de gekozen bibliotheek. Films en series krijgen een nette mapnaam
  (`Titel (Jaar)/` of `Serie/Season 01/`); muziek en video's houden de mappen van de torrent.
  Wie het vroeg, krijgt een melding.

Een vastgelopen download haalt de app niet zelf weg (een mens koos hem): de pagina toont het en
de beheerder kan hem stoppen. Lukt het klaarzetten niet (bv. de schijf vol), dan blijft de
download staan met de reden en probeert de volgende ronde het opnieuw. Laat de import iets in
de staging staan, dan probeert `leftovers` het elk uur opnieuw, een dag lang.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify
from app.arr import engine, prowlarr, qbit, score, unpack
from app.arr import settings as arr_settings
from app.arr.release import parse_release
from app.config import Settings
from app.db import get_engine
from app.models import MediaLibrary, Node, TorrentDownload, TorrentRequest

log = logging.getLogger("platform.arr.torrents")

RESULT_TTL_S = 30 * 60
MAX_RESULTS = 300
MAX_TOKENS = 200
SEARCH_TIMEOUT = httpx.Timeout(90.0, connect=5.0)
ACTIVE = ("downloading", "importing")
# Torznab: 1000 Console, 4000 PC (Games, 7-12); 7000 Boeken en 3030 Luisterboeken (Boeken, 7-12)
CATEGORIES = {
    "movie": (2000,),
    "show": (5000,),
    "music": (3000,),
    "game": (1000, 4000),
    "book": (7000,),
    "audiobook": (3030,),
    "all": (),
}
TAG = "hand-"


@dataclass(frozen=True)
class Hit:
    n: int
    title: str
    indexer: str
    size: int
    seeders: int
    leechers: int
    published: str | None
    categories: tuple[str, ...]
    quality: str | None
    magnet: bool
    # Nooit naar de browser: het adres via Prowlarr (met sleutel) of de magnet
    link: str | None = None
    magnet_url: str | None = None
    # Zelf toegevoegd (Torrents → Zelf toevoegen): de inhoud van een .torrent-bestand
    torrent_file: bytes | None = None
    # "usenet": een NZB via Prowlarr (alleen Boeken vraagt die op; link is het NZB-adres)
    protocol: str = "torrent"


# token -> (verloopt op, id van wie zocht, resultaten)
_results: dict[str, tuple[float, uuid.UUID, list[Hit]]] = {}


def _int(value: object) -> int:
    try:
        return max(0, int(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _quality(title: str, kind: str) -> str | None:
    if kind not in ("movie", "show", "all"):
        return None
    release = parse_release(title, "shows" if kind == "show" else "movies")
    q = score.quality(release)
    return release.resolution if q == "unknown" else q


def parse(raw: object, kind: str, protocols: tuple[str, ...] = ("torrent",)) -> list[Hit]:
    """De resultaten van `/api/v1/search` (standaard alleen torrents; Boeken vraagt met usenet
    aan ook NZB's), de meeste seeders eerst."""
    if not isinstance(raw, list):
        raise prowlarr.ProwlarrError("Prowlarr geeft geen geldige lijst")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        if str(item.get("protocol", "torrent")).lower() not in protocols:
            continue
        title = str(item.get("title") or "").strip()
        link = item.get("downloadUrl") if isinstance(item.get("downloadUrl"), str) else None
        magnet = item.get("magnetUrl") if isinstance(item.get("magnetUrl"), str) else None
        if not title or not (link or magnet):
            continue
        guid = str(item.get("guid") or link or magnet)
        if guid in seen:
            continue
        seen.add(guid)
        rows.append(item | {"_title": title, "_link": link, "_magnet": magnet})
    rows.sort(key=lambda i: (_int(i.get("seeders")), _int(i.get("size"))), reverse=True)
    out: list[Hit] = []
    for n, item in enumerate(rows[:MAX_RESULTS]):
        cats = tuple(
            str(c.get("name"))[:60]
            for c in item.get("categories") or []
            if isinstance(c, dict) and c.get("name")
        )[:3]
        out.append(
            Hit(
                n=n,
                title=item["_title"][:500],
                indexer=str(item.get("indexer") or "")[:200],
                size=_int(item.get("size")),
                seeders=_int(item.get("seeders")),
                leechers=_int(item.get("leechers")),
                published=str(item["publishDate"])[:40] if item.get("publishDate") else None,
                categories=cats,
                quality=_quality(item["_title"], kind),
                magnet=bool(item["_magnet"] and str(item["_magnet"]).startswith("magnet:")),
                link=item["_link"],
                magnet_url=item["_magnet"],
                protocol=str(item.get("protocol", "torrent")).lower(),
            )
        )
    return out


def _sweep() -> None:
    now = time.monotonic()
    for token in [t for t, (until, _, _) in _results.items() if until < now]:
        _results.pop(token, None)
    while len(_results) > MAX_TOKENS:
        _results.pop(next(iter(_results)))


def remember(user_id: uuid.UUID, hits: list[Hit]) -> str:
    _sweep()
    token = secrets.token_urlsafe(16)
    _results[token] = (time.monotonic() + RESULT_TTL_S, user_id, hits)
    return token


def recall(user_id: uuid.UUID, token: str, n: int) -> Hit | None:
    _sweep()
    entry = _results.get(token)
    if entry is None or entry[1] != user_id:
        return None
    hits = entry[2]
    return hits[n] if 0 <= n < len(hits) else None


async def _prowlarr_raw(
    client: httpx.AsyncClient,
    conf: arr_settings.ProwlarrConf,
    query: str,
    kind: str,
    indexer_ids: list[int],
) -> list[Any]:
    params: dict[str, object] = {"query": query, "type": "search", "limit": 100}
    if CATEGORIES.get(kind):
        params["categories"] = list(CATEGORIES[kind])
    if indexer_ids:
        params["indexerIds"] = indexer_ids
    raw = await prowlarr.call(
        client,
        conf.url,
        conf.key,
        "GET",
        "/api/v1/search",
        params=params,
        wait=SEARCH_TIMEOUT,
        max_body=16 * 1024 * 1024,
    )
    if not isinstance(raw, list):
        raise prowlarr.ProwlarrError("Prowlarr geeft geen geldige lijst")
    return raw


@dataclass(frozen=True)
class Extra:
    """Een zoekbron van een plugin (haak torrent_search): een object met `site_id` (negatief,
    zodat het nooit een site van Prowlarr is), `name` en `async search(client, options, query,
    kind) -> rijen zoals Prowlarr`, plus de instellingen van zijn plugin."""

    plugin_id: str
    source: Any
    options: dict[str, Any]


async def search(
    client: httpx.AsyncClient,
    conf: arr_settings.ProwlarrConf | None,
    query: str,
    kind: str,
    site_ids: list[int],
    extras: list[Extra] = (),  # type: ignore[assignment]
    protocols: tuple[str, ...] = ("torrent",),
) -> list[Hit]:
    """Zoekt bij Prowlarr en bij de zoekbronnen van plugins tegelijk. Een bron van een plugin
    die faalt, laat de rest niet vallen (richtlijn 8); faalt alles, dan de fout van Prowlarr.
    Een lege zoekterm geeft de nieuwste releases (RSS, Boeken)."""
    wanted = set(site_ids)
    prowlarr_ids = [i for i in site_ids if i > 0]
    jobs: list[Any] = []
    names: list[str] = []
    if conf is not None and (not wanted or prowlarr_ids):
        jobs.append(_prowlarr_raw(client, conf, query, kind, prowlarr_ids))
        names.append("prowlarr")
    for extra in extras:
        if wanted and extra.source.site_id not in wanted:
            continue
        jobs.append(extra.source.search(client, extra.options, query, kind))
        names.append(extra.plugin_id)
    results = await asyncio.gather(*jobs, return_exceptions=True)
    raw: list[Any] = []
    errors: dict[str, BaseException] = {}
    for name, result in zip(names, results, strict=True):
        if isinstance(result, BaseException):
            log.warning("torrents: zoeken bij %s faalt: %s", name, result)
            errors[name] = result
        else:
            raw.extend(result)
    # Alleen een fout als elke bron faalde: Prowlarr zonder resultaten en een plugin die even
    # weg is (TPB geblokkeerd) is gewoon "niets gevonden" (Boeken, 7-12)
    if errors and len(errors) == len(jobs):
        err = errors.get("prowlarr") or next(iter(errors.values()))
        if isinstance(err, prowlarr.ProwlarrError):
            raise err
        raise prowlarr.ProwlarrError(str(err))
    return parse(raw, kind, protocols)


def tag_of(download_id: uuid.UUID) -> str:
    return f"{TAG}{download_id}"


async def start(
    session: AsyncSession,
    q: qbit.QBit,
    conf: arr_settings.QBitConf,
    hit: Hit,
    library: MediaLibrary | None,
    user_id: uuid.UUID,
    request: TorrentRequest | None,
    folder: Node | None = None,
) -> TorrentDownload:
    """library of folder: waar het komt (een bibliotheek, of een gewone map in Bestanden)."""
    row = TorrentDownload(
        id=uuid.uuid4(),
        release=hit.title[:500],
        indexer=hit.indexer[:200],
        size=hit.size,
        library_id=library.id if library is not None else None,
        folder_id=folder.id if folder is not None else None,
        request_id=request.id if request is not None else None,
        started_by=user_id,
        state="downloading",
        progress=0.0,
    )
    await q.ensure_category(conf.category, conf.save_path)
    if hit.torrent_file is not None:
        await q.add(torrent_file=hit.torrent_file, tag=tag_of(row.id), category=conf.category)
    else:
        target = hit.magnet_url if hit.magnet else hit.link or hit.magnet_url
        await q.add(target, tag=tag_of(row.id), category=conf.category)
    session.add(row)
    if request is not None:
        request.state = "downloading"
        request.reason = None
        request.decided_at = datetime.now(UTC)
    await session.commit()
    if request is not None:
        tell_request(request)
    where = library.name if library is not None else folder.name if folder is not None else "?"
    log.info("torrents: %s gekozen voor %s", row.release, where)
    return row


def _gone(row: TorrentDownload) -> str:
    return "de map is weg" if row.folder_id is not None else "de bibliotheek is weg"


def tell_request(row: TorrentRequest) -> None:
    events.publish(
        [row.user_id],
        "torrents.request",
        {"id": str(row.id), "state": row.state, "text": row.text},
    )


# --- volgen en importeren ---------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def stage_tree(settings: Settings, download: TorrentDownload, source: Path) -> Path | None:
    """Muziek en video's: alle bestanden met hun mappen (onder de naam van de torrent). Archieven
    worden eerst uitgepakt; zijn ze uitgepakt, dan komen de archiefdelen zelf niet mee."""
    unpack.unpack(source)
    files = engine._files(source)
    if (source / unpack.OUT).is_dir():
        packed = {f for vols in unpack.archives(files) for f in vols}
        files = [f for f in files if f not in packed]
    if not files:
        return None
    top = engine.staging_dir(settings) / str(download.id)
    root = source if source.is_dir() else source.parent
    name = engine._safe(source.name if source.is_dir() else Path(download.release).stem)
    for f in files:
        rest = f.relative_to(root)
        dest = top / name / Path(*[engine._safe(p) for p in rest.parts])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            engine._place(f, dest)
    return top.relative_to(engine.staging_dir(settings).parent)


def stage(
    settings: Settings, download: TorrentDownload, library: MediaLibrary, source: Path
) -> Path | None:
    """Klaarzetten voor de import; None als er niets bruikbaars in zit."""
    if library.kind in ("movies", "shows"):
        kind = "movies" if library.kind == "movies" else "shows"
        release = parse_release(Path(download.release).name, kind)
        # engine.stage verwacht een gevolgde titel en een grab: alleen deze velden telt hij
        wanted = SimpleNamespace(
            kind="movie" if kind == "movies" else "show",
            title=release.title or download.release,
            year=release.year,
        )
        grab = SimpleNamespace(id=download.id, season=release.season)
        return engine.stage(settings, grab, wanted, source)  # type: ignore[arg-type]
    return stage_tree(settings, download, source)


async def _fail(session: AsyncSession, row: TorrentDownload, reason: str) -> None:
    row.state = "failed"
    row.reason = reason[:200]
    row.updated_at = row.done_at = _now()
    if row.request_id is not None:
        request = await session.get(TorrentRequest, row.request_id)
        if request is not None and request.state == "downloading":
            request.state = "pending"  # een beheerder kiest een andere release
            await session.commit()
            tell_request(request)
    await session.commit()
    log.info("torrents: %s mislukt: %s", row.release, reason)
    await _tell(session, row, "failed")


async def _tell(session: AsyncSession, row: TorrentDownload, state: str, where: str = "") -> None:
    """Een melding in het belletje voor wie de download startte (meldingencentrum, UX 1-12):
    klaar met een link naar de map of de bibliotheek, mislukt met een link naar Torrents."""
    if row.started_by is None:
        return
    if state == "failed":
        link = "/media/torrents"
    elif row.folder_id is not None:
        link = f"/map/{row.folder_id}"
    elif row.library_id is not None:
        link = f"/media/bibliotheek/{row.library_id}"
    else:
        link = "/media/torrents"
    params = {"release": row.release[:200], "state": state, "where": where[:200]}
    if state == "failed" and row.reason:
        params["reason"] = row.reason
    await notify.add(session, [row.started_by], "download", params, link)


async def _folder(session: AsyncSession, row: TorrentDownload) -> Node | None:
    """De gewone map van deze download, als hij er nog is (niet in de prullenbak)."""
    if row.folder_id is None:
        return None
    node = await session.get(Node, row.folder_id)
    return node if node is not None and node.kind == "dir" and node.deleted_at is None else None


async def _start_import(session: AsyncSession, row: TorrentDownload) -> str | None:
    """De import naar de bibliotheek of de map; de naam ervan, of None als die weg is."""
    if row.folder_id is not None:
        folder = await _folder(session, row)
        if folder is None:
            return None
        await engine.start_import_folder(row.staged or "", folder.id, folder.owner_id)
        return folder.name
    library = await session.get(MediaLibrary, row.library_id) if row.library_id else None
    if library is None:
        return None
    await engine.start_import(row.staged or "", library)
    return library.name


async def _import(session: AsyncSession, row: TorrentDownload) -> None:
    try:
        where = await _start_import(session, row)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail.get("code") == "media_import_busy":
            return  # er loopt al een import: volgende ronde
        await _fail(session, row, f"import: {detail.get('code', exc.status_code)}")
        return
    if where is None:
        await _fail(session, row, _gone(row))
        return
    row.state = "imported"
    row.progress = 1.0
    row.reason = None
    row.updated_at = row.done_at = _now()
    await session.commit()
    log.info("torrents: %s geïmporteerd in %s", row.release, where)
    await _tell(session, row, "done", where)
    if row.request_id is not None:
        request = await session.get(TorrentRequest, row.request_id)
        if request is not None:
            request.state = "done"
            await session.commit()
            tell_request(request)


async def follow(
    session: AsyncSession, settings: Settings, conf: arr_settings.QBitConf, q: qbit.QBit
) -> None:
    rows = list(
        await session.scalars(select(TorrentDownload).where(TorrentDownload.state.in_(ACTIVE)))
    )
    if not rows:
        return
    torrents = {
        tag: t
        for t in await q.torrents(category=conf.category)
        for tag in t.tags
        if tag.startswith(TAG)
    }
    now = _now()
    for row in rows:
        try:
            await _follow_one(session, settings, conf, q, row, torrents.get(tag_of(row.id)), now)
        except (qbit.QBitError, asyncio.CancelledError):
            raise
        except Exception:  # noqa: BLE001 - één download houdt de rest niet tegen
            log.exception("torrents: %s volgen mislukte", row.release)
            await session.rollback()


async def _follow_one(
    session: AsyncSession,
    settings: Settings,
    conf: arr_settings.QBitConf,
    q: qbit.QBit,
    row: TorrentDownload,
    torrent: qbit.Torrent | None,
    now: datetime,
) -> None:
    if row.state == "importing":
        await _import(session, row)
        return
    created = engine._aware(row.created_at) or now
    if torrent is None:
        if now - created > timedelta(minutes=10):
            await _fail(session, row, "niet meer in qBittorrent")
        return
    if torrent.progress > row.progress:
        row.progress = torrent.progress
        row.updated_at = now
    if torrent.stage == "fout":
        await q.delete([torrent.hash], files=True)
        await _fail(session, row, "qBittorrent meldt een fout")
        return
    if torrent.stage != "klaar" and torrent.progress < 1.0:
        await session.commit()
        return
    done = torrent.completion_on
    if done and now - datetime.fromtimestamp(done, UTC) < timedelta(seconds=engine.SETTLE_S):
        await session.commit()
        return
    library = await session.get(MediaLibrary, row.library_id) if row.library_id else None
    folder = await _folder(session, row)
    there = folder is not None if row.folder_id is not None else library is not None
    source = engine.local_path(settings, conf, torrent.content_path)
    try:
        if source is None or not there or not source.exists():
            staged = None
        elif library is not None and row.folder_id is None:
            staged = await asyncio.to_thread(stage, settings, row, library, source)
        else:
            # Een gewone map: alle bestanden met de mappen van de torrent
            staged = await asyncio.to_thread(stage_tree, settings, row, source)
    except OSError as exc:
        # Bv. de schijf vol: de download blijft staan en de volgende ronde probeert het opnieuw
        row.reason = f"klaarzetten mislukt: {exc.strerror or exc}"[:200]
        row.updated_at = now
        await session.commit()
        log.warning("torrents: %s klaarzetten mislukt: %s", row.release, exc)
        return
    await q.delete([torrent.hash], files=False)
    if source is not None:
        await asyncio.to_thread(engine._remove_download, settings, source)
    if staged is None:
        reason = _gone(row) if not there else "niets bruikbaars in de download"
        await _fail(session, row, reason)
        return
    row.state = "importing"
    row.reason = None
    row.staged = str(staged)
    row.updated_at = now
    await session.commit()
    await _import(session, row)


async def leftovers(session: AsyncSession, settings: Settings) -> None:
    """Wat de import in de staging liet staan (bv. "in gebruik"), elk uur opnieuw importeren, een
    dag lang (zoals engine.leftovers voor de keten); hooguit één per ronde."""
    now = _now()
    since = now - engine.LEFTOVER_GIVE_UP
    rows = await session.scalars(
        select(TorrentDownload).where(
            TorrentDownload.state == "imported", TorrentDownload.done_at >= since
        )
    )
    for row in rows:
        tried = engine._aware(row.updated_at) or now
        if now - tried < engine.LEFTOVER_RETRY or not row.staged:
            continue
        folder = engine.staging_dir(settings) / str(row.id)
        if not folder.is_dir() or not await asyncio.to_thread(engine._files, folder):
            continue
        try:
            if await _start_import(session, row) is None:
                continue
        except HTTPException:
            return  # er loopt een import: volgende ronde
        row.updated_at = now
        await session.commit()
        log.info("torrents: rest van %s opnieuw naar de import", row.release)
        return


async def tick(settings: Settings) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session, arr_settings.http_client() as client:
        conf = await arr_settings.load_qbit(session, settings)
        if conf is None:
            return
        q = qbit.QBit(client, conf.url, conf.username, conf.password)
        try:
            await follow(session, settings, conf, q)
        except qbit.QBitError as exc:
            log.warning("torrents: qBittorrent: %s", exc)
        await leftovers(session, settings)


async def live(conf: arr_settings.QBitConf, ids: list[uuid.UUID]) -> dict[uuid.UUID, qbit.Torrent]:
    """De stand in qBittorrent van deze downloads (voor de pagina); leeg als hij niet antwoordt."""
    if not ids:
        return {}
    async with arr_settings.http_client() as client:
        q = qbit.QBit(client, conf.url, conf.username, conf.password)
        try:
            found = await q.torrents(category=conf.category)
        except qbit.QBitError:
            return {}
    wanted = {tag_of(i): i for i in ids}
    return {wanted[tag]: t for t in found for tag in t.tags if tag in wanted}


async def stop(conf: arr_settings.QBitConf, download_id: uuid.UUID) -> None:
    """De torrent weg uit qBittorrent, met wat hij al binnenhaalde."""
    async with arr_settings.http_client() as client:
        q = qbit.QBit(client, conf.url, conf.username, conf.password)
        found = await q.torrents(category=conf.category, tag=tag_of(download_id))
        await q.delete([t.hash for t in found], files=True)
