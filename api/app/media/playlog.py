"""Afspeeldiagnose (Android-Chrome, 2026-11-29): bij elke play één regel in de log met het
clientprofiel en de beslissing, zodat te zien is waarom een browser direct, remux of transcode
kreeg (of een weigering). Geen sid, geen token, geen bestandsnaam: alleen de node-id, de naam
van de client en de codecs.

Voorbeeld:

    afspelen node=… client="Chrome 142" base=web engines=mse,hls file=video/mp4,audio/mp4
    bron=matroska video=hvc1.1.6.L120.90[mse,file] audio=ec-3[file] -> remux (container)

De regel gaat via de logger uvicorn.error.afspelen: die van uvicorn heeft een handler op info
(serve.py), platform.* niet.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.media import profile as profiles
from app.media.types import ClientProfile, Plan, Probe, SourceInfo, Stream

log = logging.getLogger("uvicorn.error.afspelen")

# De laatste regels ook in het geheugen, voor /beheer → Media (backlog 19): zo ziet de beheerder
# ze zonder `docker logs`. Per proces (in het cluster: die van dit app-proces), weg na een herstart.
RECENT_MAX = 100
_recent: deque[tuple[float, str]] = deque(maxlen=RECENT_MAX)


class PlayLogLine(BaseModel):
    at: datetime
    line: str


def _keep(text: str) -> None:
    _recent.append((time.time(), text))


def recent(limit: int = RECENT_MAX) -> list[PlayLogLine]:
    """De laatste regels, nieuwste eerst."""
    items = list(_recent)[-limit:][::-1]
    return [PlayLogLine(at=datetime.fromtimestamp(ts, UTC), line=text) for ts, text in items]


def source_info(probe: Probe, audio: Stream | None) -> SourceInfo:
    """De bron zoals de speler hem in de i-knop toont."""
    video = probe.video()
    return SourceInfo(
        container=probe.container,
        video=(video.codec_string or video.codec) if video else None,
        audio=(audio.codec_string or audio.codec) if audio else None,
        audio_channels=audio.channels if audio else None,
    )


def _engines(profile: ClientProfile) -> str:
    e = profile.engines
    names = [n for n, on in (("mse", e.mse), ("mms", e.mms), ("hls", e.native_hls)) if on]
    return ",".join(names) or "geen"


def _codec(profile: ClientProfile, string: str | None) -> str:
    if not string:
        return "-"
    found = profiles.support(profile, string)
    if found is None:
        return f"{string}[?]"
    flags = [n for n, on in (("mse", found.mse), ("file", found.file)) if on]
    if found.smooth is False:
        flags.append("niet-vloeiend")
    return f"{string}[{','.join(flags) or 'nee'}]"


def line(
    node_id: object,
    profile: ClientProfile,
    probe: Probe,
    audio: Stream | None,
    *,
    plan: Plan | None = None,
    error: str | None = None,
) -> str:
    video = probe.video()
    if plan is not None:
        outcome = plan.mode + (f" ({','.join(plan.reasons)})" if plan.reasons else "")
    else:
        outcome = f"geweigerd ({error or 'onbekend'})"
    return (
        f"afspelen node={node_id} client={profile.client.name or '-'!r} "
        f"app={profile.client.app or '-'} base={profile.base} engines={_engines(profile)} "
        f"file={','.join(profile.file) or '-'} track_switch={int(profile.audio.track_switch)} "
        f"max={profile.max.height}p bron={probe.container or '-'} "
        f"video={_codec(profile, video.codec_string if video else None)} "
        f"audio={_codec(profile, audio.codec_string if audio else None)}"
        f"{f'/{audio.channels}ch' if audio and audio.channels else ''} -> {outcome}"
    )


def write(
    node_id: object,
    profile: ClientProfile,
    probe: Probe,
    audio: Stream | None,
    *,
    plan: Plan | None = None,
    error: str | None = None,
) -> None:
    """De regel in de log; een fout hierin breekt play nooit."""
    try:
        text = line(node_id, profile, probe, audio, plan=plan, error=error)
        log.info("%s", text)
        _keep(text)
    except Exception:  # noqa: BLE001 - alleen diagnose
        log.debug("afspeellog mislukt", exc_info=True)


# --- de melding van de speler (POST …/play-report) ----------------------------------------------

# Alleen vaste woorden en getallen: geen vrije tekst van de client in de log (security, backlog 11)
Code = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,40}$")]
REPORT_RATE = 10  # per gebruiker per minuut
REPORT_WINDOW_S = 60.0
_reports: dict[uuid.UUID, deque[float]] = {}


class PlayReport(BaseModel):
    """Wat de speler meldt als afspelen mislukt of terugvalt (backlog 4). Onbekende velden: 422."""

    model_config = ConfigDict(extra="forbid")

    event: Literal["failed", "fallback", "started"]
    engine: Literal["file", "mse", "mms", "hls", "none"] = "none"
    mode: Literal["direct", "remux", "transcode", "audio"] | None = None
    error: Code | None = None
    status: int | None = Field(default=None, ge=0, le=999)
    media_error: int | None = Field(default=None, ge=0, le=4)
    missing: Literal["audio", "picture"] | None = None
    at_s: float | None = Field(default=None, ge=0, le=1e6)
    # Bij started: tijd van open() tot het eerste beeld (backlog 21)
    ttff_ms: int | None = Field(default=None, ge=0, le=600_000)


def allow_report(user_id: uuid.UUID, now: float | None = None) -> bool:
    """Hooguit REPORT_RATE meldingen per gebruiker per minuut (de rest: 429)."""
    t = time.monotonic() if now is None else now
    q = _reports.setdefault(user_id, deque())
    while q and q[0] <= t - REPORT_WINDOW_S:
        q.popleft()
    if len(q) >= REPORT_RATE:
        return False
    q.append(t)
    if len(_reports) > 10_000:  # nooit onbegrensd groeien
        stale = [k for k, v in _reports.items() if not v or v[-1] <= t - REPORT_WINDOW_S]
        for key in stale:
            _reports.pop(key, None)
    return True


def report_line(node_id: object, client: str, r: PlayReport) -> str:
    parts = [
        f"afspeelmelding node={node_id} client={client[:64]!r} {r.event}",
        f"engine={r.engine}",
        f"mode={r.mode or '-'}",
        f"fout={r.error or '-'}" + (f"/{r.status}" if r.status is not None else ""),
        f"videofout={r.media_error if r.media_error is not None else '-'}",
    ]
    if r.missing:
        parts.append(f"ontbrak={r.missing}")
    if r.at_s is not None:
        parts.append(f"op={r.at_s:.1f}s")
    if r.ttff_ms is not None:
        parts.append(f"eerste_beeld={r.ttff_ms}ms")
    return " ".join(parts)


def write_report(node_id: object, client: str, r: PlayReport) -> None:
    try:
        text = report_line(node_id, client, r)
        log.info("%s", text)
        _keep(text)
    except Exception:  # noqa: BLE001 - alleen diagnose
        log.debug("afspeelmelding mislukt", exc_info=True)
