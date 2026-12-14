"""Gaming (plugin gaming, docs/gaming.md): streamen naar je Sunshine-pc's in de browser, via een
losse container Moonlight Web (moonlight-web-stream, infra/gaming). Het platform zelf praat het
Moonlight-protocol niet: het kent het adres van Moonlight Web en kijkt of het antwoordt. Zo blijft
het zware werk (video, WebRTC, UDP) buiten de kern.

Jonas 8-12: de tab Gaming toont Moonlight Web ingebed (iframe). De plugin heeft daarvoor een
frame_option: zolang ze aan staat, staat de origin van het adres in frame-src van de CSP
(plugins.frame_sources). Een http-adres in een https-pagina of een andere site dan media kan de
web-app niet inbedden; dan blijft de knop In eigen venster (web/src/gaming/frame.ts).
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app import plugins

PLUGIN = "gaming"
CHECK_TTL_S = 30.0
_checked: dict[str, tuple[float, bool]] = {}


def address(state: dict[str, dict[str, Any]]) -> str:
    """Het adres van Moonlight Web uit de plugin-opties, of "" (alleen http(s), zonder
    gebruikersnaam of wachtwoord erin: het adres gaat naar elke gebruiker en in de CSP)."""
    url = str(plugins.options_of(state, PLUGIN).get("url") or "").strip().rstrip("/")
    return url if plugins.origin_of(url) else ""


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
