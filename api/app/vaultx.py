"""Ontvangstkant van de VaultX-sync (plugin vaultx, docs/vaultx.md).

VaultX (Jonas' wachtwoordkluis en notities) zet af en toe een versleutelde, alleen-lezen
snapshot op media. Het protocol is dat van VaultX (vaultx/docs/media-sync.md):
`<media>/api/vaultx-sync/v1` met `Authorization: Bearer <token>`.

- De snapshot is al versleuteld (AES-256-GCM met een sleutel uit de wachtzin, de kluis zelf
  end-to-end). Media bewaart de bytes en leest alleen de kop (tijdstip, instantie, versie,
  schema, aantallen): `VXSNAP1\\n<kop als JSON>\\n<versleuteld>`.
- Bestanden in data_dir/vaultx (plugins.state_dir: in het cluster anders
  data_dir/plugins/_data/vaultx): `<id>.vxsnap`, `<id>.json` (de kop en sha256) en `viewer.html`.
- De viewer (één HTML-bestand van VaultX) toont media aan ingelogde gebruikers via een getekend
  adres, met `Content-Security-Policy: sandbox`: de HTML komt van VaultX en draait zo niet op de
  oorsprong van het platform (geen toegang tot de sessie). De snapshot haalt hij met een getekend
  adres (CORS *, het adres is 10 minuten geldig).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from typing import Any

import anyio

from app.config import Settings

API = "/api/vaultx-sync/v1"
MAGIC = b"VXSNAP1\n"
SNAP_ID = re.compile(r"^\d{8}T\d{6}Z$")
MAX_HEAD = 64 * 1024
MAX_VIEWER = 20 * 1024 * 1024
LINK_TTL = 600
HEAD_KEYS = ("format", "created_at", "instance", "version", "schema", "counts")
VIEWER_CSP = (
    "sandbox allow-scripts allow-downloads allow-forms allow-modals allow-popups; "
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; connect-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
META = re.compile(rb'(<meta name="vaultx-snapshot-url" content=")[^"]*(")')


def folder(settings: Settings) -> Path:
    from app import plugins

    return plugins.state_dir(settings, "vaultx")


def _key(settings: Settings) -> bytes:
    return hmac.new(settings.secret().encode(), b"platform-vaultx-url", hashlib.sha256).digest()


def sign(settings: Settings, what: str, exp: int) -> str:
    mac = hmac.new(_key(settings), f"{what}/{exp}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def signed_ok(settings: Settings, what: str, exp: int, sig: str, now: float | None = None) -> bool:
    if exp < (time.time() if now is None else now):
        return False
    return hmac.compare_digest(sign(settings, what, exp).encode(), sig.encode())


def link(settings: Settings, what: str, path: str, now: float | None = None) -> str:
    exp = int(time.time() if now is None else now) + LINK_TTL
    return f"{API}{path}?exp={exp}&sig={sign(settings, what, exp)}"


def token_ok(expected: str, header: str | None) -> bool:
    if not expected or not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(expected.encode(), header[7:].strip().encode())


def head_of(first: bytes) -> dict[str, Any] | None:
    """De kop van een snapshot (alleen de bekende velden), of None als het geen snapshot is."""
    if not first.startswith(MAGIC):
        return None
    line = first[len(MAGIC) :].split(b"\n", 1)[0]
    try:
        value = json.loads(line)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    return {k: value[k] for k in HEAD_KEYS if k in value}


def _meta_sync(base: Path) -> list[dict[str, Any]]:
    out = []
    if not base.is_dir():
        return out
    for meta in base.glob("*.json"):
        if not SNAP_ID.match(meta.stem) or not (base / f"{meta.stem}.vxsnap").is_file():
            continue
        try:
            value = json.loads(meta.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(value, dict):
            out.append(value)
    out.sort(key=lambda m: str(m.get("id")), reverse=True)
    return out


async def snapshots(settings: Settings) -> list[dict[str, Any]]:
    """Nieuwste eerst: id, size, sha256, created_at, instance, head."""
    return await anyio.to_thread.run_sync(_meta_sync, folder(settings))


async def newest(settings: Settings) -> str | None:
    found = await snapshots(settings)
    return str(found[0]["id"]) if found else None


def snap_path(settings: Settings, snap_id: str) -> Path:
    return folder(settings) / f"{snap_id}.vxsnap"


def viewer_path(settings: Settings) -> Path:
    return folder(settings) / "viewer.html"


def viewer_html(html: bytes, snapshot_url: str) -> bytes:
    """De viewer met het getekende adres van de nieuwste snapshot in zijn meta-tag."""
    safe = snapshot_url.replace("&", "&amp;").encode()
    out, n = META.subn(lambda m: m.group(1) + safe + m.group(2), html, count=1)
    return out if n else html
