"""De ronde van Boeken (elke minuut, in het cluster op één node): wat Readarr op de achtergrond
doet.

1. **Downloads volgen.** Torrents: de categorie van het platform in qBittorrent met de tag
   `boek-<id van de grab>`. Usenet (13-12): de download `boek-<id>` in SABnzbd of NZBGet
   (`usenet`). Klaar (en `SETTLE_S` rustig): de boekbestanden met een harde link in
   `<data>/import/boeken/<grab>/<Schrijver>/<Titel (Jaar)>/`, de download weg (niet seeden, zoals
   de keten van films), en de import van fase 5 (verplaatsen) naar de map van de bibliotheek. Een
   e-book: het beste bestand (het eerste formaat uit de instellingen; bij een pakket het bestand
   dat bij de titel past), met de naam uit het sjabloon ("Titel - Schrijver.epub"). Een
   luisterboek: alle audiobestanden met hun submappen (CD1, …) en een hoes. Vast (fout, weg,
   `STALL_HOURS` niets): weg met de bestanden, op de zwarte lijst van het boek, en meteen opnieuw
   zoeken.
2. **RSS** (13-12): elke `RSS_MINUTES` de nieuwste releases (boeken en luisterboeken) bij
   Prowlarr, vergeleken met alles wat gevolgd wordt en ontbreekt (of beter kan).
3. **Zoeken.** Een gevolgd boek (en een gevolgde schrijver) dat een formaat mist (of een slechter
   formaat heeft dan "verbeteren tot", als upgraden aan staat), zonder lopende grab in dat
   formaat, al verschenen, hooguit eens per `SEARCH_HOURS`: bij Prowlarr (en de zoekbronnen van
   plugins, zoals The Pirate Bay) in de categorie boeken of luisterboeken, op "schrijver titel"
   en zo nodig alleen de titel. De keuze is die van `formats.choose`. Hooguit `SEARCH_PER_ROUND`
   boeken per ronde.
4. **Upgrades opruimen.** Een binnengekomen beter formaat: de slechtere bestanden van die soort
   naar de prullenbak, zodra het nieuwe bestand in de bibliotheek staat.
5. **Vernieuwen.** Een schrijver van Open Library eens per `REFRESH_HOURS`: nieuwe boeken erbij
   (gevolgd als `monitor_new` "all" is; een weggehaald boek staat op de lijst `skip`), de bio en
   de foto bij.
6. **Aanvullen.** Een boek zonder gegevens van Open Library (bv. uit Readarr of lokaal): zoeken
   op titel en schrijver; de hoes, het jaar, het ISBN, de beschrijving. Daarna de hoezen en
   foto's ophalen en omzetten (`covers`).
7. **Lijsten** (13-12, `lists`): Goodreads-planken, Open Library-lijsten, eens per 12 uur.
8. **Scannen.** Elke bibliotheek Boeken eens per `SCAN_MINUTES` (`library.sync`).

Zonder downloader (qBittorrent of usenet) geen 1, 2 en 3; zonder Prowlarr en zoekbronnen geen 2
en 3. Een fout in een stap houdt de rest niet tegen; de log noemt nooit een sleutel of
wachtwoord. Wat elke stap het laatst deed, staat in `status` (de pagina Instellingen toont het).
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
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
from app.boeken import covers, formats, library, naming, openlibrary, usenet
from app.boeken import settings as book_settings
from app.config import Settings
from app.db import get_engine
from app.models import Book, BookAuthor, BookGrab, BookRead, MediaLibrary, Setting, User

log = logging.getLogger("platform.boeken")

INTERVAL_S = 60
SEARCH_HOURS = 12
SEARCH_PER_ROUND = 3
RSS_MINUTES = 15
RSS_GRABS = 10  # hooguit zoveel releases per RSS-beurt
STALL_HOURS = 6
SETTLE_S = arr_engine.SETTLE_S
REFRESH_HOURS = 24
REFRESH_PER_ROUND = 2
ENRICH_PER_ROUND = 5
COVERS_PER_ROUND = 20
SCAN_MINUTES = 10
CLEAN_EVERY_S = 24 * 3600
TAG = "boek-"
NZB = "nzb:"  # het begin van de guid van een usenet-release
ACTIVE = ("downloading", "importing")
MAX_NEW_BOOKS = 500  # per schrijver
MAX_SKIP = 2000  # uitgesloten boeken per schrijver
IMPORTED_DAYS = 7  # zo lang telt een import als "binnen", ook als de scan het boek niet ziet
NEWS_YEARS = 1  # een nieuw boek voor een melding: van dit of vorig jaar (of nog zonder jaar)
NEWS_READERS = 20  # hooguit zoveel lezers (Mijn boeken) krijgen die melding
UPGRADE = "upgrade"  # reason van een grab die een slechter formaat vervangt
REPLACED = "replaced"  # … en waarvan de oude bestanden weg zijn
# Geen echte schrijver: niet aan Open Library koppelen (anders honderden boeken erbij)
NO_AUTHOR = re.compile(r"(?i)^(various|unknown|anonymous|diverse[n]?|onbekend|anoniem|div\.?)$")

_last_scan: dict[uuid.UUID, float] = {}
_last_clean = [0.0]
_last_rss = [0.0]
# Wat de stappen het laatst deden (voor de pagina Instellingen; in het geheugen van deze node)
status: dict[str, dict[str, Any]] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def note(step: str, ok: bool, **extra: Any) -> None:
    """Onthoud hoe een stap ging (geen sleutels of adressen: alleen een vaste reden)."""
    status[step] = {"ok": ok, "at": _now().isoformat(), **extra}


STATUS_SETTING = "boeken_status"
STATUS_EVERY_S = 600
_saved_status: list[Any] = ["", 0.0]


async def save_status(session: AsyncSession) -> None:
    """De stand in de tabel setting (rij `boeken_status`): de ronde draait op één node, de
    pagina Status kan op een andere komen. Alleen als er iets veranderde (zonder de tijden), of
    elke `STATUS_EVERY_S`."""
    shape = json.dumps({k: {x: y for x, y in v.items() if x != "at"} for k, v in status.items()},
                       sort_keys=True, default=str)  # fmt: skip
    mono = time.monotonic()
    if shape == _saved_status[0] and mono - _saved_status[1] < STATUS_EVERY_S:
        return
    row = await session.get(Setting, STATUS_SETTING)
    value = json.loads(json.dumps(status, default=str))
    if row is None:
        session.add(Setting(key=STATUS_SETTING, value=value))
    else:
        row.value = value
    await session.commit()
    _saved_status[0], _saved_status[1] = shape, mono


async def load_status(session: AsyncSession) -> dict[str, dict[str, Any]]:
    row = await session.get(Setting, STATUS_SETTING)
    saved = row.value if row is not None and isinstance(row.value, dict) else {}
    out = {k: v for k, v in saved.items() if isinstance(v, dict)}
    for k, v in status.items():  # wat deze node zelf weet, als het nieuwer is
        if str(v.get("at", "")) >= str(out.get(k, {}).get("at", "")):
            out[k] = v
    return out


def tag_of(grab_id: uuid.UUID) -> str:
    return f"{TAG}{grab_id}"


def guid_of(hit: torrents.Hit) -> str:
    """Een vaste sleutel van een release (de zwarte lijst), zonder het adres zelf te bewaren: in
    een downloadadres van Prowlarr staat de API-sleutel. Een NZB begint met "nzb:"."""
    source = hit.magnet_url if hit.magnet else (hit.link or hit.magnet_url or hit.title)
    digest = hashlib.sha256(f"{hit.indexer}|{source}".encode()).hexdigest()[:40]
    return f"{NZB}{digest}" if hit.protocol == "usenet" else digest


def is_usenet(row: BookGrab) -> bool:
    return (row.guid or "").startswith(NZB)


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


@dataclass
class Clients:
    """De downloaders die ingesteld zijn: qBittorrent (torrents) en/of usenet."""

    q: qbit.QBit | None = None
    qconf: arr_settings.QBitConf | None = None
    nzb: usenet.Sab | usenet.NzbGet | None = None
    uconf: usenet.UsenetConf | None = None

    @property
    def any(self) -> bool:
        return self.q is not None or self.nzb is not None

    @property
    def protocols(self) -> tuple[str, ...]:
        out = []
        if self.q is not None:
            out.append("torrent")
        if self.nzb is not None:
            out.append("usenet")
        return tuple(out)


async def clients(
    session: AsyncSession, settings: Settings, http: httpx.AsyncClient, nzb_http=None
) -> Clients:
    qconf = await arr_settings.load_qbit(session, settings)
    uconf = await usenet.load(session, settings)
    return Clients(
        q=qbit.QBit(http, qconf.url, qconf.username, qconf.password) if qconf else None,
        qconf=qconf,
        nzb=usenet.downloader(nzb_http or http, uconf) if uconf else None,
        uconf=uconf,
    )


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


def candidate(hit: torrents.Hit) -> formats.Candidate:
    return formats.Candidate(
        guid_of(hit), hit.title, hit.size, hit.seeders, hit.categories, hit.protocol == "usenet"
    )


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
    better_than: int | None = None,
    protocols: tuple[str, ...] = ("torrent",),
) -> tuple[list[torrents.Hit], list[formats.Verdict]]:
    """Zoek één boek in één formaat: alle resultaten (ontdubbeld) en de oordelen, de beste
    eerst. Stopt na de eerste zoekopdracht met een goede release (behalve all_queries)."""
    want = want_of(book, author, fmt)
    hits: list[torrents.Hit] = []
    seen: set[str] = set()
    verdicts: list[formats.Verdict] = []
    use = sources if "torrent" in protocols else []
    for query in queries(book, author):
        found = await torrents.search(client, conf, query, kind_of(fmt), [], use, protocols)
        for hit in found:
            guid = guid_of(hit)
            if guid in seen:
                continue
            seen.add(guid)
            hits.append(hit)
        best, verdicts = formats.choose(
            want, [candidate(h) for h in hits], prefs, blocked, better_than
        )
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
    q: qbit.QBit | Clients | None,
    conf: arr_settings.QBitConf | None,
    book: Book,
    fmt: str,
    hit: torrents.Hit,
    verdict: formats.Verdict | None,
    started_by: uuid.UUID | None = None,
    *,
    upgrade: bool = False,
) -> BookGrab:
    """Een release naar de downloader: een torrent naar qBittorrent, een NZB naar SABnzbd of
    NZBGet. q mag de Clients zijn (dan kiest het protocol van de release)."""
    box = q if isinstance(q, Clients) else Clients(q=q, qconf=conf)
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
        reason=UPGRADE if upgrade else None,
        started_by=started_by,
    )
    if hit.protocol == "usenet":
        if box.nzb is None or not hit.link:
            raise usenet.UsenetError("geen usenet-downloader ingesteld")
        await box.nzb.add(hit.link, usenet.name_of(row.id))
    else:
        if box.q is None or box.qconf is None:
            raise qbit.QBitError("qBittorrent is niet ingesteld")
        await box.q.ensure_category(box.qconf.category, box.qconf.save_path)
        if hit.torrent_file is not None:
            await box.q.add(
                torrent_file=hit.torrent_file, tag=tag_of(row.id), category=box.qconf.category
            )
        else:
            target = hit.magnet_url if hit.magnet else hit.link or hit.magnet_url
            await box.q.add(target, tag=tag_of(row.id), category=box.qconf.category)
    session.add(row)
    book.searched_at = _now()
    await session.commit()
    log.info("boeken: %s gekozen voor %s (%s)", row.release, book.title, row.quality)
    return row


def released(book: Book, today: date) -> bool:
    if book.release_date is not None:
        return book.release_date <= today
    return book.year is None or book.year <= today.year


def secondary(pos: str | None) -> bool:
    """Een tussendeel van een reeks ("1.5", "0", "1-3"): het metadataprofiel van Readarr."""
    if not pos:
        return False
    pos = pos.strip()
    return bool(re.fullmatch(r"0+|\d+[.,]\d+|\d+\s*[-–]\s*\d+", pos))


@dataclass
class Gap:
    """Wat een boek zoekt: een formaat dat ontbreekt (better_than None) of een beter formaat
    dan de plek in de volgorde van wat er nu staat (upgrade)."""

    format: str
    better_than: int | None = None


async def busy_of(
    session: AsyncSession, book_ids: list[uuid.UUID], now: datetime
) -> set[tuple[uuid.UUID, str]]:
    """Bezig, of net binnen (tot de scan het bestand ziet; daarna mag een verdwenen boek
    opnieuw)."""
    if not book_ids:
        return set()
    out: set[tuple[uuid.UUID, str]] = set()
    for i in range(0, len(book_ids), 500):
        out |= {
            (g.book_id, g.format)
            for g in await session.scalars(
                select(BookGrab).where(
                    BookGrab.book_id.in_(book_ids[i : i + 500]),
                    or_(
                        BookGrab.state.in_(ACTIVE),
                        (BookGrab.state == "imported")
                        & (BookGrab.done_at > now - timedelta(days=IMPORTED_DAYS)),
                    ),
                )
            )
        }
    return out


def gaps_of(
    book: Book,
    present: library.Present | None,
    conf: book_settings.BookSettings,
    busy: set[tuple[uuid.UUID, str]],
) -> list[Gap]:
    out = [Gap(f) for f in library.missing(book, present) if (book.id, f) not in busy]
    for kind, place in library.upgrades(book, present, conf).items():
        if (book.id, kind) not in busy:
            out.append(Gap(kind, place))
    return out


async def due(
    session: AsyncSession, now: datetime, *, every: bool = False
) -> list[tuple[Book, BookAuthor, list[Gap]]]:
    """De gevolgde boeken die nu gezocht mogen worden, met wat ze zoeken (de oudste zoekbeurt
    eerst, nooit gezocht vooraan). every: alle gevolgde boeken die iets zoeken, ook als ze net
    gezocht zijn (RSS)."""
    conf = await book_settings.load(session)
    query = (
        select(Book, BookAuthor)
        .join(BookAuthor, BookAuthor.id == Book.author_id)
        .where(Book.monitored.is_(True), BookAuthor.monitored.is_(True))
    )
    if not every:
        query = (
            query.where(
                or_(
                    Book.searched_at.is_(None),
                    Book.searched_at < now - timedelta(hours=SEARCH_HOURS),
                )
            )
            .order_by(Book.searched_at.is_not(None), Book.searched_at, Book.created_at)
            .limit(200)
        )
    rows = await session.execute(query)
    candidates = [(b, a) for b, a in rows.all() if released(b, now.date())]
    if conf.skip_secondary:
        candidates = [(b, a) for b, a in candidates if not secondary(b.series_pos)]
    if not candidates:
        return []
    busy = await busy_of(session, [b.id for b, _ in candidates], now)
    present = await _presence_for(session, {b.library_id for b, _ in candidates})
    out = []
    for book, author in candidates:
        gaps = gaps_of(book, present.get(book.id), conf, busy)
        if gaps:
            out.append((book, author, gaps))
        elif book.searched_at is None and not every:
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
    q: qbit.QBit | Clients,
    qconf: arr_settings.QBitConf | None = None,
) -> int:
    """Stap 3; geeft het aantal gekozen releases."""
    box = q if isinstance(q, Clients) else Clients(q=q, qconf=qconf)
    now = _now()
    prefs = (await book_settings.load(session)).prefs()
    todo = await due(session, now)
    await session.commit()
    chosen = 0
    for book, author, gaps in todo[:SEARCH_PER_ROUND]:
        blocked = await blocked_of(session, book.id)
        try:
            for gap in gaps:
                hits, verdicts = await releases(
                    client, pconf, sources, book, author, gap.format, prefs, blocked,
                    better_than=gap.better_than, protocols=box.protocols,
                )  # fmt: skip
                best = next((v for v in verdicts if v.ok), None)
                if best is None:
                    continue
                hit = hits[verdicts.index(best)]
                await grab(
                    session, box, None, book, gap.format, hit, best,
                    upgrade=gap.better_than is not None,
                )  # fmt: skip
                chosen += 1
        except prowlarr.ProwlarrError as exc:
            # Elke zoekbron is weg: dit boek over een uur opnieuw (niet elke minuut), de rest
            # van de ronde wacht op de volgende
            log.info("boeken: zoeken naar %s mislukt: %s", book.title, exc)
            note("search", False, reason=str(exc)[:120])
            book.searched_at = _now() - timedelta(hours=SEARCH_HOURS - 1)
            await session.commit()
            break
        except (qbit.QBitError, usenet.UsenetError) as exc:
            log.info("boeken: downloaden van %s mislukt: %s", book.title, exc)
            note("download", False, reason=str(exc)[:120])
            await session.commit()
            break
        book.searched_at = _now()
        await session.commit()
    if todo:
        note("search", True, books=min(len(todo), SEARCH_PER_ROUND), chosen=chosen)
    if chosen:
        await tell(session)
    return chosen


# --- RSS ----------------------------------------------------------------------------------------


def title_keys(book: Book) -> set[str]:
    """Waarop een release snel voorgeselecteerd wordt (fits beslist daarna)."""
    out = set()
    for t in [book.title, *(book.alt_titles or [])]:
        if isinstance(t, str):
            k = formats.squash(formats.clean_title(t))
            if len(k) >= 3:
                out.add(k)
    return out


async def rss_round(
    session: AsyncSession,
    client: httpx.AsyncClient,
    pconf: arr_settings.ProwlarrConf,
    box: Clients,
    *,
    force: bool = False,
) -> int:
    """Stap 2: de nieuwste releases (lege zoekterm bij Prowlarr) tegen alles wat gezocht wordt.
    Geeft het aantal gekozen releases."""
    conf = await book_settings.load(session)
    if not conf.rss and not force:
        return 0
    mono = time.monotonic()
    if not force and mono - _last_rss[0] < RSS_MINUTES * 60:
        return 0
    _last_rss[0] = mono
    now = _now()
    todo = await due(session, now, every=True)
    await session.commit()
    if not todo:
        note("rss", True, releases=0, chosen=0)
        return 0
    kinds = {"book"} | (
        {"audiobook"} if any(g.format == "audiobook" for *_, gs in todo for g in gs) else set()
    )
    hits: list[torrents.Hit] = []
    for kind in sorted(kinds):
        try:
            hits += await torrents.search(client, pconf, "", kind, [], [], box.protocols)
        except prowlarr.ProwlarrError as exc:
            note("rss", False, reason=str(exc)[:120])
            log.info("boeken: RSS bij Prowlarr: %s", exc)
            return 0
    prefs = conf.prefs()
    index: list[tuple[Book, BookAuthor, list[Gap], set[str]]] = [
        (b, a, gaps, title_keys(b)) for b, a, gaps in todo
    ]
    best: dict[tuple[uuid.UUID, str], tuple[formats.Verdict, torrents.Hit, Gap]] = {}
    blocked_cache: dict[uuid.UUID, set[str]] = {}
    for hit in hits:
        name = formats.squash(hit.title)
        for book, author, gaps, keys in index:
            if not any(k in name for k in keys):
                continue
            if book.id not in blocked_cache:
                blocked_cache[book.id] = await blocked_of(session, book.id)
            for gap in gaps:
                verdict = formats.judge(
                    want_of(book, author, gap.format), candidate(hit), prefs,
                    blocked_cache[book.id], gap.better_than,
                )  # fmt: skip
                if not verdict.ok:
                    continue
                key = (book.id, gap.format)
                if key not in best or verdict.score > best[key][0].score:
                    best[key] = (verdict, hit, gap)
    chosen = 0
    books = {b.id: b for b, *_ in todo}
    for (book_id, fmt), (verdict, hit, gap) in list(best.items())[:RSS_GRABS]:
        try:
            await grab(
                session, box, None, books[book_id], fmt, hit, verdict,
                upgrade=gap.better_than is not None,
            )  # fmt: skip
            chosen += 1
        except (qbit.QBitError, usenet.UsenetError) as exc:
            log.info("boeken: RSS-release naar de downloader mislukt: %s", exc)
            note("download", False, reason=str(exc)[:120])
            break
    note("rss", True, releases=len(hits), chosen=chosen)
    if chosen:
        await tell(session)
    return chosen


# --- klaarzetten en importeren -------------------------------------------------------------------


def _safe(name: str) -> str:
    return naming.safe(name)


def target_dirs(
    book: Book, author: BookAuthor, conf: book_settings.BookSettings | None = None
) -> list[str]:
    """De mappen onder de hoofdmap waar het boek komt: die van het boek als het er al staat (een
    tweede formaat komt ernaast), anders volgens de sjablonen (`Schrijver/Titel (Jaar)`)."""
    conf = conf or book_settings.BookSettings()
    if book.path and "/" in book.path:
        parts = [p for p in book.path.split("/") if p]
        last = parts[-1]
        if formats.kind_of(last) is None:  # een map, geen los bestand
            return [_safe(p) for p in parts]
        return [_safe(p) for p in parts[:-1]] + [naming.book_dir(book, author, conf)]
    return [
        _safe(author.path) if author.path else naming.author_dir(author, conf),
        naming.book_dir(book, author, conf),
    ]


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
    target = top.joinpath(*target_dirs(book, author, conf))
    want = want_of(book, author, grab_row.format)
    if grab_row.format == "ebook":
        best = pick_ebook(files, want, conf.ebook_formats)
        if best is None:
            return None
        target.mkdir(parents=True, exist_ok=True)
        ext = formats.ext_of(best.name)
        name = f"{naming.file_stem(book, author, conf)}.{ext}" if conf.rename else best.name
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


def _remove_usenet(settings: Settings, path: Path) -> None:
    """Een usenet-download weg uit de gedeelde map (nooit iets daarbuiten)."""
    root = usenet.staging_root(settings).resolve()
    if path.is_symlink():
        path.unlink(missing_ok=True)
        return
    try:
        path.resolve().relative_to(root)
    except ValueError:
        return
    if path.resolve() == root:
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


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
    row.reason = UPGRADE if row.reason == UPGRADE else None
    row.updated_at = row.done_at = _now()
    author = await session.get(BookAuthor, book.author_id)
    if author is not None:
        conf = await book_settings.load(session)
        dirs = target_dirs(book, author, conf)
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
    session: AsyncSession, settings: Settings, conf: arr_settings.QBitConf | None, q
) -> None:
    """Stap 1. q: qBittorrent (en conf zijn instellingen), of de Clients."""
    box = q if isinstance(q, Clients) else Clients(q=q, qconf=conf)
    rows = list(await session.scalars(select(BookGrab).where(BookGrab.state.in_(ACTIVE))))
    if not rows:
        return
    torrents_of: dict[str, qbit.Torrent] = {}
    if box.q is not None and box.qconf is not None and any(not is_usenet(r) for r in rows):
        torrents_of = {
            tag: t for t in await box.q.torrents(category=box.qconf.category) for tag in t.tags
            if tag.startswith(TAG)
        }  # fmt: skip
    jobs: dict[str, usenet.Job] | None = None
    if box.nzb is not None and any(is_usenet(r) for r in rows):
        try:
            jobs = {j.name: j for j in await box.nzb.jobs() if j.name.startswith(usenet.PREFIX)}
        except usenet.UsenetError as exc:
            note("usenet", False, reason=str(exc)[:120])
            jobs = None
    now = _now()
    prefs = await book_settings.load(session)
    for row in rows:
        try:
            if is_usenet(row):
                if row.state == "importing":
                    await _import(session, row)
                elif jobs is not None and box.nzb is not None and box.uconf is not None:
                    await _follow_nzb(session, settings, box, row, jobs, now, prefs)
                continue
            if box.q is None or box.qconf is None:
                if row.state == "importing":
                    await _import(session, row)
                continue
            await _follow_one(
                session, settings, box.qconf, box.q, row, torrents_of.get(tag_of(row.id)), now,
                prefs,
            )  # fmt: skip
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
    source = arr_engine.local_path(settings, conf, torrent.content_path)
    staged = await _stage_row(session, settings, row, source, now, prefs)
    if staged is False:
        return
    await q.delete([torrent.hash], files=False)
    if source is not None:
        await asyncio.to_thread(_remove_download, settings, source)
    await _staged(session, row, staged, now)


async def _stage_row(
    session: AsyncSession,
    settings: Settings,
    row: BookGrab,
    source: Path | None,
    now: datetime,
    prefs: book_settings.BookSettings,
) -> str | None | bool:
    """Klaarzetten; False als het (nu) niet lukt (de reden staat op de rij, de volgende ronde
    probeert het opnieuw)."""
    book = await session.get(Book, row.book_id)
    author = await session.get(BookAuthor, book.author_id) if book is not None else None
    try:
        if book is None or author is None or source is None:
            return None
        if not await asyncio.to_thread(source.exists):
            return None
        return await asyncio.to_thread(stage, settings, row, book, author, source, prefs)
    except OSError as exc:
        row.reason = f"klaarzetten mislukt: {exc.strerror or exc}"[:200]
        row.updated_at = now
        await session.commit()
        log.warning("boeken: %s klaarzetten mislukt: %s", row.release, exc)
        return False


async def _staged(session: AsyncSession, row: BookGrab, staged: str | None, now: datetime) -> None:
    if staged is None:
        what = "e-book" if row.format == "ebook" else "luisterboek"
        await fail(session, row, f"geen {what} in de download")
        return
    row.state = "importing"
    row.reason = UPGRADE if row.reason == UPGRADE else None
    row.staged = staged
    row.updated_at = now
    await session.commit()
    await _import(session, row)


async def _follow_nzb(
    session: AsyncSession,
    settings: Settings,
    box: Clients,
    row: BookGrab,
    jobs: dict[str, usenet.Job],
    now: datetime,
    prefs: book_settings.BookSettings,
) -> None:
    assert box.nzb is not None and box.uconf is not None
    job = jobs.get(usenet.name_of(row.id))
    if job is None:
        if now - (_aware(row.created_at) or now) > timedelta(minutes=10):
            await fail(session, row, "niet meer bij de downloader")
        return
    if job.state == "failed":
        await box.nzb.remove(job, files=True)
        await fail(session, row, f"de downloader meldt: {job.reason or 'mislukt'}")
        return
    if job.state != "done":
        if job.progress > row.progress:
            row.progress = job.progress
            row.updated_at = now
        elif now - (_aware(row.updated_at) or now) > timedelta(hours=STALL_HOURS):
            await box.nzb.remove(job, files=True)
            await fail(session, row, f"vastgelopen ({STALL_HOURS} uur niets)")
            return
        await session.commit()
        return
    source = usenet.local_path(settings, box.uconf, job.path)
    if source is None or not await asyncio.to_thread(source.exists):
        row.reason = "de map van de downloader is niet te zien (zie Instellingen → Usenet)"
        row.updated_at = now
        await session.commit()
        if now - (_aware(row.created_at) or now) > timedelta(days=1):
            await fail(session, row, "de map van de downloader is niet te zien")
        return
    staged = await _stage_row(session, settings, row, source, now, prefs)
    if staged is False:
        return
    await box.nzb.remove(job, files=False)
    await asyncio.to_thread(_remove_usenet, settings, source)
    await _staged(session, row, staged, now)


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


async def upgrade_round(session: AsyncSession, settings: Settings) -> None:
    """Stap 4: een binnengekomen beter formaat vervangt het slechtere. Pas als het nieuwe bestand
    in de bibliotheek staat; de oude bestanden van die soort met een slechter formaat gaan naar
    de prullenbak (terug te halen)."""
    from app.boeken import manage

    rows = list(
        await session.scalars(
            select(BookGrab).where(BookGrab.state == "imported", BookGrab.reason == UPGRADE)
        )
    )
    if not rows:
        return
    conf = await book_settings.load(session)
    now = _now()
    for row in rows:
        book = await session.get(Book, row.book_id)
        if book is None:
            row.reason = None
            continue
        order = conf.order(row.format)
        new_rank = formats.rank(row.quality, order)
        present = (await _presence_for(session, {book.library_id})).get(book.id)
        files = [f for f in (present.files if present else []) if f.kind == row.format]
        if not any(formats.rank(f.format, order) <= new_rank for f in files):
            if now - (_aware(row.done_at) or now) > timedelta(days=IMPORTED_DAYS):
                row.reason = None  # het nieuwe bestand kwam nooit: niets weggooien
            continue
        worse = [f for f in files if formats.rank(f.format, order) > new_rank]
        if worse:
            lib = await session.get(MediaLibrary, book.library_id)
            if lib is not None:
                await manage.trash_nodes(session, lib, [f.id for f in worse])
        row.reason = REPLACED
        await session.commit()
        await tell(session, [book.id])


# --- schrijvers vernieuwen en boeken aanvullen ---------------------------------------------------


SETS = re.compile(
    r"(?i)\b(boxed? ?set|box set|collection|omnibus|trilogy|\d+\s*(?:books?|novels?)|"
    r"books?\s*\d+\s*[-–&]\s*\d+|complete works|verzamelde)\b|\s/\s"
)


def keep_work(hit: openlibrary.WorkHit, conf: book_settings.BookSettings) -> bool:
    """Het metadataprofiel van Readarr: zonder jaar, te weinig edities of pagina's, zonder ISBN,
    een andere (of onbekende) taal, een bundel of een woord om te negeren valt weg."""
    if conf.skip_no_year and hit.year is None:
        return False
    if hit.editions < conf.min_editions:
        return False
    if conf.min_pages and hit.pages is not None and hit.pages < conf.min_pages:
        return False
    if conf.skip_no_isbn and not hit.isbn:
        return False
    marc = conf.marc()
    if not hit.languages:
        if not conf.unknown_language:
            return False
    elif marc and not (set(hit.languages) & marc):
        return False
    if any(formats.term_in(t, hit.title) for t in conf.ignore_terms):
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


def skipped(author: BookAuthor) -> set[str]:
    """De boeken van Open Library die bij deze schrijver weggehaald zijn (en dus niet terugkomen
    bij het vernieuwen): de "list exclusions" van Readarr."""
    raw = (author.ids or {}).get("skip")
    return {k for k in raw if isinstance(k, str)} if isinstance(raw, list) else set()


def skip(
    author: BookAuthor,
    keys: list[str],
    *,
    add: bool = True,
    titles: dict[str, str] | None = None,
) -> None:
    """Sleutels op (of van) de lijst van uitgesloten boeken van een schrijver; titles: de titel
    per sleutel (voor de lijst Uitsluitingen in de instellingen)."""
    ids = dict(author.ids or {})
    now = [k for k in (ids.get("skip") or []) if isinstance(k, str)]
    raw = ids.get("skip_titles")
    names = (
        {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(raw, dict)
        else {}
    )
    if add:
        now = list(dict.fromkeys(now + [k for k in keys if k]))[-MAX_SKIP:]
        for k, t in (titles or {}).items():
            if k and isinstance(t, str):
                names[k] = t[:200]
    else:
        drop = set(keys)
        now = [k for k in now if k not in drop]
    keep = set(now)
    ids["skip"] = now
    ids["skip_titles"] = {k: v for k, v in names.items() if k in keep}
    author.ids = ids


async def add_works(
    session: AsyncSession,
    author: BookAuthor,
    hits: list[openlibrary.WorkHit],
    conf: book_settings.BookSettings,
    *,
    monitored: bool,
    by: uuid.UUID | None = None,
) -> list[Book]:
    """De boeken van Open Library die nog niet in de bibliotheek staan (op sleutel of titel), en
    niet weggehaald zijn."""
    existing = list(await session.scalars(select(Book).where(Book.library_id == author.library_id)))
    keys = {b.ol_key for b in existing if b.ol_key} | skipped(author)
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


async def announce(session: AsyncSession, author: BookAuthor, added: list[Book]) -> None:
    """Een melding als een gevolgde schrijver een nieuw boek heeft (deel 2, 13-12): voor de
    eigenaar van de bibliotheek, wie de schrijver toevoegde en wie een boek van hem in Mijn
    boeken heeft (en de bibliotheek nog ziet). Alleen boeken van dit of vorig jaar, of nog zonder
    jaar: Open Library vult ook oude werken aan, en dat is geen nieuws."""
    if not author.monitored or not added:
        return
    year = _now().year
    fresh = [b for b in added if b.year is None or b.year >= year - NEWS_YEARS]
    if not fresh:
        return
    lib = await session.get(MediaLibrary, author.library_id)
    if lib is None:
        return
    from app.media import library as media_library

    who = [u for u in (lib.owner_id, author.added_by) if u is not None]
    readers = await session.scalars(
        select(BookRead.user_id)
        .join(Book, Book.id == BookRead.book_id)
        .where(Book.author_id == author.id)
        .distinct()
        .limit(NEWS_READERS)
    )
    for user_id in readers:
        user = await session.get(User, user_id)
        if user is None or user_id in who or user.disabled_at is not None:
            continue
        if any(s.library.id == lib.id for s in await media_library.seen(session, user)):
            who.append(user_id)
    first = sorted(fresh, key=lambda b: (b.year or 9999, b.title))[-1]
    params = {"author": author.name, "title": first.title, "count": len(fresh), "where": lib.name}
    link = f"/boeken/boek/{first.id}" if len(fresh) == 1 else f"/boeken/schrijver/{author.id}"
    await notify.add(session, who, "book", params, link)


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
        if hit is not None and taken is None and hit.key not in skipped(author):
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
    # Een tussendeel van een reeks dat vanzelf (bij het vernieuwen) binnenkwam: niet volgen als
    # het profiel tussendelen overslaat
    conf = await book_settings.load(session)
    if (
        conf.skip_secondary
        and book.monitored
        and book.added_by is None
        and book.source == "openlibrary"
        and book.path is None
        and secondary(book.series_pos)
    ):
        book.monitored = False
    book.enriched_at = _now()
    await session.commit()


async def metadata_round(session: AsyncSession) -> None:
    """Stap 5 en 6: een paar schrijvers vernieuwen, een paar boeken aanvullen."""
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
                # De eerste keer (net toegevoegd of overgenomen) is alles "nieuw": geen melding
                known = author.refreshed_at is not None
                added = await refresh_author(session, http, author)
                changed += [b.id for b in added]
                if known:
                    await announce(session, author, added)
            except openlibrary.OpenLibraryError as exc:
                log.info("boeken: %s vernieuwen: %s", author.name, exc)
                note("openlibrary", False, reason=str(exc)[:120])
                return  # Open Library is weg: volgende ronde
        for book in books:
            try:
                await enrich(session, http, book)
                changed.append(book.id)
            except openlibrary.OpenLibraryError as exc:
                log.info("boeken: %s aanvullen: %s", book.title, exc)
                note("openlibrary", False, reason=str(exc)[:120])
                return
    note("openlibrary", True)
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
    """Stap 8: elke bibliotheek Boeken eens per SCAN_MINUTES."""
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


async def lists_round(session: AsyncSession) -> None:
    """Stap 7: de lijsten die aan de beurt zijn (app/boeken/lists.py)."""
    from app.boeken import lists

    added = await lists.sync_due(session)
    if added:
        await tell(session, added)


async def tick(settings: Settings) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session, http_client() as client, usenet.http_client() as nzb_http:
        box = await clients(session, settings, client, nzb_http)
        pconf = await arr_settings.load_prowlarr(session, settings)
        sources = await extras(session)
        if box.q is None:
            sources = []  # zoekbronnen van plugins geven alleen torrents
        steps: list[tuple[str, Any]] = []
        if box.any:
            steps.append(("volgen", lambda: follow(session, settings, None, box)))
        steps.append(("restanten", lambda: leftovers(session, settings)))
        steps.append(("scannen", lambda: scan_round(session, settings)))
        steps.append(("upgrades", lambda: upgrade_round(session, settings)))
        if box.any and pconf is not None:
            steps.append(("rss", lambda: rss_round(session, client, pconf, box)))
        if box.any and (pconf is not None or sources):
            steps.append(("zoeken", lambda: search_round(session, client, pconf, sources, box)))
        steps.append(("lijsten", lambda: lists_round(session)))
        steps.append(("gegevens", lambda: metadata_round(session)))
        steps.append(("hoezen", lambda: covers_round(session, settings)))
        steps.append(("opruimen", lambda: clean_round(session, settings)))
        for name, step in steps:
            try:
                await step()
            except asyncio.CancelledError:
                raise
            except (qbit.QBitError, prowlarr.ProwlarrError, usenet.UsenetError) as exc:
                log.warning("boeken: %s: %s", name, exc)
                note("download" if name == "volgen" else name, False, reason=str(exc)[:120])
                await session.rollback()
            except Exception:  # noqa: BLE001 - de volgende stap en ronde gaan door
                log.exception("boeken: %s mislukte", name)
                await session.rollback()
        try:
            await save_status(session)
        except Exception:  # noqa: BLE001 - de stand bewaren mag de ronde nooit breken
            log.exception("boeken: de stand bewaren mislukte")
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
