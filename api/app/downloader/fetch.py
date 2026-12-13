"""Het eigenlijke downloaden (plugin downloader): http(s) en ftp(s), hervatbaar.

Alles van één link staat in een eigen werkmap: plan.json (adres, naam, grootte, de stukken) en
per stuk een bestand part.<n>. Hervatten (pauze, een netwerkfout, een herstart van de server)
vraagt elk stuk verder vanaf zijn huidige lengte (Range, met If-Range op de ETag of
Last-Modified: is het bestand op de server intussen veranderd, dan begint het opnieuw). Kent de
server Range en is het bestand groot genoeg, dan loopt het in meerdere stukken tegelijk (zoals
pyLoad en JDownloader: sneller bij servers die per verbinding beperken). Aan het einde worden de
stukken één bestand in out/.

Zonder `lan` geen adressen uit het eigen netwerk (192.168.…, localhost, …), ook niet na een
doorverwijzing: de downloader is geen manier om binnen het netwerk rond te kijken.
"""

from __future__ import annotations

import asyncio
import ftplib
import ipaddress
import json
import re
import shutil
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

import anyio
import httpx

from app.downloader import links

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
CHUNK = 1 << 16
# Pas boven deze grootte in stukken, en elk stuk minstens zo groot
MIN_SPLIT = 8 * 1024 * 1024
MIN_PART = 4 * 1024 * 1024
_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)")


class FetchError(Exception):
    """Een vaste reden (code) en of opnieuw proberen zin heeft."""

    def __init__(self, code: str, retry: bool = False, detail: str = "") -> None:
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.retry = retry


class NotAFile(FetchError):
    """Het adres geeft een webpagina, geen bestand (misschien een video: yt-dlp proberen)."""

    def __init__(self) -> None:
        super().__init__("webpage")


@dataclass
class Progress:
    done: int = 0
    size: int | None = None
    name: str = ""
    parts: int = 1


class Limiter:
    """Eén snelheidsgrens voor alle downloads samen (bytes per seconde, 0 = geen), ook vanuit de
    thread van ftp."""

    def __init__(self, rate: int = 0) -> None:
        self.rate = rate
        self._lock = threading.Lock()
        self._next = time.monotonic()

    def _delay(self, n: int) -> float:
        if self.rate <= 0:
            return 0.0
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + n / self.rate
            return max(0.0, start - now)

    async def take(self, n: int) -> None:
        if (wait := self._delay(n)) > 0:
            await asyncio.sleep(wait)

    def take_sync(self, n: int) -> None:
        if (wait := self._delay(n)) > 0:
            time.sleep(wait)


def private(host: str) -> bool:
    """Wijst de naam (ook) naar het eigen netwerk?"""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def _load(work: Path) -> dict | None:
    try:
        plan = json.loads((work / "plan.json").read_text())
    except (OSError, ValueError):
        return None
    return plan if isinstance(plan, dict) and isinstance(plan.get("segs"), list) else None


def _save(work: Path, plan: dict) -> None:
    tmp = work / "plan.json.tmp"
    tmp.write_text(json.dumps(plan))
    tmp.replace(work / "plan.json")


def reset(work: Path) -> None:
    """Opnieuw beginnen: plan en stukken weg."""
    for f in work.glob("part.*"):
        f.unlink(missing_ok=True)
    (work / "plan.json").unlink(missing_ok=True)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _done(work: Path, plan: dict) -> int:
    return sum(_size(work / f"part.{k}") for k in range(len(plan["segs"])))


def _assemble(work: Path, plan: dict) -> Path:
    out = work / "out"
    out.mkdir(exist_ok=True)
    target = out / links.clean_name(plan.get("name") or "download")
    parts = [work / f"part.{k}" for k in range(len(plan["segs"]))]
    if len(parts) == 1:
        parts[0].replace(target)
    else:
        with target.open("wb") as dst:
            for p in parts:
                with p.open("rb") as src:
                    shutil.copyfileobj(src, dst, 1 << 20)
        for p in parts:
            p.unlink(missing_ok=True)
    (work / "plan.json").unlink(missing_ok=True)
    return target


