"""Een .torrent-bestand of een adres dat je zelf geeft (Torrents → Zelf toevoegen): de naam en de
grootte eruit halen, zonder iets te downloaden. Een .torrent is bencode; we lezen alleen `info`
(name, length, files) en weigeren alles wat er niet als een torrent uitziet."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from urllib.parse import parse_qs, unquote, urlsplit

MAX_FILE = 10 * 1024 * 1024  # een .torrent van een hele seizoensbox is een paar MB
MAX_DEPTH = 64
_BTIH = re.compile(r"^urn:btih:([0-9a-zA-Z]{32}|[0-9a-fA-F]{40})$", re.IGNORECASE)


class NotATorrent(ValueError):
    pass


def _decode(data: bytes, i: int, depth: int = 0):
    if depth > MAX_DEPTH:
        raise NotATorrent("te diep genest")
    if i >= len(data):
        raise NotATorrent("afgebroken")
    c = data[i : i + 1]
    if c == b"i":
        end = data.index(b"e", i)
        return int(data[i + 1 : end]), end + 1
    if c == b"l":
        i += 1
        items = []
        while data[i : i + 1] != b"e":
            value, i = _decode(data, i, depth + 1)
            items.append(value)
        return items, i + 1
    if c == b"d":
        i += 1
        out: dict[bytes, object] = {}
        while data[i : i + 1] != b"e":
            key, i = _decode(data, i, depth + 1)
            if not isinstance(key, bytes):
                raise NotATorrent("sleutel is geen tekst")
            out[key], i = _decode(data, i, depth + 1)
        return out, i + 1
    if c.isdigit():
        colon = data.index(b":", i)
        n = int(data[i:colon])
        start = colon + 1
        if n < 0 or start + n > len(data):
            raise NotATorrent("afgebroken")
        return data[start : start + n], start + n
    raise NotATorrent("geen bencode")


def read(data: bytes) -> tuple[str, int]:
    """(naam, totale grootte in bytes) van een .torrent; NotATorrent als het er geen is."""
    if not data or len(data) > MAX_FILE:
        raise NotATorrent("leeg of te groot")
    try:
        root, _ = _decode(data, 0)
    except (ValueError, IndexError) as exc:
        raise NotATorrent(str(exc)) from None
    info = root.get(b"info") if isinstance(root, dict) else None
    if not isinstance(info, dict):
        raise NotATorrent("geen info")
    raw = info.get(b"name.utf-8") or info.get(b"name")
    name = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else ""
    size = 0
    if isinstance(info.get(b"length"), int):
        size = info[b"length"]
    elif isinstance(info.get(b"files"), list):
        size = sum(
            f[b"length"]
            for f in info[b"files"]
            if isinstance(f, dict) and isinstance(f.get(b"length"), int)
        )
    elif isinstance(info.get(b"file tree"), dict):  # v2-only: de grootte laten we open
        size = 0
    else:
        raise NotATorrent("geen bestanden")
    return name, max(0, size)


def url_name(url: str) -> str:
    """Een naam voor een magnet (dn=) of een http(s)-adres (laatste stuk van het pad)."""
    if url.lower().startswith("magnet:"):
        q = parse_qs(url.split("?", 1)[1] if "?" in url else "")
        dn = (q.get("dn") or [""])[0].strip()
        if dn:
            return dn
        xt = (q.get("xt") or [""])[0]
        return xt.rsplit(":", 1)[-1] if xt else "magnet"
    tail = PurePosixPath(unquote(urlsplit(url).path)).name
    if tail.lower().endswith(".torrent"):
        tail = tail[: -len(".torrent")]
    return tail or urlsplit(url).hostname or "torrent"


def check_url(url: str) -> str | None:
    """Het adres netjes, of None als het geen magnet of http(s)-adres is."""
    url = url.strip()
    if not url or len(url) > 4000 or any(ch.isspace() for ch in url):
        return None
    low = url.lower()
    if low.startswith("magnet:?"):
        xts = parse_qs(url.split("?", 1)[1]).get("xt", [])
        return url if any(_BTIH.match(x) or x.startswith("urn:btmh:") for x in xts) else None
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.hostname:
        return url
    return None
