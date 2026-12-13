"""De ronde van Boeken (elke minuut, in het cluster op één node): wat Readarr op de achtergrond
doet.

1. **Downloads volgen.** De torrents van de categorie van het platform met de tag
   `boek-<id van de grab>`. Klaar (en `SETTLE_S` rustig): de boekbestanden met een harde link in
   `<data>/import/boeken/<grab>/<Schrijver>/<Titel (Jaar)>/`, de torrent en de download weg (niet
   seeden, zoals de keten van films), en de import van fase 5 (verplaatsen) naar de map van de
   bibliotheek. Een e-book: het beste bestand (het eerste formaat uit de instellingen; bij een
   pakket het bestand dat bij de titel past), hernoemd naar "Titel - Schrijver.epub". Een
   luisterboek: alle audiobestanden met hun submappen (CD1, …) en een hoes. Vast (fout, weg uit
   qBittorrent, `STALL_HOURS` niets): weg met de bestanden, op de zwarte lijst van het boek, en
   meteen opnieuw zoeken.
2. **Zoeken.** Een gevolgd boek (en een gevolgde schrijver) dat een formaat mist, zonder lopende
   grab in dat formaat, al verschenen, hooguit eens per `SEARCH_HOURS`: bij Prowlarr (en de
   zoekbronnen van plugins, zoals The Pirate Bay) in de categorie boeken of luisterboeken, op
   "schrijver titel" en zo nodig alleen de titel. De keuze is die van `formats.choose`.
   Hooguit `SEARCH_PER_ROUND` boeken per ronde.
3. **Vernieuwen.** Een schrijver van Open Library eens per `REFRESH_HOURS`: nieuwe boeken erbij
   (gevolgd als `monitor_new` "all" is), de bio en de foto bij.
4. **Aanvullen.** Een boek zonder gegevens van Open Library (bv. uit Readarr of lokaal): zoeken
   op titel en schrijver; de hoes, het jaar, het ISBN, de beschrijving. Daarna de hoezen en
   foto's ophalen en omzetten (`covers`).
5. **Scannen.** Elke bibliotheek Boeken eens per `SCAN_MINUTES` (`library.sync`).

Zonder qBittorrent geen 1 en 2; zonder Prowlarr en zoekbronnen geen 2. Een fout in een stap houdt
de rest niet tegen; de log noemt nooit een sleutel of wachtwoord.
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify
from app.arr import engine as arr_engine
from app.arr import prowlarr, qbit, torrents
from app.arr import settings as arr_settings
from app.boeken import covers, formats, library, openlibrary
from app.boeken import settings as book_settings
from app.config import Settings
from app.db import get_engine
from app.models import Book, BookAuthor, BookGrab, MediaLibrary, User

log = logging.getLogger("platform.boeken")

INTERVAL_S = 60
SEARCH_HOURS = 12
SEARCH_PER_ROUND = 3
STALL_HOURS = 6
SETTLE_S = arr_engine.SETTLE_S
REFRESH_HOURS = 24
REFRESH_PER_ROUND = 2
ENRICH_PER_ROUND = 5
COVERS_PER_ROUND = 20
SCAN_MINUTES = 10
CLEAN_EVERY_S = 24 * 3600
TAG = "boek-"
ACTIVE = ("downloading", "importing")
MAX_NEW_BOOKS = 500  # per schrijver
IMPORTED_DAYS = 7  # zo lang telt een import als "binnen", ook als de scan het boek niet ziet
# Geen echte schrijver: niet aan Open Library koppelen (anders honderden boeken erbij)
NO_AUTHOR = re.compile(r"(?i)^(various|unknown|anonymous|diverse[n]?|onbekend|anoniem|div\.?)$")

_last_scan: dict[uuid.UUID, float] = {}
_last_clean = [0.0]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def tag_of(grab_id: uuid.UUID) -> str:
    return f"{TAG}{grab_id}"


def guid_of(hit: torrents.Hit) -> str:
    """Een vaste sleutel van een release (de zwarte lijst), zonder het adres zelf te bewaren: in
    een downloadadres van Prowlarr staat de API-sleutel."""
    source = hit.magnet_url if hit.magnet else (hit.link or hit.magnet_url or hit.title)
    return hashlib.sha256(f"{hit.indexer}|{source}".encode()).hexdigest()[:40]


def staging_dir(settings: Settings) -> Path:
    return Path(settings.data_dir) / "import" / "boeken"


def http_client() -> httpx.AsyncClient:
    return arr_settings.http_client()


async def extras(session: AsyncSession) -> list[torrents.Extra]:
    """De zoekbronnen van plugins die aan staan (haak torrent_search, bv. The Pirate Bay)."""
    from app import plugins

    state = await plugins.read(session)
    return [
        torrents.Extra(plugin_id, source, plugins.options_of(state, plugin_id))
        for plugin_id, source in plugins.hooks(state, "torrent_search")
    ]


async def admins(session: AsyncSession) -> list[uuid.UUID]:
    return list(await session.scalars(select(User.id).where(User.role == "admin")))


async def tell(session: AsyncSession, book_ids: list[uuid.UUID] | None = None) -> None:
    """Een live melding voor de pagina Boeken van de beheerders (lijst en activiteit opnieuw)."""
    events.publish(await admins(session), "boeken", {"books": [str(b) for b in (book_ids or [])]})


# --- zoeken -----------------------------------------------------------------------------------


def want_of(book: Book, author: BookAuthor, fmt: str) -> formats.Want:
    return formats.Want(
        title=book.title,
        author=author.name,
        format=fmt,
        alt_titles=tuple(t for t in (book.alt_titles or []) if isinstance(t, str)),
        language=book.language,
    )


def queries(book: Book, author: BookAuthor) -> list[str]:
    """Waarop gezocht wordt: "schrijver titel", dan de titel alleen (als hij lang genoeg is),
    dan de andere titels."""
    main = formats.clean_title(book.title)
    out = [f"{author.name} {main}".strip()]
    if len(formats.squash(main)) >= 8:
        out.append(main)
    for alt in book.alt_titles or []:
        if isinstance(alt, str) and alt.strip():
            out.append(f"{author.name} {formats.clean_title(alt)}".strip())
    return list(dict.fromkeys(q[:200] for q in out))[:4]


def kind_of(fmt: str) -> str:
    """De soort zoekopdracht bij Torrents (de categorieën van Prowlarr en TPB)."""
    return "audiobook" if fmt == "audiobook" else "book"


async def releases(
    client: httpx.AsyncClient,
    conf: arr_settings.ProwlarrConf | None,
    sources: list[torrents.Extra],
    book: Book,
    author: BookAuthor,
    fmt: str,
    prefs: formats.Prefs,
    blocked: set[str],
    *,
    all_queries: bool = False,
) -> tuple[list[torrents.Hit], list[formats.Verdict]]:
    """Zoek één boek in één formaat: alle resultaten (ontdubbeld) en de oordelen, de beste
    eerst. Stopt na de eerste zoekopdracht met een goede release (behalve all_queries)."""
    want = want_of(book, author, fmt)
    hits: list[torrents.Hit] = []
    seen: set[str] = set()
    verdicts: list[formats.Verdict] = []
    for query in queries(book, author):
        found = await torrents.search(client, conf, query, kind_of(fmt), [], sources)
        for hit in found:
            guid = guid_of(hit)
            if guid in seen:
                continue
            seen.add(guid)
            hits.append(hit)
        candidates = [
            formats.Candidate(guid_of(h), h.title, h.size, h.seeders, h.categories) for h in hits
        ]
        best, verdicts = formats.choose(want, candidates, prefs, blocked)
        if best is not None and not all_queries:
            break
    # De volgorde van de oordelen, met per release zijn Hit
    by_guid = {guid_of(h): h for h in hits}
    ordered = [by_guid[v.candidate.id] for v in verdicts]
    return ordered, verdicts


async def blocked_of(session: AsyncSession, book_id: uuid.UUID) -> set[str]:
    rows = await session.scalars(
        select(BookGrab.guid).where(BookGrab.book_id == book_id, BookGrab.state == "failed")
    )
    return set(rows)


async def grab(
    session: AsyncSession,
    q: qbit.QBit,
    conf: arr_settings.QBitConf,
    book: Book,
    fmt: str,
    hit: torrents.Hit,
    verdict: formats.Verdict | None,
    started_by: uuid.UUID | None = None,
) -> BookGrab:
    row = BookGrab(
        id=uuid.uuid4(),
        book_id=book.id,
        format=fmt,
        release=hit.title[:500],
        indexer=hit.indexer[:200],
        guid=guid_of(hit),
        size=hit.size,
        quality=formats.quality_of(verdict.release, fmt) if verdict else "?",
        state="downloading",
        progress=0.0,
        started_by=started_by,
    )
    await q.ensure_category(conf.category, conf.save_path)
    if hit.torrent_file is not None:
        await q.add(torrent_file=hit.torrent_file, tag=tag_of(row.id), category=conf.category)
    else:
        target = hit.magnet_url if hit.magnet else hit.link or hit.magnet_url
        await q.add(target, tag=tag_of(row.id), category=conf.category)
    session.add(row)
    book.searched_at = _now()
    await session.commit()
    log.info("boeken: %s gekozen voor %s (%s)", row.release, book.title, row.quality)
    return row


def released(book: Book, today: date) -> bool:
    if book.release_date is not None:
        return book.release_date <= today
    return book.year is None or book.year <= today.year


async def due(session: AsyncSession, now: datetime) -> list[tuple[Book, BookAuthor, list[str]]]:
    """De gevolgde boeken die nu gezocht mogen worden, met de ontbrekende formaten (de oudste
    zoekbeurt eerst, nooit gezocht vooraan)."""
    rows = await session.execute(
        select(Book, BookAuthor)
        .join(BookAuthor, BookAuthor.id == Book.author_id)
        .where(Book.monitored.is_(True), BookAuthor.monitored.is_(True))
        .where(
            or_(
                Book.searched_at.is_(None),
                Book.searched_at < now - timedelta(hours=SEARCH_HOURS),
            )
        )
        .order_by(Book.searched_at.is_not(None), Book.searched_at, Book.created_at)
        .limit(200)
    )
    candidates = [(b, a) for b, a in rows.all() if released(b, now.date())]
    if not candidates:
        return []
    # Bezig, of net binnen (tot de scan het bestand ziet; daarna mag een verdwenen boek opnieuw)
    busy = {
        (g.book_id, g.format)
        for g in await session.scalars(
            select(BookGrab).where(
                BookGrab.book_id.in_([b.id for b, _ in candidates]),
                or_(
                    BookGrab.state.in_(ACTIVE),
                    (BookGrab.state == "imported")
                    & (BookGrab.done_at > now - timedelta(days=IMPORTED_DAYS)),
                ),
            )
        )
    }
    present = await _presence_for(session, {b.library_id for b, _ in candidates})
    out = []
    for book, author in candidates:
        gaps = [f for f in library.missing(book, present.get(book.id)) if (book.id, f) not in busy]
        if gaps:
            out.append((book, author, gaps))
        elif book.searched_at is None:
            book.searched_at = now  # niets te doen: niet elke ronde opnieuw bekijken
    return out


async def _presence_for(
    session: AsyncSession, library_ids: set[uuid.UUID]
) -> dict[uuid.UUID, library.Present]:
    out: dict[uuid.UUID, library.Present] = {}
    for lib_id in library_ids:
        lib = await session.get(MediaLibrary, lib_id)
        if lib is None:
            continue
        tree = await library.read_tree(session, lib)
        authors = list(
            await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib_id))
        )
        books = list(await session.scalars(select(Book).where(Book.library_id == lib_id)))
        out.update(library.presence(library.match(tree, authors, books)))
    return out


async def search_round(
    session: AsyncSession,
    client: httpx.AsyncClient,
    pconf: arr_settings.ProwlarrConf | None,
    sources: list[torrents.Extra],
    q: qbit.QBit,
    qconf: arr_settings.QBitConf,
) -> int:
    """Stap 2; geeft het aantal gekozen releases."""
    now = _now()
    prefs = (await book_settings.load(session)).prefs()
    todo = await due(session, now)
    await session.commit()
    chosen = 0
    for book, author, gaps in todo[:SEARCH_PER_ROUND]:
        blocked = await blocked_of(session, book.id)
        try:
            for fmt in gaps:
                hits, verdicts = await releases(
                    client, pconf, sources, book, author, fmt, prefs, blocked
                )
                best = next((v for v in verdicts if v.ok), None)
                if best is None:
                    continue
                hit = hits[verdicts.index(best)]
                await grab(session, q, qconf, book, fmt, hit, best)
                chosen += 1
        except prowlarr.ProwlarrError as exc:
            # Elke zoekbron is weg: dit boek over een uur opnieuw (niet elke minuut), de rest
            # van de ronde wacht op de volgende
            log.info("boeken: zoeken naar %s mislukt: %s", book.title, exc)
            book.searched_at = _now() - timedelta(hours=SEARCH_HOURS - 1)
            await session.commit()
            break
        book.searched_at = _now()
        await session.commit()
    if chosen:
        await tell(session)
    return chosen


# --- klaarzetten en importeren -------------------------------------------------------------------


def _safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name).strip(" .")
    return re.sub(r"\s+", " ", name)[:180] or "Onbekend"


def target_dirs(book: Book, author: BookAuthor) -> list[str]:
    """De mappen onder de hoofdmap waar het boek komt: die van het boek als het er al staat (een
    tweede formaat komt ernaast), anders `Schrijver/Titel (Jaar)`."""
    if book.path and "/" in book.path:
        parts = [p for p in book.path.split("/") if p]
        last = parts[-1]
        if formats.kind_of(last) is None:  # een map, geen los bestand
            return [_safe(p) for p in parts]
        return [_safe(p) for p in parts[:-1]] + [_safe(_book_dir(book))]
    return [_safe(author.path or author.name), _safe(_book_dir(book))]


def _book_dir(book: Book) -> str:
    return f"{book.title} ({book.year})" if book.year else book.title


def _files(root: Path) -> list[Path]:
    return arr_engine._files(root)


def _place(src: Path, dest: Path) -> None:
    try:
        os.link(src, dest)
    except OSError as exc:
        if exc.errno not in (errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EMLINK):
            raise
        shutil.copy2(src, dest)


def pick_ebook(files: list[Path], want: formats.Want, order: tuple[str, ...]) -> Path | None:
    """Het e-book uit een download: een toegestaan formaat, liefst met de titel in de naam, het
    beste formaat, dan het grootste."""
    books = [f for f in files if formats.ext_of(f.name) in order]
    if not books:
        return None
    named = [f for f in books if formats.fits(want, f.name)]
    pool = named or (books if len(books) <= len(order) else [])
    if not pool:
        return None
    return min(pool, key=lambda f: (order.index(formats.ext_of(f.name)), -f.stat().st_size))


def stage(
    settings: Settings,
    grab_row: BookGrab,
    book: Book,
    author: BookAuthor,
    source: Path,
    conf: book_settings.BookSettings,
) -> str | None:
    """Klaarzetten in <staging>/<grab>/…; geeft de bron voor de import (relatief aan de
    importmap) of None als er niets bruikbaars in zit."""
    files = _files(source)
    top = staging_dir(settings) / str(grab_row.id)
    target = top.joinpath(*target_dirs(book, author))
    want = want_of(book, author, grab_row.format)
    if grab_row.format == "ebook":
        best = pick_ebook(files, want, conf.ebook_formats)
        if best is None:
            return None
        target.mkdir(parents=True, exist_ok=True)
        ext = formats.ext_of(best.name)
        name = f"{book.title} - {author.name}.{ext}" if conf.rename else best.name
        _place(best, target / _safe(name))
    else:
        audio = [f for f in files if formats.kind_of(f.name) == "audiobook"]
        if not audio:
            return None
        keep = audio + [f for f in files if formats.is_cover(f.name)]
        for f, parts in zip(keep, _inner_parts(source, keep), strict=True):
            dest = target.joinpath(*(_safe(p) for p in parts))
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                _place(f, dest)
    return str(top.relative_to(staging_dir(settings).parent))


def _inner_parts(source: Path, files: list[Path]) -> list[tuple[str, ...]]:
    """De plek van elk bestand in het boek: relatief aan de torrent, zonder de mappen eromheen
    die alle bestanden delen (bv. "Schrijver - Titel/"); submappen als CD1 blijven."""
    if not source.is_dir():
        return [(f.name,) for f in files]
    parts = [f.relative_to(source).parts for f in files]
    while (
        parts
        and all(len(p) > 1 for p in parts)
        and len({p[0] for p in parts}) == 1
        and not library.PART.match(parts[0][0])
    ):
        parts = [p[1:] for p in parts]
    return parts


def _remove_download(settings: Settings, path: Path) -> None:
    arr_engine._remove_download(settings, path)


async def start_import(source: str, lib: MediaLibrary) -> None:
    """De import van fase 5 (verplaatsen). Tests vervangen deze functie."""
    from app.media import importer

    await importer.start(source, lib.root_id, lib.owner_id, move=True)


async def _tell_user(session: AsyncSession, row: BookGrab, book: Book | None, state: str) -> None:
    """Een melding in het belletje voor wie de release koos of het boek toevoegde (anders de
    eigenaar van de bibliotheek): klaar of mislukt, met een link naar het boek."""
    lib = await session.get(MediaLibrary, book.library_id) if book is not None else None
    who = row.started_by or (book.added_by if book is not None else None)
    if who is None and lib is not None:
        who = lib.owner_id
    if who is None:
        return
    params: dict[str, Any] = {"release": row.release[:200], "state": state}
    params["where"] = lib.name if lib is not None else ""
    if state == "failed" and row.reason:
        params["reason"] = row.reason
    link = f"/boeken/boek/{book.id}" if book is not None else "/boeken/activiteit"
    await notify.add(session, [who], "download", params, link)


async def fail(session: AsyncSession, row: BookGrab, reason: str, *, retry: bool = True) -> None:
    row.state = "failed"
    row.reason = reason[:200]
    row.updated_at = row.done_at = _now()
    book = await session.get(Book, row.book_id)
    if book is not None and retry:
        book.searched_at = None  # meteen opnieuw zoeken
    await session.commit()
    log.info("boeken: %s mislukt: %s", row.release, reason)
    await _tell_user(session, row, book, "failed")
    await tell(session, [row.book_id])


async def _import(session: AsyncSession, row: BookGrab) -> None:
    book = await session.get(Book, row.book_id)
    lib = await session.get(MediaLibrary, book.library_id) if book is not None else None
    if book is None or lib is None:
        await fail(session, row, "het boek of de bibliotheek is weg", retry=False)
        return
    try:
        await start_import(row.staged or "", lib)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail.get("code") == "media_import_busy":
            return  # er loopt al een import: volgende ronde
        await fail(session, row, f"import: {detail.get('code', exc.status_code)}")
        return
    row.state = "imported"
    row.progress = 1.0
    row.reason = None
    row.updated_at = row.done_at = _now()
    author = await session.get(BookAuthor, book.author_id)
    if author is not None:
        dirs = target_dirs(book, author)
        if not book.path or formats.kind_of(book.path.rsplit("/", 1)[-1]) is not None:
            book.path = "/".join(dirs)[:1000]
        if not author.path:
            author.path = dirs[0][:255]
    await session.commit()
    log.info("boeken: %s geïmporteerd in %s", row.release, lib.name)
    _last_scan.pop(lib.id, None)  # bij de volgende ronde scannen
    await _tell_user(session, row, book, "done")
    await tell(session, [book.id])


async def follow(
    session: AsyncSession, settings: Settings, conf: arr_settings.QBitConf, q: qbit.QBit
) -> None:
    rows = list(await session.scalars(select(BookGrab).where(BookGrab.state.in_(ACTIVE))))
    if not rows:
        return
    found = {
        tag: t for t in await q.torrents(category=conf.category) for tag in t.tags
        if tag.startswith(TAG)
    }  # fmt: skip
    now = _now()
    prefs = await book_settings.load(session)
    for row in rows:
        try:
            await _follow_one(
                session, settings, conf, q, row, found.get(tag_of(row.id)), now, prefs
            )
        except (qbit.QBitError, asyncio.CancelledError):
            raise
        except Exception:  # noqa: BLE001 - één download houdt de rest niet tegen
            log.exception("boeken: %s volgen mislukte", row.release)
            await session.rollback()


async def _follow_one(
    session: AsyncSession,
    settings: Settings,
    conf: arr_settings.QBitConf,
    q: qbit.QBit,
    row: BookGrab,
    torrent: qbit.Torrent | None,
    now: datetime,
    prefs: book_settings.BookSettings,
) -> None:
    if row.state == "importing":
        await _import(session, row)
        return
    if torrent is None:
        if now - (_aware(row.created_at) or now) > timedelta(minutes=10):
            await fail(session, row, "niet meer in qBittorrent")
        return
    if torrent.progress > row.progress:
        row.progress = torrent.progress
        row.updated_at = now
    if torrent.stage == "fout":
        await q.delete([torrent.hash], files=True)
        await fail(session, row, "qBittorrent meldt een fout")
        return
    if torrent.stage != "klaar" and torrent.progress < 1.0:
        last = max(torrent.last_activity, torrent.added_on)
        quiet = now - datetime.fromtimestamp(last, UTC) if last else timedelta(0)
        if torrent.stage in ("vastgelopen", "metadata") and quiet > timedelta(hours=STALL_HOURS):
            await q.delete([torrent.hash], files=True)
            await fail(session, row, f"vastgelopen ({STALL_HOURS} uur niets)")
            return
        await session.commit()
        return
    done = torrent.completion_on
    if done and now - datetime.fromtimestamp(done, UTC) < timedelta(seconds=SETTLE_S):
        await session.commit()
        return
    book = await session.get(Book, row.book_id)
    author = await session.get(BookAuthor, book.author_id) if book is not None else None
    source = arr_engine.local_path(settings, conf, torrent.content_path)
    try:
        if book is None or author is None or source is None or not source.exists():
            staged = None
        else:
            staged = await asyncio.to_thread(stage, settings, row, book, author, source, prefs)
    except OSError as exc:
        row.reason = f"klaarzetten mislukt: {exc.strerror or exc}"[:200]
        row.updated_at = now
        await session.commit()
        log.warning("boeken: %s klaarzetten mislukt: %s", row.release, exc)
        return
    await q.delete([torrent.hash], files=False)
    if source is not None:
        await asyncio.to_thread(_remove_download, settings, source)
    if staged is None:
        what = "e-book" if row.format == "ebook" else "luisterboek"
        await fail(session, row, f"geen {what} in de download")
        return
    row.state = "importing"
    row.reason = None
    row.staged = staged
    row.updated_at = now
    await session.commit()
    await _import(session, row)


async def leftovers(session: AsyncSession, settings: Settings) -> None:
    """Wat de import in de staging liet staan (bv. "in gebruik"), elk uur opnieuw, een dag lang;
    hooguit één per ronde. Lege mappen weg, allemaal: ook die na de map van de nieuwe poging (de
    volgorde is die van de namen, dus willekeurig; eerst stopte de lus daar)."""
    root = staging_dir(settings)
    if not root.is_dir():
        return
    now = _now()
    retried = False
    for grab_dir in sorted(root.iterdir()):
        try:
            grab_id = uuid.UUID(grab_dir.name)
        except ValueError:
            continue
        files = await asyncio.to_thread(_files, grab_dir)
        if not files:
            await asyncio.to_thread(shutil.rmtree, grab_dir, True)
            continue
        if retried:
            continue
        row = await session.get(BookGrab, grab_id)
        if row is None or row.state != "imported":
            continue
        done = _aware(row.done_at) or now
        tried = _aware(row.updated_at) or done
        if now - done > arr_engine.LEFTOVER_GIVE_UP or now - tried < arr_engine.LEFTOVER_RETRY:
            continue
        book = await session.get(Book, row.book_id)
        lib = await session.get(MediaLibrary, book.library_id) if book is not None else None
        if lib is None:
            continue
        retried = True
        try:
            await start_import(row.staged or f"boeken/{row.id}", lib)
        except HTTPException:
            continue  # de import kan nu niet: deze ronde geen nieuwe poging meer
        row.updated_at = now
        await session.commit()


# --- schrijvers vernieuwen en boeken aanvullen ---------------------------------------------------


SETS = re.compile(
    r"(?i)\b(boxed? ?set|box set|collection|omnibus|trilogy|\d+\s*(?:books?|novels?)|"
    r"books?\s*\d+\s*[-–&]\s*\d+|complete works|verzamelde)\b|\s/\s"
)


def keep_work(hit: openlibrary.WorkHit, conf: book_settings.BookSettings) -> bool:
    """Het metadataprofiel van Readarr: zonder jaar, te weinig edities, een andere taal of een
    bundel valt weg."""
    if conf.skip_no_year and hit.year is None:
        return False
    if hit.editions < conf.min_editions:
        return False
    marc = conf.marc()
    if marc and hit.languages and not (set(hit.languages) & marc):
        return False
    return not (conf.skip_sets and SETS.search(hit.title))


def dedupe(hits: list[openlibrary.WorkHit]) -> list[openlibrary.WorkHit]:
    """Open Library heeft soms twee works met dezelfde titel: die met de meeste edities blijft."""
    best: dict[str, openlibrary.WorkHit] = {}
    for h in hits:
        key = formats.squash(h.title)
        if key not in best or h.editions > best[key].editions:
            best[key] = h
    return [h for h in hits if best.get(formats.squash(h.title)) is h]


def book_from_hit(
    hit: openlibrary.WorkHit, author: BookAuthor, *, monitored: bool, by: uuid.UUID | None
) -> Book:
    return Book(
        id=uuid.uuid4(),
        library_id=author.library_id,
        author_id=author.id,
        title=hit.title,
        alt_titles=[],
        year=hit.year,
        ol_key=hit.key,
        isbn=hit.isbn,
        language=_language(hit.languages),
        pages=hit.pages,
        cover_id=hit.cover_id,
        monitored=monitored,
        want=author.want,
        source="openlibrary",
        ids={},
        added_by=by,
    )


def _language(languages: list[str]) -> str | None:
    """De taal van een boek: Nederlands als het er in het Nederlands is, anders de eerste."""
    if not languages:
        return None
    return "dut" if "dut" in languages else languages[0][:8]


async def add_works(
    session: AsyncSession,
    author: BookAuthor,
    hits: list[openlibrary.WorkHit],
    conf: book_settings.BookSettings,
    *,
    monitored: bool,
    by: uuid.UUID | None = None,
) -> list[Book]:
    """De boeken van Open Library die nog niet in de bibliotheek staan (op sleutel of titel)."""
    existing = list(await session.scalars(select(Book).where(Book.library_id == author.library_id)))
    keys = {b.ol_key for b in existing if b.ol_key}
    titles = {
        formats.squash(b.title) for b in existing if b.author_id == author.id
    } | {formats.squash(t) for b in existing if b.author_id == author.id
         for t in (b.alt_titles or []) if isinstance(t, str)}  # fmt: skip
    added = []
    for hit in dedupe([h for h in hits if keep_work(h, conf)])[:MAX_NEW_BOOKS]:
        if hit.key in keys or formats.squash(hit.title) in titles:
            continue
        book = book_from_hit(hit, author, monitored=monitored, by=by)
        session.add(book)
        keys.add(hit.key)
        titles.add(formats.squash(hit.title))
        added.append(book)
    return added


async def refresh_author(
    session: AsyncSession, http: httpx.AsyncClient, author: BookAuthor
) -> list[Book]:
    """Gegevens en nieuwe boeken van Open Library; geeft de nieuwe boeken."""
    conf = await book_settings.load(session)
    info = await openlibrary.author(http, author.ol_key or "")
    if info is not None:
        author.bio = info.bio or author.bio
        if info.photo_id and info.photo_id != author.photo_id:
            author.photo_id = info.photo_id
            author.photo = None
    hits = await openlibrary.works_of(http, author.ol_key or "")
    added = await add_works(
        session, author, hits, conf, monitored=author.monitor_new == "all" and author.monitored
    )
    author.refreshed_at = _now()
    await session.commit()
    return added


async def enrich(session: AsyncSession, http: httpx.AsyncClient, book: Book) -> None:
    """Een boek zonder gegevens van Open Library: zoeken op titel en schrijver, of (met een
    sleutel) de beschrijving en de reeks ophalen. Wat er al staat, blijft."""
    author = await session.get(BookAuthor, book.author_id)
    if book.ol_key is None and author is not None:
        hits = await openlibrary.search_books(
            http, formats.clean_title(book.title), limit=5, author=author.name
        )
        hit = next(
            (h for h in hits if formats.squash(formats.clean_title(h.title))
             == formats.squash(formats.clean_title(book.title))),
            None,
        )  # fmt: skip
        taken = (
            await session.scalar(
                select(Book.id).where(Book.library_id == book.library_id, Book.ol_key == hit.key)
            )
            if hit is not None
            else None
        )
        if hit is not None and taken is None:
            book.ol_key = hit.key
            book.year = book.year or hit.year
            book.isbn = book.isbn or hit.isbn
            book.pages = book.pages or hit.pages
            book.language = book.language or _language(hit.languages)
            if book.cover_id is None and book.cover is None:
                book.cover_id = hit.cover_id
            if author.ol_key is None and hit.authors:
                key = hit.authors[0][0]
                clash = await session.scalar(
                    select(BookAuthor.id).where(
                        BookAuthor.library_id == author.library_id, BookAuthor.ol_key == key
                    )
                )
                same = formats.squash(hit.authors[0][1]) == formats.squash(author.name)
                if clash is None and same and not NO_AUTHOR.match(author.name.strip()):
                    author.ol_key = key
    if book.ol_key is not None and (book.description is None or book.series is None):
        work = await openlibrary.work(http, book.ol_key)
        if work is not None:
            book.description = book.description or work.description
            book.series = book.series or work.series
            book.series_pos = book.series_pos or work.series_pos
            if book.cover_id is None and book.cover is None:
                book.cover_id = work.cover_id
            book.year = book.year or work.year
    book.enriched_at = _now()
    await session.commit()


async def metadata_round(session: AsyncSession) -> None:
    """Stap 3 en 4: een paar schrijvers vernieuwen, een paar boeken aanvullen."""
    now = _now()
    authors = list(
        await session.scalars(
            select(BookAuthor)
            .where(BookAuthor.ol_key.is_not(None))
            .where(
                or_(
                    BookAuthor.refreshed_at.is_(None),
                    BookAuthor.refreshed_at < now - timedelta(hours=REFRESH_HOURS),
                )
            )
            .order_by(BookAuthor.refreshed_at.is_not(None), BookAuthor.refreshed_at)
            .limit(REFRESH_PER_ROUND)
        )
    )
    books = list(
        await session.scalars(
            select(Book).where(Book.enriched_at.is_(None)).order_by(Book.created_at)
            .limit(ENRICH_PER_ROUND)
        )
    )  # fmt: skip
    if not authors and not books:
        return
    changed: list[uuid.UUID] = []
    async with openlibrary.client() as http:
        for author in authors:
            try:
                added = await refresh_author(session, http, author)
                changed += [b.id for b in added]
            except openlibrary.OpenLibraryError as exc:
                log.info("boeken: %s vernieuwen: %s", author.name, exc)
                return  # Open Library is weg: volgende ronde
        for book in books:
            try:
                await enrich(session, http, book)
                changed.append(book.id)
            except openlibrary.OpenLibraryError as exc:
                log.info("boeken: %s aanvullen: %s", book.title, exc)
                return
    if changed:
        await tell(session, changed)


async def covers_round(session: AsyncSession, settings: Settings) -> None:
    """De hoezen en foto's die nog opgehaald moeten worden (hooguit COVERS_PER_ROUND)."""
    books = list(
        await session.scalars(
            select(Book)
            .where(Book.cover.is_(None))
            .where(or_(Book.cover_id.is_not(None), Book.cover_url.is_not(None)))
            .limit(COVERS_PER_ROUND)
        )
    )
    authors = list(
        await session.scalars(
            select(BookAuthor)
            .where(BookAuthor.photo.is_(None), BookAuthor.photo_id.is_not(None))
            .limit(max(0, COVERS_PER_ROUND - len(books)))
        )
    )
    if not books and not authors:
        return
    addresses = [
        openlibrary.cover_url(b.cover_id) if b.cover_id else str(b.cover_url) for b in books
    ] + [openlibrary.photo_url(a.photo_id or 0) for a in authors]
    try:
        shas = await covers.fetch(settings, addresses)
    except covers.Unavailable as exc:
        log.info("boeken: hoezen ophalen: %s", exc)
        return
    for book, sha in zip(books, shas[: len(books)], strict=True):
        if sha:
            book.cover = sha
        elif book.cover_id and book.cover_url and covers.allowed(book.cover_url):
            book.cover_id = None  # niet bij Open Library: dan die van elders
        else:
            book.cover_id = None
            book.cover_url = None
    for author, sha in zip(authors, shas[len(books) :], strict=True):
        if sha:
            author.photo = sha
        else:
            author.photo_id = None
    await session.commit()
    await tell(session, [b.id for b in books])


