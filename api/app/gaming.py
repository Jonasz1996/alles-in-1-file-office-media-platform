"""Gaming (plugin gaming, docs/gaming.md): streamen naar je Sunshine-pc's in de browser, via een
losse container Moonlight Web (moonlight-web-stream, infra/gaming). Het platform zelf praat het
Moonlight-protocol niet: het kent het adres van Moonlight Web, kijkt of het antwoordt en opent
het in een eigen venster. Zo blijft het zware werk (video, WebRTC, UDP) buiten de kern.

Waarom geen iframe: de CSP van de web-app (frame-src) is vast en staat ook in web/nginx.conf,
en een http-adres in het LAN mag niet in een https-pagina (gemengde inhoud).
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app import plugins

PLUGIN = "gaming"
CHECK_TTL_S = 30.0
_checked: dict[str, tuple[float, bool]] = {}


def address(state: dict[str, dict[str, Any]]) -> str:
    """Het adres van Moonlight Web uit de plugin-opties, of "" (alleen http(s))."""
    url = str(plugins.options_of(state, PLUGIN).get("url") or "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return url


async def reachable(url: str, now: float | None = None) -> bool:
    """Antwoordt Moonlight Web? Eén GET met een korte timeout, 30 s onthouden."""
    t = time.monotonic() if now is None else now
    hit = _checked.get(url)
    if hit is not None and t - hit[0] < CHECK_TTL_S:
        return hit[1]
    try:
        ok = await _probe(url + "/")
    except httpx.HTTPError:
        ok = False
    _checked[url] = (t, ok)
    return ok


async def _probe(url: str) -> bool:
    async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
        return (await client.get(url)).status_code < 500


def clear() -> None:
    _checked.clear()
