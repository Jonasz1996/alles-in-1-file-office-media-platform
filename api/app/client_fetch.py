"""De client-apps op het platform zelf (fase 11, stap 9-11).

GitHub bouwt de apps (workflows android.yml en desktop.yml) en zet ze in de release `clients`
van het repo. Het platform haalt ze daar zelf op en bewaart ze in data_dir/apps, zodat de
downloadpagina /apps ze van de eigen server geeft (ook zonder internet bij wie downloadt).

Bij de start en daarna elke 6 uur; een beheerder kan ook meteen laten ophalen
(POST /api/v1/apps/refresh). Een bestand wordt alleen opnieuw gehaald als het op GitHub nieuwer
is (updated_at van de asset, bewaard in apps/manifest.json). Het label van de asset is de versie
van de app (de workflows zetten het); die gaat naar apps/versions.json, voor /apps en de
update-check van de desktop-app. Alleen in productie: tests en de
ontwikkelomgeving gaan niet naar het internet.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

TAG = "clients"
# Kanalen (14/12): "test" = de release `clients` (main en de integratiebranch), in data/apps zoals
# altijd; "stabiel" = de release `clients-stabiel` (tags clients-v*), in data/apps/stabiel. Elk
# toestel kiest zijn kanaal in de app; zonder stabiele build van een app geeft de API die van test.
CHANNELS = {"test": (TAG, ""), "stabiel": ("clients-stabiel", "stabiel")}
ROUND_S = 6 * 3600
NAMES = (
    "platform-android.apk",
    "platform-windows.exe",
    "platform-linux.deb",
    "platform-linux-arm64.deb",
    "platform-macos.dmg",
)
# De minisign-handtekeningen van de desktop-apps (14/12): de app installeert een update alleen als
# die klopt met de sleutel in de app
NAMES = NAMES + tuple(f"{n}.sig" for n in NAMES if not n.endswith(".apk"))
MAX_BYTES = 500 * 1024 * 1024


def apps_dir(settings: Settings, channel: str = "test") -> Path:
    sub = CHANNELS[channel][1]
    base = settings.data_dir / "apps"
    return base / sub if sub else base


class NoAccess(OSError):
    """De map voor de apps kan niet gemaakt of beschreven worden (in het cluster: de gedeelde
    datamap is van root en de map apps bestaat nog niet)."""


def ready(folder: Path) -> Path:
    """Maakt de map als ze er niet is, en kijkt of het platform erin mag schrijven. Anders
    NoAccess met wat je eraan doet, in plaats van een kale "Permission denied"."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        pass
    if folder.is_dir() and os.access(folder, os.W_OK | os.X_OK):
        return folder
    uid = os.getuid()
    name = f"{folder.parent.name}/{folder.name}" if folder.parent.name == "apps" else folder.name
    raise NoAccess(
        f"de map {folder} {'mag niet beschreven worden' if folder.is_dir() else 'bestaat niet'}"
        f" en het platform (uid {uid}) mag ze niet maken. Eenmalig, als root op de server (in het"
        f" cluster op één node, in de gedeelde datamap): mkdir -p <datamap>/{name} &&"
        f" chown {uid}:{uid} <datamap>/{name}"
    )


