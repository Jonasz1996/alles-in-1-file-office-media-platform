"""Ontbrekende ondertitels in de doeltaal aanvullen, en de dekking per taal (bugfixronde 1 van
8/12, punt 3: "media zou moeten scannen of nl ondertitels beschikbaar zijn en die dat niet zijn
door Whisper laten doen in zijn blok"; "nl subs default aan op iedere serie en film").

Wie: films en afleveringen zonder ondertitel in de doeltaal (`WhisperConf.target`, standaard nl)
nadat de bronnen (app/arr/subs.py) niets vonden, en waarvan het geluid niet al in die taal is.
De automatische ronde van app/arr/whisper.py (instelling "auto") kiest per video:

1. **Vertalen** als er al een ondertitel in een andere taal is (een los bestand, of een ingebed
   tekstspoor dat de analyse als VTT klaarzette) en de vertaalmotor (Tools → Vertalen: de eigen
   motor van `vertalen-lokaal`, anders LibreTranslate) die taal kan: de taak
   `ondertitels.vertalen` op het platform, zonder grafische kaart. Resultaat
   `<video>.<doeltaal>.vertaald.srt` (of .vtt) naast de video. Lukt het niet, dan alsnog Whisper.
2. **Whisper** (de ondertitelaar, in zijn venster op de RTX 3060 Ti): wat er gezegd wordt, in de
   gesproken taal; daarna vertaalt dezelfde taak dat naar de doeltaal:
   `<video>.<doeltaal>.whisper.srt`. De ondertitel in de gesproken taal blijft ernaast.

Een gelukte vertaling komt in arr_subtitle (taal = doeltaal, found), zodat de rondes hem niet
opnieuw kiezen. `coverage()` telt voor Beheer → Media hoeveel video's een ondertitel in de
doeltaal hebben, en welke nog niet.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import jobs
from app.config import Settings
from app.db import get_engine
from app.media import subtitles as media_subs
from app.media.subtitles import lang_code
from app.media.types import TEXT_SUBTITLES
from app.models import (
    ArrSubtitle,
    ArrWhisper,
    MediaItem,
    MediaLibrary,
    MediaProbe,
    MediaShow,
    Node,
    User,
)
from app.storage import BlobStore

log = logging.getLogger("platform.arr")

JOB = "ondertitels.vertalen"
MAX_SOURCE_BYTES = 5 * 1024 * 1024
# Zoveel ontbrekende video's toont Beheer
SAMPLE = 30
COVERAGE_TTL = 120.0
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def two(code: str | None) -> str | None:
    """Een taal voor de vertaalmotor (ISO 639-1: en, de), uit nld/eng/nl/en; None als onbekend."""
    full = lang_code(code)
    if full is None:
        return None
    names = media_subs._LANGUAGES.get(full)
    if names and len(names[0]) == 2:
        return names[0]
    return full if len(full) == 2 else None


def audio_lang(probe: MediaProbe | None) -> str | None:
    """De taal (ISO 639-2/T) van het standaard-audiospoor, of None."""
    streams = [
        s
        for s in ((probe.streams if probe is not None else None) or [])
        if isinstance(s, dict) and s.get("type") == "audio"
    ]
    first = next((s for s in streams if s.get("default")), streams[0] if streams else None)
    return lang_code(first.get("lang")) if first else None


@dataclass(frozen=True)
class SourceSub:
    """Een ondertitel om te vertalen: een los bestand (node) of een ingebed tekstspoor (index,
    als VTT in de cache van de analyse)."""

    kind: str  # file | embedded | whisper
    lang: str  # ISO 639-1 (en) of "auto"
    node: uuid.UUID | None = None
    index: int | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "lang": self.lang,
            "node": str(self.node) if self.node else None,
            "index": self.index,
        }


def pick_source(
    settings: Settings, item: MediaItem, probe: MediaProbe | None, target: str
) -> SourceSub | None:
    """De beste ondertitel in een andere taal om naar `target` te vertalen: Engels eerst, een
    los bestand vóór een ingebed spoor, niet geforceerd, liefst niet voor slechthorenden."""
    want = lang_code(target)
    found: list[tuple[tuple[int, int, int], SourceSub]] = []
    for sub in item.subs or []:
        if not isinstance(sub, dict) or sub.get("forced") or not sub.get("node"):
            continue
        lang = two(sub.get("lang"))
        if lang is None or lang_code(lang) == want:
            continue
        try:
            node = uuid.UUID(str(sub["node"]))
        except ValueError:
            continue
        rank = (lang == "en", 1, 0 if sub.get("sdh") else 1)
        found.append((rank, SourceSub("file", lang, node=node)))
    sha = probe.blob_sha if probe is not None else None
    for s in (probe.streams if probe is not None else None) or []:
        if not isinstance(s, dict) or s.get("type") != "subtitle" or s.get("forced"):
            continue
        if (s.get("codec") or "") not in TEXT_SUBTITLES or not isinstance(s.get("index"), int):
            continue
        lang = two(s.get("lang"))
        if lang is None or lang_code(lang) == want or not sha:
            continue
        if media_subs.state(settings, sha, f"e{s['index']}") != "ready":
            continue
        rank = (lang == "en", 0, 0 if s.get("hearing_impaired") else 1)
        found.append((rank, SourceSub("embedded", lang, index=s["index"])))
    if not found:
        return None
    return max(found, key=lambda f: f[0])[1]


# --- de vertaalmotor ----------------------------------------------------------------------------


async def translator(session: AsyncSession, settings: Settings) -> Any | None:
    """De vertaalmotor als die er is (Tools → Vertalen), anders None."""
    from app.translate import engine

    conf = await engine.load(session, settings)
    try:
        return engine.pick(settings, conf)
    except engine.EngineError:
        return None


def can(eng: Any, source: str, target: str) -> bool:
    """Kan deze motor van `source` naar `target`? De eigen motor kent zijn paren; van
    LibreTranslate weten we het pas bij het vragen."""
    from app.translate import local

    if isinstance(eng, local.Local):
        return source != "auto" and local.route(eng.pairs, source, target) is not None
    return True


async def queue(
    session: AsyncSession,
    video: uuid.UUID,
    source: SourceSub,
    target: str,
    whisper_id: uuid.UUID | None = None,
) -> None:
    """De vertaling in de rij (in de transactie van de aanroeper)."""
    await jobs.enqueue(
        session,
        JOB,
        {
            "video": str(video),
            "target": target,
            "source": source.payload(),
            "whisper": str(whisper_id) if whisper_id else None,
        },
        key=f"{JOB}:{video}:{source.kind}",
    )


async def _once(data: bytes) -> AsyncIterator[bytes]:
    yield data


def out_name(video: str, target: str, kind: str, ext: str) -> str:
    stem = video.rsplit(".", 1)[0] if "." in video else video
    tail = f".{target}.{'whisper' if kind == 'whisper' else 'vertaald'}.{ext}"
    return stem[: 255 - len(tail)] + tail


async def _read_source(
    session: AsyncSession, settings: Settings, video: Node, src: dict[str, Any]
) -> tuple[bytes, str] | None:
    """De tekst van de bron en zijn soort (srt of vtt), of None als hij weg is."""
    if src.get("kind") == "embedded":
        if not video.blob_id or not isinstance(src.get("index"), int):
            return None
        path = media_subs.cached(settings, video.blob_id, f"e{src['index']}")
        try:
            data = path.read_bytes()
        except OSError:
            return None
        return (data, "vtt") if len(data) <= MAX_SOURCE_BYTES else None
    try:
        node = await session.get(Node, uuid.UUID(str(src.get("node"))))
    except ValueError:
        return None
    if node is None or node.deleted_at is not None or not node.blob_id:
        return None
    ext = node.name.rsplit(".", 1)[-1].lower() if "." in node.name else ""
    if ext not in ("srt", "vtt") or node.size > MAX_SOURCE_BYTES:
        return None
    try:
        data = BlobStore(settings.blob_dir).path(node.blob_id).read_bytes()
    except OSError:
        return None
    return data, ext


async def _fallback(session: AsyncSession, video: Node, why: str) -> None:
    """Vertalen lukte niet: dan alsnog Whisper (als die aan staat), één keer."""
    from app import plugins
    from app.arr import whisper

    log.info("arr: vertalen van de ondertitel van %s lukte niet (%s)", video.name, why)
    if not plugins.on("whisper"):
        return
    conf = await whisper.load(session)
    if not conf.enabled:
        return
    exists = await session.scalar(select(ArrWhisper.id).where(ArrWhisper.node_id == video.id))
    if exists is None:
        session.add(
            ArrWhisper(
                node_id=video.id,
                state="queued",
                task=whisper.task_for(conf),
                language=conf.language,
                auto=True,
            )
        )
    await session.commit()


async def run_translate(settings: Settings, payload: dict[str, Any]) -> None:
    """De taak ondertitels.vertalen: de bron vertalen en als los bestand naast de video zetten."""
    from app.routers.files import place_file
    from app.translate import engine, files

    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    target = str(payload.get("target") or "nl")
    src = payload.get("source") if isinstance(payload.get("source"), dict) else {}
    kind = str(src.get("kind") or "file")
    whisper_id = uuid.UUID(payload["whisper"]) if payload.get("whisper") else None
    async with maker() as session:
        video = await session.get(Node, uuid.UUID(str(payload["video"])))
        if video is None or video.deleted_at is not None:
            return
        got = await _read_source(session, settings, video, src)
        if got is None:
            if kind != "whisper":
                await _fallback(session, video, "de ondertitel is weg")
            return
        data, ext = got
        parts, template = files.segments(ext, files.decode(data))
        if not parts:
            if kind != "whisper":
                await _fallback(session, video, "de ondertitel is leeg")
            return
        conf = await engine.load(session, settings)
        await session.commit()
        source = str(src.get("lang") or "auto")
        if source in ("und", ""):
            source = "auto"
        try:
            done, _ = await engine.pick(settings, conf).translate(parts, source, target)
        except engine.EngineError as exc:
            engine.STATS.fail("file", exc.code)
            if kind == "whisper" and whisper_id is not None:
                row = await session.get(ArrWhisper, whisper_id)
                if row is not None:
                    row.reason = f"Vertalen naar {target} lukte niet ({exc.code})"[:200]
                    await session.commit()
            else:
                await _fallback(session, video, exc.code)
            return
        engine.STATS.ok("file", sum(map(len, parts)))
        out = files.rebuild(template, done).encode("utf-8")
        parent = await session.get(Node, video.parent_id) if video.parent_id else None
        owner = await session.get(User, video.owner_id)
        if parent is None or owner is None or parent.deleted_at is not None:
            return
        blobs = BlobStore(settings.blob_dir)
        tmp, sha, size = await blobs.receive(_once(out), MAX_SOURCE_BYTES * 2)
        try:
            placed = await place_file(
                session,
                blobs,
                owner,
                parent,
                out_name(video.name, target, kind, ext),
                "replace",
                sha,
                size,
                tmp,
                actor=owner,
                tz=settings.timezone,
            )
        finally:
            tmp.unlink(missing_ok=True)
        row = await session.get(ArrSubtitle, (video.id, target))
        if row is None:
            row = ArrSubtitle(node_id=video.id, lang=target, tries=0)
            session.add(row)
        row.tries = (row.tries or 0) + 1
        row.tried_at = datetime.now(UTC)
        row.state = "found"
        row.file_id = None
        row.release = (
            "whisper: vertaald" if kind == "whisper" else f"vertaald uit {src.get('lang')}"
        )[:200]
        row.sub_node_id = placed.id
        if whisper_id is not None:
            job = await session.get(ArrWhisper, whisper_id)
            if job is not None:
                job.result_node_id = placed.id
                job.reason = None
        await session.commit()
        log.info("arr: ondertitel %s voor %s (vertaald)", target, video.name)


jobs.register(JOB, run_translate, lane="media_net", timeout=30 * 60.0, rank=5, max_attempts=2)


# --- de dekking (Beheer → Media → Ondertitels) --------------------------------------------------


def label(kind: str, title: str | None, show: str | None, season: Any, episode: Any, name: str):
    if kind == "episode" and show and isinstance(season, int) and isinstance(episode, int):
        return f"{show} S{season:02d}E{episode:02d}"
    return title or name


async def coverage(
    session: AsyncSession, target: str, *, fresh: bool = False, sample: int = SAMPLE
) -> dict[str, Any]:
    """Hoeveel films en afleveringen een ondertitel in `target` hebben (los of ingebed, niet
    geforceerd), en de nieuwste die er geen hebben (met de stand van het zoeken). Twee minuten
    in het geheugen; `fresh` rekent opnieuw."""
    from app.arr.subs import have

    hit = _cache.get(target)
    if hit is not None and not fresh and time.monotonic() - hit[0] < COVERAGE_TTL:
        return hit[1]
    want = lang_code(target)
    rows = list(
        await session.execute(
            select(MediaItem, Node.name, Node.blob_id, MediaShow.title)
            .join(Node, Node.id == MediaItem.node_id)
            .join(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
            .outerjoin(MediaShow, MediaShow.id == MediaItem.show_id)
            .where(
                MediaItem.kind.in_(("movie", "episode")),
                MediaItem.present.is_(True),
                MediaItem.extra.is_(None),
                MediaLibrary.kind.in_(("movies", "shows")),
                Node.deleted_at.is_(None),
                Node.blob_id.is_not(None),
            )
            .order_by(MediaItem.added_at.desc(), MediaItem.node_id)
        )
    )
    probes: dict[str, MediaProbe] = {}
    shas = list({r[2] for r in rows if r[2]})
    for at in range(0, len(shas), 500):
        for p in await session.scalars(
            select(MediaProbe).where(MediaProbe.blob_sha.in_(shas[at : at + 500]))
        ):
            probes[p.blob_sha] = p
    states: dict[uuid.UUID, ArrSubtitle] = {
        r.node_id: r
        for r in await session.scalars(select(ArrSubtitle).where(ArrSubtitle.lang == target))
    }
    whisper: dict[uuid.UUID, str] = {
        n: s for n, s in await session.execute(select(ArrWhisper.node_id, ArrWhisper.state))
    }
    total = with_lang = native = 0
    missing: list[dict[str, Any]] = []
    missing_count = 0
    for item, name, sha, show in rows:
        total += 1
        probe = probes.get(sha or "")
        if want in have(item, probe):
            with_lang += 1
            continue
        if audio_lang(probe) == want:
            native += 1
            continue
        missing_count += 1
        if len(missing) >= sample:
            continue
        row = states.get(item.node_id)
        missing.append(
            {
                "node_id": item.node_id,
                "label": label(item.kind, item.title, show, item.season, item.episode, name),
                "kind": item.kind,
                "search": row.state if row is not None else None,
                "tries": row.tries if row is not None else 0,
                "whisper": whisper.get(item.node_id),
            }
        )
    queued = await session.scalar(
        select(func.count())
        .select_from(ArrWhisper)
        .where(ArrWhisper.state.in_(("queued", "running")))
    )
    out = {
        "target": target,
        "total": total,
        "with_lang": with_lang,
        "native": native,
        "missing": missing_count,
        "whisper_queued": int(queued or 0),
        "sample": missing,
        "counted_at": datetime.now(UTC),
    }
    _cache[target] = (time.monotonic(), out)
    return out


def forget_coverage() -> None:
    _cache.clear()
