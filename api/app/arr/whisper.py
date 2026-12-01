"""Automatische ondertitels met Whisper: de instellingen, de rij en het venster.

Ontwerp: docs/whisper.md.

De ondertitelaar is een eigen container op de node met de RTX 3060 Ti (jbogaertmedia2), naast
de upscaler (infra/ondertitelaar). Hij haalt werk bij de app (routers/arr_whisper.py, met een
eigen token) en werkt alleen binnen het venster: standaard van minuut 20 tot 35 van elk uur,
want de kaart is daarbuiten van Jonas' AI-verslag en de security-analyse. Er draait nooit
tegelijk een upscale en een Whisper-job op de kaart: wie nu bezig is (gezien in de laatste
`GPU_SEEN` seconden), gaat voor; de ander krijgt geen werk tot hij klaar is of stilvalt.

Instellingen in de rij `arr_settings` onder "whisper":

    {"enabled": false, "start": 20, "end": 35, "vram_mb": 3072, "model": "large-v3-turbo",
     "language": "auto", "task": "transcribe", "auto": false, "token_sha": "<sha256>"}

`auto`: zet de app zelf films en afleveringen zonder enige ondertitel in de rij, als
OpenSubtitles niets vond (of als OpenSubtitles niet is ingesteld). Hooguit `AUTO_PER_ROUND` per
ronde van `AUTO_ROUND`, de nieuwste eerst.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.arr import settings as arr_settings
from app.config import Settings
from app.db import get_engine
from app.models import (
    ArrSubtitle,
    ArrUpscale,
    ArrWhisper,
    MediaItem,
    MediaLibrary,
    MediaProbe,
    Node,
)

log = logging.getLogger("platform.arr")

KEY = "whisper"
MODELS = ("large-v3-turbo", "large-v3", "medium", "small", "base")
# Hoe lang een job die "running" is en zich niet meer meldde, de kaart nog bezet houdt
GPU_SEEN = timedelta(seconds=180)
AUTO_ROUND = timedelta(minutes=30)
AUTO_PER_ROUND = 5
AUTO_SCAN = 300


@dataclass(frozen=True)
class WhisperConf:
    enabled: bool = False
    start: int = 20
    end: int = 35
    vram_mb: int = 3072
    model: str = "large-v3-turbo"
    language: str = "auto"
    task: str = "transcribe"
    auto: bool = False
    token_sha: str | None = None


async def load(session: AsyncSession) -> WhisperConf:
    entry: Any = (await arr_settings._raw(session)).get(KEY)
    if not isinstance(entry, dict):
        return WhisperConf()
    d = WhisperConf()
    model = entry.get("model", d.model)
    task = entry.get("task", d.task)
    return WhisperConf(
        enabled=bool(entry.get("enabled", d.enabled)),
        start=int(entry.get("start", d.start)),
        end=int(entry.get("end", d.end)),
        vram_mb=int(entry.get("vram_mb", d.vram_mb)),
        model=model if model in MODELS else d.model,
        language=str(entry.get("language") or d.language)[:8],
        task=task if task in ("transcribe", "translate") else d.task,
        auto=bool(entry.get("auto", d.auto)),
        token_sha=entry.get("token_sha") or None,
    )


async def store(session: AsyncSession, conf: WhisperConf) -> None:
    raw = await arr_settings._raw(session)
    raw[KEY] = {
        "enabled": conf.enabled,
        "start": conf.start,
        "end": conf.end,
        "vram_mb": conf.vram_mb,
        "model": conf.model,
        "language": conf.language,
        "task": conf.task,
        "auto": conf.auto,
        "token_sha": conf.token_sha,
    }
    await arr_settings._write(session, raw)


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def new_token(session: AsyncSession) -> str:
    """Een nieuw token voor de ondertitelaar; het oude werkt dan niet meer."""
    token = "wsp_" + secrets.token_urlsafe(32)
    await store(session, replace(await load(session), token_sha=_sha(token)))
    return token


def token_ok(conf: WhisperConf, token: str | None) -> bool:
    if not token or not conf.token_sha:
        return False
    return hmac.compare_digest(_sha(token), conf.token_sha)


def _aware(v: datetime | None) -> datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=UTC)


async def gpu_busy(session: AsyncSession, model: type[ArrUpscale] | type[ArrWhisper]) -> bool:
    """Is de kaart nu van een job uit de andere rij (running en kort geleden gezien)?"""
    seen = await session.scalar(
        select(model.seen_at)
        .where(model.state == "running", model.seen_at.is_not(None))
        .order_by(model.seen_at.desc())
        .limit(1)
    )
    seen = _aware(seen)
    return seen is not None and datetime.now(UTC) - seen < GPU_SEEN


# --- automatisch in de rij ----------------------------------------------------------------------


@dataclass
class _State:
    last: datetime | None = None
    offset: int = 0


STATE = _State()


def no_subs(item: MediaItem, probe: MediaProbe | None) -> bool:
    """Geen enkele ondertitel (ingebed of los, ook geen geforceerde)."""
    if item.subs:
        return False
    streams = (probe.streams if probe is not None else None) or []
    return not any(isinstance(s, dict) and s.get("type") == "subtitle" for s in streams)


async def candidates(session: AsyncSession, limit: int, opensubs_on: bool) -> list[Node]:
    """Films en afleveringen zonder ondertitel en zonder Whisper-job (ooit), de nieuwste eerst.
    Met OpenSubtitles aan alleen als die al zocht en niets vond (een rij "none")."""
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
            .limit(AUTO_SCAN)
        )
    )
    STATE.offset = 0 if len(rows) < AUTO_SCAN else STATE.offset + AUTO_SCAN
    if not rows:
        return []
    ids = [item.node_id for item, _ in rows]
    queued = set(
        await session.scalars(select(ArrWhisper.node_id).where(ArrWhisper.node_id.in_(ids)))
    )
    none_found = set(
        await session.scalars(
            select(ArrSubtitle.node_id).where(
                ArrSubtitle.node_id.in_(ids), ArrSubtitle.state == "none"
            )
        )
    )
    probes = {
        p.blob_sha: p
        for p in await session.scalars(
            select(MediaProbe).where(MediaProbe.blob_sha.in_({n.blob_id for _, n in rows}))
        )
    }
    out: list[Node] = []
    for item, node in rows:
        if node.id in queued or (opensubs_on and node.id not in none_found):
            continue
        if not no_subs(item, probes.get(node.blob_id or "")):
            continue
        out.append(node)
        if len(out) >= limit:
            break
    return out


async def tick(settings: Settings, *, force: bool = False) -> int:
    """Eén ronde van "auto" (vanuit de lus van mediabeheer); geeft het aantal nieuwe jobs."""
    now = datetime.now(UTC)
    if not force and STATE.last is not None and now - STATE.last < AUTO_ROUND:
        return 0
    STATE.last = now
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        conf = await load(session)
        if not (conf.enabled and conf.auto):
            return 0
        opensubs_on = await arr_settings.load_opensubs(session, settings) is not None
        nodes = await candidates(session, AUTO_PER_ROUND, opensubs_on)
        for node in nodes:
            session.add(
                ArrWhisper(
                    node_id=node.id,
                    state="queued",
                    task=conf.task,
                    language=conf.language,
                    auto=True,
                )
            )
            log.info("arr: Whisper-ondertitels in de rij voor %s", node.name)
        await session.commit()
        return len(nodes)
