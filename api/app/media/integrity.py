"""Beschadigde bestanden: herkennen, één melding, en vanzelf opnieuw downloaden (bugfixronde 1
van 8/12, "zelfherstel").

Wat er gebeurde: 32 bestanden misten stukken (chunks) op alle drie de kopieën in SeaweedFS (30
afleveringen van één serie, geïmporteerd tijdens de storing van 2-3/12). Lezen gaf EIO; de analyse
probeerde ze bij elke scan opnieuw, drie keer per taak (zo'n 700 mislukte taken), en niemand kreeg
een melding.

1. **Herkennen.** Een leesfout EIO in de mediaworker is Code.DAMAGED. De probe bewaart dat als
   failed met error "damaged" (analysis.FILE_ERRORS): blijvend, de scanner zet geen nieuwe analyse
   meer klaar. Ook de controle (`media.controle`: het hele bestand lezen en de sha256 nakijken; een
   blob heet naar zijn inhoud) zet die stand. De controle loopt CHECK_AFTER_IMPORT na elke import
   van een video of muziek (teruglezen als het bestand niet meer in de cache van de mount zit), en
   op vraag voor een hele bibliotheek (Beheer → Media → Bibliotheken → Controleren). Een controle
   die alles weer leest, haalt een oude stand "damaged" weg.
2. **Melden.** De ronde (housekeeping, elke ROUND_S) bundelt wat nieuw is in één melding voor de
   beheerders (kind media_damaged; ntfy-media: probleem-ID media-beschadigd, prioriteit 4), en
   "opgelost" als er niets meer beschadigd is. De stand staat in de instelling SETTING.
3. **Herstellen** (`media.herstel:<sha>`). Eerst opnieuw lezen: leest alles weer en klopt de sha,
   dan alleen de probe weg (de analyse begint opnieuw), niets weggooien. Anders, per film of
   aflevering met een TMDB-id in een bibliotheek films of series: Film/serie downloaden volgt hem
   (ArrWanted, met dat seizoen), wat hem bracht (de grab) gaat op failed met REPAIRED (dat zet de
   release níet op de zwarte lijst, arr.engine._blocked), het bestand gaat naar de prullenbak van
   de eigenaar en de app zoekt bij de volgende ronde van mediabeheer (binnen een minuut). Zonder
   TMDB-id, muziek, of met Film/serie downloaden uit: "handmatig", met de reden in de lijst.
   Automatisch alleen met de instelling aan (standaard) en als er niet te veel tegelijk zijn
   (meer dan AUTO_MAX beschadigd, of meer dan AUTO_DAY hersteld vandaag): zoveel tegelijk wijst
   op de opslag zelf (een volume weg), en dan haal je beter niet alles opnieuw. Dan staat
   automatisch herstel op pauze, zegt de melding dat, en doet de knop "Alles herstellen" het met
   de hand. Automatisch wacht eerst CONFIRM_AFTER (een hapering van de opslag gaat zo vanzelf
   over); de vervangen bestanden gaan naar de prullenbak, niet weg.

Lezen gebeurt in een thread, zonder databaseverbinding (regel 8). Een andere leesfout dan EIO
(ENOTCONN: de mount is even weg) is geen schade: de taak faalt en probeert het later opnieuw.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

import anyio.to_thread
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import jobs
from app.config import Settings
from app.db import get_engine
from app.models import (
    ArrGrab,
    ArrWanted,
    Job,
    MediaItem,
    MediaLibrary,
    MediaProbe,
    MediaShow,
    Node,
    Setting,
    User,
)
from app.storage import BlobStore

log = logging.getLogger("platform.media")

DAMAGED = "damaged"  # MediaProbe.error (= wire.Code.DAMAGED)
SETTING = "media_damaged"
CHECK_JOB = "media.controle"
REPAIR_JOB = "media.herstel"
ROUND = "media.beschadigd"
LANE = "import"
ROUND_S = 300.0
CHECK_AFTER_IMPORT = timedelta(hours=1)
CONFIRM_AFTER = timedelta(minutes=10)
AUTO_MAX = 50
AUTO_DAY = 100
BLOCK = 4 * 1024 * 1024
KEEP_REPAIRS = 50
# De reden op een grab die vervangen wordt: arr.engine._blocked slaat die release niet over
REPAIRED = "Bestand beschadigd in de opslag; opnieuw gezocht"
MEDIA_SUFFIXES = frozenset(
    "mkv mp4 m4v avi mov wmv webm ts m2ts mpg mpeg flv ogv "
    "mp3 flac m4a aac opus ogg oga wav wma".split()
)


def _now() -> datetime:
    return datetime.now(UTC)


def _maker(settings: Settings) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(settings), expire_on_commit=False)


# --- lezen ---------------------------------------------------------------------------------------


def read_check(path: Path, sha: str) -> str:
    """Het hele bestand lezen en de sha256 nakijken: "ok", "damaged" (EIO), "mismatch" (andere
    inhoud dan de naam zegt) of "gone". Een andere OSError (de mount is weg) gaat door."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return "gone"
    except OSError as exc:
        if exc.errno == errno.EIO:
            return "damaged"
        raise
    try:
        # Niet uit de cache van de kernel: echt bij de opslag nakijken
        with contextlib.suppress(OSError, AttributeError):
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        digest = hashlib.sha256()
        offset = 0
        while True:
            try:
                chunk = os.pread(fd, BLOCK, offset)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    return "damaged"
                raise
            if not chunk:
                break
            digest.update(chunk)
            offset += len(chunk)
        return "ok" if digest.hexdigest() == sha else "mismatch"
    finally:
        os.close(fd)