def finished(work: Path) -> Path | None:
    """Het klare bestand, als het er al is (de vorige keer stopte het na het downloaden)."""
    out = work / "out"
    files = [f for f in out.iterdir() if f.is_file()] if out.is_dir() else []
    return files[0] if len(files) == 1 else None


def _status_error(code: int) -> FetchError:
    return FetchError(f"status_{code}", retry=code >= 500 or code in (408, 425, 429))


async def http(
    url: str,
    work: Path,
    progress: Progress,
    *,
    parts: int = 4,
    lan: bool = False,
    limiter: Limiter | None = None,
    max_bytes: int = 0,
) -> Path:
    """Downloadt url naar work en geeft het klare bestand. FetchError of NotAFile."""
    limiter = limiter or Limiter()
    await anyio.Path(work).mkdir(parents=True, exist_ok=True)

    async def guard(request: httpx.Request) -> None:
        if not lan and await asyncio.to_thread(private, request.url.host):
            raise FetchError("private")

    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=True,
            max_redirects=10,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            event_hooks={"request": [guard]},
            trust_env=False,
        ) as client:
            plan = _load(work)
            if plan is None:
                plan = await _probe(client, url, work, progress, parts, limiter, max_bytes)
            progress.name, progress.size = plan["name"], plan.get("total")
            progress.parts = len(plan["segs"])
            progress.done = await asyncio.to_thread(_done, work, plan)
            await asyncio.gather(
                *(
                    _segment(client, url, work, plan, k, progress, limiter, max_bytes)
                    for k in range(len(plan["segs"]))
                )
            )
    except httpx.TransportError as exc:
        raise FetchError("network", retry=True, detail=type(exc).__name__) from exc
    total = plan.get("total")
    if total is not None and await asyncio.to_thread(_done, work, plan) != total:
        await asyncio.to_thread(reset, work)
        raise FetchError("incomplete", retry=True)
    return await asyncio.to_thread(_assemble, work, plan)


