"""Plugins (docs/plugins.md): welke aan staan voor de web-app, en /beheer → Plugins.

GET    /api/v1/plugins                         → {"on": [...]} (iedereen die ingelogd is)
GET    /api/v1/admin/plugins                   → PluginsOut
POST   /api/v1/admin/plugins/{id}/install      → 200 (ingebouwd) of 202 (download, achtergrond)
POST   /api/v1/admin/plugins/{id}/upload       → 202: installeren uit een geüpload zip-bestand
POST   /api/v1/admin/plugins/{id}/enable       → 200
POST   /api/v1/admin/plugins/{id}/disable      → 200
PUT    /api/v1/admin/plugins/{id}/options      OptionsIn → 200: de instellingen (een leeg geheim
                                                houdt de oude waarde)
DELETE /api/v1/admin/plugins/{id}              → 200: verwijderen; gegevens blijven bewaard

Een wijziging koppelt de plugin meteen in dit proces (app/plugins/runtime.py); andere nodes volgen
binnen plugins.CACHE_S. Elke wijziging staat in de log van de app.
"""

from __future__ import annotations

import importlib
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.plugins import catalog, install, runtime
from app.security import AdminUser, CurrentUser

log = logging.getLogger("app.plugins")

router = APIRouter(prefix="/api/v1/plugins", tags=["plugins"])
admin_router = APIRouter(prefix="/api/v1/admin/plugins", tags=["beheer"])


class OnOut(BaseModel):
    on: list[str]


class OptionOut(BaseModel):
    key: str
    label: str
    label_en: str
    kind: str
    help: str
    help_en: str
    # Een geheim gaat nooit terug: alleen of het ingevuld is (value = null, filled)
    value: str | int | bool | None
    filled: bool
    # Wat geldt als het veld leeg blijft (Option.auto), alleen als het leeg is
    auto: str | None = None


class OptionsIn(BaseModel):
    values: dict[str, str | int | bool | None]


class PluginOut(BaseModel):
    id: str
    category: catalog.Category
    # De categorie van het hoofdmenu (of "systeem") en de kop daarin (catalog.Menu)
    menu: catalog.Menu
    subgroup: str = ""
    name: str
    description: str
    name_en: str
    description_en: str
    # ingebouwd: de code zit in het image; anders een download
    builtin: bool
    # Nog niet stabiel: de web-app toont het label 'Experimental' (catalog.STABLE)
    experimental: bool = False
    installed: bool
    enabled: bool
    # Echt in gebruik: geïnstalleerd, aan, en wat hij nodig heeft ook
    active: bool
    requires: list[str]
    # ok, installing of error
    state: Literal["ok", "installing", "error"]
    error: str | None = None
    # Dezelfde fout in het Engels (de web-app kiest op taal); leeg bij een oudere fout
    error_en: str | None = None
    version: str | None = None
    # De versie die deze versie van het platform meebrengt (bijwerken als die anders is)
    available_version: str | None = None
    size: int | None = None
    installed_at: str | None = None
    # Tijdens het downloaden: ontvangen en verwachte bytes
    progress: list[int] | None = None
    # Wat het manifest zegt (docs/plugins.md, "Manifest")
    permissions: list[str] = []
    # Een fout bij het koppelen of in een achtergrondtaak in dit proces (de rest draait door)
    failure: str | None = None
    options: list[OptionOut] = []


class PluginsOut(BaseModel):
    plugins: list[PluginOut]


@router.get("", response_model=OnOut)
async def enabled(user: CurrentUser, session: Session) -> OnOut:
    state = await plugins.read(session)
    return OnOut(on=[p.id for p in catalog.PLUGINS if plugins.is_on(state, p.id)])


def _state(row: dict[str, Any], plugin_id: str) -> str:
    value = row.get("state") or "ok"
    if value == "installing" and not install.busy(plugin_id):
        started = row.get("started_at")
        try:
            age = (datetime.now(UTC) - datetime.fromisoformat(started)).total_seconds()
        except (TypeError, ValueError):
            age = install.STALE_S + 1
        # Een ander proces (node) kan nog bezig zijn; na STALE_S telt het als onderbroken
        if age > install.STALE_S:
            return "error"
    return value if value in ("ok", "installing", "error") else "ok"


def _out(
    plugin: catalog.Plugin,
    state: dict[str, dict[str, Any]],
    rt: runtime.Runtime | None = None,
    seen: str | None = None,
) -> PluginOut:
    row = state[plugin.id]
    status = _state(row, plugin.id)
    error, error_en = row.get("error"), row.get("error_en")
    if status == "error" and row.get("state") == "installing":
        error = "Installeren is onderbroken (de app herstartte?). Probeer opnieuw."
        error_en = "Installing was interrupted (did the app restart?). Try again."
    done = install.progress.get(plugin.id)
    return PluginOut(
        id=plugin.id,
        category=plugin.category,
        menu=plugin.menu,
        subgroup=plugin.subgroup,
        name=plugin.name or plugin.id,
        description=plugin.description,
        name_en=plugin.name_en or plugin.name or plugin.id,
        description_en=plugin.description_en or plugin.description,
        builtin=plugin.builtin,
        experimental=plugin.experimental,
        installed=bool(row.get("installed")),
        enabled=bool(row.get("enabled")),
        active=plugins.is_on(state, plugin.id),
        requires=list(plugin.requires),
        state=status,  # type: ignore[arg-type]
        error=error if status == "error" else None,
        error_en=error_en if status == "error" else None,
        version=row.get("version") if row.get("installed") else None,
        available_version=plugin.asset.version if plugin.asset else None,
        size=plugin.asset.size if plugin.asset else None,
        installed_at=row.get("installed_at"),
        progress=list(done) if done and status == "installing" else None,
        permissions=list(plugin.permissions),
        failure=rt.failures.get(plugin.id) if rt is not None else None,
        options=_options_out(plugin, state, rt, seen),
    )