async def scan_round(session: AsyncSession, settings: Settings) -> None:
    """Stap 5: elke bibliotheek Boeken eens per SCAN_MINUTES."""
    mono = time.monotonic()
    libs = list(await session.scalars(select(MediaLibrary).where(MediaLibrary.kind == "books")))
    for lib in libs:
        last = _last_scan.get(lib.id)
        if last is not None and mono - last < SCAN_MINUTES * 60:
            continue
        _last_scan[lib.id] = mono
        result = await library.sync(session, lib)
        if result.new_books:
            log.info("boeken: %s: %d nieuwe boeken op schijf", lib.name, result.new_books)
            await tell(session)


async def clean_round(session: AsyncSession, settings: Settings) -> None:
    """Eens per dag: hoezen zonder boek of schrijver weg."""
    if time.time() - _last_clean[0] < CLEAN_EVERY_S:
        return
    _last_clean[0] = time.time()
    used = set(await session.scalars(select(Book.cover).where(Book.cover.is_not(None))))
    used |= set(
        await session.scalars(select(BookAuthor.photo).where(BookAuthor.photo.is_not(None)))
    )
    await asyncio.to_thread(covers.cleanup, settings, used, time.time() - 3600)


async def tick(settings: Settings) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session, http_client() as client:
        qconf = await arr_settings.load_qbit(session, settings)
        pconf = await arr_settings.load_prowlarr(session, settings)
        sources = await extras(session)
        q = qbit.QBit(client, qconf.url, qconf.username, qconf.password) if qconf else None
        steps: list[tuple[str, Any]] = []
        if q is not None and qconf is not None:
            steps.append(("volgen", lambda: follow(session, settings, qconf, q)))
        steps.append(("restanten", lambda: leftovers(session, settings)))
        steps.append(("scannen", lambda: scan_round(session, settings)))
        if q is not None and qconf is not None and (pconf is not None or sources):
            steps.append(
                ("zoeken", lambda: search_round(session, client, pconf, sources, q, qconf))
            )
        steps.append(("gegevens", lambda: metadata_round(session)))
        steps.append(("hoezen", lambda: covers_round(session, settings)))
        steps.append(("opruimen", lambda: clean_round(session, settings)))
        for name, step in steps:
            try:
                await step()
            except asyncio.CancelledError:
                raise
            except (qbit.QBitError, prowlarr.ProwlarrError) as exc:
                log.warning("boeken: %s: %s", name, exc)
                await session.rollback()
            except Exception:  # noqa: BLE001 - de volgende stap en ronde gaan door
                log.exception("boeken: %s mislukte", name)
                await session.rollback()


async def loop(settings: Settings) -> None:
    """De taak van de plugin (app/plugins/catalog.py): elke minuut een ronde, op één node."""
    from app import singleton

    while True:
        try:
            async with singleton.once(settings, "boeken") as mine:
                if mine:
                    await tick(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - bv. de database even weg: de volgende ronde opnieuw
            log.exception("boeken: geen ronde")
        await asyncio.sleep(INTERVAL_S)
