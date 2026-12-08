"""Eén plek voor de HTTP-clients van de plugin navigatie (tests zetten TRANSPORT op een nep)."""

from __future__ import annotations

from typing import Any

import httpx

HEADERS = {"User-Agent": "media-platform-navigatie/1"}
TRANSPORT: httpx.AsyncBaseTransport | None = None


def client(timeout: float | None = 30.0, **kw: Any) -> httpx.AsyncClient:
    headers = {**HEADERS, **kw.pop("headers", {})}
    return httpx.AsyncClient(
        timeout=timeout, headers=headers, follow_redirects=True, transport=TRANSPORT, **kw
    )
