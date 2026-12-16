"""Een plugin met download installeren (docs/plugins.md, "Installeren met download").

Ophalen (of een zelf geüpload bestand) → sha256 controleren → veilig uitpakken in een tijdelijke
map → wat weg mag weg, gzip ernaast → verwachte bestanden controleren → pas dan op zijn plaats
(data_dir/plugins/<id>/<versie>) en de stand schrijven. Gaat er iets mis, dan blijft de vorige
stand (en een vorige versie) gewoon werken.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import logging
import shutil
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path, PurePosixPath

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import client_fetch, plugins
from app.config import Settings
from app.db import get_engine
from app.plugins import catalog

log = logging.getLogger("app.plugins")

CHUNK = 1 << 20
# Na zoveel tijd zonder klaar te zijn telt een installatie als onderbroken (bv. de app herstartte)
STALE_S = 3600

# Voortgang per plugin in dit proces: (ontvangen bytes, verwacht)
progress: dict[str, tuple[int, int]] = {}
_tasks: dict[str, asyncio.Task] = {}


class InstallError(Exception):
    """Een fout voor /beheer: str() is de Nederlandse tekst, .en de Engelse."""

    def __init__(self, nl: str, en: str) -> None:
        super().__init__(nl)
        self.en = en


async def fetch(url: str) -> AsyncIterator[bytes]:
    """De download, in stukken. Tests vervangen deze functie."""
    timeout = httpx.Timeout(60.0, connect=20.0)
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise InstallError(
                    f"Download mislukt: HTTP {response.status_code}",
                    f"Download failed: HTTP {response.status_code}",
                )
            async for chunk in response.aiter_bytes(CHUNK):
                yield chunk


Fetcher = Callable[[str], AsyncIterator[bytes]]


def _tmp_dir(settings: Settings) -> Path:
    # In het cluster is de gedeelde datamap van root: een duidelijke fout met het commando
    # (zoals bij de client-apps) in plaats van "Permission denied: '/data/plugins'"
    try:
        client_fetch.ready(plugins.plugins_dir(settings))
    except client_fetch.NoAccess as e:
        raise InstallError(f"Installeren kan niet: {e}", f"Cannot install: {e}") from None
    path = plugins.plugins_dir(settings) / ".tmp"
    path.mkdir(parents=True, exist_ok=True)
    return path


async def receive(
    settings: Settings, plugin_id: str, chunks: AsyncIterator[bytes], expected: int
) -> tuple[Path, str]:
    """Schrijft de stukken naar een tijdelijk bestand; geeft het pad en de sha256."""
    target = _tmp_dir(settings) / f"{plugin_id}-{uuid.uuid4().hex}.zip"
    digest = hashlib.sha256()
    done = 0
    progress[plugin_id] = (0, expected)
    try:
        with target.open("wb") as out:
            async for chunk in chunks:
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress[plugin_id] = (done, expected)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target, digest.hexdigest()


def _safe_name(name: str) -> PurePosixPath | None:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        return None
    return path


def unpack(zip_path: Path, asset: catalog.Asset, dest: Path) -> None:
    """Pakt de bestanden onder asset.root uit naar dest (die nog niet bestaat). Sync: in een
    thread aanroepen."""
    root = PurePosixPath(asset.root) if asset.root else None
    dest.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info in archive.infolist():
                name = _safe_name(info.filename)
                if name is None:
                    raise InstallError(
                        f"Ongeldig pad in het zip-bestand: {info.filename}",
                        f"Invalid path in the zip file: {info.filename}",
                    )
                if root is not None:
                    if name.parts[: len(root.parts)] != root.parts:
                        continue
                    name = PurePosixPath(*name.parts[len(root.parts) :])
                if not name.parts or info.is_dir() or name.name in asset.drop:
                    continue
                out = dest.joinpath(*name.parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
    except zipfile.BadZipFile as e:
        raise InstallError("Dit is geen geldig zip-bestand", "This is not a valid zip file") from e
    missing = [f for f in asset.required if not (dest / f).is_file()]
    if missing:
        raise InstallError(
            f"Het zip-bestand mist {', '.join(missing)}",
            f"The zip file lacks {', '.join(missing)}",
        )
    for path in list(dest.rglob("*")):
        if path.is_file() and path.suffix in asset.gzip:
            with path.open("rb") as src, gzip.open(f"{path}.gz", "wb", 9) as dst:
                shutil.copyfileobj(src, dst, CHUNK)


async def install_zip(settings: Settings, plugin: catalog.Plugin, zip_path: Path, sha: str) -> None:
    """Controle, uitpakken, op zijn plaats. Gooit InstallError bij een fout."""
    asset = plugin.asset
    assert asset is not None
    if sha != asset.sha256:
        raise InstallError(
            f"Controlegetal klopt niet (sha256 {sha[:12]}…, verwacht {asset.sha256[:12]}…)",
            f"Checksum does not match (sha256 {sha[:12]}…, expected {asset.sha256[:12]}…)",
        )
    work = _tmp_dir(settings) / f"{plugin.id}-{uuid.uuid4().hex}"
    try:
        await asyncio.to_thread(unpack, zip_path, asset, work)
        final = plugins.plugins_dir(settings) / plugin.id / asset.version
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            await asyncio.to_thread(shutil.rmtree, final)
        work.rename(final)
    finally:
        if work.exists():
            await asyncio.to_thread(shutil.rmtree, work, True)


async def _finish(settings: Settings, plugin_id: str, **changes) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        await plugins.store(session, plugin_id, **changes)


async def run(settings: Settings, plugin: catalog.Plugin, source: Path | Fetcher | None) -> None:
    """De hele installatie op de achtergrond. source: een al ontvangen zip-bestand (upload), of
    None/een fetcher voor de download."""
    asset = plugin.asset
    assert asset is not None
    zip_path: Path | None = None
    try:
        if isinstance(source, Path):
            zip_path = source
            sha = await asyncio.to_thread(_sha256, source)
        else:
            fetcher = source or fetch
            zip_path, sha = await receive(settings, plugin.id, fetcher(asset.url), asset.size)
        await install_zip(settings, plugin, zip_path, sha)
        old = plugins.effective(plugins._cache).get(plugin.id, {}).get("version")
        await _finish(
            settings,
            plugin.id,
            installed=True,
            enabled=True,
            version=asset.version,
            installed_at=plugins.now_iso(),
            state="ok",
            error=None,
            error_en=None,
        )
        if old and old != asset.version:
            stale = plugins.plugins_dir(settings) / plugin.id / old
            await asyncio.to_thread(shutil.rmtree, stale, True)
        log.info("Plugin %s %s geïnstalleerd", plugin.id, asset.version)
    except Exception as e:  # noqa: BLE001 - alles naar /beheer, de app blijft draaien
        message = str(e) if isinstance(e, InstallError) else f"Installeren mislukt: {e}"
        english = e.en if isinstance(e, InstallError) else f"Installing failed: {e}"
        log.warning("Plugin %s installeren mislukt: %s", plugin.id, message)
        try:
            await _finish(
                settings, plugin.id, state="error", error=message[:500], error_en=english[:500]
            )
        except Exception:  # noqa: BLE001
            log.exception("Plugin %s: stand niet bewaard", plugin.id)
    finally:
        progress.pop(plugin.id, None)
        if zip_path is not None:
            zip_path.unlink(missing_ok=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def busy(plugin_id: str) -> bool:
    task = _tasks.get(plugin_id)
    return task is not None and not task.done()


def start(
    settings: Settings, plugin: catalog.Plugin, source: Path | Fetcher | None = None
) -> asyncio.Task:
    task = asyncio.create_task(run(settings, plugin, source), name=f"plugin {plugin.id}")
    _tasks[plugin.id] = task
    return task


async def wait(plugin_id: str) -> None:
    """Voor tests: wacht tot een installatie klaar is."""
    task = _tasks.get(plugin_id)
    if task is not None:
        await task


def remove_files(settings: Settings, plugin_id: str) -> None:
    shutil.rmtree(plugins.plugins_dir(settings) / plugin_id, ignore_errors=True)


async def upload_stream(
    settings: Settings, plugin_id: str, chunks: AsyncIterator[bytes], limit: int
) -> Path:
    """Een geüpload zip-bestand naar een tijdelijk bestand, hoogstens limit bytes."""

    async def capped() -> AsyncIterator[bytes]:
        total = 0
        async for chunk in chunks:
            total += len(chunk)
            if total > limit:
                raise InstallError(
                    "Dit bestand is groter dan verwacht", "This file is larger than expected"
                )
            yield chunk

    path, _ = await receive(settings, plugin_id, capped(), limit)
    progress.pop(plugin_id, None)
    return path
