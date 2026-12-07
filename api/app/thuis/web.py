"""Een webpagina ophalen voor Thuis (recept van een adres), met dezelfde regels als elders:
alleen http(s), geen adres in het eigen netwerk (tenzij de beheerder), elke doorverwijzing
opnieuw nagekeken, hooguit MAX_BYTES."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import anyio
import httpx

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 20.0
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131"


class FetchError(RuntimeError):
    pass


async def check_host(url: str, allow_lan: bool) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Geef een adres dat met http:// of https:// begint")
    if parts.username or parts.password:
        raise FetchError("Een adres met een wachtwoord erin kan niet")
    try:
        infos = await anyio.getaddrinfo(parts.hostname, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError(f"{parts.hostname} is niet te vinden") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise FetchError("Dat adres kan niet")
        if not ip.is_global and not allow_lan:
            raise FetchError("Een adres in het eigen netwerk kan alleen de beheerder kiezen")


async def fetch(
    url: str, *, allow_lan: bool = False, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[str, str]:
    """(eind-adres, tekst)."""
    async with httpx.AsyncClient(
        timeout=TIMEOUT, transport=transport, headers={"User-Agent": UA}
    ) as client:
        for _ in range(6):
            if transport is None:
                await check_host(url, allow_lan)
            async with client.stream("GET", url) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise FetchError(f"De pagina gaf {r.status_code}")
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FetchError("De pagina is te groot")
                return url, body.decode(r.encoding or "utf-8", "replace")
    raise FetchError("Te veel doorverwijzingen")
