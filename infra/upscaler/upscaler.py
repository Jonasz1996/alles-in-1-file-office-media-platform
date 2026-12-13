#!/usr/bin/env python3
"""De upscaler (fase 11, stap 5c): vergroot video's en foto's vooraf met AI op de RTX 3060 Ti.

Draait als eigen container op de node met de kaart (jbogaertmedia2) en praat met de app via
/api/v1/upscaler (token van /beheer → Media → AI-upscaling). Alleen de standaardbibliotheek van
Python; ffmpeg (met NVENC), ffprobe, nvidia-smi en realesrgan-ncnn-vulkan staan in de image.

De lus:

1. Elke minuut `claim`. De app geeft alleen werk binnen het venster (standaard :20-:35), met
   `seconds_left`, de VRAM-grens, het soort (video of image) en het model (preset):
   - natuurlijk: realesrgan-x4plus (foto's en film; ×4, voor ×2 daarna lanczos), het beste
     voor echte beelden maar per beeld traag;
   - animatie: bij een foto realesrgan-x4plus-anime, bij een video realesr-animevideov3 (×2,
     snel; ook bruikbaar voor gewone video).
   Een foto: in één keer (png erin, ×4 of ×2 eruit als png); de app maakt er weer een jpg, png
   of webp van, met de EXIF van het origineel. Meer dan MAX_PIXELS: dan ×2, en anders `fail`.
2. Het origineel naar /work/<job>/source (hervat met Range als het half binnen is).
3. In stukken van SEGMENT_S seconden, vanaf `segments_done`:
   - genoeg tijd over voor nog een stuk (de duur van het vorige stuk × 1,3), en genoeg vrij
     videogeheugen (`nvidia-smi`)? Anders stoppen tot het volgende venster;
   - ffmpeg pakt de beelden van dat stuk uit (CPU) als PNG;
   - realesrgan-ncnn-vulkan vergroot ze ×2 (GPU), met een tile-grootte naar de VRAM-grens;
   - ffmpeg codeert ze met hevc_nvenc tot seg_NNNNN.mkv en ruimt de PNG's op;
   - `progress` met het aantal klare stukken (de app zegt hoeveel tijd er nog is).
4. Alle stukken klaar: aan elkaar (zonder opnieuw coderen), met de audio en ondertitels van het
   origineel erbij, en als `result` naar de app. Dan /work/<job> weg.

Een fout in een stuk: nog twee keer proberen, dan `fail` met een korte reden. Een fout in de job
zelf (de werkmap, het origineel ophalen): de volgende minuut opnieuw, en de derde keer na elkaar
`fail`, zodat een job die nooit kan lukken de kaart niet bezet houdt.

De werkmap (bugfixronde 1 van 8/12, zoals `Permission denied: '/work/<job>'` bij de
ondertitelaar): de container start als root, zet /work op de dienstgebruiker (UPSCALER_UID,
standaard 10001; een bind mount die Docker of ClusterForge maakte, is van root) en werkt daarna
als die gebruiker, nooit als root. Start de container toch als een andere gebruiker en is /work
niet schrijfbaar, dan een map in /tmp van de container, met één regel in de log.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

URL = os.environ.get("PLATFORM_URL", "").rstrip("/")
TOKEN = os.environ.get("UPSCALER_TOKEN", "")
WORK = Path(os.environ.get("UPSCALER_WORK", "/work"))
GPU = os.environ.get("UPSCALER_GPU", "0")
UID = int(os.environ.get("UPSCALER_UID", "10001"))
SEGMENT_S = 10
# Met het fotomodel worden de tijdelijke beelden 4× zo groot (×4, daarna pas ×2): kortere stukken
SEGMENT_S_NATURAL = 2
MAX_PIXELS = 200_000_000
POLL_S = 60
SAFETY = 1.3
TRIES = 3


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# --- pure stukjes (getest in api/tests/arr/test_upscaler_script.py) ----------------------------


def segments(duration_s: float, segment_s: int = SEGMENT_S) -> int:
    return max(1, math.ceil(duration_s / segment_s))


def segment_s(preset: str) -> int:
    return SEGMENT_S_NATURAL if preset == "natuurlijk" else SEGMENT_S


@dataclass(frozen=True)
class Plan:
    model: str  # het model van realesrgan-ncnn-vulkan
    native: int  # de schaal van het model zelf (-s)
    scale: int  # wat er gevraagd is; kleiner dan native: daarna lanczos omlaag


def plan(kind: str, preset: str, scale: int) -> Plan:
    """Welk model, en hoe naar de gevraagde schaal."""
    if kind == "video" and preset != "natuurlijk":
        return Plan("realesr-animevideov3", 2, 2)
    model = "realesrgan-x4plus-anime" if preset == "animatie" else "realesrgan-x4plus"
    return Plan(model, 4, scale)


def image_scale(width: int, height: int, scale: int) -> int | None:
    """De schaal voor een foto onder MAX_PIXELS: de gevraagde, anders ×2, anders None."""
    for s in (scale, 2):
        if s <= scale and width * height * s * s <= MAX_PIXELS:
            return s
    return None


def tile_for(vram_mb: int) -> int:
    """De tile-grootte van realesrgan-ncnn-vulkan voor deze VRAM-grens (0 = automatisch, dat
    neemt te veel)."""
    if vram_mb >= 6144:
        return 400
    if vram_mb >= 4096:
        return 256
    if vram_mb >= 2048:
        return 128
    return 64


def time_enough(seconds_left: float, last_segment_s: float | None) -> bool:
    """Nog een stuk beginnen? Het eerste stuk schatten we op 60 s."""
    need = (last_segment_s if last_segment_s is not None else 60.0) * SAFETY
    return seconds_left >= need


def vram_free_mb(smi_output: str) -> int | None:
    """Uit `nvidia-smi --query-gpu=memory.total,memory.used --format=csv,noheader,nounits`."""
    try:
        total, used = (int(x.strip()) for x in smi_output.strip().splitlines()[0].split(","))
    except (ValueError, IndexError):
        return None
    return total - used


# --- de app -------------------------------------------------------------------------------------


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            if r.status == 204:  # waarom er niets te doen is (uit, venster, de kaart is bezig...)
                note = r.headers.get("X-Platform-Note")
                return r.status, ({"note": note} if note else None)
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def download(job: str, size: int, dest: Path) -> None:
    have = dest.stat().st_size if dest.exists() else 0
    if have == size:
        return
    req = urllib.request.Request(f"{URL}/api/v1/upscaler/jobs/{job}/source")
    req.add_header("Authorization", f"Bearer {TOKEN}")
    if have:
        req.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(req, timeout=120) as r, dest.open("ab" if have else "wb") as f:
        if have and r.status != 206:
            f.truncate(0)
        shutil.copyfileobj(r, f, 4 * 1024 * 1024)


def upload(job: str, path: Path, content_type: str = "video/x-matroska") -> int:
    parts = urlsplit(URL)
    conn_cls = (
        http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    )
    conn = conn_cls(parts.netloc, timeout=600)
    size = path.stat().st_size
    conn.putrequest("PUT", f"{parts.path}/api/v1/upscaler/jobs/{job}/result")
    conn.putheader("Authorization", f"Bearer {TOKEN}")
    conn.putheader("Content-Type", content_type)
    conn.putheader("Content-Length", str(size))
    conn.endheaders()
    with path.open("rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            conn.send(chunk)
    status = conn.getresponse().status
    conn.close()
    return status


# --- ffmpeg en het model ------------------------------------------------------------------------


def run(cmd: list[str]) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        tail = (done.stderr or "").strip().splitlines()[-1:] or ["?"]
        if gpu_problem(done.stderr or ""):
            _gpu.update(at=time.monotonic(), error=tail[0][:150])
            raise NoGpu(f"{Path(cmd[0]).name}: {tail[0][:150]}")
        raise RuntimeError(f"{Path(cmd[0]).name}: {tail[0][:150]}")


@dataclass
class Probe:
    duration: float
    fps: str


def probe(source: Path) -> Probe:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=avg_frame_rate:format=duration", "-of", "json", str(source)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    data = json.loads(out)
    fps = data["streams"][0].get("avg_frame_rate") or "24000/1001"
    return Probe(float(data["format"]["duration"]), fps if fps != "0/0" else "24000/1001")


def free_vram() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--id={GPU}", "--query-gpu=memory.total,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip
    except (OSError, subprocess.CalledProcessError):
        return None
    return vram_free_mb(out)


def do_segment(
    source: Path, folder: Path, n: int, info: Probe, vram_mb: int, p: Plan, seg_s: int
) -> None:
    frames, big = folder / "frames", folder / "big"
    for d in (frames, big):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(n * seg_s), "-t", str(seg_s),
         "-i", str(source), "-map", "0:v:0", "-vf", f"fps={info.fps}", "-compression_level", "1",
         str(frames / "%06d.png")])  # fmt: skip
    if not any(frames.iterdir()):
        return  # na het laatste beeld: leeg stuk
    run(["realesrgan-ncnn-vulkan", "-i", str(frames), "-o", str(big), "-n", p.model,
         "-s", str(p.native), "-t", str(tile_for(vram_mb)), "-g", GPU, "-f", "png"])  # fmt: skip
    shrink = (
        ["-vf", f"scale=iw*{p.scale}/{p.native}:-2:flags=lanczos"] if p.scale < p.native else []
    )
    tmp = folder / f"seg_{n:05d}.part.mkv"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", info.fps,
         "-i", str(big / "%06d.png"), *shrink, "-c:v", "hevc_nvenc", "-preset", "p5",
         "-rc", "vbr", "-cq", "20", "-pix_fmt", "p010le", str(tmp)])  # fmt: skip
    tmp.rename(folder / f"seg_{n:05d}.mkv")
    shutil.rmtree(frames, ignore_errors=True)
    shutil.rmtree(big, ignore_errors=True)


def image_size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def do_image(source: Path, folder: Path, claim: dict) -> Path:
    """Een foto: naar png (ffmpeg leest jpg, webp, bmp en tiff), het model, en zo nodig lanczos
    omlaag naar de gevraagde schaal. Geeft de png van het resultaat."""
    w, h = image_size(source)
    scale = image_scale(w, h, int(claim["scale"]))
    if scale is None:
        raise RuntimeError("de foto is te groot om te vergroten")
    p = plan("image", claim["preset"], scale)
    flat, big, out = folder / "in.png", folder / "big.png", folder / "result.png"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source), "-frames:v", "1",
         str(flat)])  # fmt: skip
    run(["realesrgan-ncnn-vulkan", "-i", str(flat), "-o", str(big), "-n", p.model,
         "-s", str(p.native), "-t", str(tile_for(int(claim["vram_mb"]))), "-g", GPU,
         "-f", "png"])  # fmt: skip
    if p.scale < p.native:
        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(big), "-vf",
             f"scale={w * p.scale}:{h * p.scale}:flags=lanczos", str(out)])  # fmt: skip
    else:
        big.rename(out)
    return out


def finish(source: Path, folder: Path, total: int) -> Path:
    listing = folder / "list.txt"
    names = [
        f"file 'seg_{n:05d}.mkv'" for n in range(total) if (folder / f"seg_{n:05d}.mkv").exists()
    ]
    listing.write_text("\n".join(names) + "\n")
    video = folder / "video.mkv"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0",
         "-i", str(listing), "-c", "copy", str(video)])  # fmt: skip
    result = folder / "result.mkv"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-i", str(source),
         "-map", "0:v:0", "-map", "1:a?", "-map", "1:s?", "-c", "copy", str(result)])  # fmt: skip
    return result


# --- de GPU (testronde 13/12) ------------------------------------------------------------------
# "realesrgan-ncnn-vulkan: invalid gpu device": de helper claimde jobs zonder bruikbare Vulkan-GPU
# en liet ze één voor één mislukken (Paris has Fallen S01E05-07). Nu: eerst een klein beeldje
# proberen; geen GPU = niet claimen, de app één keer de reden geven, later opnieuw kijken.

GPU_CHECK_S = 600
GPU_ERRORS = ("invalid gpu device", "vkcreateinstance", "vkenumeratephysicaldevices",
              "no vulkan", "failed to create gpu instance")  # fmt: skip
_gpu: dict[str, object] = {"at": 0.0, "error": None}


class NoGpu(RuntimeError):
    """realesrgan-ncnn-vulkan vindt geen bruikbare Vulkan-GPU: geen fout van de job."""


def gpu_problem(text: str) -> bool:
    low = text.lower()
    return any(e in low for e in GPU_ERRORS)


def gpu_error(force: bool = False) -> str | None:
    """None als realesrgan-ncnn-vulkan een klein beeldje kan vergroten op GPU, anders de reden.
    Bewaard voor GPU_CHECK_S seconden."""
    now = time.monotonic()
    if not force and _gpu["at"] and now - float(_gpu["at"]) < GPU_CHECK_S:  # type: ignore[arg-type]
        return _gpu["error"]  # type: ignore[return-value]
    error: str | None = None
    with tempfile.TemporaryDirectory(prefix="gpu-test-") as tmp:
        small, big = Path(tmp) / "klein.png", Path(tmp) / "groot.png"
        try:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=16x16",
                 "-frames:v", "1", str(small)],
                capture_output=True, timeout=60, check=True,
            )  # fmt: skip
            done = subprocess.run(
                ["realesrgan-ncnn-vulkan", "-i", str(small), "-o", str(big), "-n",
                 "realesr-animevideov3", "-s", "2", "-g", GPU],
                capture_output=True, text=True, timeout=120,
            )  # fmt: skip
            out = f"{done.stdout}\n{done.stderr}"
            if done.returncode != 0 or gpu_problem(out) or not big.exists():
                lines = [ln for ln in out.strip().splitlines() if ln.strip()]
                pick = next((ln for ln in lines if gpu_problem(ln)), lines[-1] if lines else "")
                error = (pick or f"exitcode {done.returncode}").strip()[:150]
        except FileNotFoundError as exc:
            error = f"{exc.filename or 'programma'} ontbreekt"
        except (subprocess.SubprocessError, OSError) as exc:
            error = f"{type(exc).__name__}: {exc}"[:150]
    _gpu.update(at=now, error=error)
    return error


# --- de werkmap ---------------------------------------------------------------------------------


def own(top: Path, uid: int, gid: int) -> None:
    """De map en alles erin van uid:gid (symlinks niet volgen)."""
    paths = [str(top)]
    for root, dirs, files in os.walk(top):
        paths += [os.path.join(root, name) for name in dirs + files]
    for path in paths:
        st = os.lstat(path)
        if (st.st_uid, st.st_gid) != (uid, gid):
            os.lchown(path, uid, gid)


def prepare(dirs: list[Path], uid: int = UID) -> None:
    """Als root gestart: de werkmap van de dienstgebruiker maken en daarna als die verder."""
    if os.getuid() != 0:
        return
    for top in dirs:
        try:
            top.mkdir(parents=True, exist_ok=True)
            own(top, uid, uid)
        except OSError as exc:
            log(f"kon {top} niet klaarzetten voor uid {uid}: {exc}")
    os.setgroups([])
    os.setgid(uid)
    os.setuid(uid)


def writable(path: Path) -> bool:
    """Echt een bestand proberen te maken: os.access zegt op sommige mounts ja (FUSE, NFS met
    root_squash) terwijl schrijven faalt."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".schrijftest-{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def usable(wanted: Path, spare_name: str) -> Path:
    """De werkmap, of (niet schrijfbaar) een map in /tmp van de container, met één regel uitleg."""
    if writable(wanted):
        return wanted
    spare = Path(tempfile.gettempdir()) / spare_name
    spare.mkdir(parents=True, exist_ok=True)
    log(
        f"{wanted} is niet schrijfbaar voor uid {os.getuid()}: tijdelijk {spare} in de container"
        f" (start de container als root, of zet {wanted} op eigenaar {os.getuid()})"
    )
    return spare


# --- de lus -------------------------------------------------------------------------------------

# Een fout van het netwerk (de app herstart): geen fout van de job
NETWORK = (urllib.error.URLError, ConnectionError, TimeoutError, http.client.HTTPException)


def attempt(claim: dict, errors: dict[str, int]) -> str:
    """Eén job, met een teller van fouten na elkaar per job; de derde = `fail` met de reden
    (bugfixronde 1 van 8/12: een job die elke minuut op dezelfde fout stukloopt, blijft anders
    "bezig" en houdt de kaart bezet). Geeft de stand voor de log."""
    job = claim["id"]
    try:
        work(claim)
    except NETWORK as exc:
        return f"de app op {URL} is niet bereikbaar: {exc}"
    except NoGpu as exc:
        # De job blijft lopen en gaat verder zodra er weer een GPU is (claim hervat hem)
        return f"geen bruikbare GPU, {claim.get('name', job)} wacht: {exc}"
    except Exception as exc:  # noqa: BLE001 - elke andere fout telt
        n = errors[job] = errors.get(job, 0) + 1
        reason = f"{type(exc).__name__}: {exc}"[:200]
        if n < TRIES:
            return f"fout bij {claim.get('name', job)} ({n} van {TRIES}): {reason}"
        errors.pop(job, None)
        try:
            call("POST", f"/api/v1/upscaler/jobs/{job}/fail", {"reason": reason})
        except Exception:  # noqa: BLE001 - dan geeft de app hem de volgende keer opnieuw
            pass
        shutil.rmtree(WORK / job, ignore_errors=True)
        return f"{claim.get('name', job)} mislukt: {reason}"
    errors.pop(job, None)
    return "aan het werk"


def work(claim: dict) -> None:
    job = claim["id"]
    folder = WORK / job
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "source"
    download(job, int(claim["size"]), source)
    if claim.get("kind") == "image":
        work_image(claim, folder, source)
        return
    preset = claim.get("preset", "animatie")
    p = plan("video", preset, int(claim["scale"]))
    seg_s = segment_s(preset)
    info = probe(source)
    total = segments(info.duration, seg_s)
    left = float(claim["seconds_left"])
    started = time.monotonic()
    last: float | None = None
    n = int(claim["segments_done"])
    log(f"{claim['name']}: stuk {n} van {total} ({p.model}), {int(left)} s in het venster")
    while n < total:
        remaining = left - (time.monotonic() - started)
        if not time_enough(remaining, last):
            log("het venster gaat dicht: verder in het volgende")
            return
        free = free_vram()
        if free is not None and free < int(claim["vram_mb"]):
            log(f"te weinig vrij videogeheugen ({free} MB): later verder")
            return
        t0 = time.monotonic()
        for attempt in range(TRIES):
            try:
                do_segment(source, folder, n, info, int(claim["vram_mb"]), p, seg_s)
                break
            except NoGpu:
                raise
            except RuntimeError as exc:
                if attempt == TRIES - 1:
                    call("POST", f"/api/v1/upscaler/jobs/{job}/fail", {"reason": str(exc)[:200]})
                    shutil.rmtree(folder, ignore_errors=True)
                    return
        last = time.monotonic() - t0
        n += 1
        status, body = call(
            "POST",
            f"/api/v1/upscaler/jobs/{job}/progress",
            {"segments_done": n, "segments_total": total},
        )
        if status == 409:
            log("geannuleerd")
            shutil.rmtree(folder, ignore_errors=True)
            return
        if body is not None:
            left, started = float(body["seconds_left"]), time.monotonic()
    result = finish(source, folder, total)
    deliver(claim, folder, result, "video/x-matroska")


def work_image(claim: dict, folder: Path, source: Path) -> None:
    job = claim["id"]
    free = free_vram()
    if free is not None and free < int(claim["vram_mb"]):
        log(f"te weinig vrij videogeheugen ({free} MB): later verder")
        return
    try:
        result = do_image(source, folder, claim)
    except NoGpu:
        raise
    except (RuntimeError, subprocess.CalledProcessError, KeyError, ValueError) as exc:
        call("POST", f"/api/v1/upscaler/jobs/{job}/fail", {"reason": str(exc)[:200]})
        shutil.rmtree(folder, ignore_errors=True)
        return
    call("POST", f"/api/v1/upscaler/jobs/{job}/progress", {"segments_done": 1, "segments_total": 1})
    deliver(claim, folder, result, "image/png")


def deliver(claim: dict, folder: Path, result: Path, content_type: str) -> None:
    status = upload(claim["id"], result, content_type)
    if status == 204:
        log(f"{claim['name']}: klaar")
        shutil.rmtree(folder, ignore_errors=True)
    else:
        log(f"het resultaat kwam niet aan ({status}); volgende ronde opnieuw")


def main() -> int:
    global WORK
    prepare([WORK])
    if not URL or not TOKEN:
        log("PLATFORM_URL en UPSCALER_TOKEN ontbreken")
        return 2
    WORK = usable(WORK, "upscaler-work")
    log(f"verbinden met {URL}")
    last = ""
    errors: dict[str, int] = {}
    while True:
        try:
            no_gpu = gpu_error()
            if no_gpu:
                # Niet claimen; de app hoort de reden (één melding voor de beheerder)
                status, claim = call("POST", "/api/v1/upscaler/claim", {"gpu_error": no_gpu})
                state = f"geen bruikbare GPU ({no_gpu}); over {GPU_CHECK_S // 60} min opnieuw"
            else:
                status, claim = call("POST", "/api/v1/upscaler/claim")
            if no_gpu:
                pass
            elif status == 200 and claim:
                state = attempt(claim, errors)
            elif status == 204:
                why = (claim or {}).get("note") or "uit, buiten het venster of lege rij"
                state = f"aangemeld bij de app; niets te doen ({why})"
            elif status == 401:
                state = "de app weigert het token (zie /beheer → Media)"
            else:
                state = f"de app antwoordt {status} op {URL}/api/v1/upscaler/claim"
        except Exception as exc:  # noqa: BLE001 - de volgende ronde probeert het opnieuw
            state = f"de app op {URL} is niet bereikbaar: {exc}"
        # Elke verandering één keer in de log (bug 4 van 6/12: zonder log zag je niet waarom
        # hij zich niet aanmeldde)
        if state != last:
            log(state)
            last = state
        time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())
