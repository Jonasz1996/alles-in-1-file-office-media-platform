"""RustDesk (plugin rustdesk, docs/rustdesk.md): eigen ID- en relayserver (infra/rustdesk) en de
gegevens om toestellen daarop in te stellen. Het platform praat het RustDesk-protocol niet: het
toont de serverinstellingen met de sleutel, kijkt of hbbs antwoordt (TCP 21116) en opent een
webclient als de beheerder er een adres voor invulde.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from urllib.parse import urlsplit

from app import plugins

PLUGIN = "rustdesk"
ID_PORT = 21116
RELAY_PORT = 21117
CHECK_TTL_S = 30.0
HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^\[[0-9A-Fa-f:]{2,45}\]$")
KEY = re.compile(r"^[A-Za-z0-9+/=]{20,100}$")
_checked: dict[str, tuple[float, bool]] = {}


def config(state: dict[str, dict[str, Any]]) -> dict[str, str]:
    """De instellingen, nagekeken: host zonder poort of schema, sleutel als base64, webclient
    alleen http(s). Wat niet klopt, wordt leeg."""
    opts = plugins.options_of(state, PLUGIN)
    host = str(opts.get("id_server") or "").strip()
    host = re.sub(r"^[a-z]+://", "", host).split("/")[0]
    host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    key = str(opts.get("key") or "").strip()
    web = str(opts.get("web_url") or "").strip()
    parts = urlsplit(web)
    return {
        "id_server": host if HOST.match(host) else "",
        "key": key if KEY.match(key) else "",
        "web_url": web if parts.scheme in ("http", "https") and parts.netloc else "",
    }


async def reachable(host: str, now: float | None = None) -> bool:
    """Neemt hbbs een TCP-verbinding aan op 21116? 30 s onthouden."""
    t = time.monotonic() if now is None else now
    hit = _checked.get(host)
    if hit is not None and t - hit[0] < CHECK_TTL_S:
        return hit[1]
    ok = await _probe(host.strip("[]"), ID_PORT)
    _checked[host] = (t, ok)
    return ok


async def _probe(host: str, port: int) -> bool:
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 3.0)
    except (OSError, TimeoutError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


def clear() -> None:
    _checked.clear()