def is_media(name: str) -> bool:
    return PurePosixPath(name).suffix.lower().lstrip(".") in MEDIA_SUFFIXES


# --- de stand per inhoud -----------------------------------------------------------------------


async def mark(session: AsyncSession, sha: str) -> None:
    """Deze inhoud is beschadigd: de probe op failed/damaged (blijvend, in de transactie van de
    aanroeper). Wat er al stond (streams, duur) blijft; de stappen gaan terug naar none."""
    from app.media import analysis

    row = await session.get(MediaProbe, sha)
    if row is None:
        session.add(
            MediaProbe(
                blob_sha=sha,
                version=analysis.PROBE_VERSION,
                state="failed",
                error=DAMAGED,
                probed_at=_now(),
            )
        )
        return
    row.state, row.error, row.probed_at = "failed", DAMAGED, _now()
    row.version = max(row.version, analysis.PROBE_VERSION)


async def clear(session: AsyncSession, sha: str) -> bool:
    """Weer leesbaar: een probe met "damaged" weg (de scanner zet de analyse dan opnieuw klaar).
    Geeft of er een was."""
    result = await session.execute(
        delete(MediaProbe).where(MediaProbe.blob_sha == sha, MediaProbe.error == DAMAGED)
    )
    return bool(result.rowcount)


async def check_later(session: AsyncSession, sha: str, after: timedelta, why: str) -> None:
    """De controle van deze inhoud in de rij (in de transactie van de aanroeper)."""
    await jobs.enqueue(
        session,
        CHECK_JOB,
        {"sha": sha, "why": why},
        key=f"{CHECK_JOB}:{sha}",
        run_after=_now() + after,
    )


async def check_library(session: AsyncSession, library_id: uuid.UUID) -> int:
    """Controleren (Beheer → Media → Bibliotheken): elke inhoud van de bibliotheek in de rij.
    Geeft het aantal."""
    shas = (
        await session.scalars(
            select(Node.blob_id)
            .join(MediaItem, MediaItem.node_id == Node.id)
            .where(
                MediaItem.library_id == library_id,
                MediaItem.present.is_(True),
                Node.deleted_at.is_(None),
                Node.blob_id.is_not(None),
            )
            .distinct()
        )
    ).all()
    for sha in shas:
        await check_later(session, sha, timedelta(0), "bibliotheek")
    return len(shas)


async def run_check(settings: Settings, payload: dict[str, Any]) -> None:
    """De job media.controle: lezen, en de stand bijwerken."""
    sha = str(payload["sha"])
    path = BlobStore(settings.blob_dir).path(sha)
    verdict = await anyio.to_thread.run_sync(read_check, path, sha)
    async with _maker(settings)() as session:
        if verdict == "ok":
            if await clear(session, sha):
                log.info("media: inhoud %s… is weer leesbaar", sha[:12])
        elif verdict in ("damaged", "mismatch"):
            log.warning("media: inhoud %s… is beschadigd (%s)", sha[:12], verdict)
            await mark(session, sha)
        await session.commit()


# --- de lijst ---------------------------------------------------------------------------------


