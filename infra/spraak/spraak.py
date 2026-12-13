#!/usr/bin/env python3
"""De spraakdienst van Jarvis (plugin jarvis, docs/jarvis.md): spraak naar tekst en tekst naar
spraak, op de processor (CPU). Alleen de standaardbibliotheek van Python.

- Spraak naar tekst: whisper.cpp (MIT), dezelfde motor als de ondertitelaar, maar als
  `whisper-server` die het model in het geheugen houdt (127.0.0.1:8090, niet van buiten). Het
  model (standaard ggml-small-q5_1.bin, ±190 MB) komt bij de eerste start in /models.
- Tekst naar spraak: Piper (MIT). De stemmen (een .onnx met een .onnx.json) komen bij het eerste
  gebruik in /models/piper. Geen stem te halen: /tts geeft 404 en de browser leest zelf voor.

Geen grafische kaart: de RTX 3060 Ti is in vensters verdeeld (ondertitelaar, upscaler, het
AI-verslag) en Jarvis moet altijd meteen antwoorden. Een kort commando duurt op 4 kernen ±1 s.

De app (en alleen de app) praat met deze dienst, met `Authorization: Bearer <SPRAAK_TOKEN>`:

    GET  /health                    {"stt": true, "tts": true, "model": "small-q5_1", ...}
    POST /stt?lang=auto|nl|en&prompt=...   body: WAV (mono, 16 kHz, 16 bit), hoogstens 4 MB
                                    {"text": "...", "language": "nl", "duration": 2.1}
    POST /tts                       {"text": "...", "voice": "nl_BE-nathalie-medium"}
                                    → audio/wav

Er wordt niets bewaard: de audio en de tekst blijven in het geheugen van één verzoek, en de log
noemt alleen de duur en de lengte, nooit wat er gezegd is.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TOKEN = os.environ.get("SPRAAK_TOKEN", "")
PORT = int(os.environ.get("SPRAAK_PORT", "8089"))
MODELS = Path(os.environ.get("SPRAAK_MODELS", "/models"))
MODEL = os.environ.get("SPRAAK_MODEL", "small-q5_1")
MODEL_BASE = os.environ.get(
    "SPRAAK_MODEL_URL", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
).rstrip("/")
MODEL_SHA256 = os.environ.get("SPRAAK_MODEL_SHA256", "").strip().lower()
THREADS = os.environ.get("SPRAAK_THREADS", "4")
WHISPER = os.environ.get("SPRAAK_WHISPER", "whisper-server")
WHISPER_PORT = int(os.environ.get("SPRAAK_WHISPER_PORT", "8090"))
PIPER = os.environ.get("SPRAAK_PIPER", "/opt/piper/piper")
VOICE_BASE = os.environ.get(
    "SPRAAK_VOICE_URL", "https://huggingface.co/rhasspy/piper-voices/resolve/main"
).rstrip("/")
VOICES = [
    v.strip()
    for v in os.environ.get("SPRAAK_VOICES", "nl_BE-nathalie-medium,en_GB-alan-medium").split(",")
    if v.strip()
]
UID = int(os.environ.get("SPRAAK_UID", "10003"))

MAX_AUDIO = 4 * 1024 * 1024  # ±2 minuten mono 16 kHz 16 bit
MAX_TEXT = 2000
# taal-voorland-stem-kwaliteit, zoals in rhasspy/piper-voices: nl_BE-nathalie-medium
VOICE = re.compile(r"^([a-z]{2,3})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)$")
LANG = re.compile(r"^(auto|[a-z]{2})$")
# whisper.cpp geeft de volledige naam van de taal
LANG_CODES = {"dutch": "nl", "english": "en", "german": "de", "french": "fr", "afrikaans": "af"}

_whisper: subprocess.Popen | None = None
_whisper_lock = threading.Lock()
_voice_lock = threading.Lock()
_tts = threading.Semaphore(2)
# Een stem die niet te halen was: zo lang niet opnieuw proberen (anders wacht elk antwoord)
_voice_failed: dict[str, float] = {}
VOICE_RETRY = 300


def log(msg: str) -> None:
    print(f"spraak: {msg}", file=sys.stderr, flush=True)


# --- bestanden ophalen --------------------------------------------------------------------------


def fetch(url: str, path: Path, sha256: str = "") -> Path:
    """Eén keer ophalen naar `path` (eerst naar .part, dan hernoemen)."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    log(f"ophalen: {path.name}")
    with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as f:
        while block := r.read(1024 * 1024):
            digest.update(block)
            f.write(block)
    if sha256 and digest.hexdigest() != sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{path.name}: sha256 klopt niet")
    tmp.rename(path)
    return path


