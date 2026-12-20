"""Plugins (docs/plugins.md): de stand per plugin, en hoe de rest van het platform daarop let.

- De routers en taken van een plugin koppelt app/plugins/runtime.py alleen als hij aan staat
  (uit = niet geïmporteerd, geen route, geen taak).
- `require(id)`: een dependency voor een route die in een router van de kern staat maar bij een
  plugin hoort (bv. een rechtsklik-actie in files.py); uit = 404 plugin_off.
- `on(id)`: de laatst gelezen stand in dit proces, voor workers en periodieke taken (sync).
- `asset_dir(settings, id)`: de map met de bestanden van een plugin met download, of None.
- `own_hosts()`: de hostnamen van plugins met een eigen adres (haakpunt own_host), voor
  main.OwnHosts en de tunnel van app/office/tunnel.py.

De stand staat in setting "plugins" (een JSON per plugin-id). Een plugin zonder rij krijgt de
standaard uit de catalogus. Elk proces houdt de stand CACHE_S seconden vast; wie iets wijzigt,
werkt zijn eigen geheugen meteen bij (`store`), andere nodes volgen binnen CACHE_S.
"""

from __future__ import annotations

import asyncio
import importlib
import ipaddress
import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.config import Settings
from app.db import get_session
from app.models import Setting
from app.plugins import catalog

log = logging.getLogger("app.plugins")

KEY = "plugins"
CACHE_S = 5.0

# "uit" of "aan": alle plugins, ongeacht de stand (Settings.plugins_force, het perf-budget)
force = ""
_cache: dict[str, dict[str, Any]] | None = None
_read_at = 0.0
# Telt elke store(): een read() die al liep toen er geschreven werd, zet de oude rij niet meer
# in het geheugen (een achtergrondtaak las net voor een wijziging en overschreef ze daarna tot
# CACHE_S later met de oude stand)
_stored = 0
_lock = asyncio.Lock()


def _default(plugin: catalog.Plugin) -> dict[str, Any]:
    return {"installed": plugin.builtin, "enabled": plugin.default_on}


