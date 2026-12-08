"""Ondertitelbronnen: wat een bron is en welke ondertitel de beste is (bugfixronde 1 van 8/12,
punt 3: "bijna geen Nederlandse ondertitels, tegenover Plex").

De ronde van app/arr/subs.py vraagt elke bron die aan staat om ondertitels voor één video:
OpenSubtitles (kern, met sleutel) en de bronnen van de plugin `ondertitelbronnen` (haakpunt
`subtitle_source`: Podnapisi, Addic7ed via Gestdown, SubDL). Per taal kiest `ranked()` de beste
over alle bronnen heen:

1. een treffer op de hash van het bestand (OpenSubtitles): die past precies in de tijd;
2. dan hoe goed de release past bij de bestandsnaam (groep, bron als WEB-DL of BluRay,
   resolutie): dezelfde release heeft dezelfde timing;
3. geen ondertitel voor slechthorenden, vertrouwde uploader, aantal downloads;
4. bij gelijke stand een bron zonder krappe daggrens vóór OpenSubtitles (20 downloads per dag
   met een gratis account).

Machinevertalingen telt geen enkele bron mee. Een bron die op titel zoekt, geeft alleen
ondertitels terug waarvan titel en jaar (of seizoen en aflevering) kloppen: `same_title`.

Een download komt als `Sub` terug, in UTF-8 (`to_utf8`). Een zip pakt `unzip` uit, met grenzen
(aantal bestanden, grootte): bij een seizoenspakket alleen het bestand van de juiste aflevering.
"""

from __future__ import annotations

import io
import json
import math
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import httpx

USER_AGENT = "AllesInEen v0.9"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_SUB_BYTES = 2 * 1024 * 1024
# Een download (zip) mag groter zijn dan één ondertitel: een seizoenspakket
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_ZIP_FILES = 500
SUB_EXT = ("srt", "vtt", "ass", "ssa")


class SourceError(Exception):
    """Een bron gaf een fout of is niet bereikbaar. De melding noemt nooit een sleutel."""


class SourceAuth(SourceError):
    """De bron weigert de sleutel of het account: deze ronde niet meer vragen."""


class SourceQuota(SourceError):
    """De grens van vandaag is op; `reset` zegt wanneer hij terugkomt, als de bron dat meldt."""

    def __init__(self, message: str, reset: datetime | None = None) -> None:
        super().__init__(message)
        self.reset = reset


@dataclass(frozen=True)
class Video:
    """Wat een bron over de video moet weten."""

    kind: str  # movie | episode
    title: str  # de film, of de serie bij een aflevering
    year: int | None
    season: int | None
    episode: int | None
    imdb: str | None  # tt… van de film, of van de serie
    tmdb: int | None
    tvdb: int | None  # van de serie
    file_name: str
    moviehash: str | None = None


@dataclass(frozen=True)
class Candidate:
    source: str
    # Wat download() nodig heeft (een file_id, een id of een pad); nooit een sleutel
    ref: str
    lang: str  # zoals in de instellingen: nl, en, pt-br
    release: str
    hash_match: bool = False
    hearing_impaired: bool = False
    trusted: bool = False
    downloads: int = 0
    machine: bool = False
    # Een seizoenspakket: bij het uitpakken het bestand van de aflevering zoeken
    pack: bool = False


@dataclass(frozen=True)
class Sub:
    data: bytes
    ext: str = "srt"


class Source(Protocol):
    name: str
    # Krappe daggrens (OpenSubtitles): bij gelijke stand gaat een andere bron voor
    scarce: bool

    async def search(
        self, client: httpx.AsyncClient, video: Video, langs: list[str]
    ) -> list[Candidate]: ...

    async def download(
        self, client: httpx.AsyncClient, cand: Candidate, video: Video
    ) -> Sub | None: ...


# --- titels en releases -------------------------------------------------------------------------


