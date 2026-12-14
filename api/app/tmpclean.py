"""Tijdelijke bestanden en werkmappen opruimen (docs/backlog-tools.md punt 9).

Onder <data>/blobs/.tmp en <data>/office/.tmp staan de werkmappen van de tools (PDF, omzetten,
archieven), uploads die nog samengevoegd worden (WebDAV) en wat office ophaalt. Elke route ruimt
zijn eigen map op (finally); wat een kill (OOM, stroom weg) achterliet, ruimt dit op:

- bij het starten: standalone alles (niets anders gebruikt de map nog); in het cluster alleen wat
  ouder is dan KEEP_S, want de datamap is gedeeld en een andere node kan er nog mee bezig zijn;
- elk uur (loop): wat ouder is dan KEEP_S, op elke node.

"Ouder" kijkt naar de jongste mtime van het item en (bij een map) van wat er direct in staat: een
map waarin nog geschreven wordt, is zo jong.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from pathlib import Path

import anyio.to_thread

from app.config import Settings
from app.storage import BlobStore

log = logging.getLogger(__name__)

KEEP_S = 6 * 3600
EVERY_S = 3600
# Een kopie van blobsplit ruimt blobsplit zelf op (met zijn eigen regels)
SKIP_PREFIX = ("split-",)


def tmp_dirs(settings: Settings) -> list[Path]:
    blobs = BlobStore(settings.blob_dir)
    # office/.tmp staat naast blobs/ (office.convert.office_dir)
    return [blobs.tmp, blobs.root.parent / "office" / ".tmp"]


def _newest(path: Path) -> float:
    st = path.lstat()
    newest = st.st_mtime
    if path.is_dir() and not path.is_symlink():
        try:
            with os.scandir(path) as it:
                for e in it:
                    try:
                        newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
                    except OSError:
                        continue
        except OSError:
            pass
    return newest


def _sweep(folder: Path, before: float | None) -> int:
    """Haal de items in folder weg (allemaal bij before=None, anders die ouder dan before)."""
    try:
        entries = list(folder.iterdir())
    except OSError:
        return 0
    gone = 0
    for p in entries:
        if p.name.startswith(SKIP_PREFIX):
            continue
        try:
            if before is not None and _newest(p) >= before:
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
            gone += 1
        except FileNotFoundError:
            continue
        except OSError:
            log.warning("Tijdelijk item niet weg te halen: %s", p.name)
    return gone


async def sweep(settings: Settings, *, at_start: bool = False, now: float | None = None) -> int:
    """Ruim de tijdelijke mappen op; geeft het aantal weggehaalde items."""
    t = time.time() if now is None else now
    before = None if at_start and settings.mode == "standalone" else t - KEEP_S
    gone = 0
    for folder in tmp_dirs(settings):
        gone += await anyio.to_thread.run_sync(_sweep, folder, before)
    return gone


async def loop(settings: Settings) -> None:
    while True:
        await asyncio.sleep(EVERY_S)
        try:
            if gone := await sweep(settings):
                log.info("%s oude tijdelijke bestanden opgeruimd", gone)
        except Exception:  # noqa: BLE001 - opruimen mag de app nooit stoppen
            log.exception("Tijdelijke bestanden opruimen mislukt")