def effective(raw: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """De stand van elke plugin in de catalogus: de rij, of de standaard."""
    raw = raw or {}
    out: dict[str, dict[str, Any]] = {}
    for plugin in catalog.PLUGINS:
        row = raw.get(plugin.id)
        out[plugin.id] = {**_default(plugin), **row} if isinstance(row, dict) else _default(plugin)
    return out


def _is_on(state: dict[str, dict[str, Any]], plugin_id: str) -> bool:
    row = state.get(plugin_id)
    if row is None:
        # Niet in de catalogus: geen plugin, dus nooit uit te zetten
        return plugin_id not in catalog.by_id()
    if force in ("uit", "aan"):
        return force == "aan"
    if not (row.get("installed") and row.get("enabled")):
        return False
    plugin = catalog.by_id()[plugin_id]
    return all(_is_on(state, dep) for dep in plugin.requires)


async def read(session: AsyncSession, *, fresh: bool = False) -> dict[str, dict[str, Any]]:
    """De stand, uit het geheugen als die jonger is dan CACHE_S (fresh: altijd uit de database)."""
    global _cache, _read_at
    if not fresh and _cache is not None and time.monotonic() - _read_at < CACHE_S:
        return effective(_cache)
    before = _stored
    row = await session.get(Setting, KEY, populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    if before != _stored and _cache is not None:
        return effective(_cache)  # intussen geschreven: die stand is nieuwer dan deze rij
    _cache, _read_at = value, time.monotonic()
    return effective(_cache)


async def read_or_none(maker: Any) -> dict[str, dict[str, Any]] | None:
    """Voor de lus van een achtergrondtaak: de stand, of None als de database even niet te
    bereiken is (een failover van Patroni, het VIP dat verhuist, PostgreSQL dat nog start). De
    taak houdt dan wat hij had en probeert het de volgende ronde opnieuw, in plaats van te
    vallen en zijn poort een minuut dicht te zetten."""
    try:
        async with maker() as session:
            return await read(session)
    except (TimeoutError, OSError, SQLAlchemyError) as e:
        log.warning("plugins: stand lezen mislukt (%s); volgende ronde opnieuw", e)
        return None


async def store(session: AsyncSession, plugin_id: str, **changes: Any) -> dict[str, Any]:
    """Wijzigt de rij van één plugin (en commit). Geeft de nieuwe stand van die plugin."""
    global _cache, _read_at, _stored
    async with _lock:
        row = await session.get(Setting, KEY, populate_existing=True)
        value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
        plugin = catalog.by_id()[plugin_id]
        current = value.get(plugin_id)
        merged = {**_default(plugin), **(current if isinstance(current, dict) else {}), **changes}
        value[plugin_id] = merged
        if row is None:
            session.add(Setting(key=KEY, value=value))
        else:
            row.value = value  # een nieuw dict: SQLAlchemy ziet de wijziging
        await session.commit()
        _cache, _read_at = value, time.monotonic()
        _stored += 1
        return effective(value)[plugin_id]


def on(plugin_id: str) -> bool:
    """De laatst gelezen stand in dit proces (voor workers; sync). Nog niets gelezen: de
    standaard uit de catalogus."""
    return _is_on(effective(_cache), plugin_id)


def current() -> dict[str, dict[str, Any]]:
    """De laatst gelezen stand in dit proces (sync, zonder database); zie on()."""
    return effective(_cache)


def is_on(state: dict[str, dict[str, Any]], plugin_id: str) -> bool:
    return _is_on(state, plugin_id)


def require(plugin_id: str):
    """Een dependency: 404 plugin_off als de plugin uit staat of niet geïnstalleerd is."""

    async def check(session: Annotated[AsyncSession, Depends(get_session)]) -> None:
        if not _is_on(await read(session), plugin_id):
            raise errors.fail(
                404,
                "plugin_off",
                "Deze plugin staat uit of is niet geïnstalleerd",
                plugin=plugin_id,
            )

    check.__name__ = f"plugin_{plugin_id.replace('-', '_')}"
    return check


def options_of(state: dict[str, dict[str, Any]], plugin_id: str) -> dict[str, Any]:
    """De instellingen van een plugin: wat bewaard is, anders de standaard uit de catalogus."""
    plugin = catalog.by_id()[plugin_id]
    saved = (state.get(plugin_id) or {}).get("options")
    saved = saved if isinstance(saved, dict) else {}
    return {o.key: saved.get(o.key, o.default) for o in plugin.options}


def hooks(state: dict[str, dict[str, Any]], point: str) -> list[tuple[str, Any]]:
    """De haken van één punt van plugins die aan staan, als (plugin-id, object). Pas hier
    geïmporteerd; een haak die niet laadt, wordt overgeslagen en gelogd (richtlijn 8)."""
    out: list[tuple[str, Any]] = []
    for plugin in catalog.PLUGINS:
        refs = [ref for p, ref in plugin.hooks if p == point]
        if not refs or not _is_on(state, plugin.id):
            continue
        for ref in refs:
            module, _, name = ref.partition(":")
            try:
                out.append((plugin.id, getattr(importlib.import_module(module), name)))
            except Exception:
                log.exception("plugin %s: haak %s laadt niet", plugin.id, ref)
    return out


def host_of(address: Any) -> str:
    """De hostnaam van een adres (http of https), in kleine letters; "" als het geen adres is."""
    if not isinstance(address, str) or not address.strip():
        return ""
    try:
        parts = urlsplit(address.strip())
        parts.port  # noqa: B018 - een ongeldige poort geeft ValueError
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        return ""
    return parts.hostname.lower()


def lan_host(settings: Settings, state: dict[str, dict[str, Any]], seen: str | None = None) -> str:
    """Waar toestellen in het LAN het platform rechtstreeks bereiken, voor plugins met een eigen
    poort (Synchroniseren, NAS-shares): PLATFORM_LAN_ADDRESS (in het cluster het VIP), anders
    het Extern adres van NFS of FTP, anders het IP in de adresbalk van wie kijkt (`seen`; een
    domeinnaam niet: die gaat via Nginx Proxy Manager, dat alleen http doorgeeft). "" = onbekend."""
    configured = str(settings.lan_address or "").strip()
    if configured:
        return configured
    for plugin_id, key in (("nas-nfs", "address"), ("nas-ftp", "public_ip")):
        value = str(options_of(state, plugin_id).get(key) or "").strip()
        if value:
            return value
    try:
        ip = ipaddress.ip_address((seen or "").strip("[]"))
    except ValueError:
        return ""
    return "" if ip.is_loopback or ip.is_unspecified or ip.is_link_local else str(ip)


_HOST = re.compile(r"^(?:[a-z0-9-]+(?:\.[a-z0-9-]+)*|[0-9a-f:.]+)$")


def origin_of(address: Any) -> str:
    """scheme://host[:poort] van een http(s)-adres, of "" (geen adres, een login erin, of tekens
    die niet in een hostnaam horen: het komt in de CSP-header)."""
    host = host_of(address)
    if not host or not _HOST.match(host):
        return ""
    parts = urlsplit(str(address).strip())
    netloc = f"[{host}]" if ":" in host else host
    if parts.port:
        netloc += f":{parts.port}"
    return f"{parts.scheme}://{netloc}"


def frame_url(state: dict[str, dict[str, Any]], plugin_id: str) -> str:
    """Het adres dat een plugin met frame_option in de web-app inbedt, of "" (niet ingevuld of
    geen geldig http(s)-adres)."""
    plugin = catalog.by_id().get(plugin_id)
    if plugin is None or not plugin.frame_option:
        return ""
    value = str(options_of(state, plugin_id).get(plugin.frame_option) or "").strip()
    return value if origin_of(value) else ""


# [de stand waarvoor berekend, force, de origins met een spatie ertussen]
_frames_for: list[Any] = [object(), "", ""]


def frame_sources() -> str:
    """De origins die de web-app mag inbedden (frame-src): van de plugins die aan staan en hun
    frame_option invulden (Home Assistant, eigen homepage, Gaming). Eén berekening per stand:
    main.web_csp vraagt het bij elk antwoord van de web-app."""
    if _frames_for[0] is _cache and _frames_for[1] == force:
        return _frames_for[2]
    state = effective(_cache)
    found: list[str] = []
    for plugin in catalog.PLUGINS:
        if not plugin.frame_option or not _is_on(state, plugin.id):
            continue
        origin = origin_of(options_of(state, plugin.id).get(plugin.frame_option))
        if origin and origin not in found:
            found.append(origin)
    _frames_for[:] = [_cache, force, " ".join(found)]
    return _frames_for[2]


def tcp_address(host: str, port: int) -> str:
    """tcp://host:poort, met haken rond een IPv6-adres."""
    return f"tcp://[{host}]:{port}" if ":" in host else f"tcp://{host}:{port}"


# [de stand waarvoor berekend, force, {hostnaam: haak}]
_hosts_for: list[Any] = [object(), "", {}]


def own_hosts() -> dict[str, Any]:
    """{hostnaam: haak} van de plugins die aan staan en een eigen hostnaam hebben ingevuld
    (Plugin.own_host_option, haakpunt own_host). Eén berekening per gelezen stand: main.OwnHosts
    vraagt het bij elk verzoek, en de stand verandert hoogstens elke CACHE_S. De haak wordt pas
    geïmporteerd als er een hostnaam is."""
    if _hosts_for[0] is _cache and _hosts_for[1] == force:
        return _hosts_for[2]
    state = effective(_cache)
    found: dict[str, Any] = {}
    for plugin in catalog.PLUGINS:
        if not plugin.own_host_option or not _is_on(state, plugin.id):
            continue
        name = host_of(options_of(state, plugin.id).get(plugin.own_host_option))
        ref = next((r for point, r in plugin.hooks if point == "own_host"), None)
        if not name or ref is None:
            continue
        module, _, attr = ref.partition(":")
        try:
            found[name] = getattr(importlib.import_module(module), attr)
        except Exception:
            log.exception("plugin %s: haak %s laadt niet", plugin.id, ref)
    _hosts_for[:] = [_cache, force, found]
    return found


def plugins_dir(settings: Settings) -> Path:
    return settings.data_dir / "plugins"


_spare_noted: set[str] = set()
_writable_seen: set[Path] = set()


def _writable(path: Path) -> bool:
    """Kan het platform hier echt een bestand maken? os.access zegt op sommige mounts ja (FUSE
    zoals de weed mount, NFS met root_squash) terwijl schrijven faalt met Permission denied
    (bugfixronde 1 van 8/12). Een geslaagde proef onthouden we (state_dir loopt per verzoek)."""
    if path in _writable_seen:
        return True
    probe = path / f".platform-schrijftest-{os.getpid()}"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return False
    _writable_seen.add(path)
    return True


def state_dir(settings: Settings, name: str) -> Path:
    """De map met de eigen bestanden van een plugin (sleutels, snapshots, hoezen): data_dir/<name>
    (de namen staan in het manifest, `data_dirs`). In het cluster is de gedeelde datamap van root
    en mag het platform (uid 10001) er zelf geen map in maken; Platform bijwerken zet de mappen uit
    de manifesten klaar (infra/cluster/platform-bijwerken.sh). Lukt het toch niet (een oudere
    update, een nieuwe plugin, of de map bestaat maar is niet van het platform), dan
    data_dir/plugins/_data/<name>: data_dir/plugins is wel van het platform. Is er al eens
    uitgeweken, dan blijft het daar, ook als data_dir/<name> later wel klaarstaat (anders zou wat
    er al staat zoek zijn). Bugfixronde 8/12 punt 1: elke plugin met een eigen map gaat
    hierlangs."""
    main = settings.data_dir / name
    spare = plugins_dir(settings) / "_data" / name
    if spare.is_dir():
        return spare
    if main.is_dir() and _writable(main):
        return main
    if not main.exists():
        try:
            main.mkdir(parents=True, exist_ok=True)
            if _writable(main):
                return main
        except OSError:  # PermissionError, alleen-lezen
            pass
    spare.mkdir(parents=True, exist_ok=True)
    if name not in _spare_noted:
        _spare_noted.add(name)
        log.warning(
            "Map %s niet schrijfbaar voor het platform; plugin-bestanden staan in %s", main, spare
        )
    return spare


def prepare_dirs(settings: Settings, plugin: Any) -> None:
    """Zet de eigen mappen van een plugin klaar bij het aanzetten (en bij de start), zodat een
    fout over rechten meteen in het log staat en niet pas bij het eerste verzoek."""
    for name in getattr(plugin, "data_dirs", ()):
        try:
            state_dir(settings, name)
        except OSError as e:
            log.error("Plugin %s: map %s niet klaar te zetten: %s", plugin.id, name, e)


def asset_dir(settings: Settings, plugin_id: str, version: str | None = None) -> Path | None:
    """De map met de uitgepakte bestanden van een plugin met download (data_dir/plugins/<id>/
    <versie>), als die bestaat. Zonder versie: de geïnstalleerde uit de stand in dit proces."""
    if version is None:
        row = effective(_cache).get(plugin_id) or {}
        version = row.get("version")
    if not version:
        return None
    path = plugins_dir(settings) / plugin_id / version
    return path if path.is_dir() else None


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def reset_cache() -> None:
    """Voor tests: het geheugen leeg."""
    global _cache, _read_at, force
    _writable_seen.clear()
    _cache, _read_at, force = None, 0.0, ""
    _hosts_for[:] = [object(), "", {}]
    _frames_for[:] = [object(), "", ""]