def _auto(
    plugin: catalog.Plugin,
    option: catalog.Option,
    state: dict[str, dict[str, Any]],
    rt: runtime.Runtime | None,
    seen: str | None,
) -> str | None:
    """De waarde die geldt als het veld leeg blijft; pas berekend (en de code van de plugin
    geladen) als de plugin geïnstalleerd is."""
    if not option.auto or not state[plugin.id].get("installed"):
        return None
    module, _, attr = option.auto.partition(":")
    try:
        found = getattr(importlib.import_module(module), attr)(
            rt.settings if rt is not None else get_settings(), state, seen
        )
    except Exception:
        log.exception("plugin %s: %s geeft geen waarde", plugin.id, option.auto)
        return None
    return str(found) if found not in ("", None) else None


def _options_out(
    plugin: catalog.Plugin,
    state: dict[str, dict[str, Any]],
    rt: runtime.Runtime | None = None,
    seen: str | None = None,
) -> list[OptionOut]:
    values = plugins.options_of(state, plugin.id)
    return [
        OptionOut(
            key=o.key,
            label=o.label,
            label_en=o.label_en or o.label,
            kind=o.kind,
            help=o.help,
            help_en=o.help_en or o.help,
            value=None if o.kind == "secret" else values[o.key],
            filled=values[o.key] not in ("", None),
            auto=_auto(plugin, o, state, rt, seen) if values[o.key] in ("", None) else None,
        )
        for o in plugin.options
    ]


def _clean(option: catalog.Option, value: str | int | bool | None) -> str | int | bool:
    """Een waarde naar het soort van de instelling, of 422."""
    try:
        if option.kind == "bool":
            if not isinstance(value, bool):
                raise ValueError
            return value
        if option.kind == "number":
            if isinstance(value, bool):
                raise ValueError
            return int(value)  # type: ignore[arg-type]
        text = "" if value is None else str(value).strip()
        if len(text) > 2000:
            raise ValueError
        if option.kind == "url" and text and not text.startswith(("http://", "https://")):
            raise ValueError
        return text.rstrip("/") if option.kind == "url" else text
    except (TypeError, ValueError):
        raise fail(422, "invalid_input", "Ongeldige waarde", field=option.key) from None


def _plugin(plugin_id: str) -> catalog.Plugin:
    plugin = catalog.by_id().get(plugin_id)
    if plugin is None:
        raise fail(404, "plugin_not_found", "Deze plugin bestaat niet", plugin=plugin_id)
    return plugin


@admin_router.get("", response_model=PluginsOut)
async def overview(admin: AdminUser, session: Session, request: Request) -> PluginsOut:
    state = await plugins.read(session, fresh=True)
    rt = runtime.current(request.app)
    seen = request.url.hostname
    return PluginsOut(plugins=[_out(p, state, rt, seen) for p in catalog.PLUGINS])


async def _one(request: Request, session, plugin: catalog.Plugin) -> PluginOut:
    """Na een wijziging: meteen koppelen of loskoppelen in dit proces (andere nodes volgen
    binnen plugins.CACHE_S), en de nieuwe stand."""
    state = await plugins.read(session, fresh=True)
    rt = runtime.current(request.app)
    if rt is not None:
        await rt.sync(state)
    return _out(plugin, state, rt, request.url.hostname)


def _not_busy(plugin: catalog.Plugin, state: dict[str, dict[str, Any]]) -> None:
    if install.busy(plugin.id) or _state(state[plugin.id], plugin.id) == "installing":
        raise fail(409, "plugin_busy", "Deze plugin wordt al geïnstalleerd", plugin=plugin.id)


