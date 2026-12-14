"""convert: audio of video omzetten naar een ander formaat (Tools → Converteren, ConvertX-achtig).

De argv komt uit gevalideerde argumenten (ConvertArgs: alleen vaste woorden en getallen; er
gaat nooit een vrije string naar ffmpeg). De invoer is die van stream (`_input`: de witte
lijsten, `-max_alloc`, de fd van de app); de uitvoer is een gewoon bestand dat de app opende
(fd 4: run.spawn zet de invoer op 3 en extra fd's daarna), zoals bij synth. Het fd-protocol kan
zoeken, dus mp4/mov krijgen hun moov aan het eind (faststart kan niet op een fd; afspelen en
downloaden werkt gewoon).

    ffmpeg {invoer, -ss start} [-t duur] -map 0:v:0 -map 0:a:0? -sn -dn
      {beeld: -c:v libx264 -crf .. | libvpx-vp9 | gif met palet} {geluid: -c:a ..}
      -threads 4 -f {muxer} -fd 4 fd:

RLIMIT_FSIZE is CONVERT_MAX_BYTES (de enige opdracht naast synth die schrijft). Hooguit elke
PROGRESS_S een `progress` met de tijd van ffmpeg; de app rekent met de duur van de probe het
percentage uit.
"""

from __future__ import annotations

import asyncio
import contextlib

from app.media.wire import Code
from app.media.worker import guard
from app.media.worker.args import CONVERT_MAX_BYTES, THREADS, VIDEO_TARGETS, ConvertArgs
from app.media.worker.ops.stream import PROGRESS_S, _input, number
from app.media.worker.server import Context, OpError

OUT_FD = 4  # invoer op 3, de uitvoer (extra) op 4

MUXER = {
    "mp4": "mp4", "mov": "mov", "mkv": "matroska", "webm": "webm", "gif": "gif",
    "mp3": "mp3", "m4a": "ipod", "aac": "adts", "ogg": "ogg", "opus": "opus", "flac": "flac",
    "wav": "wav",
}  # fmt: skip
AUDIO_CODEC = {
    "mp4": "aac", "mov": "aac", "mkv": "aac", "webm": "libopus", "mp3": "libmp3lame",
    "m4a": "aac", "aac": "aac", "ogg": "libvorbis", "opus": "libopus", "flac": "flac",
    "wav": "pcm_s16le",
}  # fmt: skip
LOSSLESS = frozenset({"flac", "wav"})
# CRF per kwaliteit: H.264 (mp4, mov, mkv) en VP9 (webm)
CRF_H264 = {"hoog": 18, "normaal": 23, "klein": 28}
CRF_VP9 = {"hoog": 28, "normaal": 33, "klein": 40}
GIF_FPS = 12
GIF_HEIGHT = 480


def _scale(height: int) -> str:
    """Hooguit `height` lijnen (nooit groter dan de bron), even maten voor de encoder."""
    return f"scale=-2:'trunc(min({height},ih)/2)*2'"


def _video_filters(a: ConvertArgs) -> list[str]:
    filters: list[str] = []
    if a.speed != 1.0:
        filters.append(f"setpts=PTS/{number(a.speed)}")
    fps = a.fps or (GIF_FPS if a.target == "gif" else 0)
    if fps:
        filters.append(f"fps={fps}")
    height = a.height or (GIF_HEIGHT if a.target == "gif" else 0)
    if height:
        filters.append(_scale(height))
    elif a.target != "gif":
        filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")  # yuv420p vraagt even maten
    return filters


def _audio_filters(a: ConvertArgs) -> list[str]:
    filters: list[str] = []
    if a.speed != 1.0:
        filters.append(f"atempo={number(a.speed)}")
    if a.normalize:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    return filters


def argv(a: ConvertArgs) -> list[str]:
    """De argv voor deze argumenten, zonder het voorvoegsel nice (dat zet Context.spawn)."""
    out = ["ffmpeg", *_input(a.demuxer, 3, a.start_s)]
    if a.end_s:
        out += ["-t", number(a.end_s - a.start_s)]
    video = a.video and a.target in VIDEO_TARGETS
    if video and a.target != "gif":
        out += ["-map", "0:v:0"]  # gif: de filter_complex kiest het beeld
    if a.audio and a.target != "gif":
        out += ["-map", "0:a:0" + ("?" if video else "")]
    out += ["-sn", "-dn"]
    if video and a.target == "gif":
        chain = ",".join(_video_filters(a))
        out += [
            "-filter_complex",
            f"[0:v:0]{chain},split[a][b];[a]palettegen=stats_mode=diff[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=3",
            "-loop", "0",
        ]  # fmt: skip
    elif video:
        out += ["-vf", ",".join(_video_filters(a))]
        if a.target == "webm":
            out += ["-c:v", "libvpx-vp9", "-crf", str(CRF_VP9[a.quality]), "-b:v", "0",
                    "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]  # fmt: skip
        else:
            out += ["-c:v", "libx264", "-preset", "medium", "-crf", str(CRF_H264[a.quality]),
                    "-pix_fmt", "yuv420p"]  # fmt: skip
            if a.target in ("mp4", "mov"):
                out += ["-tag:v", "avc1"]
    else:
        out += ["-vn"]
    if a.target == "gif" or not a.audio:
        out += ["-an"]
    else:
        filters = _audio_filters(a)
        if filters:
            out += ["-af", ",".join(filters)]
        codec = AUDIO_CODEC[a.target]
        out += ["-c:a", codec]
        if a.target not in LOSSLESS:
            out += ["-b:a", f"{a.audio_k}k"]
        if a.mono:
            out += ["-ac", "1"]
        elif codec in ("libopus", "libmp3lame", "aac", "libvorbis"):
            out += ["-ac", "2"]  # 5.1 naar stereo: de meeste spelers van een los bestand
        if codec == "libopus":
            out += ["-ar", "48000"]
    out += ["-threads", str(THREADS), "-f", MUXER[a.target], "-fd", str(OUT_FD), "fd:"]
    return out


async def run(ctx: Context) -> dict:
    assert isinstance(ctx.args, ConvertArgs)
    latest: list[tuple[int, float | None]] = []

    def progress(t_ms: int, speed: float | None) -> None:
        latest[:] = [(t_ms, speed)]

    child = ctx.spawn(
        argv(ctx.args),
        inputs=ctx.inputs,
        extra=ctx.outputs,
        fsize=CONVERT_MAX_BYTES,
        on_progress=progress,
    )
    waiter = asyncio.ensure_future(child.wait())
    try:
        sent: tuple[int, float | None] | None = None
        while True:
            done, _ = await asyncio.wait({waiter}, timeout=PROGRESS_S)
            if done:
                break
            if latest and latest[0] != sent:
                sent = latest[0]
                await ctx.progress(*sent)
        ended = waiter.result()
    finally:
        if not waiter.done():
            waiter.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await waiter
    if ended.rc != 0:
        reason = guard.why(child.pid)
        raise OpError(Code.FAILED, reason or child.tail() or f"ffmpeg stopte met {ended.rc}")
    return {"cpu_s": ended.cpu_s, "max_rss_kb": ended.max_rss_kb}
