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

from app.media import profile as profiles
from app.media.types import ClientProfile, Plan, Probe, SourceInfo, Stream

log = logging.getLogger("uvicorn.error.afspelen")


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
        log.info("%s", line(node_id, profile, probe, audio, plan=plan, error=error))
    except Exception:  # noqa: BLE001 - alleen diagnose
        log.debug("afspeellog mislukt", exc_info=True)