@admin_router.post("/{plugin_id}/install", response_model=PluginOut)
async def install_plugin(
    plugin_id: str,
    request: Request,
    admin: AdminUser,
    session: Session,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PluginOut:
    plugin = _plugin(plugin_id)
    state = await plugins.read(session, fresh=True)
    _not_busy(plugin, state)
    if plugin.builtin:
        await plugins.store(
            session, plugin.id, installed=True, enabled=True, installed_at=plugins.now_iso()
        )
        log.info("Plugin %s geïnstalleerd door %s", plugin.id, admin.email)
        return await _one(request, session, plugin)
    await plugins.store(
        session, plugin.id, state="installing", error=None, started_at=plugins.now_iso()
    )
    install.start(settings, plugin)
    log.info("Plugin %s: downloaden gestart door %s", plugin.id, admin.email)
    response.status_code = 202
    return await _one(request, session, plugin)


@admin_router.post("/{plugin_id}/upload", response_model=PluginOut, status_code=202)
async def upload_plugin(
    plugin_id: str,
    request: Request,
    admin: AdminUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PluginOut:
    plugin = _plugin(plugin_id)
    if plugin.asset is None:
        raise fail(409, "plugin_builtin", "Deze plugin heeft geen bestand nodig", plugin=plugin.id)
    _not_busy(plugin, await plugins.read(session, fresh=True))
    # Wat de catalogus verwacht, met wat ruimte; groter kan het juiste bestand niet zijn
    limit = plugin.asset.size + plugin.asset.size // 10 + (1 << 20)
    try:
        path = await install.upload_stream(settings, plugin.id, request.stream(), limit)
    except install.InstallError as e:
        raise fail(413, "plugin_upload_too_large", str(e), plugin=plugin.id) from None
    await plugins.store(
        session, plugin.id, state="installing", error=None, started_at=plugins.now_iso()
    )
    install.start(settings, plugin, path)
    log.info("Plugin %s: installeren uit upload door %s", plugin.id, admin.email)
    return await _one(request, session, plugin)


@admin_router.post("/{plugin_id}/enable", response_model=PluginOut)
async def enable_plugin(
    plugin_id: str, request: Request, admin: AdminUser, session: Session
) -> PluginOut:
    plugin = _plugin(plugin_id)
    state = await plugins.read(session, fresh=True)
    if not state[plugin.id].get("installed"):
        raise fail(409, "plugin_not_installed", "Installeer deze plugin eerst", plugin=plugin.id)
    await plugins.store(session, plugin.id, enabled=True)
    log.info("Plugin %s aangezet door %s", plugin.id, admin.email)
    return await _one(request, session, plugin)


@admin_router.post("/{plugin_id}/disable", response_model=PluginOut)
async def disable_plugin(
    plugin_id: str, request: Request, admin: AdminUser, session: Session
) -> PluginOut:
    plugin = _plugin(plugin_id)
    await plugins.store(session, plugin.id, enabled=False)
    log.info("Plugin %s uitgezet door %s", plugin.id, admin.email)
    return await _one(request, session, plugin)


@admin_router.put("/{plugin_id}/options", response_model=PluginOut)
async def set_options(
    plugin_id: str, body: OptionsIn, request: Request, admin: AdminUser, session: Session
) -> PluginOut:
    """De instellingen van een plugin bewaren. Een leeg geheim houdt de oude waarde."""
    plugin = _plugin(plugin_id)
    known = {o.key: o for o in plugin.options}
    state = await plugins.read(session, fresh=True)
    saved = dict(state[plugin.id].get("options") or {})
    for key, value in body.values.items():
        option = known.get(key)
        if option is None:
            raise fail(422, "invalid_input", "Onbekende instelling", field=key)
        if option.kind == "secret" and value in ("", None):
            continue
        saved[key] = _clean(option, value)
    _own_host_free(plugin, saved, request)
    await plugins.store(session, plugin.id, options=saved)
    log.info("Plugin %s: instellingen bewaard door %s", plugin.id, admin.email)
    return await _one(request, session, plugin)


def _own_host_free(plugin: catalog.Plugin, saved: dict[str, Any], request: Request) -> None:
    """Het eigen adres van een plugin (haakpunt own_host) mag niet dat van het platform zijn:
    alles op die naam gaat naar de plugin (main.OwnHosts), dus ook /beheer om het terug te zetten.
    Vergeleken met de naam waarop de beheerder nu werkt en met het domein van het certificaat."""
    if not plugin.own_host_option:
        return
    mine = plugins.host_of(saved.get(plugin.own_host_option))
    if not mine:
        return
    certs = getattr(request.app.state, "certs", None)
    platform = {
        plugins.host_of(f"http://{request.headers.get('host', '')}"),
        str(getattr(getattr(certs, "config", None), "domain", "") or "").lower(),
    }
    if mine in platform:
        raise fail(
            422,
            "own_host_is_platform",
            "Dit is het adres van het platform zelf; kies een eigen (sub)domein",
            field=plugin.own_host_option,
        )


@admin_router.delete("/{plugin_id}", response_model=PluginOut)
async def remove_plugin(
    plugin_id: str,
    request: Request,
    admin: AdminUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PluginOut:
    """Verwijderen: uit en niet geïnstalleerd. Een plugin met download verliest zijn bestanden
    (de editor zelf, niet wat je ermee maakte); de gegevens van een ingebouwde plugin blijven."""
    plugin = _plugin(plugin_id)
    _not_busy(plugin, await plugins.read(session, fresh=True))
    await plugins.store(
        session, plugin.id, installed=False, enabled=False, version=None, state="ok", error=None
    )
    if plugin.asset is not None:
        install.remove_files(settings, plugin.id)
    log.info("Plugin %s verwijderd door %s", plugin.id, admin.email)
    return await _one(request, session, plugin)