def _manifest(folder: Path, name: str = "manifest.json") -> dict[str, str]:
    try:
        data = json.loads((folder / name).read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    """Eerst een tijdelijk bestand, dan vervangen: in het cluster staat de map op de gedeelde
    mount, en een failover midden in het schrijven mag geen half bestand achterlaten."""
    tmp = path.with_name(f".{path.name}.part")
    tmp.write_text(json.dumps(data), "utf-8")
    os.replace(tmp, path)


def versions(folder: Path) -> dict[str, str]:
    """De versie per bestand (uit het label van de asset), voor zover bekend."""
    return {k: v for k, v in _manifest(folder, "versions.json").items() if isinstance(v, str)}


_VERSION_CHARS = set("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-+")


def _version(label: object) -> str | None:
    """Een versie als "0.2.0" uit het label; iets anders telt niet."""
    if not isinstance(label, str):
        return None
    label = label.strip().removeprefix("v")
    if not label or len(label) > 32 or not set(label) <= _VERSION_CHARS:
        return None
    return label


def _key(version: str) -> tuple[tuple[int, ...], int | None]:
    """ "0.8.0+69" → ((0, 8, 0), 69); zonder +code: None. Zelfde regel als
    tools/release/clients_publish.py."""
    main, _, build = version.removeprefix("v").partition("+")
    parts = [int(p) if p.isdigit() else 0 for p in main.replace("-", ".").split(".")[:3]]
    return tuple(parts + [0] * (3 - len(parts))), (int(build) if build.isdigit() else None)


def older(new: str, old: str) -> bool:
    """Is `new` ouder dan `old`? Met een code (Android) aan beide kanten telt de code."""
    (nv, nc), (ov, oc) = _key(new), _key(old)
    if nc is not None and oc is not None:
        return nc < oc
    return nv < ov


async def fetch(settings: Settings) -> list[str]:
    """Eén ronde voor elk kanaal; geeft de namen die nieuw binnenkwamen (stabiel als
    "stabiel/<naam>")."""
    repo = settings.clients_repo
    if not repo:
        return []
    ready(apps_dir(settings))  # eerst: een map zonder rechten zegt het meteen
    got: list[str] = []
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30, read=300), follow_redirects=True
    ) as http:
        for channel, (tag, sub) in CHANNELS.items():
            names = await _fetch_channel(http, repo, tag, apps_dir(settings, channel))
            got += [f"{sub}/{n}" if sub else n for n in names]
    if got:
        log.info("client-apps opgehaald: %s", ", ".join(got))
    return got


async def _fetch_channel(http: httpx.AsyncClient, repo: str, tag: str, where: Path) -> list[str]:
    res = await http.get(
        f"https://api.github.com/repos/{repo}/releases/tags/{tag}",
        headers={"Accept": "application/vnd.github+json"},
    )
    if res.status_code == 404:
        return []
    res.raise_for_status()
    folder = ready(where)
    seen = _manifest(folder)
    known = versions(folder)
    got: list[str] = []
    for asset in res.json().get("assets", []):
        name = asset.get("name")
        if name not in NAMES or int(asset.get("size") or 0) > MAX_BYTES:
            continue
        stamp = str(asset.get("updated_at") or "")
        target = folder / name
        version = _version(asset.get("label"))
        if (
            version is not None
            and (have := known.get(name))
            and target.is_file()
            and older(version, have)
        ):
            # Nooit een oudere app over een nieuwere (14/12: een werkbranch zette Android
            # 0.7.2 in de release terwijl 0.8.0 er al was): de vorige blijft staan
            log.warning("client-app %s %s overgeslagen: %s is nieuwer", name, version, have)
            continue
        if version is not None:
            known[name] = version
        if seen.get(name) == stamp and target.is_file():
            continue
        tmp = folder / f".{name}.part"
        async with http.stream(
            "GET", asset["url"], headers={"Accept": "application/octet-stream"}
        ) as dl:
            dl.raise_for_status()
            total = 0
            with tmp.open("wb") as out:
                async for chunk in dl.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError(f"{name} is te groot")
                    out.write(chunk)
        os.replace(tmp, target)
        seen[name] = stamp
        got.append(name)
        # Na elk bestand bewaren: valt de ronde daarna weg (failover, netwerk), dan hoeft
        # de volgende ronde (op deze of een andere node) dit bestand niet opnieuw te halen
        _write_json(folder / "manifest.json", seen)
        _write_json(folder / "versions.json", known)
    _write_json(folder / "manifest.json", seen)
    _write_json(folder / "versions.json", known)
    return got


def record(settings: Settings, error: str | None) -> None:
    """De laatste ronde (tijd en fout) in status.json, voor /apps bij een beheerder. Op de gedeelde
    map: na een failover ziet de andere node hem ook."""
    folder = apps_dir(settings)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _write_json(folder / "status.json", {"at": at, "error": (error or "")[:300] or None})
    except OSError as exc:
        log.warning("status van client-apps niet bewaard: %s", exc)


def status(settings: Settings) -> dict:
    """{"at", "error"} van de laatste ronde, of leeg als er nog geen was."""
    data = _manifest(apps_dir(settings), "status.json")
    return {"at": data.get("at"), "error": data.get("error")}


async def loop(settings: Settings) -> None:
    while True:
        try:
            await fetch(settings)
            record(settings, None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - de volgende ronde opnieuw
            log.warning("client-apps ophalen mislukte: %s", exc)
            record(settings, str(exc))
        await asyncio.sleep(ROUND_S)
