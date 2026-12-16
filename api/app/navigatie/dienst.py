"""De plugin navigatie aan het werk: opslag, regio's installeren, tegels en lettertypes serveren.

Alles staat in één map (Beheer → Plugins → Navigatie → "Opslagmap"; leeg = <data_dir>/navigatie,
zie plugins.state_dir):

    kaart/<regio>.pmtiles        de kaart van een regio (uit de wereldkaart van Protomaps)
    kaart/<regio>.json           wanneer, van welke bron, hoe groot
    kaart/<regio>.pmtiles.part   een installatie die bezig is (of onderbroken werd)
    fonts/<stapel>/<bereik>.pbf  lettertypes voor de labels (glyphs)
    sprites/<naam>.json|.png     de iconen

Geen database: de stand van een installatie die loopt, staat in het geheugen van het proces dat
hem draait (het platform draait op één node tegelijk); wat er op schijf staat, is de waarheid.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx

from app import vertaal
from app.config import Settings
from app.navigatie import pmtiles as P
from app.navigatie import regios as R

log = logging.getLogger("platform.navigatie")

PLUGIN = "navigatie"
TIMEOUT_S = 60.0
DEFAULT_TILES = "https://build.protomaps.com/{datum}.pmtiles"
DEFAULT_ASSETS = "https://protomaps.github.io/basemaps-assets"
FONT_STACKS = ("Noto Sans Regular", "Noto Sans Medium", "Noto Sans Italic")
# Latijn, Latijn uitgebreid, Grieks, Cyrillisch en leestekens: vooraf; de rest bij gebruik
FONT_RANGES = (0, 256, 512, 768, 1024, 8192, 8448)
SPRITES = ("light", "dark")
_RANGE = re.compile(r"^(\d{1,5})-(\d{1,5})$")


def options(state: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    from app import plugins

    return plugins.options_of(state if state is not None else plugins.current(), PLUGIN)


def root(settings: Settings, opts: dict[str, Any] | None = None) -> Path:
    raw = str((opts if opts is not None else options()).get("opslag") or "").strip()
    if raw:
        return Path(raw)
    from app import plugins

    return plugins.state_dir(settings, "navigatie")


def kaart_dir(settings: Settings) -> Path:
    return root(settings) / "kaart"


# --- HTTP ---


class HttpReader:
    """Leest stukken van een bestand op een webserver met Range-verzoeken."""

    def __init__(self, url: str, client: httpx.AsyncClient) -> None:
        self.url = url
        self.client = client
        self.requests = 0

    async def read(self, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""
        headers = {"Range": f"bytes={offset}-{offset + length - 1}"}
        for attempt in range(4):
            try:
                r = await self.client.get(self.url, headers=headers)
                self.requests += 1
                if r.status_code == 206:
                    return r.content
                if r.status_code == 200:
                    # Een server zonder Range: alleen aanvaardbaar voor een klein bestand
                    return r.content[offset : offset + length]
                if r.status_code < 500:
                    raise P.PMTilesFout(f"bron antwoordde {r.status_code}")
            except httpx.HTTPError as exc:
                if attempt == 3:
                    raise P.PMTilesFout(f"bron onbereikbaar: {exc}") from exc
            await asyncio.sleep(2 * (attempt + 1))
        raise P.PMTilesFout("bron antwoordt niet")


def client() -> httpx.AsyncClient:
    from app.navigatie import net

    return net.client(TIMEOUT_S)


def max_zoom(opts: dict[str, Any]) -> int:
    try:
        return max(6, min(15, int(opts.get("maxzoom") or 15)))
    except (TypeError, ValueError):
        return 15


async def resolve_source(c: httpx.AsyncClient, template: str, today: datetime | None = None) -> str:
    """Het adres van de wereldkaart. Met {datum}: de recentste dagelijkse build (tot 8 dagen
    terug), want de build van vandaag staat er soms nog niet."""
    template = template.strip() or DEFAULT_TILES
    if "{datum}" not in template:
        return template
    day = (today or datetime.now(UTC)).date()
    last = ""
    for back in range(0, 9):
        url = template.replace("{datum}", (day - timedelta(days=back)).strftime("%Y%m%d"))
        try:
            r = await c.get(url, headers={"Range": "bytes=0-126"})
        except httpx.HTTPError as exc:
            last = str(exc)
            continue
        if r.status_code in (200, 206) and r.content[:7] == P.MAGIC:
            return url
        last = f"HTTP {r.status_code}"
    raise P.PMTilesFout(f"geen recente wereldkaart gevonden ({last})")


# --- installaties ---


@dataclass
class Job:
    regio: str
    fase: str = "starten"
    done: int = 0
    total: int = 0
    error: str = ""
    started: float = field(default_factory=time.time)
    task: asyncio.Task | None = None

    def public(self) -> dict[str, Any]:
        return {
            "fase": self.fase,
            "done": self.done,
            "total": self.total,
            "error": vertaal.here(self.error),  # in de taal van de app (router: vertaal.taal)
            "started": datetime.fromtimestamp(self.started, UTC).isoformat(),
        }


_jobs: dict[str, Job] = {}
_sizes: dict[str, dict[str, Any]] = {}
_archives: dict[Path, P.Archive] = {}


def info_path(settings: Settings, regio: str) -> Path:
    return kaart_dir(settings) / f"{regio}.json"


def map_path(settings: Settings, regio: str) -> Path:
    return kaart_dir(settings) / f"{regio}.pmtiles"


def installed(settings: Settings) -> list[dict[str, Any]]:
    out = []
    for r in R.REGIOS:
        path = map_path(settings, r.id)
        if not path.is_file():
            continue
        try:
            meta = json.loads(info_path(settings, r.id).read_text())
        except (OSError, ValueError):
            meta = {}
        out.append({**meta, "id": r.id, "bytes": path.stat().st_size})
    return out


def free_space(path: Path) -> int | None:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def overview(settings: Settings) -> dict[str, Any]:
    have = {i["id"]: i for i in installed(settings)}
    rows = []
    for r in R.REGIOS:
        job = _jobs.get(r.id)
        part = map_path(settings, r.id).with_name(f"{r.id}.pmtiles.part")
        if job and job.task and not job.task.done():
            status = "bezig"
        elif job and job.error:
            status = "fout"
        elif r.id in have:
            status = "klaar"
        elif part.exists():
            status = "onderbroken"
        else:
            status = "niet"
        rows.append(
            {
                **R.describe(r),
                "status": status,
                "installed": have.get(r.id),
                "job": job.public() if job else None,
                "exact": _sizes.get(r.id),
            }
        )
    base = root(settings)
    return {
        "storage": str(base),
        "free": free_space(base),
        "regions": rows,
        "routedata": routedata(settings),
    }


def routedata(settings: Settings) -> list[str]:
    """De OSM-extracten van wat er geïnstalleerd is (voor de routeserver, infra/valhalla)."""
    urls: list[str] = []
    for item in installed(settings):
        r = R.by_id().get(item["id"])
        if r is None:
            continue
        if r.heel:
            return r.pbf_urls()
        for u in r.pbf_urls():
            if u not in urls:
                urls.append(u)
    return urls


def start_install(settings: Settings, regio: str) -> Job:
    r = R.by_id()[regio]
    job = _jobs.get(regio)
    if job and job.task and not job.task.done():
        return job
    job = Job(regio)
    _jobs[regio] = job
    job.task = asyncio.create_task(_install(settings, r, job, options()))
    return job


async def _install(settings: Settings, r: R.Regio, job: Job, opts: dict[str, Any]) -> None:
    out = map_path(settings, r.id)
    out.parent.mkdir(parents=True, exist_ok=True)

    async def progress(fase: str, done: int, total: int) -> None:
        job.fase, job.done, job.total = fase, done, total

    try:
        async with client() as c:
            job.fase = "bron zoeken"
            url = await resolve_source(c, str(opts.get("tegelbron") or ""))
            if r.heel:
                size = await _download_whole(c, url, out, progress)
                meta_src = {"url": url}
            else:
                src = HttpReader(url, c)
                maxzoom = max_zoom(opts)
                plan = await P.plan(src, list(r.bboxes), maxzoom, progress=progress)
                need = plan.estimate_file()
                free = free_space(out.parent)
                if free is not None and free < need + 512 * 1024 * 1024:
                    raise P.PMTilesFout(
                        f"te weinig vrije ruimte: nodig ± {need // 1_000_000} MB, vrij "
                        f"{free // 1_000_000} MB"
                    )
                size = await P.write_extract(
                    src,
                    plan,
                    out,
                    progress=progress,
                    extra_meta={"platform:regio": r.id, "platform:bron": url},
                )
                meta_src = {"url": url, "maxzoom": plan.maxzoom}
            job.fase = "lettertypes"
            await fetch_assets(settings, c, str(opts.get("assets") or ""))
        info_path(settings, r.id).write_text(
            json.dumps(
                {
                    "installed_at": datetime.now(UTC).isoformat(),
                    "source": meta_src,
                    "bytes": size,
                },
                indent=1,
            )
        )
        forget_archives()
        job.fase = "klaar"
    except asyncio.CancelledError:
        job.error = "afgebroken"
        raise
    except Exception as exc:  # noqa: BLE001 - de fout komt in Beheer
        log.exception("navigatie: installeren van %s mislukt", r.id)
        job.error = str(exc)[:300] or type(exc).__name__
        job.fase = "fout"


async def _download_whole(c: httpx.AsyncClient, url: str, out: Path, progress) -> int:
    tmp = out.with_name(out.name + ".part")
    have = tmp.stat().st_size if tmp.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    async with c.stream("GET", url, headers=headers, timeout=None) as r:
        if r.status_code not in (200, 206):
            raise P.PMTilesFout(f"bron antwoordde {r.status_code}")
        if r.status_code == 200:
            have = 0
        total = have + int(r.headers.get("content-length") or 0)
        f = await anyio.to_thread.run_sync(open, tmp, "ab" if have else "wb")
        try:
            done = have
            async for chunk in r.aiter_bytes(1 << 20):
                await anyio.to_thread.run_sync(f.write, chunk)
                done += len(chunk)
                await progress("downloaden", done, total)
        finally:
            f.close()
    return await anyio.to_thread.run_sync(_finish_whole, tmp, out)


def _finish_whole(tmp: Path, out: Path) -> int:
    P.Header.parse(_head(tmp))
    tmp.replace(out)
    return out.stat().st_size


def _head(path: Path) -> bytes:
    with open(path, "rb") as f:
        return f.read(P.HEADER_LEN)


async def compute_size(settings: Settings, regio: str) -> dict[str, Any]:
    """Leest de mappen van de wereldkaart voor deze regio: exacte grootte van de kaart."""
    r = R.by_id()[regio]
    opts = options()
    async with client() as c:
        url = await resolve_source(c, str(opts.get("tegelbron") or ""))
        if r.heel:
            h, _root, _ = await P.read_header(HttpReader(url, c))
            size = h.data_offset + h.data_length
            out = {"kaart": size, "tiles": h.addressed_tiles, "source": url}
        else:
            p = await P.plan(HttpReader(url, c), list(r.bboxes), max_zoom(opts))
            out = {"kaart": p.estimate_file(), "tiles": len(p.entries), "source": url}
    out["at"] = datetime.now(UTC).isoformat()
    _sizes[regio] = out
    return out


def remove(settings: Settings, regio: str) -> None:
    job = _jobs.pop(regio, None)
    if job and job.task and not job.task.done():
        job.task.cancel()
    for p in (
        map_path(settings, regio),
        info_path(settings, regio),
        map_path(settings, regio).with_name(f"{regio}.pmtiles.part"),
    ):
        p.unlink(missing_ok=True)
    forget_archives()


# --- tegels serveren ---


def forget_archives() -> None:
    global _arc_list
    _archives.clear()
    _arc_list = (0.0, [])


_arc_list: tuple[float, list[P.Archive]] = (0.0, [])


def archives(settings: Settings) -> list[P.Archive]:
    """De geïnstalleerde kaarten (5 s in het geheugen: een tegel kost dan geen stat-aanroepen)."""
    global _arc_list
    at, cached = _arc_list
    if time.monotonic() - at < 5.0:
        return cached
    out = []
    for r in R.REGIOS:
        path = map_path(settings, r.id)
        if not path.is_file():
            continue
        a = _archives.get(path)
        st = path.stat()
        if a is None or a.stamp != (st.st_size, st.st_mtime_ns):
            try:
                a = P.Archive(path)
            except (OSError, P.PMTilesFout):
                log.warning("navigatie: %s is geen geldig kaartbestand", path)
                continue
            _archives[path] = a
        out.append(a)
    # Kleinste eerst: een land geeft een tegel sneller dan de wereld (kleinere mappen)
    out.sort(key=lambda a: a.stamp[0])
    _arc_list = (time.monotonic(), out)
    return out


def tile(settings: Settings, z: int, x: int, y: int) -> tuple[bytes, int] | None:
    for a in archives(settings):
        data = a.tile(z, x, y)
        if data is not None:
            return data, a.header.tile_compression
    return None


def bounds(settings: Settings) -> list[float] | None:
    arcs = archives(settings)
    if not arcs:
        return None
    return [
        min(a.header.min_lon for a in arcs),
        min(a.header.min_lat for a in arcs),
        max(a.header.max_lon for a in arcs),
        max(a.header.max_lat for a in arcs),
    ]


def maxzoom(settings: Settings) -> int:
    return max((a.header.max_zoom for a in archives(settings)), default=15)


# --- lettertypes en iconen ---


def _safe_stack(stack: str) -> str | None:
    parts = [s.strip() for s in stack.split(",") if s.strip()]
    if not parts or any(not re.fullmatch(r"[A-Za-z0-9 ]{1,60}", s) for s in parts):
        return None
    return parts[0]


def font_path(settings: Settings, stack: str, rng: str) -> Path | None:
    name = _safe_stack(stack)
    m = _RANGE.match(rng)
    if name is None or m is None:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    if a % 256 or b != a + 255 or b > 65535:
        return None
    return root(settings) / "fonts" / name / f"{a}-{b}.pbf"


def sprite_path(settings: Settings, name: str) -> Path | None:
    m = re.fullmatch(r"(light|dark)(@2x)?\.(json|png)", name)
    return root(settings) / "sprites" / name if m else None


async def _fetch_to(c: httpx.AsyncClient, url: str, path: Path) -> bool:
    try:
        r = await c.get(url)
    except httpx.HTTPError:
        return False
    if r.status_code != 200 or len(r.content) > 4_000_000:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    return True


def assets_base(opts: dict[str, Any] | None = None) -> str:
    return (str((opts or options()).get("assets") or "").strip() or DEFAULT_ASSETS).rstrip("/")


async def fetch_assets(settings: Settings, c: httpx.AsyncClient, base: str = "") -> None:
    base = (base.strip() or DEFAULT_ASSETS).rstrip("/")
    for name in SPRITES:
        for suffix in ("", "@2x"):
            for ext in ("json", "png"):
                p = sprite_path(settings, f"{name}{suffix}.{ext}")
                if p and not p.exists():
                    await _fetch_to(c, f"{base}/sprites/v4/{name}{suffix}.{ext}", p)
    for stack in FONT_STACKS:
        for a in FONT_RANGES:
            p = font_path(settings, stack, f"{a}-{a + 255}")
            if p and not p.exists():
                await _fetch_to(c, f"{base}/fonts/{stack}/{a}-{a + 255}.pbf", p)


_missing: dict[str, float] = {}


async def asset(settings: Settings, path: Path, remote: str) -> bytes | None:
    """Een lettertype of icoon: van schijf, anders (als we online zijn) één keer ophalen en
    bewaren. Een mislukte poging wacht 10 minuten (geen storm naar een bron die plat ligt)."""
    data = await anyio.to_thread.run_sync(_read_if, path)
    if data is not None:
        return data
    key = str(path)
    if time.monotonic() - _missing.get(key, -1e9) < 600:
        return None
    async with client() as c:
        ok = await _fetch_to(c, f"{assets_base()}/{remote}", path)
    if not ok:
        _missing[key] = time.monotonic()
        return None
    return await anyio.to_thread.run_sync(_read_if, path)


def _read_if(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None
