"""De taak van de plugin printserver: luisteren (IPP, LPD, raw), CUPS gelijk houden met Beheer,
en de printers aankondigen in het netwerk.

Elke CHECK_S seconden:
- de printers uit setting "printserver" lezen (`config`);
- de poorten openen of sluiten zoals de opties en de printers vragen (IPP 631, LPD 515, raw
  9100-9109 per printer);
- CUPS gelijktrekken (`reconcile`): wat ontbreekt of veranderde, opnieuw toepassen; wat er niet
  meer is, weg. Wat toegepast is, staat in de gedeelde map naast de socket (applied.json): die
  hoort bij de CUPS van deze node, ook na een failover;
- announce.json schrijven voor de aankondiger in de container (mDNS/Bonjour: AirPrint, Mopria,
  IPP Everywhere).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.printserver import config, front, lpd
from app.printserver.cups import Cups, CupsError

log = logging.getLogger("app.printserver")

PLUGIN = "printserver"
CHECK_S = 5.0
RECONCILE_S = 15.0
RETRY_S = 60.0
ATTRS_S = 300.0
# Zonder driver (IPP Everywhere) maakt CUPS de PPD op de achtergrond uit de eigenschappen van de
# printer. Lukt dat niet (printer uit, geen IPP), dan blijft de wachtrij "Local Raw Printer".
EVERYWHERE_S = 45.0
RAW_MODEL = "Local Raw Printer"
GENERIC = {
    "everywhere": "everywhere",
    "generic-ps": "drv:///sample.drv/generic.ppd",
    "generic-pcl": "drv:///sample.drv/generpcl.ppd",
    "raw": "raw",
}


@dataclass
class Status:
    """De stand voor Beheer (dit proces; er is er één per node)."""

    running: bool = False
    cups: bool = False
    cups_error: str = ""
    listening: dict[str, int] = field(default_factory=dict)
    listen_errors: dict[str, str] = field(default_factory=dict)
    printer_errors: dict[str, str] = field(default_factory=dict)
    reconciled_at: float = 0.0
    tls: bool = False


STATUS = Status()


@dataclass
class Running:
    settings: Settings
    cups: Cups
    folder: Path
    config: config.Config = field(default_factory=config.Config)
    options: dict[str, Any] = field(default_factory=dict)


RUNNING: Running | None = None


def options(state: dict) -> dict[str, Any]:
    return plugins.options_of(state, PLUGIN)


def folder_of(opts: dict[str, Any]) -> Path:
    return Path(str(opts.get("socket_dir") or "/run/printserver"))


def platform_dir(folder: Path) -> Path:
    """De map voor wat het platform en de container elkaar zeggen (naast de socket)."""
    return folder / "platform"


def ppd_dir(settings: Settings) -> Path:
    return plugins.state_dir(settings, PLUGIN) / "ppd"


def driver_args(settings: Settings, printer: config.Printer) -> tuple[str | None, bytes | None]:
    if printer.driver in GENERIC:
        return GENERIC[printer.driver], None
    if printer.driver.startswith("ppd:"):
        return printer.driver[4:], None
    sha = printer.driver.split(":", 1)[1]
    path = ppd_dir(settings) / f"{sha}.ppd"
    try:
        return None, path.read_bytes()
    except OSError:
        raise CupsError("De geüploade PPD ontbreekt; upload hem opnieuw") from None


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=1, sort_keys=True))
    os.replace(tmp, path)


class Reconciler:
    def __init__(self, run: Running) -> None:
        self.run = run
        self.retry: dict[str, tuple[float, str]] = {}  # naam → (niet voor, fingerprint)
        self.attrs: dict[str, tuple[float, dict]] = {}
        self.applied_at: dict[str, float] = {}
        self.default = ""

    @property
    def applied_path(self) -> Path:
        return platform_dir(self.run.folder) / "applied.json"

    async def once(self, conf: config.Config) -> None:
        cups = self.run.cups
        present = {str(p.get("printer-name")): p for p in await cups.printers()}
        applied = _read_json(self.applied_path)
        now = time.monotonic()
        for p in conf.printers:
            fp = p.fingerprint()
            if p.name in present and applied.get(p.name) == fp:
                if self._everywhere_failed(p, present[p.name], now):
                    applied.pop(p.name, None)
                    self.retry[p.name] = (now + RETRY_S, fp)
                continue
            not_before, failed_fp = self.retry.get(p.name, (0.0, ""))
            if failed_fp == fp and now < not_before:
                continue
            try:
                ppd_name, ppd_file = await asyncio.to_thread(driver_args, self.run.settings, p)
                await cups.add_modify(
                    p.name,
                    uri=p.uri,
                    info=p.info or p.name,
                    location=p.location,
                    ppd_name=ppd_name,
                    ppd_file=ppd_file,
                    defaults=_defaults(p),
                )
            except CupsError as e:
                STATUS.printer_errors[p.name] = str(e)
                self.retry[p.name] = (now + RETRY_S, fp)
                log.warning("printserver: %s toepassen in CUPS mislukt: %s", p.name, e)
                continue
            applied[p.name] = fp
            self.applied_at[p.name] = now
            if p.name == self.default:
                self.default = ""  # (opnieuw) aangemaakt: CUPS weet de standaard niet meer
            self.attrs.pop(p.name, None)
            self.retry.pop(p.name, None)
            STATUS.printer_errors.pop(p.name, None)
            log.info("printserver: %s toegepast in CUPS (%s)", p.name, p.driver)
        names = {p.name for p in conf.printers}
        for name in present:
            if name not in names:
                await cups.delete(name)
                applied.pop(name, None)
                log.info("printserver: %s weg uit CUPS", name)
        for name in list(applied):
            if name not in names:
                applied.pop(name)
        for name in list(STATUS.printer_errors):
            if name not in names:
                STATUS.printer_errors.pop(name)
        chosen = conf.default_printer()
        if chosen is not None and chosen.name != self.default and chosen.name in applied:
            with contextlib.suppress(CupsError):
                await cups.set_default(chosen.name)
                self.default = chosen.name
        await asyncio.to_thread(_write_json, self.applied_path, applied)

    def _everywhere_failed(self, p: config.Printer, present: dict, now: float) -> bool:
        """Zonder driver: kreeg de wachtrij zijn PPD? Zo niet, Beheer zegt het en later opnieuw."""
        if p.driver != "everywhere":
            return False
        model = str(present.get("printer-make-and-model") or "")
        if model and model != RAW_MODEL:
            if STATUS.printer_errors.get(p.name, "").startswith("Zonder driver"):
                STATUS.printer_errors.pop(p.name, None)
            return False
        if now - self.applied_at.get(p.name, 0.0) < EVERYWHERE_S:
            return False  # CUPS is nog bezig
        STATUS.printer_errors[p.name] = (
            "Zonder driver lukte niet: de printer gaf zijn eigenschappen niet via IPP (staat hij "
            "aan, klopt het adres?). Over een minuut opnieuw; of kies een driver"
        )
        log.warning("printserver: %s: geen PPD uit IPP Everywhere", p.name)
        return True

    async def announce(self, conf: config.Config, opts: dict[str, Any], tls: bool) -> None:
        """announce.json voor de aankondiger (mDNS) in de container."""
        port = int(opts.get("ipp_port") or 0)
        items = []
        now = time.monotonic()
        for p in conf.printers:
            if not (p.ipp and p.announce and port):
                continue
            cached = self.attrs.get(p.name)
            if cached is None or now - cached[0] > ATTRS_S:
                try:
                    cached = (now, await self.run.cups.attributes(p.name))
                except CupsError:
                    cached = (now, {})
                self.attrs[p.name] = cached
            a = cached[1]
            formats = a.get("document-format-supported") or []
            formats = formats if isinstance(formats, list) else [formats]
            urf = a.get("urf-supported") or []
            urf = urf if isinstance(urf, list) else [urf]
            sides = a.get("sides-supported") or []
            sides = sides if isinstance(sides, list) else [sides]
            items.append(
                {
                    "name": p.name,
                    "info": p.info or p.name,
                    "location": p.location,
                    "make": str(a.get("printer-make-and-model") or ""),
                    "rp": f"printers/{p.name}",
                    "auth": config.needs_login(p),
                    "pdl": [f for f in formats if f != "application/octet-stream"][:12],
                    "urf": urf,
                    "color": bool(a.get("color-supported")),
                    "duplex": any(str(s).startswith("two-sided") for s in sides),
                    "uuid": str(a.get("printer-uuid") or ""),
                }
            )
        value = {
            "host": str(opts.get("mdns_name") or "printserver"),
            "address": str(opts.get("address") or "").strip()
            or str(self.run.settings.lan_address or "").strip(),
            "port": port,
            "tls": tls,
            "printers": items,
        }
        path = platform_dir(self.run.folder) / "announce.json"
        if _read_json(path) != json.loads(json.dumps(value)):
            await asyncio.to_thread(_write_json, path, value)


def _defaults(p: config.Printer) -> dict[str, str]:
    out = {"media": p.defaults.media, "sides": p.defaults.sides}
    if p.defaults.color != "auto":
        out["print-color-mode"] = p.defaults.color
    return out


class Listeners:
    """Open poorten: (soort, poort) → (stopper)."""

    def __init__(self) -> None:
        self.open: dict[str, tuple[int, Any]] = {}

    async def want(self, key: str, port: int, start) -> None:
        current = self.open.get(key)
        if current is not None and current[0] == port:
            return
        if current is not None:
            await current[1]()
            self.open.pop(key, None)
            STATUS.listening.pop(key, None)
        if not port:
            STATUS.listen_errors.pop(key, None)
            return
        try:
            stop = await start(port)
        except OSError as e:
            STATUS.listen_errors[key] = f"poort {port}: {e.strerror or e}"
            log.warning("printserver: %s op poort %s lukt niet: %s", key, port, e)
            return
        self.open[key] = (port, stop)
        STATUS.listening[key] = port
        STATUS.listen_errors.pop(key, None)
        log.info("printserver: %s luistert op poort %s", key, port)

    async def keep_only(self, keys: set[str]) -> None:
        for key in [k for k in self.open if k not in keys]:
            await self.open.pop(key)[1]()
            STATUS.listening.pop(key, None)

    async def close(self) -> None:
        await self.keep_only(set())


async def _tcp(handler, port: int):
    server = await asyncio.start_server(handler, None, port)

    async def stop() -> None:
        server.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(server.wait_closed(), 2)

    return stop


async def serve(settings: Settings) -> None:
    """Draait zolang de plugin aan staat (app/plugins/runtime.py)."""
    global RUNNING
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    listeners = Listeners()
    run: Running | None = None
    reconciler: Reconciler | None = None
    ipp_front: front.Front | None = None
    lpd_server: lpd.Lpd | None = None
    raws: dict[str, lpd.Raw] = {}
    last_reconcile = 0.0
    global _dirty
    dirty = _dirty = asyncio.Event()  # aan de lus van deze taak
    STATUS.__init__()
    STATUS.running = True

    async def identify(printer: config.Printer, ip: str) -> config.Who | None:
        if printer.access == "lan":
            return config.Who(ip=ip)
        clients = config.parse_clients(str(run.options.get("clients") or "")) if run else []
        email = config.client_email(clients, ip)
        if email is None:
            return None
        async with maker() as session:
            who = await config.who_by_email(session, email, ip)
        return who if who is not None and config.may_print(printer, who) else None

    try:
        while True:
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            opts = options(state)
            folder = folder_of(opts)
            if run is None or run.folder != folder:
                if run is not None:
                    await run.cups.close()
                run = Running(settings, Cups(folder), folder)
                reconciler = Reconciler(run)
                ipp_front = front.Front(settings, run.cups, maker, front.tls_context(settings))
                STATUS.tls = ipp_front.tls is not None
                lpd_server = lpd.Lpd(run.cups, identify)
                await listeners.close()
                raws.clear()
            run.options = opts
            try:
                async with maker() as session:
                    run.config = await config.load(session)
            except Exception as e:  # database even weg: met de vorige verder
                log.warning("printserver: printers lezen mislukt (%s)", e)
            RUNNING = run
            assert ipp_front is not None and lpd_server is not None and reconciler is not None
            ipp_front.config = run.config
            ipp_front.clients = config.parse_clients(str(opts.get("clients") or ""))
            lpd_server.config = run.config

            async def start_ipp(port: int, f: front.Front = ipp_front):
                sock, task = await front.listen(f, port)

                async def stop() -> None:
                    await front.close(sock, task, f)

                return stop

            await listeners.want("ipp", int(opts.get("ipp_port") or 0), start_ipp)
            await listeners.want(
                "lpd",
                int(opts.get("lpd_port") or 0),
                lambda port, s=lpd_server: _tcp(s.handle, port),
            )
            wanted = {"ipp", "lpd"}
            for p in run.config.printers:
                if p.raw_port is None:
                    continue
                key = f"raw:{p.name}"
                wanted.add(key)
                raw = raws.get(key)
                if raw is None:
                    raw = raws[key] = lpd.Raw(run.cups, identify, p)
                raw.printer = p
                await listeners.want(key, p.raw_port, lambda port, r=raw: _tcp(r.handle, port))
            await listeners.keep_only(wanted)
            for key in [k for k in raws if k not in wanted]:
                raws.pop(key)
            if time.monotonic() - last_reconcile >= RECONCILE_S or dirty.is_set():
                dirty.clear()
                last_reconcile = time.monotonic()
                try:
                    STATUS.cups = await run.cups.alive()
                    STATUS.cups_error = (
                        ""
                        if STATUS.cups
                        else (f"Geen CUPS op {run.cups.socket}: draait de container printserver?")
                    )
                    if STATUS.cups:
                        await reconciler.once(run.config)
                        await reconciler.announce(run.config, opts, ipp_front.tls is not None)
                        STATUS.reconciled_at = time.time()
                except (CupsError, OSError) as e:
                    STATUS.cups = False
                    STATUS.cups_error = str(e)
                    log.warning("printserver: CUPS bijwerken mislukt: %s", e)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(dirty.wait(), CHECK_S)
    finally:
        STATUS.running = False
        RUNNING = None
        await listeners.close()
        if run is not None:
            await run.cups.close()


_dirty: asyncio.Event | None = None


def poke() -> None:
    """Na een wijziging in Beheer: meteen opnieuw toepassen in plaats van te wachten."""
    if _dirty is not None:
        _dirty.set()