def voice_url(name: str, suffix: str) -> str:
    """nl_BE-nathalie-medium → <basis>/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx"""
    m = VOICE.fullmatch(name)
    if not m:
        raise ValueError(name)
    lang, region, speaker, quality = m.groups()
    return f"{VOICE_BASE}/{lang}/{lang}_{region}/{speaker}/{quality}/{name}{suffix}"


def voice_path(name: str) -> Path | None:
    """De stem in /models/piper (ophalen als nodig); None als het niet lukt."""
    if not VOICE.fullmatch(name):
        return None
    folder = MODELS / "piper"
    onnx = folder / f"{name}.onnx"
    with _voice_lock:
        if time.monotonic() - _voice_failed.get(name, -VOICE_RETRY) < VOICE_RETRY:
            return None
        try:
            fetch(voice_url(name, ".onnx.json"), folder / f"{name}.onnx.json")
            fetch(voice_url(name, ".onnx"), onnx)
        except (OSError, urllib.error.URLError, RuntimeError, ValueError) as e:
            log(f"stem {name}: {type(e).__name__}")
            _voice_failed[name] = time.monotonic()
            return None
    return onnx


# --- whisper-server -----------------------------------------------------------------------------


def whisper_args(model: Path) -> list[str]:
    return [
        WHISPER,
        "--model", str(model),
        "--host", "127.0.0.1",
        "--port", str(WHISPER_PORT),
        "--threads", THREADS,
        "--language", "auto",
        "--no-timestamps",
    ]  # fmt: skip


def whisper_ready() -> bool:
    try:
        c = http.client.HTTPConnection("127.0.0.1", WHISPER_PORT, timeout=2)
        c.request("GET", "/health")
        r = c.getresponse()
        r.read()
        c.close()
        return r.status == 200
    except OSError:
        return False


