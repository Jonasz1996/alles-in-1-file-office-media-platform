"""Links lezen en herkennen (plugin downloader): uit geplakte tekst of een linklijst, en welke
soort download elke link wordt.

Soorten: torrent (magnet: of een adres dat op .torrent eindigt; via Media → Torrents), video
(een bekende videosite; via de YouTube-helper met yt-dlp), ftp (ftp:// en ftps://) en http (de
rest). Een http-adres dat een webpagina blijkt in plaats van een bestand, probeert de downloader
daarna nog als video (app/downloader/service.py).
"""

from __future__ import annotations

import re
from email.message import Message
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

MAX_LINKS = 500
MAX_URL = 4000

# Een link ergens in een tekst (een linklijst, een mail, een forumbericht)
_FIND = re.compile(r"""(?:magnet:\?[^\s"'<>]+|(?:https?|ftps?)://[^\s"'<>]+)""", re.IGNORECASE)
_BTIH = re.compile(r"^urn:bt(?:ih|mh):", re.IGNORECASE)
# Sites waar een gewone link een pagina met een video is (yt-dlp kent er nog veel meer; die
# probeert de downloader als de link een webpagina blijkt)
VIDEO_SITES = (
    "youtube.com",
    "youtu.be",
    "vimeo.com",
    "dailymotion.com",
    "twitch.tv",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "fb.watch",
    "x.com",
    "twitter.com",
    "reddit.com",
    "soundcloud.com",
    "bandcamp.com",
    "bilibili.com",
    "rumble.com",
    "streamable.com",
    "vrt.be",
    "vtm.be",
    "goplay.be",
    "npo.nl",
)
_BAD_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def find(text: str) -> list[str]:
    """De links in een tekst, in volgorde, zonder dubbele; hooguit MAX_LINKS."""
    seen: dict[str, None] = {}
    for m in _FIND.finditer(text or ""):
        url = m.group(0).rstrip(").,;]>'\"")
        if len(url) <= MAX_URL:
            seen.setdefault(url, None)
        if len(seen) >= MAX_LINKS:
            break
    return list(seen)


def _host_matches(host: str, sites: tuple[str, ...]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in sites)


def kind_of(url: str) -> str | None:
    """torrent, video, ftp of http; None als het geen bruikbare link is."""
    low = url.lower()
    if low.startswith("magnet:?"):
        query = url.split("?", 1)[1]
        xts = [v for k, v in (p.partition("=")[::2] for p in query.split("&")) if k == "xt"]
        return "torrent" if any(_BTIH.match(unquote(x)) for x in xts) else None
    parts = urlsplit(url)
    if not parts.hostname:
        return None
    if parts.scheme in ("ftp", "ftps"):
        return "ftp"
    if parts.scheme not in ("http", "https"):
        return None
    if parts.path.lower().endswith(".torrent"):
        return "torrent"
    if _host_matches(parts.hostname, VIDEO_SITES):
        return "video"
    return "http"


def clean_name(name: str, fallback: str = "download") -> str:
    """Een bestandsnaam die overal kan: geen mappen, geen stuurtekens, niet te lang."""
    name = PurePosixPath(name.replace("\\", "/")).name
    name = _BAD_NAME.sub("_", name).strip().strip(".")
    if not name:
        return fallback
    if len(name.encode()) > 200:
        stem, dot, ext = name.rpartition(".")
        if not dot or len(ext) > 10:
            stem, ext = name, ""
        while len(stem.encode()) > 190:
            stem = stem[:-1]
        name = f"{stem}.{ext}" if ext else stem
    return name


def name_from_url(url: str) -> str:
    """Het laatste stuk van het pad, of de hostnaam."""
    parts = urlsplit(url)
    tail = unquote(PurePosixPath(parts.path).name)
    return clean_name(tail or parts.hostname or "download")


def name_from_disposition(value: str | None) -> str | None:
    """De bestandsnaam uit een Content-Disposition (ook filename*=UTF-8''…)."""
    if not value:
        return None
    msg = Message()
    msg["content-disposition"] = value
    name = msg.get_filename()
    return clean_name(name) if name else None


ARCHIVE = re.compile(r"\.(zip|7z|rar|tar|tgz|tar\.gz|tar\.bz2|tar\.xz|tar\.zst)$", re.IGNORECASE)
# Een deel van een archief in stukken (.part2.rar, .r01, .7z.002): alleen het eerste pakken we uit
_LATER_PART = re.compile(
    r"(\.part0*([2-9]|\d{2,})\.rar|\.r\d\d|\.(7z|zip)\.0*([2-9]|\d{2,}))$", re.I
)


def is_archive(name: str) -> bool:
    return bool(ARCHIVE.search(name)) and not _LATER_PART.search(name)