@dataclass
class Damaged:
    sha: str
    node_id: uuid.UUID
    name: str
    owner_id: uuid.UUID
    found_at: datetime
    library_id: uuid.UUID | None = None
    library: str | None = None
    library_kind: str | None = None
    kind: str | None = None  # movie | episode | track | ...
    title: str | None = None
    show: str | None = None
    season: int | None = None
    episode: int | None = None


async def listing(session: AsyncSession, limit: int = 500) -> list[Damaged]:
    """De bestanden (niet in de prullenbak) waarvan de inhoud beschadigd is, het nieuwste eerst;
    met de bibliotheek als het bestand erin staat."""
    rows = await session.execute(
        select(
            MediaProbe.blob_sha,
            MediaProbe.probed_at,
            Node.id,
            Node.name,
            Node.owner_id,
            MediaItem.node_id,
            MediaItem.kind,
            MediaItem.title,
            MediaItem.season,
            MediaItem.episode,
            MediaLibrary.id,
            MediaLibrary.name,
            MediaLibrary.kind,
            MediaShow.title,
        )
        .join(Node, Node.blob_id == MediaProbe.blob_sha)
        .outerjoin(MediaItem, (MediaItem.node_id == Node.id) & MediaItem.present.is_(True))
        .outerjoin(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
        .outerjoin(MediaShow, MediaShow.id == MediaItem.show_id)
        .where(
            MediaProbe.state == "failed",
            MediaProbe.error == DAMAGED,
            Node.deleted_at.is_(None),
        )
        .order_by(MediaProbe.probed_at.desc(), Node.name)
        .limit(limit)
    )
    out: list[Damaged] = []
    seen: set[uuid.UUID] = set()
    for (sha, at, node_id, name, owner, _item, kind, title, season, episode, lib_id, lib,
         lib_kind, show) in rows:  # fmt: skip
        if node_id in seen:
            continue
        seen.add(node_id)
        out.append(
            Damaged(
                sha=sha,
                node_id=node_id,
                name=name,
                owner_id=owner,
                found_at=at if at.tzinfo else at.replace(tzinfo=UTC),
                library_id=lib_id,
                library=lib,
                library_kind=lib_kind,
                kind=kind,
                title=title,
                show=show,
                season=season,
                episode=episode,
            )
        )
    return out


def label(d: Damaged) -> str:
    """Hoe een bestand in de melding heet: "Serie S01E02", "Film (2004)" of de bestandsnaam."""
    if d.kind == "episode" and d.show and d.season is not None and d.episode is not None:
        return f"{d.show} S{d.season:02d}E{d.episode:02d}"
    return d.title or d.name


# --- de stand (instelling) ----------------------------------------------------------------------


async def load_state(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, SETTING)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    value.setdefault("auto", True)
    value.setdefault("notified", [])
    value.setdefault("repairs", [])
    value.setdefault("paused", None)
    value.setdefault("day", {"date": "", "count": 0})
    return value


async def save_state(session: AsyncSession, value: dict[str, Any]) -> None:
    row = await session.get(Setting, SETTING)
    if row is None:
        session.add(Setting(key=SETTING, value=value))
    else:
        row.value = dict(value)


# De uitkomst van een herstel (de web-app vertaalt ze): searching = Film/serie downloaden zoekt
# een nieuwe kopie, readable = toch weer leesbaar, gone = de inhoud is er niet meer, manual = met
# de hand (reason: no_library, downloads_off, not_video, no_tmdb)
Result = str


def _note_repair(
    state: dict[str, Any], sha: str, name: str, result: Result, reason: str | None = None
) -> None:
    repairs = [r for r in state.get("repairs", []) if r.get("sha") != sha]
    repairs.insert(
        0,
        {"sha": sha, "name": name, "result": result, "reason": reason, "at": _now().isoformat()},
    )
    state["repairs"] = repairs[:KEEP_REPAIRS]


async def queue_repair(session: AsyncSession, sha: str, after: timedelta, manual: bool) -> bool:
    """Het herstel van deze inhoud in de rij; False als het er al stond."""
    job = await jobs.enqueue(
        session,
        REPAIR_JOB,
        {"sha": sha, "manual": manual},
        key=f"{REPAIR_JOB}:{sha}",
        run_after=_now() + after,
    )
    return job is not None


async def waiting(session: AsyncSession) -> set[str]:
    """De inhoud waarvan het herstel in de rij staat of loopt."""
    keys = await session.scalars(
        select(Job.key).where(Job.type == REPAIR_JOB, Job.status.in_(jobs.ACTIVE))
    )
    return {k.split(":", 1)[1] for k in keys if k and ":" in k}


# --- de ronde: melden en vanzelf herstellen ----------------------------------------------------


async def tick(settings: Settings) -> None:
    """Elke ROUND_S: nieuwe beschadigde bestanden melden (één melding) en, als het mag, herstellen
    (_auto). In het cluster op één node tegelijk (singleton): anders meldt elke node."""
    if not settings.media_enabled:
        return
    from app import singleton

    async with singleton.once(settings, ROUND) as mine:
        if mine:
            await _round(settings)


async def _round(settings: Settings) -> None:
    from app import notify

    async with _maker(settings)() as session:
        found = await listing(session)
        state = await load_state(session)
        admins = await _admins(session)
        known = set(state["notified"])
        shas = {d.sha for d in found}
        new = [d for d in found if d.sha not in known]
        new_shas = list(dict.fromkeys(d.sha for d in new))
        params: dict[str, Any] | None = None
        if not found:
            if not known and not state["paused"]:
                return
            state["notified"], state["paused"] = [], None
            if known:
                params = {"state": "resolved"}
        elif not new:
            # Wat intussen hersteld of weg is, vergeten (komt het terug, dan opnieuw melden)
            if not known - shas:
                return
            state["notified"] = sorted(known & shas)
        else:
            total = await counts(session)
            auto = _auto(state, total, len(new_shas))
            if auto == "started":
                for sha in new_shas:
                    await queue_repair(session, sha, CONFIRM_AFTER, manual=False)
            params = {
                "state": "open",
                "count": total,
                "new": len(new_shas),
                "names": ", ".join(label(d) for d in new[:3]) + (" …" if len(new) > 3 else ""),
                "auto": auto,
            }
            state["notified"] = sorted((known & shas) | set(new_shas))
            log.warning(
                "media: %d beschadigde bestanden (%d nieuw), herstel: %s", total, len(new), auto
            )
        await save_state(session, state)
        await session.commit()
        if params is not None:
            # Na de commit: notify.add schrijft met een eigen sessie (SQLite: één schrijver)
            await notify.add(session, admins, "media_damaged", params, LINK)


async def _admins(session: AsyncSession) -> list[uuid.UUID]:
    return list(
        await session.scalars(
            select(User.id).where(User.role == "admin", User.disabled_at.is_(None))
        )
    )


LINK = "/beheer/media#beschadigd"


def _auto(state: dict[str, Any], total: int, new: int) -> str:
    """started | paused | off (total: hoeveel er nu beschadigd zijn, new: hoeveel daarvan
    nieuw); telt het herstel van vandaag (in state)."""
    if not state.get("auto", True):
        return "off"
    if state.get("paused"):
        return "paused"
    today = _now().date().isoformat()
    day = state.get("day") or {}
    count = int(day.get("count") or 0) if day.get("date") == today else 0
    if total > AUTO_MAX or count + new > AUTO_DAY:
        state["paused"] = _now().isoformat()
        return "paused"
    state["day"] = {"date": today, "count": count + new}
    return "started"


# --- herstellen ---------------------------------------------------------------------------------


async def run_repair(settings: Settings, payload: dict[str, Any]) -> None:
    """De job media.herstel: eerst opnieuw lezen, dan vervangen (zie de kop)."""
    sha = str(payload["sha"])
    path = BlobStore(settings.blob_dir).path(sha)
    verdict = await anyio.to_thread.run_sync(read_check, path, sha)
    nodes: list[uuid.UUID] = []
    async with _maker(settings)() as session:
        state = await load_state(session)
        names = [d for d in await listing(session) if d.sha == sha]
        name = label(names[0]) if names else sha[:12]
        if verdict == "gone":
            _note_repair(state, sha, name, "gone")
        elif verdict == "ok":
            await clear(session, sha)
            _note_repair(state, sha, name, "readable")
        else:
            await mark(session, sha)
            result, reason, nodes = await replace(session, sha)
            _note_repair(state, sha, name, result, reason)
            log.warning("media: herstel van %s…: %s %s", sha[:12], result, reason or "")
        await save_state(session, state)
        await session.commit()
    if verdict not in ("gone", "ok") and nodes:
        await _trash(settings, nodes)


async def replace(session: AsyncSession, sha: str) -> tuple[Result, str | None, list[uuid.UUID]]:
    """Laat Film/serie downloaden een nieuwe kopie halen van elke film en aflevering met deze
    inhoud (in de transactie van de aanroeper). Geeft (searching of manual, de reden bij manual,
    de bestanden die daarna naar de prullenbak gaan, _trash)."""
    from app import plugins
    from app.arr import settings as arr_settings

    items = (
        await session.execute(
            select(MediaItem, MediaLibrary)
            .join(Node, Node.id == MediaItem.node_id)
            .join(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
            .where(
                Node.blob_id == sha,
                Node.deleted_at.is_(None),
                MediaItem.present.is_(True),
            )
        )
    ).all()
    if not items:
        return "manual", "no_library", []
    if not plugins.on("mediabeheer"):
        return "manual", "downloads_off", []
    profile = (await arr_settings.load_requests(session)).profile
    why = ""
    nodes: list[uuid.UUID] = []
    for item, library in items:
        if library.kind not in ("movies", "shows"):
            why = "not_video"
            continue
        if item.kind == "movie":
            tmdb = _tmdb(item.ids)
            if tmdb is None:
                why = "no_tmdb"
                continue
            wanted = await _wanted(
                session, library, "movie", tmdb, item.title, item.year, None, profile
            )
            grabs = select(ArrGrab).where(ArrGrab.wanted_id == wanted.id)
        elif item.kind == "episode" and item.show_id is not None and item.season is not None:
            show = await session.get(MediaShow, item.show_id)
            tmdb = _tmdb(show.ids if show else None)
            if show is None or tmdb is None:
                why = "no_tmdb"
                continue
            wanted = await _wanted(
                session, library, "show", tmdb, show.title, show.year, item.season, profile
            )
            numbers = list(range(item.episode or 0, (item.episode_end or item.episode or 0) + 1))
            grabs = select(ArrGrab).where(
                ArrGrab.wanted_id == wanted.id,
                ArrGrab.season == item.season,
                (ArrGrab.episode.is_(None)) | (ArrGrab.episode.in_(numbers)),
            )
        else:
            why = "not_video"
            continue
        # Wat dit bestand bracht, telt niet meer (anders slaat het zoeken dit seizoen of deze
        # film over); een grab die nog loopt, brengt zelf een nieuwe kopie
        for grab in await session.scalars(grabs.where(ArrGrab.state == "imported")):
            grab.state, grab.reason, grab.updated_at = "failed", REPAIRED, _now()
        wanted.monitored = True
        wanted.searched_at = None
        item.present = False
        nodes.append(item.node_id)
    if not nodes:
        return "manual", why or "not_video", []
    return "searching", None, nodes


def _tmdb(ids: dict | None) -> int | None:
    try:
        value = int(str((ids or {}).get("tmdb") or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


async def _wanted(
    session: AsyncSession,
    library: MediaLibrary,
    kind: str,
    tmdb: int,
    title: str,
    year: int | None,
    season: int | None,
    profile: str,
) -> ArrWanted:
    """De gevolgde titel (bestaand of nieuw), met dit seizoen erbij."""
    wanted = await session.scalar(
        select(ArrWanted).where(
            ArrWanted.library_id == library.id,
            ArrWanted.kind == kind,
            ArrWanted.tmdb_id == tmdb,
        )
    )
    if wanted is None:
        wanted = ArrWanted(
            kind=kind,
            tmdb_id=tmdb,
            title=title[:500],
            year=year,
            library_id=library.id,
            profile=profile,
            seasons=[season] if season is not None else None,
            monitored=True,
        )
        session.add(wanted)
        await session.flush()
    elif season is not None and wanted.seasons is not None and season not in wanted.seasons:
        wanted.seasons = sorted({*wanted.seasons, season})
    return wanted


async def _trash(settings: Settings, node_ids: list[uuid.UUID]) -> None:
    """De vervangen bestanden naar de prullenbak van hun eigenaar (zoals een gebruiker het doet:
    de scanner ziet ze dan ook weg); de inhoud blijft tot de prullenbak leeg gaat."""
    from app.routers import files

    async with _maker(settings)() as session:
        rows = (
            await session.execute(
                select(Node, User)
                .join(User, User.id == Node.owner_id)
                .where(Node.id.in_(node_ids), Node.deleted_at.is_(None))
            )
        ).all()
        for node, owner in rows:
            try:
                await files.trash(node.id, owner, session)
            except Exception:  # noqa: BLE001 - de volgende ronde ziet hem nog in de lijst
                log.exception("media: beschadigd bestand niet naar de prullenbak")
                await session.rollback()


async def repair_now(session: AsyncSession, shas: list[str] | None) -> int:
    """Herstellen met de hand (Beheer → Media): deze inhoud, of alles (None). Haalt een pauze
    van het automatisch herstel weg. Geeft hoeveel er in de rij kwamen."""
    found = await listing(session)
    wanted = [d.sha for d in found if shas is None or d.sha in set(shas)]
    queued = 0
    for sha in dict.fromkeys(wanted):
        queued += await queue_repair(session, sha, timedelta(0), manual=True)
    state = await load_state(session)
    state["paused"] = None
    await save_state(session, state)
    return queued


async def counts(session: AsyncSession) -> int:
    """Hoeveel bestanden er beschadigd zijn (voor Inzichten en tests)."""
    return int(
        await session.scalar(
            select(func.count(Node.id))
            .join(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
            .where(
                MediaProbe.state == "failed",
                MediaProbe.error == DAMAGED,
                Node.deleted_at.is_(None),
            )
        )
        or 0
    )


# --- Beheer → Media → Beschadigde bestanden ---------------------------------------------------


class DamagedFile(BaseModel):
    sha: str
    node_id: uuid.UUID
    name: str
    label: str  # "Serie S01E02", de titel of de bestandsnaam
    found_at: datetime
    library_id: uuid.UUID | None = None
    library: str | None = None
    repairing: bool = False  # het herstel staat in de rij of loopt


class DamagedRepair(BaseModel):
    sha: str
    name: str
    result: str  # searching | readable | gone | manual
    reason: str | None = None  # bij manual: no_library | downloads_off | not_video | no_tmdb
    at: datetime


class DamagedView(BaseModel):
    """GET /api/v1/admin/media/damaged."""

    files: list[DamagedFile] = Field(default_factory=list)
    total: int = 0  # ook boven de lijst (hooguit LIST_MAX regels)
    auto: bool = True
    paused: bool = False
    checking: int = 0  # controles in de rij (na een import of Controleren)
    repairs: list[DamagedRepair] = Field(default_factory=list)


class DamagedRepairIn(BaseModel):
    """POST /api/v1/admin/media/damaged/repair: deze inhoud, of alles (shas weg)."""

    shas: (
        Annotated[list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]], Field(max_length=1000)]
        | None
    ) = None


class DamagedAutoIn(BaseModel):
    """PUT /api/v1/admin/media/damaged/auto."""

    auto: bool


LIST_MAX = 500


async def view(session: AsyncSession) -> DamagedView:
    found = await listing(session, LIST_MAX)
    state = await load_state(session)
    busy = await waiting(session)
    checking = await session.scalar(
        select(func.count(Job.id)).where(Job.type == CHECK_JOB, Job.status.in_(jobs.ACTIVE))
    )
    repairs = []
    for r in state.get("repairs", []):
        try:
            repairs.append(DamagedRepair.model_validate(r))
        except ValueError:
            continue
    return DamagedView(
        files=[
            DamagedFile(
                sha=d.sha,
                node_id=d.node_id,
                name=d.name,
                label=label(d),
                found_at=d.found_at,
                library_id=d.library_id,
                library=d.library,
                repairing=d.sha in busy,
            )
            for d in found
        ],
        total=await counts(session) if len(found) >= LIST_MAX else len(found),
        auto=bool(state.get("auto", True)),
        paused=bool(state.get("paused")),
        checking=int(checking or 0),
        repairs=repairs,
    )


async def set_auto(session: AsyncSession, auto: bool) -> None:
    """Automatisch herstellen aan of uit; aan haalt ook een pauze weg."""
    state = await load_state(session)
    state["auto"] = auto
    if auto:
        state["paused"] = None
    await save_state(session, state)


# In de rij van de import, maar daarachter (rank): een controle van een hele bibliotheek houdt
# een import niet op (elke inhoud is een eigen taak)
jobs.register(CHECK_JOB, run_check, lane=LANE, timeout=3 * 3600.0, rank=2)
jobs.register(REPAIR_JOB, run_repair, lane=LANE, timeout=3 * 3600.0, rank=1)
jobs.housekeeping(ROUND, tick, ROUND_S)
