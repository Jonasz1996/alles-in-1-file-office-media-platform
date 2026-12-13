"""Jarvis (plugin `jarvis`, docs/jarvis.md): de AI-assistent met spraak.

Het gesprek zelf is dat van de AI-assistent (app/assistent.py, dezelfde Ollama en hetzelfde
model; Jarvis laadt nooit een ander model). Deze module praat alleen met de spraakdienst
(infra/spraak, op de processor): spraak naar tekst en tekst naar spraak. Het wekwoord herkent de
browser zelf (web/src/jarvis/wake.ts) in korte stukjes tekst die hier vandaan komen.

Er wordt niets bewaard: geen audio, geen tekst, en de log noemt niet wat er gezegd is.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from app import plugins

PLUGIN = "jarvis"

LANGS = ("nl", "en")
DEFAULT_VOICES = {"nl": "nl_BE-nathalie-medium", "en": "en_GB-alan-medium"}
VOICE = re.compile(r"^[a-z]{2,3}_[A-Z]{2}-[a-z0-9_]+-(x_low|low|medium|high)$")
NAME = re.compile(r"^[^\W\d_][\w' -]{1,30}$")

# Een WAV zoals de browser hem maakt (web/src/jarvis/wav.ts): PCM, mono, 16 kHz, 16 bit
RATE = 16_000
BYTES_PER_S = RATE * 2
# Het wekwoord: korte stukjes; een vraag: hoogstens een halve minuut
MAX_WAKE_S = 6
MAX_ASK_S = 30
MAX_TTS = 1000


class SpeechError(Exception):
    def __init__(self, code: str, message: str, status: int = 503):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Config:
    url: str = ""
    token: str = ""
    name: str = "Jarvis"
    langs: tuple[str, ...] = LANGS
    voices: tuple[tuple[str, str], ...] = tuple(DEFAULT_VOICES.items())
    server_tts: bool = True
    follow_s: int = 8

    def voice(self, lang: str) -> str:
        d = dict(self.voices)
        return d.get(lang) or d.get(self.langs[0] if self.langs else "nl") or ""


def clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return url


def parse_langs(raw: str) -> tuple[str, ...]:
    """'nl, en' → ('nl', 'en'); alleen de talen die Jarvis kent, in de gegeven volgorde."""
    out: list[str] = []
    for part in re.split(r"[\s,;]+", (raw or "").lower()):
        if part in LANGS and part not in out:
            out.append(part)
    return tuple(out) or LANGS


def _int(v: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def config(state: dict[str, dict[str, Any]]) -> Config:
    o = plugins.options_of(state, PLUGIN)
    name = " ".join(str(o.get("naam") or "").split())
    voices = []
    for lang in LANGS:
        v = str(o.get(f"stem_{lang}") or "").strip()
        voices.append((lang, v if VOICE.fullmatch(v) else DEFAULT_VOICES[lang]))
    return Config(
        url=clean_url(str(o.get("url") or "")),
        token=str(o.get("token") or "").strip(),
        name=name if NAME.fullmatch(name) else "Jarvis",
        langs=parse_langs(str(o.get("talen") or "")),
        voices=tuple(voices),
        server_tts=o.get("stem_server", True) is not False,
        follow_s=_int(o.get("opvolgen_s"), 8, 0, 60),
    )


def check_wav(data: bytes, max_s: int) -> float:
    """De kop van de WAV controleren (PCM, mono, 16 kHz, 16 bit) en de duur teruggeven."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE" or data[12:16] != b"fmt ":
        raise SpeechError("audio", "Dit is geen WAV-bestand.", 422)
    fmt = int.from_bytes(data[20:22], "little")
    channels = int.from_bytes(data[22:24], "little")
    rate = int.from_bytes(data[24:28], "little")
    bits = int.from_bytes(data[34:36], "little")
    if (fmt, channels, rate, bits) != (1, 1, RATE, 16):
        raise SpeechError("audio", "De audio moet mono 16 kHz 16 bit PCM zijn.", 422)
    seconds = (len(data) - 44) / BYTES_PER_S
    if seconds <= 0.1:
        raise SpeechError("audio", "Te kort.", 422)
    if seconds > max_s + 0.5:
        raise SpeechError("too_long", f"Hoogstens {max_s} seconden.", 413)
    return seconds


# --- de spraakdienst ----------------------------------------------------------------------------

# Hoogstens zoveel verzoeken tegelijk naar de dienst; de rest van het wekwoord valt weg (een
# volgend stukje komt zo), een vraag wacht even
_slots = asyncio.Semaphore(3)
ASK_WAIT_S = 30


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


def _headers(cfg: Config) -> dict[str, str]:
    return {"Authorization": f"Bearer {cfg.token}"}


def _need(cfg: Config) -> None:
    if not cfg.url or not cfg.token:
        raise SpeechError(
            "not_configured",
            "De spraakdienst is nog niet ingesteld (Beheer → Plugins → Jarvis).",
            422,
        )


