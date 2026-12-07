"""image: één beeld van PNG naar JPEG XL of terug (Tools → Afbeeldingen omzetten). Pillow kent
JPEG XL niet; ffmpeg (libjxl) wel. De rest van het omzetten (maat, draaien, ...) doet
app/convert/work.py met Pillow; deze opdracht doet alleen de laatste of de eerste stap.

    ffmpeg {eigen invoer: alleen png_pipe en jpegxl_pipe} -map 0:v:0 -frames:v 1
      {-c:v libjxl -distance D -effort 7 | -c:v png} -f image2pipe -fd 4 fd:

De uitvoer is een gewoon bestand dat de app opende (fd 4), zoals bij convert.
"""

from __future__ import annotations

import asyncio

from app.media.wire import Code
from app.media.worker import guard
from app.media.worker.args import IMAGE_DEMUXERS, IMAGE_MAX_BYTES, THREADS, ImageArgs
from app.media.worker.ops.stream import number
from app.media.worker.server import Context, OpError

OUT_FD = 4
LIMIT_S = 240.0
# Hooguit 100 megapixel (een grote panorama), zoals de grens van Pillow in de app
MAX_PIXELS = 100_000_000


def argv(a: ImageArgs) -> list[str]:
    out = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-nostats",
        "-max_alloc", "1073741824", "-protocol_whitelist", "fd,pipe",
        "-format_whitelist", ",".join(IMAGE_DEMUXERS), "-max_pixels", str(MAX_PIXELS),
        "-f", a.demuxer, "-fd", "3", "-i", "fd:",
        "-map", "0:v:0", "-frames:v", "1",
    ]  # fmt: skip
    if a.to == "jxl":
        out += ["-c:v", "libjxl", "-distance", number(a.distance), "-effort", "7"]
    else:
        out += ["-c:v", "png"]
    return out + ["-threads", str(THREADS), "-f", "image2pipe", "-fd", str(OUT_FD), "fd:"]


async def run(ctx: Context) -> dict:
    assert isinstance(ctx.args, ImageArgs)
    child = ctx.spawn(argv(ctx.args), inputs=ctx.inputs, extra=ctx.outputs, fsize=IMAGE_MAX_BYTES)
    try:
        async with asyncio.timeout(LIMIT_S):
            done = await child.wait()
    except TimeoutError:
        raise OpError(Code.TIMEOUT, f"image duurde langer dan {LIMIT_S:g} s") from None
    if done.rc != 0:
        reason = guard.why(child.pid)
        if reason:
            raise OpError(Code.FAILED, reason)
        raise OpError(Code.UNREADABLE, child.tail() or f"ffmpeg stopte met {done.rc}")
    return {"cpu_s": done.cpu_s}
