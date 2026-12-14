"""Hoezen van boeken en foto's van schrijvers: ophalen, veilig omzetten en tonen.

Een plaatje komt van Open Library (op id, `covers.openlibrary.org`) of van een vaste lijst
andere hosts (de hoezen die Readarr kende: Goodreads, Amazon, Hardcover, Google Books). Het gaat
door hetzelfde renderproces als de art van media (`media.providers.art.render`: Pillow in een
eigen proces met grenzen, alles opnieuw gecodeerd als WebP van 256, 512 en 1.280 px) en komt in
`<data>/boeken/hoezen/<sha>/`. De rij van het boek of de schrijver bewaart de sha.

Tonen gaat via `GET /api/v1/boeken/hoes/<sha>/<maat>.webp?sig=…` (een <img> stuurt geen kop):
een HMAC met een eigen sleutel uit het app-geheim, zonder einddatum (zoals art bij een item). Een
hoes waar geen boek of schrijver meer naar verwijst, ruimt `cleanup` op (eens per dag).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import logging
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import httpx

from app.media.providers import art

log = logging.getLogger("platform.boeken.covers")

SIZES = art.SIZES  # w256, w512, w1280
MAX_BYTES = 10 * 1024 * 1024
HOSTS = (
    "covers.openlibrary.org",
    "archive.org",  # en *.archive.org: daar leidt Open Library naar om
    "gr-assets.com",  # Goodreads (images.gr-assets.com, i.gr-assets.com)
    "media-amazon.com",
    "ssl-images-amazon.com",
    "assets.hardcover.app",
    "books.google.com",
    "books.googleusercontent.com",
)


class Unavailable(Exception):
    """De bron is even niet bereikbaar (geen verbinding, 5xx, 429): later opnieuw, niets
    vergeten."""


def allowed(url: str) -> bool:
    """Alleen https en alleen de hosts hierboven (of een subdomein ervan)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    return any(host == h or host.endswith("." + h) for h in HOSTS)


def root(settings) -> Path:
    from app import plugins

    return plugins.state_dir(settings, "boeken") / "hoezen"


def find(settings, sha: str, size: str) -> Path | None:
    if not art.SHA.match(sha) or size not in SIZES:
        return None
    path = root(settings) / sha / f"{size}.webp"
    return path if path.is_file() else None


def url_key(settings) -> bytes:
    return hmac.new(
        settings.secret().encode(), b"platform-boeken-hoes-url", hashlib.sha256
    ).digest()


def signature(key: bytes, sha: str, size: str) -> str:
    mac = hmac.new(key, f"{sha}/{size}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def url(key: bytes, sha: str | None, size: str = "w256") -> str | None:
    if not sha:
        return None
    return f"/api/v1/boeken/hoes/{sha}/{size}.webp?sig={signature(key, sha, size)}"


def valid(key: bytes, sha: str, size: str, sig: str) -> bool:
    return hmac.compare_digest(signature(key, sha, size).encode(), sig.encode())


def http_client() -> httpx.AsyncClient:
    """Tests vervangen deze functie."""
    from app.boeken import openlibrary

    return openlibrary.client()


async def download(http: httpx.AsyncClient, address: str) -> bytes | None:
    """Het plaatje, of None (geen toegestaan adres, 404, te groot, geen jpeg/png/webp). Een
    omleiding volgt de functie zelf (hooguit 3), alleen naar een toegestane host. Unavailable
    als de bron even weg is."""
    for _hop in range(4):
        if not allowed(address):
            return None
        try:
            async with http.stream("GET", address, follow_redirects=False) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location") or ""
                    address = str(resp.url.join(location))
                    continue
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise Unavailable(f"de bron antwoordt {resp.status_code}")
                if resp.status_code != 200:
                    return None
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        return None
        except httpx.HTTPError as exc:
            raise Unavailable("de bron is niet bereikbaar") from exc
        data = bytes(body)
        return data if art.sniff(data) in art.TYPES else None
    return None


async def store(settings, bodies: list[bytes]) -> list[str | None]:
    """Omzetten en bewaren; per plaatje de sha of None. Wat er al staat, blijft staan."""
    base = root(settings)
    out: list[str | None] = []
    todo: dict[str, bytes] = {}
    for body in bodies:
        try:
            art.check(body)
        except art.Refused:
            out.append(None)
            continue
        sha = hashlib.sha256(body).hexdigest()
        out.append(sha)
        if not (base / sha / "w256.webp").is_file():
            todo[sha] = body
    if not todo:
        return out
    await anyio.to_thread.run_sync(lambda: base.mkdir(parents=True, exist_ok=True))
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=base)))
    try:
        items = []
        for sha, body in todo.items():
            source = work / f"{sha}.src"
            await anyio.to_thread.run_sync(source.write_bytes, body)
            items.append({"sha": sha, "source": str(source), "out": str(work / sha)})
        try:
            result = await art.render({"items": items}, work)
        except art.Refused:
            result = {}
        ready = {s for s in result.get("ready") or [] if isinstance(s, str)}
        for sha in todo:
            if sha in ready:
                await anyio.to_thread.run_sync(_place, work / sha, base / sha)
            else:
                out = [None if s == sha else s for s in out]
    finally:
        await anyio.to_thread.run_sync(lambda: shutil.rmtree(work, ignore_errors=True))
    return out


def _place(made: Path, target: Path) -> None:
    try:
        made.rename(target)
    except OSError:
        if not (target / "w256.webp").is_file():
            raise


async def fetch(settings, addresses: list[str]) -> list[str | None]:
    """Een rij adressen → per adres de sha (of None). Eén renderproces voor alles. Unavailable
    als de bron even weg is (dan verandert er niets)."""
    async with http_client() as http:
        bodies = [await download(http, a) for a in addresses]
    got = [(i, b) for i, b in enumerate(bodies) if b]
    shas: list[str | None] = [None] * len(addresses)
    if not got:
        return shas
    stored = await store(settings, [b for _, b in got])
    for (i, _), sha in zip(got, stored, strict=True):
        shas[i] = sha
    return shas


def cleanup(settings, used: set[str], before: float) -> int:
    """Hoezen zonder boek of schrijver weg, en werkmappen van een renderproces dat stopte
    (ouder dan before). In een thread aanroepen. Geeft het aantal."""
    base = root(settings)
    if not base.is_dir():
        return 0
    gone = 0
    for path in base.iterdir():
        with contextlib.suppress(OSError):
            if not path.is_dir() or path.stat().st_mtime >= before:
                continue
            if art.SHA.match(path.name) and path.name in used:
                continue
            shutil.rmtree(path)
            gone += 1
    return gone
