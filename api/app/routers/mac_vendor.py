"""De fabrikant bij een MAC-adres (IT-Tools "MAC address lookup"), met de openbare lijsten van
de IEEE: MA-L (oui.csv, 24 bits), MA-M (mam.csv, 28 bits) en MA-S (oui36.csv, 36 bits). De
lijsten komen bij het eerste gebruik van standards-oui.ieee.org naar data_dir/tools/oui en worden
na 30 dagen opnieuw gehaald; lukt dat niet, dan blijft de oude lijst gelden.

GET /api/v1/tools/mac/vendor?mac=..  -> {prefix, vendor, address, block} of vendor null
Fouten: 422 invalid_input (geen MAC-adres); 503 mac_no_data (nog geen lijst en geen internet).
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time
from pathlib import Path
from typing import Annotated

import anyio
import httpx
from fastapi import APIRouter, Depends, Query

from app import errors, plugins
from app.config import Settings, get_settings
from app.security import CurrentUser

log = logging.getLogger("platform.tools")

router = APIRouter(prefix="/api/v1/tools/mac", tags=["tools"])

SOURCES = {
    "MA-L": "https://standards-oui.ieee.org/oui/oui.csv",
    "MA-M": "https://standards-oui.ieee.org/oui28/mam.csv",
    "MA-S": "https://standards-oui.ieee.org/oui36/oui36.csv",
}
MAX_AGE_S = 30 * 24 * 3600
MAX_BYTES = 20 * 1024 * 1024
HEX = re.compile(r"[0-9A-F]")

# Per blok: prefix (hex, zonder tekens) -> (naam, adres)
_TABLE: dict[str, dict[str, tuple[str, str]]] = {}
_LOADED_AT = 0.0
_LOCK = asyncio.Lock()


def normalize(mac: str) -> str | None:
    """De hexcijfers van een MAC-adres (6 tot 12), of None."""
    digits = "".join(HEX.findall(mac.upper()))
    if len(digits) < 6 or len(digits) > 12 or re.search(r"[^0-9A-Fa-f:.\-\s]", mac):
        return None
    return digits


def parse(data: str) -> dict[str, tuple[str, str]]:
    """Een CSV van de IEEE: Registry, Assignment, Organization Name, Organization Address."""
    out: dict[str, tuple[str, str]] = {}
    for row in csv.reader(io.StringIO(data)):
        if len(row) < 3 or row[0] == "Registry":
            continue
        out[row[1].strip().upper()] = (row[2].strip(), row[3].strip() if len(row) > 3 else "")
    return out


async def _download(url: str) -> str:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        r = await client.get(url, headers={"User-Agent": "platform-tools/1.0"})
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError("te groot")
        return r.content.decode("utf-8", "replace")


async def _load(folder: Path) -> None:
    """De lijsten inlezen (en zo nodig eerst ophalen)."""
    global _LOADED_AT
    await anyio.Path(folder).mkdir(parents=True, exist_ok=True)
    tables: dict[str, dict[str, tuple[str, str]]] = {}
    for block, url in SOURCES.items():
        path = folder / f"{block}.csv"
        apath = anyio.Path(path)
        fresh = await apath.exists() and time.time() - (await apath.stat()).st_mtime < MAX_AGE_S
        if not fresh:
            try:
                await apath.write_text(await _download(url), encoding="utf-8")
            except (httpx.HTTPError, ValueError, OSError) as e:
                log.warning("mac: %s niet opgehaald: %s", block, e)
        if await apath.exists():
            tables[block] = await anyio.to_thread.run_sync(parse, await apath.read_text("utf-8"))
    if tables:
        _TABLE.clear()
        _TABLE.update(tables)
        _LOADED_AT = time.time()


def lookup(digits: str) -> dict:
    """De langste prefix die past: eerst 36 bits, dan 28, dan 24."""
    for block, size in (("MA-S", 9), ("MA-M", 7), ("MA-L", 6)):
        prefix = digits[:size]
        hit = _TABLE.get(block, {}).get(prefix) if len(prefix) == size else None
        if hit:
            return {"prefix": prefix, "vendor": hit[0], "address": hit[1], "block": block}
    return {"prefix": digits[:6], "vendor": None, "address": None, "block": None}


@router.get("/vendor")
async def mac_vendor(
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    mac: Annotated[str, Query(max_length=64)],
) -> dict:
    """De fabrikant bij een MAC-adres (of de eerste helft ervan)."""
    digits = normalize(mac)
    if digits is None:
        raise errors.fail(422, "invalid_input", "Geen MAC-adres")
    async with _LOCK:
        if not _TABLE or time.time() - _LOADED_AT > MAX_AGE_S:
            base = await anyio.to_thread.run_sync(plugins.state_dir, settings, "tools")
            await _load(base / "oui")
    if not _TABLE:
        raise errors.fail(
            503, "mac_no_data", "De lijst met fabrikanten kon niet worden opgehaald (internet?)"
        )
    result = lookup(digits)
    if digits[1] in "26AE":  # het bit "lokaal beheerd": willekeurig (privé-wifi), geen fabrikant
        result["local"] = True
    return result


def _reset() -> None:
    """Voor de tests."""
    global _LOADED_AT
    _TABLE.clear()
    _LOADED_AT = 0.0
