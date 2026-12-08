"""Ondertitels zoeken (fase 11, stap 4; zoals Bazarr, eigen code). Bugfixronde 1 van 8/12, punt
3: meer bronnen, ook zoeken zonder id, en Nederlands eerst.

Elke `ROUND` (vanuit de lus van mediabeheer) bekijkt de app een stuk van de films en
afleveringen in de bibliotheken met films en series, de nieuwste eerst; de volgende ronde het
volgende stuk, en na het laatste weer van voren. Per video en per gewenste taal (/beheer →
Mediabeheer → OpenSubtitles, standaard nl en en, in die volgorde):

- **Is er al een?** Een ingebed ondertitelspoor of een los bestand in die taal telt, behalve een
  geforceerde (die vertaalt alleen anderstalige stukjes).
- **Zoeken** bij elke bron die aan staat (app/arr/subsource.py): OpenSubtitles (met sleutel) op
  de hash van het bestand (een treffer daarop past precies in de tijd) en op het id van de film
  of de serie (TMDB of IMDb); zonder id op titel en jaar, en dan telt een treffer alleen als
  titel en jaar (of seizoen en aflevering) kloppen. Daarnaast de bronnen van de plugin
  `ondertitelbronnen` (Podnapisi, Addic7ed via Gestdown, SubDL). De beste over alle bronnen heen
  wint (`subsource.ranked`).
- **Gevonden:** de ondertitel komt als los bestand naast de video, `<naam van de video>.<taal>.srt`,
  als de eigenaar van de bibliotheek (`place_file`, zoals een upload). De scanner van fase 5
  koppelt hem dan aan de video, en de speler toont hem.
- **Niets gevonden:** opnieuw na 6 uur, dan na een dag, 3 dagen, en daarna elke week (er komen
  vaak later ondertitels bij).

Per ronde hooguit `MAX_PER_ROUND` video's. Meldt een bron dat de grens van vandaag op is
(OpenSubtitles: 20 downloads per dag met een gratis account), dan pauzeert de app alleen die bron
tot de grens terugkomt (of een dag); een treffer die daardoor niet binnen kon, komt later opnieuw.
Zonder enige bron doet een ronde niets. `status()` geeft de stand voor Beheer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.arr import opensubs
from app.arr import settings as arr_settings
from app.arr.subsource import (
    Candidate,
    Source,
    SourceAuth,
    SourceError,
    SourceQuota,
    Sub,
    Video,
    as_sub,
    ranked,
    same_title,
)
from app.config import Settings
from app.db import get_engine
from app.media.subtitles import lang_code
from app.models import (
    ArrSubtitle,
    MediaItem,
    MediaLibrary,
    MediaProbe,
    MediaShow,
    Node,
    User,
)
from app.storage import BlobStore

log = logging.getLogger("platform.arr")

ROUND = timedelta(minutes=10)
MAX_PER_ROUND = 6
SCAN = 300
RETRY = (timedelta(hours=6), timedelta(days=1), timedelta(days=3), timedelta(days=7))
OPENSUBS = "opensubtitles"
# Een bron die de sleutel weigert: zo lang niet meer vragen
AUTH_PAUSE = timedelta(hours=1)


@dataclass
class _State:
    last: datetime | None = None
    offset: int = 0
    # Per bron: niet vragen tot dan (grens van vandaag op, of sleutel geweigerd)
    paused: dict[str, datetime] = field(default_factory=dict)
    # Per bron de laatste fout (zonder adres of sleutel), en wat er vandaag gevonden is
    errors: dict[str, str] = field(default_factory=dict)
    found: dict[str, int] = field(default_factory=dict)
    day: str = ""
    # Downloads van OpenSubtitles die vandaag nog over zijn (als de API het zegt)
    remaining: int | None = None


STATE = _State()


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _digits(value: Any) -> int | None:
    m = re.search(r"(\d+)$", str(value or ""))
    return int(m.group(1)) if m else None


def _imdb(value: Any) -> str | None:
    text = str(value or "").strip()
    return text if re.fullmatch(r"tt\d{7,10}", text) else None


def retry_after(tries: int) -> timedelta:
    return RETRY[min(max(tries, 1), len(RETRY)) - 1]


def paused(name: str, now: datetime) -> bool:
    until = STATE.paused.get(name)
    return until is not None and now < until


def _pause(name: str, until: datetime, why: str) -> None:
    STATE.paused[name] = until
    STATE.errors[name] = why


def _new_day(now: datetime) -> None:
    day = now.date().isoformat()
    if STATE.day != day:
        STATE.day = day
        STATE.found = {}


def have(item: MediaItem, probe: MediaProbe | None) -> set[str]:
    """De talen (ISO 639-2/T) waarvan er al een niet-geforceerde ondertitel is."""
    out: set[str] = set()
    for sub in item.subs or []:
        if isinstance(sub, dict) and not sub.get("forced") and (code := lang_code(sub.get("lang"))):
            out.add(code)
    for stream in (probe.streams if probe is not None else None) or []:
        if (
            isinstance(stream, dict)
            and stream.get("type") == "subtitle"
            and not stream.get("forced")
            and (code := lang_code(stream.get("lang")))
        ):
            out.add(code)
    return out


@dataclass
class Todo:
    item: MediaItem
    node: Node
    show: MediaShow | None
    langs: list[str]


async def todo(
    session: AsyncSession, languages: tuple[str, ...], limit: int, now: datetime
) -> list[Todo]:
    """Een stuk van de bibliotheek (vanaf STATE.offset): de video's met een taal die ontbreekt
    en nu aan de beurt is."""
    rows = list(
        await session.execute(
            select(MediaItem, Node)
            .join(Node, Node.id == MediaItem.node_id)
            .join(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
            .where(
                MediaItem.kind.in_(("movie", "episode")),
                MediaItem.present.is_(True),
                MediaItem.extra.is_(None),
                MediaLibrary.kind.in_(("movies", "shows")),
                Node.deleted_at.is_(None),
                Node.blob_id.is_not(None),
            )
            .order_by(MediaItem.added_at.desc(), MediaItem.node_id)
            .offset(STATE.offset)
            .limit(SCAN)
        )
    )
    STATE.offset = 0 if len(rows) < SCAN else STATE.offset + SCAN
    if not rows:
        return []
    node_ids = [item.node_id for item, _ in rows]
    done: dict[tuple[uuid.UUID, str], ArrSubtitle] = {
        (r.node_id, r.lang): r
        for r in await session.scalars(select(ArrSubtitle).where(ArrSubtitle.node_id.in_(node_ids)))
    }
    probes = {
        p.blob_sha: p
        for p in await session.scalars(
            select(MediaProbe).where(MediaProbe.blob_sha.in_({n.blob_id for _, n in rows}))
        )
    }
    out: list[Todo] = []
    for item, node in rows:
        present = have(item, probes.get(node.blob_id or ""))
        langs = []
        for lang in languages:
            if lang_code(lang) in present:
                continue
            row = done.get((item.node_id, lang))
            if row is not None and (
                row.state == "found" or now - _aware(row.tried_at) < retry_after(row.tries)
            ):
                continue
            langs.append(lang)
        if not langs:
            continue
        show = await session.get(MediaShow, item.show_id) if item.show_id else None
        out.append(Todo(item, node, show, langs))
        if len(out) >= limit:
            break
    return out


def video_of(t: Todo, moviehash: str | None) -> Video:
    """Wat de bronnen over deze video moeten weten (bij een aflevering: de serie)."""
    if t.item.kind == "movie":
        ids = t.item.ids or {}
        return Video(
            kind="movie",
            title=t.item.title or "",
            year=t.item.year,
            season=None,
            episode=None,
            imdb=_imdb(ids.get("imdb")),
            tmdb=_digits(ids.get("tmdb")),
            tvdb=None,
            file_name=t.node.name,
            moviehash=moviehash,
        )
    show_ids = (t.show.ids if t.show is not None else None) or {}
    return Video(
        kind="episode",
        title=t.show.title if t.show is not None else "",
        year=t.show.year if t.show is not None else None,
        season=t.item.season,
        episode=t.item.episode,
        imdb=_imdb(show_ids.get("imdb")),
        tmdb=_digits(show_ids.get("tmdb")),
        tvdb=_digits(show_ids.get("tvdb")),
        file_name=t.node.name,
        moviehash=moviehash,
    )


def query_of(video: Video) -> dict[str, Any] | None:
    """De zoekvraag voor OpenSubtitles: op id, en zonder id op titel (None zonder titel, of
    bij een aflevering zonder seizoen of nummer)."""
    if video.kind == "movie":
        if video.imdb or video.tmdb:
            return {"imdb": video.imdb, "tmdb": video.tmdb, "moviehash": video.moviehash}
        if not video.title:
            return None
        return {"query": video.title, "year": video.year, "moviehash": video.moviehash}
    if video.season is None or video.episode is None:
        return None
    if video.imdb or video.tmdb:
        return {
            "show_imdb": video.imdb,
            "show_tmdb": video.tmdb,
            "season": video.season,
            "episode": video.episode,
            "moviehash": video.moviehash,
        }
    if not video.title:
        return None
    return {
        "query": video.title,
        "season": video.season,
        "episode": video.episode,
        "moviehash": video.moviehash,
    }


def _fits(f: opensubs.Found, video: Video) -> bool:
    """Een treffer van een zoekvraag op titel: gaat hij over deze film of aflevering?"""
    if video.kind == "movie":
        return not f.episode_kind and same_title(f.title, video.title, f.year, video.year)
    return (
        f.episode_kind
        and same_title(f.title, video.title, None, None)
        and f.season == video.season
        and f.episode == video.episode
    )


class OpenSubsSource:
    """OpenSubtitles als bron (kern): de API van app/arr/opensubs.py."""

    name = OPENSUBS
    scarce = True

    def __init__(self, api: opensubs.Session) -> None:
        self.api = api

    async def search(
        self, client: httpx.AsyncClient, video: Video, langs: list[str]
    ) -> list[Candidate]:
        query = query_of(video)
        if query is None:
            return []
        try:
            found = await self.api.search(langs, **query)
        except opensubs.OpenSubsError as exc:
            raise _source_error(exc) from None
        by_title = "query" in query
        return [
            Candidate(
                source=OPENSUBS,
                ref=str(f.file_id),
                lang=f.lang.lower(),
                release=f.release,
                hash_match=f.hash_match,
                hearing_impaired=f.hearing_impaired,
                trusted=f.trusted,
                downloads=f.downloads,
                machine=f.machine,
            )
            for f in found
            if not by_title or f.hash_match or _fits(f, video)
        ]

    async def download(
        self, client: httpx.AsyncClient, cand: Candidate, video: Video
    ) -> Sub | None:
        try:
            data = await self.api.download(int(cand.ref))
        except opensubs.OpenSubsError as exc:
            raise _source_error(exc) from None
        finally:
            if self.api.remaining is not None:
                STATE.remaining = self.api.remaining
        return as_sub(data, video)


def _source_error(exc: opensubs.OpenSubsError) -> SourceError:
    if isinstance(exc, opensubs.OpenSubsQuota):
        return SourceQuota(str(exc), exc.reset)
    if isinstance(exc, opensubs.OpenSubsAuth):
        return SourceAuth(str(exc))
    return SourceError(str(exc))


async def sources(
    session: AsyncSession, settings: Settings, client: httpx.AsyncClient
) -> list[Source]:
    """De bronnen die aan staan: OpenSubtitles (met sleutel) en die van plugins (haakpunt
    subtitle_source)."""
    from app import plugins

    out: list[Source] = []
    conf = await arr_settings.load_opensubs(session, settings)
    if conf is not None:
        out.append(OpenSubsSource(arr_settings.opensubs_session(client, conf)))
    state = await plugins.read(session)
    for plugin_id, hook in plugins.hooks(state, "subtitle_source"):
        try:
            out.extend(hook(plugins.options_of(state, plugin_id)))
        except Exception:  # noqa: BLE001
            log.exception("arr: de ondertitelbronnen van plugin %s laden niet", plugin_id)
    return out


def sub_name(video: str, lang: str, ext: str = "srt") -> str:
    stem = video.rsplit(".", 1)[0] if "." in video else video
    return f"{stem}.{lang.split('-')[0].lower()}.{ext}"


async def _once(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def save(
    session: AsyncSession, settings: Settings, node: Node, lang: str, sub: Sub | bytes
) -> uuid.UUID | None:
    """De ondertitel als los bestand naast de video, als de eigenaar van de video."""
    from app.routers.files import place_file

    if isinstance(sub, bytes):
        sub = Sub(sub)
    parent = await session.get(Node, node.parent_id) if node.parent_id else None
    owner = await session.get(User, node.owner_id)
    if parent is None or owner is None or parent.deleted_at is not None:
        return None
    blobs = BlobStore(settings.blob_dir)
    tmp, sha, size = await blobs.receive(_once(sub.data), opensubs.MAX_SUB_BYTES)
    try:
        placed = await place_file(
            session,
            blobs,
            owner,
            parent,
            sub_name(node.name, lang, sub.ext),
            "rename",
            sha,
            size,
            tmp,
            actor=owner,
            tz=settings.timezone,
        )
    finally:
        tmp.unlink(missing_ok=True)
    return placed.id


async def _remember(
    session: AsyncSession,
    node_id: uuid.UUID,
    lang: str,
    found: Candidate | None,
    sub_node: uuid.UUID | None,
    now: datetime,
) -> None:
    row = await session.get(ArrSubtitle, (node_id, lang))
    if row is None:
        row = ArrSubtitle(node_id=node_id, lang=lang, tries=0)
        session.add(row)
    row.tries = (row.tries or 0) + 1
    row.tried_at = now
    row.state = "found" if sub_node is not None else "none"
    row.file_id = (
        int(found.ref)
        if found is not None and found.source == OPENSUBS and found.ref.isdigit()
        else None
    )
    row.release = f"{found.source}: {found.release}"[:200] if found is not None else None
    row.sub_node_id = sub_node
    await session.commit()


async def _ask(
    client: httpx.AsyncClient, src: Source, video: Video, langs: list[str], now: datetime
) -> list[Candidate] | None:
    """Zoeken bij één bron; None als dat nu niet lukte."""
    try:
        return await src.search(client, video, langs)
    except SourceQuota as exc:
        _pause(src.name, exc.reset or now + timedelta(days=1), str(exc))
        log.info("arr: %s: de grens van vandaag is op", src.name)
    except SourceAuth as exc:
        _pause(src.name, now + AUTH_PAUSE, str(exc))
        log.warning("arr: %s: %s", src.name, exc)
    except SourceError as exc:
        STATE.errors[src.name] = str(exc)
        log.warning("arr: %s: %s", src.name, exc)
    return None


async def _get(
    client: httpx.AsyncClient, src: Source, cand: Candidate, video: Video, now: datetime
) -> Sub | None | bool:
    """Downloaden bij één bron: de ondertitel, None (onbruikbaar) of False (lukte nu niet)."""
    try:
        sub = await src.download(client, cand, video)
    except SourceQuota as exc:
        _pause(src.name, exc.reset or now + timedelta(days=1), str(exc))
        log.info("arr: %s: de downloads van vandaag zijn op", src.name)
        return False
    except SourceAuth as exc:
        _pause(src.name, now + AUTH_PAUSE, str(exc))
        log.warning("arr: %s: %s", src.name, exc)
        return False
    except SourceError as exc:
        STATE.errors[src.name] = str(exc)
        log.warning("arr: %s: %s", src.name, exc)
        return False
    if src.name == OPENSUBS and STATE.remaining == 0:
        _pause(OPENSUBS, now + timedelta(days=1), "de downloads van vandaag zijn op")
    return sub


async def fetch(
    session: AsyncSession,
    settings: Settings,
    client: httpx.AsyncClient,
    srcs: list[Source],
    t: Todo,
    now: datetime,
) -> int:
    """Zoeken en zetten voor één video; geeft het aantal gezette ondertitels."""
    path = BlobStore(settings.blob_dir).path(t.node.blob_id or "")
    moviehash = await asyncio.to_thread(opensubs.moviehash, path)
    video = video_of(t, moviehash)
    by_name = {s.name: s for s in srcs}
    found: list[Candidate] = []
    asked = 0
    for src in srcs:
        if paused(src.name, now):
            continue
        got = await _ask(client, src, video, t.langs, now)
        if got is not None:
            asked += 1
            found += got
    if not asked:
        return 0  # geen bron kon antwoorden: niets onthouden, later opnieuw
    placed = 0
    for lang in t.langs:
        chosen: Candidate | None = None
        sub_node: uuid.UUID | None = None
        blocked = False
        for cand in ranked(found, lang, video):
            src = by_name.get(cand.source)
            if src is None or paused(cand.source, now):
                blocked = True
                continue
            sub = await _get(client, src, cand, video, now)
            if sub is False:
                blocked = True
                continue
            if not isinstance(sub, Sub):
                continue
            sub_node = await save(session, settings, t.node, lang, sub)
            if sub_node is not None:
                chosen = cand
                STATE.found[cand.source] = STATE.found.get(cand.source, 0) + 1
                log.info("arr: ondertitel %s voor %s (%s)", lang, t.node.name, cand.source)
                break
        if sub_node is None and blocked:
            continue  # er was een treffer die nu niet binnen kon: later opnieuw
        await _remember(session, t.node.id, lang, chosen, sub_node, now)
        placed += sub_node is not None
    return placed


async def _close(srcs: list[Source]) -> None:
    for src in srcs:
        close = getattr(src, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001
                log.debug("arr: %s sluit niet netjes", src.name)


async def tick(settings: Settings, *, force: bool = False) -> None:
    now = _now()
    if not force and STATE.last is not None and now - STATE.last < ROUND:
        return
    STATE.last = now
    _new_day(now)
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session, arr_settings.http_client() as client:
        srcs = await sources(session, settings, client)
        try:
            if not any(not paused(s.name, now) for s in srcs):
                return
            languages = await arr_settings.load_sub_languages(session)
            for t in await todo(session, languages, MAX_PER_ROUND, now):
                await fetch(session, settings, client, srcs, t, now)
                if not any(not paused(s.name, now) for s in srcs):
                    return
        finally:
            await _close(srcs)


def status(names: list[str], now: datetime | None = None) -> list[dict[str, Any]]:
    """Per bron de stand voor Beheer: gepauzeerd tot, laatste fout, vandaag gevonden."""
    now = now or _now()
    _new_day(now)
    out = []
    for name in names:
        until = STATE.paused.get(name)
        out.append(
            {
                "name": name,
                "paused_until": until if until is not None and now < until else None,
                "error": STATE.errors.get(name),
                "found_today": STATE.found.get(name, 0),
                "remaining": STATE.remaining if name == OPENSUBS else None,
            }
        )
    return out