def keep_whisper() -> None:
    """Haalt het model en houdt whisper-server in leven (herstart na een crash)."""
    global _whisper
    while True:
        try:
            model = fetch(
                f"{MODEL_BASE}/ggml-{MODEL}.bin", MODELS / f"ggml-{MODEL}.bin", MODEL_SHA256
            )
        except (OSError, urllib.error.URLError, RuntimeError) as e:
            log(f"model {MODEL}: {type(e).__name__}: {e}; over 60 s opnieuw")
            time.sleep(60)
            continue
        log(f"whisper-server start ({MODEL}, {THREADS} threads)")
        proc = subprocess.Popen(
            whisper_args(model), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        with _whisper_lock:
            _whisper = proc
        proc.wait()
        with _whisper_lock:
            _whisper = None
        log(f"whisper-server stopte ({proc.returncode}); over 5 s opnieuw")
        time.sleep(5)


def multipart(fields: dict[str, str], audio: bytes) -> tuple[bytes, str]:
    boundary = "spraak" + uuid.uuid4().hex
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n".encode()
        + audio
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def lang_code(name: str) -> str:
    name = (name or "").strip().lower()
    if len(name) == 2:
        return name
    return LANG_CODES.get(name, name[:2])


def wav_seconds(audio: bytes) -> float:
    """De duur van een PCM-WAV (de app controleerde de kop al)."""
    if len(audio) < 44:
        return 0.0
    rate = int.from_bytes(audio[24:28], "little") or 16000
    block = int.from_bytes(audio[32:34], "little") or 2
    return max(0, len(audio) - 44) / (rate * block)


def transcribe(audio: bytes, lang: str, prompt: str) -> dict:
    fields = {
        "response_format": "verbose_json",
        "temperature": "0",
        "language": lang,
        "no_timestamps": "true",
        # Geen "(muziek)" of "[applaus]": alleen woorden
        "suppress_nst": "true",
    }
    if prompt:
        fields["prompt"] = prompt
    body, ctype = multipart(fields, audio)
    c = http.client.HTTPConnection("127.0.0.1", WHISPER_PORT, timeout=60)
    try:
        c.request("POST", "/inference", body=body, headers={"Content-Type": ctype})
        r = c.getresponse()
        raw = r.read()
    finally:
        c.close()
    if r.status != 200:
        raise RuntimeError(f"whisper-server {r.status}")
    data = json.loads(raw or b"{}")
    text = str(data.get("text") or "")
    if not text and isinstance(data.get("segments"), list):
        text = " ".join(str(s.get("text") or "") for s in data["segments"])
    language = lang_code(str(data.get("detected_language") or data.get("language") or ""))
    return {
        "text": " ".join(text.split()),
        "language": language if lang == "auto" else lang,
        "duration": round(wav_seconds(audio), 2),
    }


def speak(text: str, voice: Path) -> bytes:
    """Piper: tekst op stdin, WAV op stdout."""
    with _tts:
        done = subprocess.run(
            [PIPER, "--model", str(voice), "--output_file", "-", "--quiet"],
            input=text.encode(),
            capture_output=True,
            timeout=60,
        )
    if done.returncode != 0 or not done.stdout.startswith(b"RIFF"):
        raise RuntimeError("piper")
    return done.stdout


# --- HTTP ---------------------------------------------------------------------------------------


def authorized(header: str | None) -> bool:
    if not TOKEN:
        return False
    given = (header or "").removeprefix("Bearer ").strip()
    return hmac.compare_digest(given.encode(), TOKEN.encode())


class Handler(BaseHTTPRequestHandler):
    server_version = "spraak"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass  # niets over wat er gezegd is in de log

    def send(self, status: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status: int, data: dict) -> None:
        self.send(status, json.dumps(data, ensure_ascii=False).encode())

    def body(self, limit: int) -> bytes | None:
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            n = -1
        if n <= 0 or n > limit:
            self.close_connection = True
            self.json(413 if n > limit else 400, {"error": "body"})
            return None
        return self.rfile.read(n)

    def do_GET(self) -> None:  # noqa: N802
        if not authorized(self.headers.get("Authorization")):
            return self.json(401, {"error": "token"})
        if urlsplit(self.path).path != "/health":
            return self.json(404, {"error": "not_found"})
        voices = (
            sorted(p.name.removesuffix(".onnx") for p in (MODELS / "piper").glob("*.onnx"))
            if (MODELS / "piper").is_dir()
            else []
        )
        self.json(
            200,
            {
                "stt": whisper_ready(),
                "tts": Path(PIPER).exists(),
                "model": MODEL,
                "voices": voices,
                "threads": int(THREADS),
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        if not authorized(self.headers.get("Authorization")):
            return self.json(401, {"error": "token"})
        url = urlsplit(self.path)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path == "/stt":
            lang = q.get("lang", "auto")
            if not LANG.fullmatch(lang):
                return self.json(400, {"error": "lang"})
            audio = self.body(MAX_AUDIO)
            if audio is None:
                return None
            if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
                return self.json(400, {"error": "wav"})
            if not whisper_ready():
                return self.json(503, {"error": "starting"})
            t0 = time.monotonic()
            try:
                out = transcribe(audio, lang, q.get("prompt", "")[:200])
            except (OSError, RuntimeError, ValueError) as e:
                log(f"stt: {type(e).__name__}")
                return self.json(502, {"error": "stt"})
            log(f"stt {out['duration']:.1f} s audio in {time.monotonic() - t0:.2f} s")
            return self.json(200, out)
        if url.path == "/tts":
            raw = self.body(16 * 1024)
            if raw is None:
                return None
            try:
                data = json.loads(raw)
                text = " ".join(str(data.get("text") or "").split())[:MAX_TEXT]
                name = str(data.get("voice") or (VOICES[0] if VOICES else ""))
            except (ValueError, AttributeError):
                return self.json(400, {"error": "json"})
            if not text:
                return self.json(400, {"error": "text"})
            if not Path(PIPER).exists():
                return self.json(404, {"error": "no_tts"})
            voice = voice_path(name)
            if voice is None:
                return self.json(404, {"error": "voice"})
            try:
                wav = speak(text, voice)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                return self.json(502, {"error": "tts"})
            return self.send(200, wav, "audio/wav")
        return self.json(404, {"error": "not_found"})


# --- start --------------------------------------------------------------------------------------


def prepare() -> None:
    """Start als root: /models van de dienstgebruiker maken en daarna als die gebruiker werken."""
    MODELS.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0:
        for root, dirs, files in os.walk(MODELS):
            for name in [*dirs, *files]:
                os.chown(os.path.join(root, name), UID, UID)
        os.chown(MODELS, UID, UID)
        os.setgid(UID)
        os.setuid(UID)


def main() -> None:
    if not TOKEN:
        log("SPRAAK_TOKEN ontbreekt (zie README.md)")
        sys.exit(2)
    prepare()
    threading.Thread(target=keep_whisper, daemon=True).start()
    # De standaardstemmen alvast ophalen, zodat het eerste antwoord niet wacht
    threading.Thread(target=lambda: [voice_path(v) for v in VOICES], daemon=True).start()
    log(f"luistert op :{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
