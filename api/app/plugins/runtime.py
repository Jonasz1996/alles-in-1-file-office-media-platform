"""Plugins koppelen en loskoppelen terwijl de app draait (docs/plugins.md, "Uit = nul kost").

Bij het starten en daarna elke plugins.CACHE_S seconden (één opzoeking op de primaire sleutel
van setting "plugins") vergelijkt sync() wat aan staat met wat gekoppeld is:

- aan en nog niet gekoppeld: de modules van zijn routers importeren, de routes vóór de
  catch-all van de web-app zetten, zijn achtergrondtaken starten;
- uit en wel gekoppeld: de routes weg, de taken annuleren. De geïmporteerde module blijft in het
  geheugen van dit proces (Python kan dat niet netjes terugdraaien); na een herstart is ook die
  weg.

Een fout bij het importeren of in een taak raakt alleen die plugin: die komt in `failures`
(en in /beheer), de rest van de app draait door.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
from typing import Any

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.routing import BaseRoute

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.plugins import catalog

log = logging.getLogger("app.plugins")

CATCH_ALL = "/{path:path}"
# Een taak die faalt, start na zoveel seconden opnieuw (zolang de plugin aan staat)
RETRY_S = 60.0
# Zo lang moet een taak na een fout weer draaien voor de fout uit /beheer gaat
HEALTHY_S = 30.0


def load(ref: str) -> Any:
    module, _, name = ref.partition(":")
    return getattr(importlib.import_module(module), name)


class Runtime:
    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        plugins.force = settings.plugins_force
        self.routes: dict[str, list[BaseRoute]] = {}
        self.tasks: dict[str, list[asyncio.Task]] = {}
        # Plugin-id → de laatste fout bij koppelen of in een taak (voor /beheer)
        self.failures: dict[str, str] = {}
        self._loop: asyncio.Task | None = None
        self._sync_lock = asyncio.Lock()

    # -- routes -----------------------------------------------------------------------------

    def _insert_at(self) -> int:
        for i, route in enumerate(self.app.router.routes):
            if getattr(route, "path", None) == CATCH_ALL:
                return i
        return len(self.app.router.routes)

    def _mount(self, plugin: catalog.Plugin) -> None:
        routes = self.app.router.routes
        added: list[BaseRoute] = []
        # include_router (FastAPI 0.150+) wikkelt de lifespan van de app elke keer in die van de
        # router, ook als die er geen heeft. Na de start draait die lifespan niet meer, maar de
        # app in de tests start vaak opnieuw: dan groeide de ketting tot een RecursionError bij
        # het starten. Plugins hebben geen eigen lifespan (hun taken start sync()), dus houden
        # we de oude.
        lifespan = self.app.router.lifespan_context
        for ref in plugin.routers:
            before = len(routes)
            try:
                self.app.include_router(load(ref))
            finally:
                self.app.router.lifespan_context = lifespan
            added.extend(routes[before:])
            del routes[before:]
        at = self._insert_at()
        routes[at:at] = added
        self.routes[plugin.id] = added
        self._changed()

    def _changed(self) -> None:
        """De routes zijn met de hand gewijzigd: de OpenAPI opnieuw, en FastAPI (0.150+) houdt een
        versie bij voor zijn eigen caches."""
        self.app.openapi_schema = None
        mark = getattr(self.app.router, "_mark_routes_changed", None)
        if mark is not None:
            mark()

    def _unmount(self, plugin_id: str) -> None:
        gone = {id(r) for r in self.routes.pop(plugin_id, [])}
        if gone:
            self.app.router.routes[:] = [r for r in self.app.router.routes if id(r) not in gone]
            self._changed()

    # -- taken ------------------------------------------------------------------------------

    async def _guarded(self, plugin_id: str, ref: str) -> None:
        loop = asyncio.get_running_loop()
        while True:
            # Draait de taak na een fout weer HEALTHY_S seconden, dan is de fout opgelost: weg
            # uit /beheer (anders bleef een fout van één keer, bv. de database die even weg was
            # bij het starten, er staan tot de volgende herstart).
            failure = self.failures.get(plugin_id)
            timer = None
            if failure is not None and failure.startswith(f"Taak {ref}:"):
                timer = loop.call_later(HEALTHY_S, self._clear, plugin_id, failure)
            try:
                await load(ref)(self.settings)
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - een plugin mag de kern niet laten vallen
                self.failures[plugin_id] = f"Taak {ref}: {e}"
                log.exception(
                    "Plugin %s: taak %s faalde; opnieuw over %ss", plugin_id, ref, RETRY_S
                )
            finally:
                if timer is not None:
                    timer.cancel()
            await asyncio.sleep(RETRY_S)

    def _clear(self, plugin_id: str, failure: str) -> None:
        if self.failures.get(plugin_id) == failure:
            self.failures.pop(plugin_id, None)
            log.info("Plugin %s: taak draait weer", plugin_id)

    def _start_tasks(self, plugin: catalog.Plugin) -> None:
        self.tasks[plugin.id] = [
            asyncio.create_task(self._guarded(plugin.id, ref), name=f"plugin {plugin.id} {ref}")
            for ref in plugin.tasks
        ]

    async def _stop_tasks(self, plugin_id: str) -> None:
        tasks = self.tasks.pop(plugin_id, [])
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # -- samen ------------------------------------------------------------------------------

    def active(self) -> set[str]:
        return set(self.routes) | set(self.tasks)

    async def sync(self, state: dict[str, dict[str, Any]]) -> None:
        async with self._sync_lock:
            mounted = self.active()
            for plugin in catalog.PLUGINS:
                want = plugins.is_on(state, plugin.id)
                if want and plugin.id not in mounted:
                    if plugin.data_dirs:
                        await asyncio.to_thread(plugins.prepare_dirs, self.settings, plugin)
                    try:
                        self._mount(plugin)
                        self._start_tasks(plugin)
                        self.failures.pop(plugin.id, None)
                        log.info("Plugin %s gekoppeld", plugin.id)
                    except Exception as e:  # noqa: BLE001
                        self._unmount(plugin.id)
                        self.failures[plugin.id] = f"Koppelen mislukt: {e}"
                        # Toch als gekoppeld onthouden: niet elke ronde opnieuw proberen. Een
                        # herstart, of uit en weer aan, probeert opnieuw.
                        self.routes[plugin.id] = []
                        log.exception("Plugin %s: koppelen mislukt", plugin.id)
                elif not want and plugin.id in mounted:
                    self._unmount(plugin.id)
                    await self._stop_tasks(plugin.id)
                    self.routes.pop(plugin.id, None)
                    self.failures.pop(plugin.id, None)
                    log.info("Plugin %s losgekoppeld", plugin.id)

    async def refresh(self) -> None:
        maker = async_sessionmaker(get_engine(self.settings), expire_on_commit=False)
        async with maker() as session:
            state = await plugins.read(session, fresh=True)
        await self.sync(state)

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(plugins.CACHE_S)
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
                log.warning("Plugins: stand lezen mislukt", exc_info=True)

    async def start(self) -> None:
        try:
            await self.refresh()
        except Exception:  # noqa: BLE001 - zonder stand: de standaard uit de catalogus
            log.exception("Plugins: stand lezen bij het starten mislukt; standaard gebruikt")
            await self.sync(plugins.effective(None))
        self._loop = asyncio.create_task(self._watch(), name="plugins")

    async def stop(self) -> None:
        if self._loop is not None:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)
        for plugin_id in list(self.tasks):
            await self._stop_tasks(plugin_id)
        for plugin_id in list(self.routes):
            self._unmount(plugin_id)
        self.routes.clear()


def current(app: FastAPI) -> Runtime | None:
    return getattr(app.state, "plugins", None)
