"""Over & updates (plugin `updates`, docs/updates.md): de versie van deze installatie, nieuwe
releases op GitHub met hun notities, en de zelfupdate voor een installatie ZONDER ClusterForge.

De zelfupdate zelf draait niet in de app: de app kan geen Docker aansturen en hoort dat ook niet
te kunnen. install.sh zet op de host een systemd-pad-eenheid neer die `<data>/updates/aanvraag.json`
in de gaten houdt en dan `/opt/platform/zelfupdate.sh` start (root). De app schrijft alleen die
aanvraag (enkel een tag; de bron blijft de git-remote van de host) en leest `status.json` en
`laatste.log` terug. Zonder `updater.json` (die install.sh schrijft) is er geen knop.

In het cluster (PLATFORM_MODE=cluster) werkt ClusterForge het platform bij: geen knop, wel de
melding "Beheerd door ClusterForge" met een link naar ClusterForge als die is ingevuld.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app import __version__, plugins
from app.config import Settings

log = logging.getLogger(__name__)

PLUGIN = "updates"
TIMEOUT_S = 10.0
MAX_BYTES = 2_000_000
CACHE_S = 15 * 60
# Een tag die de host mag uitchecken: hetzelfde patroon als zelfupdate.sh (geen spaties, geen
# opties, geen ..)
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# Semver-achtig: v1.2.3, 1.2.3, 1.2.3-rc.1
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
# owner/repo zoals GitHub ze toelaat
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


class BronFout(Exception):
    """GitHub antwoordde niet of niet zoals verwacht."""


def options(state: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    return plugins.options_of(state if state is not None else plugins.current(), PLUGIN)


def repo_of(value: Any) -> str:
    """`owner/repo` uit `owner/repo` of een adres van GitHub (https://github.com/owner/repo[.git]).
    Ongeldig: ""."""
    text = str(value or "").strip()
    if text.startswith(("http://", "https://")):
        parts = [p for p in urlparse(text).path.split("/") if p]
        text = "/".join(parts[:2]) if len(parts) >= 2 else ""
    text = text.removesuffix(".git")
    return text if REPO_RE.match(text) else ""


def safe_url(value: Any) -> str:
    """Alleen een http(s)-adres met een host; al de rest wordt "" (geen javascript: of data:)."""
    text = str(value or "").strip()
    u = urlparse(text)
    return text if u.scheme in ("http", "https") and u.netloc else ""


def semver(tag: str) -> tuple[int, int, int, int, str] | None:
    """Een sorteersleutel: een voorversie (1.0.0-rc.1) komt vóór 1.0.0. Geen semver: None."""
    m = SEMVER_RE.match(tag.strip())
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    return (int(major), int(minor), int(patch), 0 if pre else 1, pre or "")


def newer(tag: str, current: str = __version__) -> bool:
    a, b = semver(tag), semver(current)
    return a is not None and b is not None and a > b


def updates_dir(settings: Settings) -> Path:
    return settings.data_dir / "updates"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def updater(settings: Settings) -> dict[str, Any] | None:
    """Wat install.sh op de host neerzette (`updater.json`), of None: geen zelfupdate hier."""
    if settings.mode == "cluster":
        return None
    return _read_json(updates_dir(settings) / "updater.json")


def built_info(settings: Settings) -> dict[str, str]:
    """De commit en builddatum die install.sh in `versie.json` zette (alleen tekst, kort)."""
    raw = _read_json(updates_dir(settings) / "versie.json") or {}
    return {k: str(raw.get(k) or "")[:64] for k in ("commit", "build_date")}


def status(settings: Settings) -> dict[str, Any] | None:
    return _read_json(updates_dir(settings) / "status.json")


def pending(settings: Settings) -> bool:
    return (updates_dir(settings) / "aanvraag.json").exists()


def log_tail(settings: Settings, lines: int = 200) -> list[str]:
    try:
        with (updates_dir(settings) / "laatste.log").open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 64_000))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return text.splitlines()[-lines:]


def running(settings: Settings) -> bool:
    st = status(settings)
    return pending(settings) or bool(st and st.get("state") == "bezig")


def overview(settings: Settings, state: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Alles voor de pagina, zonder iets op te halen."""
    opts = options(state)
    repo = repo_of(opts.get("releases"))
    managed = "clusterforge" if settings.mode == "cluster" else None
    up = updater(settings)
    built = built_info(settings)
    origin_repo = repo_of((up or {}).get("origin"))
    docs = safe_url(opts.get("docs_url")) or (
        f"https://github.com/{repo}/tree/HEAD/docs" if repo else ""
    )
    return {
        "version": __version__,
        "commit": settings.commit or built.get("commit", ""),
        "build_date": settings.build_date or built.get("build_date", ""),
        "mode": settings.mode,
        "managed_by": managed,
        "clusterforge_url": safe_url(opts.get("clusterforge_url")) if managed else "",
        "releases_repo": repo,
        "releases_url": f"https://github.com/{repo}/releases" if repo else "",
        "docs_url": docs,
        "sponsor_url": safe_url(opts.get("sponsor_url")),
        "coffee_url": safe_url(opts.get("koffie_url")),
        "self_update": up is not None,
        # De host haalt de code bij zijn eigen git-remote: een andere bron dan de releases die de
        # pagina toont, kan een tag missen. De pagina zegt het dan.
        "origin_repo": origin_repo,
        "origin_differs": bool(up and repo and origin_repo and origin_repo.lower() != repo.lower()),
        "running": running(settings) if up is not None else False,
        "status": status(settings) if up is not None else None,
    }


async def fetch_json(url: str, params: dict[str, Any] | None = None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"alles-in-1-platform/{__version__} (updates)",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, headers=headers) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise BronFout(type(exc).__name__) from exc
    if r.status_code != 200:
        raise BronFout(f"HTTP {r.status_code}")
    if len(r.content) > MAX_BYTES:
        raise BronFout("antwoord te groot")
    try:
        return r.json()
    except ValueError as exc:
        raise BronFout("geen JSON") from exc


def _release(raw: dict[str, Any]) -> dict[str, Any] | None:
    tag = str(raw.get("tag_name") or "")
    if raw.get("draft") or not TAG_RE.match(tag) or semver(tag) is None:
        # Geen versie (bv. de release "clients" met de apps): niet tonen
        return None
    return {
        "tag": tag,
        "name": str(raw.get("name") or tag)[:200],
        "notes": str(raw.get("body") or "")[:50_000],
        "published_at": raw.get("published_at"),
        "url": safe_url(raw.get("html_url")),
        "prerelease": bool(raw.get("prerelease")),
        # De branch (of commit) waarvan de release getagd is, voor de stappen in ClusterForge
        "branch": str(raw.get("target_commitish") or "")[:100],
        "newer": newer(tag),
    }


async def releases(
    state: dict[str, dict[str, Any]] | None = None, *, fresh: bool = False
) -> dict[str, Any]:
    """De releases van de ingestelde bron, nieuwste eerst, met `latest`: de nieuwste die nieuwer is
    dan deze versie (voorversies alleen met de optie aan)."""
    opts = options(state)
    repo = repo_of(opts.get("releases"))
    if not repo:
        return {"releases": [], "latest": None, "checked_at": None, "error": "no_source"}
    api = safe_url(opts.get("api_url")) or "https://api.github.com"
    url = f"{api.rstrip('/')}/repos/{repo}/releases"
    hit = _cache.get(url)
    if hit and not fresh and time.monotonic() - hit[0] < CACHE_S:
        items = hit[1]
    else:
        data = await fetch_json(url, {"per_page": 30})
        if not isinstance(data, list):
            raise BronFout("geen lijst")
        items = [r for r in (_release(x) for x in data if isinstance(x, dict)) if r]
        items.sort(key=lambda r: semver(r["tag"]) or (0, 0, 0, 0, ""), reverse=True)
        _cache[url] = (time.monotonic(), items)
    pre = bool(opts.get("voorversies"))
    shown = [r for r in items if pre or not r["prerelease"]]
    latest = next((r for r in shown if r["newer"]), None)
    return {
        "releases": shown[:15],
        "latest": latest,
        "checked_at": datetime.now(UTC).isoformat(),
        "error": None,
    }


def request_update(settings: Settings, tag: str, by: str) -> dict[str, Any]:
    """Schrijf de aanvraag voor de host (atomisch: eerst een tijdelijk bestand, dan rename)."""
    d = updates_dir(settings)
    body = {"tag": tag, "door": by, "op": datetime.now(UTC).isoformat()}
    tmp = d / ".aanvraag.json.part"
    tmp.write_text(json.dumps(body), encoding="utf-8")
    tmp.replace(d / "aanvraag.json")
    return body


def reset_cache() -> None:
    _cache.clear()
