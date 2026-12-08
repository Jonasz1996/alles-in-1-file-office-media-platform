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
     "language": "auto", "task": "transcribe", "auto": false, "target": "nl",
     "translate_first": true, "token_sha": "<sha256>"}

`target` (bugfixronde 1 van 8/12, punt 3): elke film en aflevering hoort een ondertitel in die
taal te hebben. Wat Whisper in een andere taal hoort, vertaalt het platform daarna naar `target`
(app/arr/subfill.py). Leeg: geen doeltaal (zoals vroeger).

`auto`: zet de app zelf films en afleveringen zonder ondertitel in `target` in de rij, als de
bronnen niets vonden (of als er geen bron is ingesteld), en niet als het geluid al in die taal
is. Met `translate_first` vertaalt het platform eerst een ondertitel in een andere taal als die
er is (geen grafische kaart nodig); anders Whisper. Hooguit `AUTO_PER_ROUND` nieuwe Whisper-jobs
per ronde van `AUTO_ROUND` en `AUTO_QUEUE` tegelijk in de rij (de kaart doet er een paar per
uur), en `TRANSLATE_PER_ROUND` vertalingen; de nieuwste video's eerst. Zonder `target`: alleen
video's zonder enige ondertitel.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.arr import settings as arr_settings
from app.arr import subfill  # registreert de taak ondertitels.vertalen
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
AUTO_QUEUE = 20
TRANSLATE_PER_ROUND = 20
AUTO_SCAN = 300
TARGET = re.compile(r"^([a-z]{2})?$")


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
    target: str = "nl"
    translate_first: bool = True
    token_sha: str | None = None


def task_for(conf: WhisperConf) -> str:
    """Wat Whisper doet bij een automatische job: met een doeltaal eerst in de gesproken taal
    (het platform vertaalt daarna), behalve naar het Engels (dat kan Whisper zelf)."""
    if conf.target == "en":
        return "translate"
    return "transcribe" if conf.target else conf.task


async def load(session: AsyncSession) -> WhisperConf:
    entry: Any = (await arr_settings._raw(session)).get(KEY)
    if not isinstance(entry, dict):
        return WhisperConf()
    d = WhisperConf()
    model = entry.get("model", d.model)
    task = entry.get("task", d.task)
    target = str(entry.get("target", d.target) or "")
    return WhisperConf(
        enabled=bool(entry.get("enabled", d.enabled)),
        start=int(entry.get("start", d.start)),
        end=int(entry.get("end", d.end)),
        vram_mb=int(entry.get("vram_mb", d.vram_mb)),
        model=model if model in MODELS else d.model,
        language=str(entry.get("language") or d.language)[:8],
        task=task if task in ("transcribe", "translate") else d.task,
        auto=bool(entry.get("auto", d.auto)),
        target=target if TARGET.fullmatch(target) else d.target,
        translate_first=bool(entry.get("translate_first", d.translate_first)),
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
        "target": conf.target,
        "translate_first": conf.translate_first,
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


@dataclass(frozen=True)
class Candidate:
    item: MediaItem
    node: Node
    probe: MediaProbe | None


async def candidates(
    session: AsyncSession, limit: int, searching: bool, target: str = ""
) -> list[Candidate]:
    """Films en afleveringen zonder ondertitel in `target` (zonder target: zonder enige
    ondertitel) en zonder Whisper-job (ooit), de nieuwste eerst; niet als het geluid al in die
    taal is. Met bronnen (`searching`) alleen als die al zochten en niets vonden (een rij
    "none" in arr_subtitle)."""
    from app.arr.subs import have
    from app.media.subtitles import lang_code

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
    searched = select(ArrSubtitle.node_id, ArrSubtitle.state).where(ArrSubtitle.node_id.in_(ids))
    if target:
        searched = searched.where(ArrSubtitle.lang == target)
    states: dict[Any, set[str]] = {}
    for node_id, state in await session.execute(searched):
        states.setdefault(node_id, set()).add(state)
    probes = {
        p.blob_sha: p
        for p in await session.scalars(
            select(MediaProbe).where(MediaProbe.blob_sha.in_({n.blob_id for _, n in rows}))
        )
    }
    want = lang_code(target) if target else None
    out: list[Candidate] = []
    for item, node in rows:
        if node.id in queued:
            continue
        state = states.get(node.id, set())
        probe = probes.get(node.blob_id or "")
        if want:
            if "found" in state or (searching and "none" not in state):
                continue
            if want in have(item, probe) or subfill.audio_lang(probe) == want:
                continue
        elif (searching and "none" not in state) or not no_subs(item, probe):
            continue
        out.append(Candidate(item, node, probe))
        if len(out) >= limit:
            break
    return out


async def searching(session: AsyncSession, settings: Settings, target: str) -> bool:
    """Zoeken de bronnen (app/arr/subs.py) naar `target`? Dan wacht "auto" tot ze niets vonden."""
    from app import plugins

    if target and target not in await arr_settings.load_sub_languages(session):
        return False
    if await arr_settings.load_opensubs(session, settings) is not None:
        return True
    return bool(plugins.hooks(await plugins.read(session), "subtitle_source"))


async def tick(settings: Settings, *, force: bool = False) -> int:
    """Eén ronde van "auto" (vanuit de lus van mediabeheer); geeft het aantal nieuwe jobs
    (Whisper en vertalingen)."""
    now = datetime.now(UTC)
    if not force and STATE.last is not None and now - STATE.last < AUTO_ROUND:
        return 0
    STATE.last = now
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        conf = await load(session)
        if not (conf.enabled and conf.auto):
            return 0
        found = await candidates(
            session,
            AUTO_PER_ROUND + TRANSLATE_PER_ROUND,
            await searching(session, settings, conf.target),
            conf.target,
        )
        eng = (
            await subfill.translator(session, settings)
            if conf.target and conf.translate_first
            else None
        )
        waiting = await session.scalar(
            select(func.count())
            .select_from(ArrWhisper)
            .where(ArrWhisper.auto.is_(True), ArrWhisper.state == "queued")
        )
        room = min(AUTO_PER_ROUND, max(0, AUTO_QUEUE - int(waiting or 0)))
        added = translated = 0
        for c in found:
            if eng is not None and translated < TRANSLATE_PER_ROUND:
                src = subfill.pick_source(settings, c.item, c.probe, conf.target)
                if src is not None and subfill.can(eng, src.lang, conf.target):
                    await subfill.queue(session, c.node.id, src, conf.target)
                    translated += 1
                    log.info("arr: ondertitel van %s wordt vertaald", c.node.name)
                    continue
            if added >= room:
                continue
            session.add(
                ArrWhisper(
                    node_id=c.node.id,
                    state="queued",
                    task=task_for(conf),
                    language=conf.language,
                    auto=True,
                )
            )
            added += 1
            log.info("arr: Whisper-ondertitels in de rij voor %s", c.node.name)
        await session.commit()
        return added + translated