async def _probe(
    client: httpx.AsyncClient,
    url: str,
    work: Path,
    progress: Progress,
    parts: int,
    limiter: Limiter,
    max_bytes: int,
) -> dict:
    """Het eerste verzoek: naam, grootte, kan Range? Kan het niet, dan meteen helemaal."""
    async with client.stream("GET", url, headers={"Range": "bytes=0-"}) as r:
        if r.status_code >= 400:
            raise _status_error(r.status_code)
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        disposition = r.headers.get("content-disposition", "")
        if ctype in ("text/html", "application/xhtml+xml") and "attachment" not in disposition:
            raise NotAFile
        total: int | None = None
        ranges = False
        if r.status_code == 206 and (m := _RANGE.search(r.headers.get("content-range", ""))):
            ranges = True
            total = int(m.group(3)) if m.group(3) != "*" else None
        elif r.headers.get("content-length", "").isdigit():
            total = int(r.headers["content-length"])
            ranges = r.headers.get("accept-ranges", "").lower() == "bytes"
        if max_bytes and total is not None and total > max_bytes:
            raise FetchError("too_big")
        name = links.name_from_disposition(disposition) or links.name_from_url(str(r.url))
        validator = r.headers.get("etag") or r.headers.get("last-modified") or ""
        if validator.startswith("W/"):
            validator = r.headers.get("last-modified") or ""
        segs: list[list[int | None]]
        if ranges and total and total >= MIN_SPLIT and parts > 1:
            n = max(1, min(parts, total // MIN_PART))
            step = total // n
            segs = [[k * step, (k + 1) * step - 1 if k < n - 1 else total - 1] for k in range(n)]
        else:
            segs = [[0, total - 1 if total else None]]
        plan = {"name": name, "total": total, "ranges": ranges, "validator": validator}
        plan["segs"] = segs
        await asyncio.to_thread(reset, work)
        await asyncio.to_thread(_save, work, plan)
        if not ranges:
            # Geen Range: dit antwoord is de download (hervatten kan dan niet)
            progress.name, progress.size, progress.parts = name, total, 1
            await _write(r, work / "part.0", progress, limiter, max_bytes, append=False)
            plan["complete"] = True
        return plan


async def _write(
    r: httpx.Response,
    path: Path,
    progress: Progress,
    limiter: Limiter,
    max_bytes: int,
    *,
    append: bool,
) -> None:
    async with await anyio.open_file(path, "ab" if append else "wb") as f:
        async for chunk in r.aiter_bytes(CHUNK):
            await limiter.take(len(chunk))
            await f.write(chunk)
            progress.done += len(chunk)
            if max_bytes and progress.done > max_bytes:
                raise FetchError("too_big")


async def _segment(
    client: httpx.AsyncClient,
    url: str,
    work: Path,
    plan: dict,
    k: int,
    progress: Progress,
    limiter: Limiter,
    max_bytes: int,
) -> None:
    if plan.get("complete"):
        return
    start, end = plan["segs"][k]
    path = work / f"part.{k}"
    have = _size(path)
    if end is not None and have >= end - start + 1:
        return
    headers = {"Range": f"bytes={start + have}-{'' if end is None else end}"}
    if plan.get("validator"):
        headers["If-Range"] = plan["validator"]
    async with client.stream("GET", url, headers=headers) as r:
        if r.status_code == 206:
            await _write(r, path, progress, limiter, max_bytes, append=True)
            return
        if r.status_code == 200 and len(plan["segs"]) == 1:
            # Het bestand veranderde (If-Range) of Range kan niet meer: van voor af aan
            progress.done -= have
            await _write(r, path, progress, limiter, max_bytes, append=False)
            return
        if r.status_code in (200, 416):
            await asyncio.to_thread(reset, work)
            raise FetchError("changed", retry=True)
        raise _status_error(r.status_code)


class Stopped(Exception):
    """De ftp-download moest stoppen (pauze, weg)."""


def ftp(
    url: str,
    work: Path,
    progress: Progress,
    stop: threading.Event,
    *,
    lan: bool = False,
    limiter: Limiter | None = None,
    max_bytes: int = 0,
) -> Path:
    """Downloadt een ftp:// of ftps://-adres (in een thread). Hervat met REST."""
    limiter = limiter or Limiter()
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not lan and private(host):
        raise FetchError("private")
    path = unquote(parts.path) or "/"
    name = links.clean_name(Path(path).name or host)
    work.mkdir(parents=True, exist_ok=True)
    client: ftplib.FTP
    if parts.scheme == "ftps":
        client = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=60)
    else:
        client = ftplib.FTP(timeout=60)
    try:
        client.connect(host, parts.port or 21)
        client.login(
            unquote(parts.username or "anonymous"), unquote(parts.password or "anonymous@")
        )
        if isinstance(client, ftplib.FTP_TLS):
            client.prot_p()
        client.voidcmd("TYPE I")
        try:
            total: int | None = client.size(path)
        except ftplib.error_perm:
            total = None
        if max_bytes and total is not None and total > max_bytes:
            raise FetchError("too_big")
        part = work / "part.0"
        have = _size(part)
        if total is not None and have > total:
            part.unlink()
            have = 0
        if have:
            try:
                client.sendcmd(f"REST {have}")
            except ftplib.error_perm:
                # De server kan niet hervatten: van voor af aan
                part.unlink()
                have = 0
        progress.name, progress.size, progress.parts, progress.done = name, total, 1, have
        _save(work, {"name": name, "total": total, "segs": [[0, None]]})
        if total is None or have < total:
            with part.open("ab") as f:

                def take(chunk: bytes) -> None:
                    if stop.is_set():
                        raise Stopped
                    limiter.take_sync(len(chunk))
                    f.write(chunk)
                    progress.done += len(chunk)
                    if max_bytes and progress.done > max_bytes:
                        raise FetchError("too_big")

                client.retrbinary(f"RETR {path}", take, blocksize=CHUNK, rest=have or None)
    except ftplib.error_perm as exc:
        raise FetchError("ftp", detail=str(exc)[:150]) from exc
    except (ftplib.error_temp, ftplib.error_reply, EOFError, OSError) as exc:
        raise FetchError("network", retry=True, detail=str(exc)[:150]) from exc
    finally:
        try:
            client.close()
        except OSError:
            pass
    plan = _load(work) or {"name": name, "segs": [[0, None]]}
    if total is not None and _size(work / "part.0") != total:
        reset(work)
        raise FetchError("incomplete", retry=True)
    return _assemble(work, plan)