async def health(cfg: Config) -> dict[str, Any]:
    _need(cfg)
    try:
        async with _client(4) as c:
            r = await c.get(f"{cfg.url}/health", headers=_headers(cfg))
    except httpx.HTTPError:
        raise SpeechError("offline", "De spraakdienst is niet bereikbaar.") from None
    if r.status_code == 401:
        raise SpeechError("token", "Het token van de spraakdienst klopt niet.", 502)
    if r.status_code != 200:
        raise SpeechError("offline", "De spraakdienst is niet bereikbaar.")
    data = r.json()
    return data if isinstance(data, dict) else {}


async def _stt_once(cfg: Config, audio: bytes, lang: str, prompt: str) -> dict[str, Any]:
    try:
        async with _client(45) as c:
            r = await c.post(
                f"{cfg.url}/stt",
                params={"lang": lang, "prompt": prompt},
                content=audio,
                headers={**_headers(cfg), "Content-Type": "audio/wav"},
            )
    except httpx.HTTPError:
        raise SpeechError("offline", "De spraakdienst is niet bereikbaar.") from None
    if r.status_code == 401:
        raise SpeechError("token", "Het token van de spraakdienst klopt niet.", 502)
    if r.status_code == 503:
        raise SpeechError("starting", "De spraakdienst start nog (het model laadt).")
    if r.status_code != 200:
        raise SpeechError("stt", "Spraak omzetten lukte niet.", 502)
    data = r.json()
    return data if isinstance(data, dict) else {}


async def transcribe(cfg: Config, audio: bytes, wake: bool, lang: str = "auto") -> dict[str, Any]:
    """Spraak naar tekst. Een stukje voor het wekwoord: meteen of niet (bezet = 429, de browser
    stuurt het volgende); met de naam als hint. Een vraag: in de talen van de plugin; hoort
    whisper een andere taal (een korte zin in het Nederlands klinkt soms als Afrikaans of Duits),
    dan nog eens in de eerste taal."""
    if lang != "auto" and lang not in cfg.langs:
        lang = "auto"
    if wake:
        if _slots.locked():
            raise SpeechError("busy", "Even bezet.", 429)
        async with _slots:
            out = await _stt_once(cfg, audio, lang, cfg.name)
    else:
        try:
            await asyncio.wait_for(_slots.acquire(), ASK_WAIT_S)
        except TimeoutError:
            raise SpeechError(
                "busy", "De spraakdienst is bezet; probeer het zo opnieuw.", 429
            ) from None
        try:
            out = await _stt_once(cfg, audio, lang, "")
            heard = str(out.get("language") or "")
            if lang == "auto" and heard not in cfg.langs and str(out.get("text") or "").strip():
                out = await _stt_once(cfg, audio, cfg.langs[0], "")
                out["language"] = cfg.langs[0]
        finally:
            _slots.release()
    text = " ".join(str(out.get("text") or "").split())
    heard = str(out.get("language") or "")
    return {
        "text": text,
        "language": heard if heard in LANGS else (cfg.langs[0] if cfg.langs else "nl"),
    }


async def speak(cfg: Config, text: str, lang: str) -> bytes:
    """Tekst naar spraak (WAV). Geen stem op de dienst: SpeechError no_tts (de browser leest dan
    zelf voor)."""
    _need(cfg)
    if not cfg.server_tts:
        raise SpeechError("no_tts", "Voorlezen gebeurt in de browser.", 404)
    text = " ".join(text.split())[:MAX_TTS]
    if not text:
        raise SpeechError("text", "Geen tekst.", 422)
    try:
        async with _client(60) as c:
            r = await c.post(
                f"{cfg.url}/tts",
                json={"text": text, "voice": cfg.voice(lang)},
                headers=_headers(cfg),
            )
    except httpx.HTTPError:
        raise SpeechError("offline", "De spraakdienst is niet bereikbaar.") from None
    if r.status_code == 404:
        raise SpeechError("no_tts", "De spraakdienst heeft deze stem niet.", 404)
    if r.status_code == 401:
        raise SpeechError("token", "Het token van de spraakdienst klopt niet.", 502)
    if r.status_code != 200 or not r.content.startswith(b"RIFF"):
        raise SpeechError("tts", "Voorlezen lukte niet.", 502)
    return r.content


# --- voor het gesprek (app/routers/assistent.py) ------------------------------------------------


def voice_prompt(name: str, lang: str) -> str:
    """De regels als de gebruiker spreekt en het antwoord voorgelezen wordt."""
    language = "Engels" if lang == "en" else "Nederlands"
    return (
        f"\nSpraak: je heet {name}. De gebruiker spreekt tegen je en je antwoord wordt "
        f"voorgelezen. Antwoord in het {language}, in één tot drie korte zinnen spreektaal. "
        "Geen opmaak, geen lijstjes, tabellen, links, code of emoji; schrijf getallen en tijden "
        "zoals je ze zegt. Noem nooit ids. De tekst kan verkeerd verstaan zijn: raad wat de "
        "gebruiker bedoelde, en vraag het kort als het echt onduidelijk is."
    )