def norm(text: str | None) -> str:
    """Een titel om te vergelijken: kleine letters, zonder accenten en leestekens, & als and."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def same_title(found: str | None, want: str, found_year: int | None, want_year: int | None) -> bool:
    """Is dit dezelfde film of serie? Titel gelijk (zonder lidwoord vooraan of een jaartal
    erachter), en het jaar ±1 als beide er een hebben."""
    a, b = _bare(found), _bare(want)
    if not a or a != b:
        return False
    return found_year is None or want_year is None or abs(found_year - want_year) <= 1


def _bare(text: str | None) -> str:
    words = norm(text).split()
    if words and words[-1].isdigit() and len(words[-1]) == 4 and len(words) > 1:
        words = words[:-1]  # "Doctor Who 2005"
    if len(words) > 1 and words[0] in ("the", "a", "an", "de", "het", "een"):
        words = words[1:]
    return " ".join(words)


_SOURCES = {
    "bluray": "bluray",
    "bdrip": "bluray",
    "brrip": "bluray",
    "bdremux": "bluray",
    "remux": "bluray",
    "webdl": "web",
    "webrip": "web",
    "web": "web",
    "hdtv": "hdtv",
    "dvdrip": "dvd",
    "dvd": "dvd",
}
_RES = re.compile(r"^(480|576|720|1080|2160)[pi]$")


def _tokens(name: str) -> list[str]:
    stem = re.sub(r"\.(mkv|mp4|avi|m4v|ts|wmv|mov|srt|sub|ass|zip)$", "", name.lower())
    return [t for t in re.split(r"[^a-z0-9]+", stem.replace("web-dl", "webdl")) if t]


def _group(name: str) -> str | None:
    stem = re.sub(r"\.(mkv|mp4|avi|m4v|ts|wmv|mov|srt|sub|ass|zip)$", "", name.lower())
    m = re.search(r"-([a-z0-9]+)(?:\[[^\]]*\])?$", stem)
    return m.group(1) if m else None


def release_score(file_name: str, release: str) -> int:
    """Hoe goed past de release van een ondertitel bij de bestandsnaam van de video?"""
    if not release:
        return 0
    have, got = _tokens(file_name), _tokens(release)
    score = 0
    group = _group(file_name)
    if group and (group == _group(release) or group in got):
        score += 100
    src = {_SOURCES[t] for t in have if t in _SOURCES}
    if src and src & {_SOURCES[t] for t in got if t in _SOURCES}:
        score += 40
    res = {t for t in have if _RES.match(t)}
    if res and res & set(got):
        score += 20
    return score


def score(c: Candidate, video: Video) -> tuple[int, int, int, int, float, int]:
    return (
        1 if c.hash_match else 0,
        release_score(video.file_name, c.release),
        0 if c.hearing_impaired else 1,
        1 if c.trusted else 0,
        min(3.0, math.log10(1 + max(0, c.downloads))),
        0 if c.source == "opensubtitles" else 1,
    )


def ranked(found: list[Candidate], lang: str, video: Video) -> list[Candidate]:
    """De ondertitels in taal `lang`, de beste eerst (zonder machinevertaling)."""
    lang = lang.lower()
    fitting = [c for c in found if c.lang.lower() == lang and not c.machine]
    return sorted(fitting, key=lambda c: score(c, video), reverse=True)


# --- downloads ---------------------------------------------------------------------------------


def to_utf8(data: bytes) -> bytes:
    """Een ondertitel als UTF-8 (zonder BOM); cp1252 en latin-1 worden omgezet."""
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc).encode("utf-8")
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1").encode("utf-8")


def episode_fits(name: str, season: int | None, episode: int | None) -> bool:
    """Gaat dit bestand (uit een pakket) over deze aflevering? S01E02, 1x02, of E02/Ep 2 als
    er geen seizoen in de naam staat."""
    if episode is None:
        return True
    low = name.lower()
    m = re.search(r"s(\d{1,2})[ ._-]?e(\d{1,3})(?!\d)", low) or re.search(
        r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)", low
    )
    if m:
        return (season is None or int(m.group(1)) == season) and int(m.group(2)) == episode
    m = re.search(r"(?:^|[^a-z])(?:ep?|episode|aflevering)[ ._-]?(\d{1,3})(?!\d)", low)
    return m is not None and int(m.group(1)) == episode


def unzip(data: bytes, video: Video, *, pack: bool = False) -> Sub | None:
    """De ondertitel uit een zip. Meer dan één ondertitel (of `pack`): alleen die van de
    aflevering. Te veel bestanden of te groot: None."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_ZIP_FILES:
            return None
        subs = [
            i
            for i in infos
            if i.filename.rsplit(".", 1)[-1].lower() in SUB_EXT
            and not i.filename.split("/")[-1].startswith(".")
            and "__macosx" not in i.filename.lower()
        ]
        if (pack or len(subs) > 1) and video.kind == "episode":
            subs = [i for i in subs if episode_fits(i.filename, video.season, video.episode)]
        if not subs:
            return None
        # srt eerst, dan de grootste (een ondertitel met meer tekst is meestal volledig)
        subs.sort(key=lambda i: (i.filename.lower().endswith(".srt"), i.file_size), reverse=True)
        info = subs[0]
        if info.file_size > MAX_SUB_BYTES:
            return None
        with zf.open(info) as f:
            raw = f.read(MAX_SUB_BYTES + 1)
        if len(raw) > MAX_SUB_BYTES:
            return None
        return Sub(to_utf8(raw), info.filename.rsplit(".", 1)[-1].lower())


def as_sub(data: bytes, video: Video, *, pack: bool = False) -> Sub | None:
    """Een download: een zip uitpakken, anders de tekst zelf (als het er een ondertitel uitziet)."""
    if data[:4] == b"PK\x03\x04":
        return unzip(data, video, pack=pack)
    if len(data) > MAX_SUB_BYTES or not data.strip():
        return None
    text = to_utf8(data)
    if b"-->" in text:
        return Sub(text, "vtt" if text.lstrip().upper().startswith(b"WEBVTT") else "srt")
    if b"[Script Info]" in text[:2000]:
        return Sub(text, "ass")
    return None


@dataclass(frozen=True)
class Got:
    """Een antwoord, helemaal gelezen (gedecomprimeerd)."""

    status: int
    content: bytes
    content_type: str

    def json(self) -> Any:
        try:
            return json.loads(self.content)
        except ValueError:
            return None


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: Any = None,
    headers: dict[str, str] | None = None,
    what: str,
    limit: int = MAX_DOWNLOAD_BYTES,
) -> Got:
    """Een GET met grens op de grootte. Fouten zonder adres (dat kan een sleutel dragen)."""
    head = {"User-Agent": USER_AGENT, **(headers or {})}
    try:
        async with client.stream("GET", url, params=params, headers=head, timeout=TIMEOUT) as r:
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise SourceError(f"{what}: het antwoord is te groot")
            kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
            return Got(r.status_code, bytes(body), kind)
    except httpx.HTTPError:
        raise SourceError(f"{what} is niet bereikbaar") from None
