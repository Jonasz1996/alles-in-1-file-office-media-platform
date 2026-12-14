"""The Pirate Bay als zoekbron voor Media → Torrents (plugin "tpb", docs/plugins.md).

Zoekt via de JSON-API van apibay (dezelfde die de bekende proxy UnblockedPiratebayClean
gebruikt): `GET <adres>/q.php?q=<zoekterm>&cat=<codes>`. Het adres is een instelling van de
plugin (standaard https://apibay.org), zodat een spiegel kan als je provider het blokkeert.

Elk resultaat wordt een rij zoals Prowlarr ze geeft, met een magnet-link (info-hash plus de
gewone openbare trackers); de rest van Torrents (kiezen, downloaden via qBittorrent, importeren)
blijft dus gelijk. Geen container, geen sleutel, geen account.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

log = logging.getLogger("app.arr.tpb")

DEFAULT_URL = "https://apibay.org"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
MAX_BODY = 4 * 1024 * 1024
NO_HASH = "0" * 40

# Per soort zoekopdracht de categorieën van TPB (komma's: meerdere tegelijk)
CATS = {
    "movie": "201,202,207,209",
    "show": "205,208",
    "music": "101,104",
    # Games (7-12): pc, mac, playstation, xbox, wii, handheld, ios, android, overig
    "game": "401,402,403,404,405,406,407,408,499",
    # Boeken (7-12): e-books en strips; luisterboeken
    "book": "601,602",
    "audiobook": "102",
    "all": "",
}
NAMES = {
    100: "Audio",
    101: "Muziek",
    102: "Luisterboeken",
    104: "FLAC",
    200: "Video",
    201: "Films",
    202: "Films DVDR",
    203: "Muziekvideo's",
    204: "Filmclips",
    205: "Series",
    207: "HD-films",
    208: "HD-series",
    209: "3D",
    300: "Programma's",
    400: "Spellen",
    600: "Overig",
    601: "E-books",
}
# Zoals de webproxy ze toevoegt (openbare UDP-trackers)
TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://tracker.dler.org:6969/announce",
    "udp://opentracker.i2p.rocks:6969/announce",
    "udp://tracker.0x.tf:6969/announce",
    "udp://movies.zsw.ca:6969/announce",
    "udp://tracker.coppersurfer.tk:6969/announce",
)


class TpbError(Exception):
    pass


def magnet(info_hash: str, name: str) -> str:
    trackers = "".join(f"&tr={quote(t, safe='')}" for t in TRACKERS)
    return f"magnet:?xt=urn:btih:{info_hash}&dn={quote(name, safe='')}{trackers}"


def _int(value: object) -> int:
    try:
        return max(0, int(str(value)))
    except (TypeError, ValueError):
        return 0


def _category(code: int) -> str:
    return NAMES.get(code) or NAMES.get(code // 100 * 100) or str(code)


def rows(raw: object) -> list[dict[str, Any]]:
    """De antwoorden van q.php als rijen zoals Prowlarr ze geeft (torrents.parse)."""
    if not isinstance(raw, list):
        raise TpbError("The Pirate Bay geeft geen geldige lijst")
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        info_hash = str(item.get("info_hash") or "").strip().upper()
        name = str(item.get("name") or "").strip()
        # Geen resultaten: één rij met id 0 en een hash vol nullen
        if str(item.get("id")) == "0" or info_hash in ("", NO_HASH) or not name:
            continue
        if len(info_hash) != 40 or any(c not in "0123456789ABCDEF" for c in info_hash):
            continue
        added = _int(item.get("added"))
        out.append(
            {
                "protocol": "torrent",
                "guid": f"tpb:{info_hash}",
                "title": name,
                "indexer": "The Pirate Bay",
                "size": _int(item.get("size")),
                "seeders": _int(item.get("seeders")),
                "leechers": _int(item.get("leechers")),
                "publishDate": datetime.fromtimestamp(added, UTC).isoformat() if added else None,
                "categories": [{"name": _category(_int(item.get("category")))}],
                "magnetUrl": magnet(info_hash, name),
            }
        )
    return out


class Source:
    """De haak torrent_search (app/arr/torrents.py)."""

    site_id = -1
    name = "The Pirate Bay"

    async def search(
        self, client: httpx.AsyncClient, options: dict[str, Any], query: str, kind: str
    ) -> list[dict[str, Any]]:
        base = str(options.get("url") or DEFAULT_URL).rstrip("/")
        params = {"q": query}
        if CATS.get(kind):
            params["cat"] = CATS[kind]
        try:
            async with client.stream(
                "GET", f"{base}/q.php", params=params, timeout=TIMEOUT
            ) as resp:
                if resp.status_code != 200:
                    raise TpbError(f"The Pirate Bay antwoordt {resp.status_code}")
                body = b""
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BODY:
                        raise TpbError("Het antwoord van The Pirate Bay is te groot")
        except httpx.HTTPError as exc:
            raise TpbError(f"The Pirate Bay is niet bereikbaar ({type(exc).__name__})") from exc
        try:
            return rows(json.loads(body))
        except ValueError as exc:
            raise TpbError(
                "The Pirate Bay geeft geen JSON (geblokkeerd? kies een spiegel)"
            ) from exc


SOURCE = Source()
