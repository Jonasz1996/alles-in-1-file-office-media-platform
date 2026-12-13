#!/usr/bin/env python3
"""De ondertitelaar: maakt ondertitels met Whisper (whisper.cpp) op de RTX 3060 Ti.

Draait als eigen container op de node met de kaart (de GPU-node), naast de upscaler, en praat
met de app via /api/v1/whisper (token van /beheer → Media → Automatische ondertitels). Alleen de
standaardbibliotheek van Python; ffmpeg, nvidia-smi en whisper-cli (met CUDA) staan in de image.

De lus:

1. Elke minuut `claim`. De app geeft alleen werk binnen het venster (standaard :20-:35) en als
   de upscaler de kaart niet gebruikt, met `seconds_left`, het model en de VRAM-grens.
2. Het model naar /models (één keer; met WHISPER_MODEL_SHA256 gecontroleerd als die gezet is).
3. De audio uit de video (ffmpeg leest hem rechtstreeks via HTTP; alleen het geluid wordt
   bewaard, mono 16 kHz) naar /work/<job>/audio.wav, en in stukken van CHUNK_S seconden.
4. Per stuk, vanaf `chunks_done`: genoeg tijd en vrij videogeheugen? Dan whisper-cli op de GPU
   (SRT en JSON). Na het eerste stuk ligt de taal vast (anders kan elk stuk een andere kiezen).
   `progress` met het aantal klare stukken en de gehoorde taal.
5. Alles klaar: de stukken samen tot één SRT (tijden verschoven per stuk, opnieuw genummerd) en
   als `result?lang=<taal>` naar de app. Dan /work/<job> weg.

Een fout in een stuk: nog twee keer proberen, dan `fail` met een korte reden. Een fout in de job
zelf (de werkmap, het model, de audio): de volgende minuut opnieuw, en de derde keer na elkaar
`fail`, zodat een job die nooit kan lukken de kaart niet bezet houdt.

De werkmappen (bugfixronde 1 van 8/12, `Permission denied: '/work/<job>'`): de container start als
root, zet /work en /models op de dienstgebruiker (WHISPER_UID, standaard 10002; een bind mount die
Docker of ClusterForge maakte, is van root) en werkt daarna als die gebruiker, nooit als root.
Start de container toch als een andere gebruiker en is een map niet schrijfbaar, dan een map in
/tmp van de container, met één regel in de log.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = os.environ.get("PLATFORM_URL", "").rstrip("/")
TOKEN = os.environ.get("WHISPER_TOKEN", "")
WORK = Path(os.environ.get("WHISPER_WORK", "/work"))
MODELS = Path(os.environ.get("WHISPER_MODELS", "/models"))
MODEL_BASE = os.environ.get(
    "WHISPER_MODEL_URL", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
).rstrip("/")
MODEL_SHA256 = os.environ.get("WHISPER_MODEL_SHA256", "").strip().lower()
GPU = os.environ.get("WHISPER_GPU", "0")
THREADS = os.environ.get("WHISPER_THREADS", "4")
UID = int(os.environ.get("WHISPER_UID", "10002"))
CHUNK_S = 300
POLL_S = 60
SAFETY = 1.5
TRIES = 3


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# --- pure stukjes (getest in api/tests/arr/test_ondertitelaar_script.py) -----------------------


def chunks(duration_s: float, chunk_s: int = CHUNK_S) -> int:
    return max(1, math.ceil(duration_s / chunk_s))


def time_enough(seconds_left: float, last_chunk_s: float | None) -> bool:
    """Nog een stuk beginnen? Het eerste stuk (met het model laden) schatten we op 90 s."""
    need = (last_chunk_s if last_chunk_s is not None else 90.0) * SAFETY
    return seconds_left >= need


def vram_free_mb(smi_output: str) -> int | None:
    """Uit `nvidia-smi --query-gpu=memory.total,memory.used --format=csv,noheader,nounits`."""
    try:
        total, used = (int(x.strip()) for x in smi_output.strip().splitlines()[0].split(","))
    except (ValueError, IndexError):
        return None
    return total - used


TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")


def _ms(stamp: str) -> int:
    m = TIME.fullmatch(stamp.strip())
    if not m:
        raise ValueError(stamp)
    h, mi, s, ms = (int(x) for x in m.groups())
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def _stamp(ms: int) -> str:
    ms = max(0, ms)
    h, rest = divmod(ms, 3_600_000)
    mi, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{h:02d}:{mi:02d}:{s:02d},{ms:03d}"


def parse_srt(text: str) -> list[tuple[int, int, str]]:
    """[(begin_ms, eind_ms, tekst)] uit een SRT; blokken zonder tijden of tekst vallen weg."""
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = [ln for ln in block.splitlines() if ln.strip()]
        at = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if at is None:
            continue
        begin, _, end = lines[at].partition("-->")
        body = "\n".join(lines[at + 1 :]).strip()
        try:
            cue = (_ms(begin), _ms(end.split()[0] if end.split() else end), body)
        except ValueError:
            continue
        if body:
            out.append(cue)
    return out


# Wat Whisper verzint in stilte of bij muziek: zulke regels laten we weg
NOISE = re.compile(r"^[\s\[\(♪*.-]*(music|muziek|applause|silence|stilte)?[\s\]\)♪*.-]*$", re.I)


def merge(parts: list[str], chunk_s: int = CHUNK_S) -> str:
    """De SRT's van de stukken (in volgorde) tot één, met de tijden verschoven en opnieuw
    genummerd. Lege regels en ruis ("♪", "[Music]") vallen weg, net als dezelfde tekst twee keer
    vlak na elkaar (Whisper herhaalt zich soms)."""
    cues: list[tuple[int, int, str]] = []
    for n, text in enumerate(parts):
        shift = n * chunk_s * 1000
        for begin, end, body in parse_srt(text):
            if NOISE.match(body):
                continue
            if cues and cues[-1][2] == body and begin + shift - cues[-1][1] < 2000:
                cues[-1] = (cues[-1][0], end + shift, body)
                continue
            cues.append((begin + shift, end + shift, body))
    return "".join(
        f"{i}\n{_stamp(b)} --> {_stamp(e)}\n{body}\n\n" for i, (b, e, body) in enumerate(cues, 1)
    )


def language_of(whisper_json: str) -> str | None:
    """De taal uit de JSON van whisper-cli (-oj): {"result": {"language": "en"}, ...}."""
    try:
        lang = json.loads(whisper_json).get("result", {}).get("language")
    except (ValueError, AttributeError):
        return None
    return lang if isinstance(lang, str) and re.fullmatch(r"[a-z]{2,3}", lang) else None


# --- de app -------------------------------------------------------------------------------------


def call(method: str, path: str, body: dict | bytes | None = None) -> tuple[int, dict | None]:
    raw_body = body if isinstance(body, bytes) else None
    data = raw_body if raw_body is not None else (json.dumps(body).encode() if body else None)
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    if data is not None:
        req.add_header(
            "Content-Type", "application/x-subrip" if raw_body is not None else "application/json"
        )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            if r.status == 204:  # waarom er niets te doen is (uit, venster, de kaart is bezig...)
                note = r.headers.get("X-Platform-Note")
                return r.status, ({"note": note} if note else None)
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


# --- ffmpeg, het model en whisper ---------------------------------------------------------------


def run(cmd: list[str]) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        tail = (done.stderr or "").strip().splitlines()[-1:] or ["?"]
        raise RuntimeError(f"{Path(cmd[0]).name}: {tail[0][:150]}")
    return done.stdout


def model_path(name: str) -> Path:
    """Het model (ggml-<naam>.bin) in /models; ophalen als het er nog niet is."""
    path = MODELS / f"ggml-{name}.bin"
    if path.exists():
        return path
    MODELS.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    log(f"model {name} ophalen")
    digest = hashlib.sha256()
    with urllib.request.urlopen(f"{MODEL_BASE}/ggml-{name}.bin", timeout=120) as r:
        with tmp.open("wb") as f:
            while block := r.read(4 * 1024 * 1024):
                digest.update(block)
                f.write(block)
    if MODEL_SHA256 and digest.hexdigest() != MODEL_SHA256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"model {name}: sha256 klopt niet")
    tmp.rename(path)
    log(f"model {name}: sha256 {digest.hexdigest()}")
    return path


def audio(job: str, folder: Path) -> tuple[Path, float]:
    """De audio als mono 16 kHz WAV; ffmpeg leest de video rechtstreeks bij de app."""
    wav = folder / "audio.wav"
    if not wav.exists():
        tmp = folder / "audio.part.wav"
        run(["ffmpeg", "-nostdin", "-v", "error", "-y",
             "-headers", f"Authorization: Bearer {TOKEN}\r\n",
             "-i", f"{URL}/api/v1/whisper/jobs/{job}/source",
             "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
             str(tmp)])  # fmt: skip
        tmp.rename(wav)
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
               str(wav)])  # fmt: skip
    return wav, float(json.loads(out)["format"]["duration"])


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


def do_chunk(wav: Path, folder: Path, n: int, model: Path, lang: str, task: str) -> str | None:
    """Eén stuk door whisper-cli; geeft de taal die hij hoorde (uit de JSON)."""
    piece = folder / f"chunk_{n:04d}.wav"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(n * CHUNK_S), "-t", str(CHUNK_S),
         "-i", str(wav), "-c", "copy", str(piece)])  # fmt: skip
    prefix = folder / f"chunk_{n:04d}.part"
    cmd = ["whisper-cli", "-m", str(model), "-f", str(piece), "-l", lang, "-t", THREADS,
           "-osrt", "-oj", "-of", str(prefix), "-np"]  # fmt: skip
    if task == "translate":
        cmd.append("-tr")
    run(cmd)
    # whisper-cli plakt de extensie achter -of: chunk_0000.part.srt en .part.json. Niet
    # with_suffix: dat vervangt ".part" (online-test 13/12: "No such file or directory:
    # /work/<uuid>/chunk_0000.json")
    srt, data = _output(prefix, ".srt"), _output(prefix, ".json")
    found = language_of(data.read_text(errors="replace")) if data.exists() else None
    srt.rename(folder / f"chunk_{n:04d}.srt")
    piece.unlink(missing_ok=True)
    data.unlink(missing_ok=True)
    return found


def _output(prefix: Path, ext: str) -> Path:
    """Waar whisper-cli het bestand neerzette: achter -of geplakt, of (oudere versies) met de
    extensie in de plaats van de laatste."""
    glued = Path(f"{prefix}{ext}")
    return (
        glued if glued.exists() or not prefix.with_suffix(ext).exists() else prefix.with_suffix(ext)
    )


# --- de werkmappen ------------------------------------------------------------------------------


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
    """Als root gestart: de werkmappen van de dienstgebruiker maken en daarna als die verder."""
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
    (bugfixronde 1 van 8/12: een vaste rechtenfout hield de job "bezig", elke minuut opnieuw, en
    zo kreeg de upscaler de kaart nooit). Geeft de stand voor de log."""
    job = claim["id"]
    try:
        work(claim)
    except NETWORK as exc:
        return f"de app op {URL} is niet bereikbaar: {exc}"
    except Exception as exc:  # noqa: BLE001 - elke andere fout telt
        n = errors[job] = errors.get(job, 0) + 1
        reason = f"{type(exc).__name__}: {exc}"[:200]
        if n < TRIES:
            return f"fout bij {claim.get('name', job)} ({n} van {TRIES}): {reason}"
        errors.pop(job, None)
        try:
            call("POST", f"/api/v1/whisper/jobs/{job}/fail", {"reason": reason})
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
    model = model_path(claim["model"])
    wav, duration = audio(job, folder)
    total = chunks(duration)
    task = claim["task"]
    lang = claim["language"]
    left = float(claim["seconds_left"])
    started = time.monotonic()
    last: float | None = None
    n = int(claim["chunks_done"])
    log(f"{claim['name']}: stuk {n} van {total}, taal {lang}, {int(left)} s in het venster")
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
        heard = None
        for attempt in range(TRIES):
            try:
                heard = do_chunk(wav, folder, n, model, lang, task)
                break
            except (RuntimeError, OSError) as exc:
                if attempt == TRIES - 1:
                    call("POST", f"/api/v1/whisper/jobs/{job}/fail", {"reason": str(exc)[:200]})
                    shutil.rmtree(folder, ignore_errors=True)
                    return
        last = time.monotonic() - t0
        n += 1
        body: dict = {"chunks_done": n, "chunks_total": total}
        if lang == "auto" and heard:
            lang = heard  # de rest van de film in dezelfde taal
            body["detected"] = heard
        status, answer = call("POST", f"/api/v1/whisper/jobs/{job}/progress", body)
        if status == 409:
            log("geannuleerd")
            shutil.rmtree(folder, ignore_errors=True)
            return
        if answer is not None:
            left, started = float(answer["seconds_left"]), time.monotonic()
    parts = [(folder / f"chunk_{i:04d}.srt").read_text(errors="replace") for i in range(total)]
    out_lang = "en" if task == "translate" else (lang if lang != "auto" else "und")
    status, _ = call("PUT", f"/api/v1/whisper/jobs/{job}/result?lang={out_lang}",
                     merge(parts).encode())  # fmt: skip
    if status == 204:
        log(f"{claim['name']}: klaar ({out_lang})")
        shutil.rmtree(folder, ignore_errors=True)
    else:
        log(f"de ondertitel kwam niet aan ({status}); volgende ronde opnieuw")


def main() -> int:
    global WORK, MODELS
    prepare([WORK, MODELS])
    if not URL or not TOKEN:
        log("PLATFORM_URL en WHISPER_TOKEN ontbreken")
        return 2
    WORK = usable(WORK, "ondertitelaar-work")
    MODELS = usable(MODELS, "ondertitelaar-models")
    log(f"verbinden met {URL}")
    last = ""
    errors: dict[str, int] = {}
    while True:
        try:
            status, claim = call("POST", "/api/v1/whisper/claim")
            if status == 200 and claim:
                state = attempt(claim, errors)
            elif status == 204:
                why = (claim or {}).get("note") or "uit, buiten het venster of lege rij"
                state = f"aangemeld bij de app; niets te doen ({why})"
            elif status == 401:
                state = "de app weigert het token (zie /beheer → Media)"
            else:
                state = f"de app antwoordt {status} op {URL}/api/v1/whisper/claim"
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
