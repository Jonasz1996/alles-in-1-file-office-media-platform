"""LPD/LPR (RFC 1179) en raw (poort 9100, "JetDirect"): voor oudere toestellen, Windows met
"Standaard TCP/IP-poort", scanners en printers die doorsturen.

Geen van beide kent een login. Wie het is, volgt uit het IP: een printer met toegang "iedereen
in het LAN" neemt alles aan (als anoniem@IP); anders moet het IP in de optie **Toestellen** van
de plugin staan (een regel "IP of subnet en e-mailadres", zoals bij NFS), en moet die gebruiker
op deze printer mogen printen.

De opdracht gaat als application/octet-stream naar CUPS, die zelf het formaat herkent (PDF,
PostScript, tekst, afbeeldingen) en het anders ongewijzigd doorgeeft (PCL of PostScript van een
Windows-driver). LPD met het type 'l' (zoals cups-lpd) gaat altijd ongewijzigd door.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable

import anyio

from app.printserver import config
from app.printserver.cups import Cups, CupsError

log = logging.getLogger("app.printserver.lpd")

IDLE_S = 60.0
MAX_FILE = 2 * 1024**3
# Windows zonder "LPR-bytes tellen" stuurt een onmogelijk grote lengte en sluit aan het eind
STREAM_UNTIL_EOF = 10 * 1024**3

Identify = Callable[[config.Printer, str], Awaitable[config.Who | None]]


async def _stream(reader: asyncio.StreamReader, limit: int) -> AsyncIterator[bytes]:
    got = 0
    while True:
        chunk = await asyncio.wait_for(reader.read(256 * 1024), IDLE_S)
        if not chunk:
            return
        got += len(chunk)
        if got > limit:
            raise ValueError("te groot")
        yield chunk


class Raw:
    """Eén raw-poort (9100-9109) voor één printer."""

    def __init__(self, cups: Cups, identify: Identify, printer: config.Printer) -> None:
        self.cups = cups
        self.identify = identify
        self.printer = printer

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        ip = str((writer.get_extra_info("peername") or ("?",))[0]).removeprefix("::ffff:")
        try:
            who = await self.identify(self.printer, ip)
            if who is None:
                log.info("printserver: raw %s geweigerd voor %s", self.printer.name, ip)
                return
            first = await asyncio.wait_for(reader.read(256 * 1024), IDLE_S)
            if not first:
                return

            async def data() -> AsyncIterator[bytes]:
                yield first
                async for chunk in _stream(reader, MAX_FILE):
                    yield chunk

            job = await self.cups.print_job(
                self.printer.name, data(), user=who.ident, title=f"Raw van {ip}"
            )
            log.info("printserver: raw-opdracht %s op %s van %s", job, self.printer.name, ip)
        except (CupsError, ValueError, TimeoutError, ConnectionError) as e:
            log.warning("printserver: raw %s van %s mislukt: %s", self.printer.name, ip, e)
        finally:
            with contextlib.suppress(Exception):
                writer.close()


class Lpd:
    """Eén LPD-server (poort 515) voor alle printers met LPD aan; de wachtrij = de naam."""

    def __init__(self, cups: Cups, identify: Identify) -> None:
        self.cups = cups
        self.identify = identify
        self.config = config.Config()

    def printer(self, queue: str) -> config.Printer | None:
        p = self.config.by_name(queue.strip())
        return p if p is not None and p.lpd else None

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        ip = str((writer.get_extra_info("peername") or ("?",))[0]).removeprefix("::ffff:")
        spooled: dict[str, str] = {}
        try:
            line = await asyncio.wait_for(reader.readuntil(b"\n"), IDLE_S)
            cmd, args = line[:1], line[1:-1].decode("utf-8", "replace").split()
            if cmd in (b"\x03", b"\x04"):  # stand van de wachtrij
                await self.state(writer, args)
                return
            if cmd != b"\x02" or not args:  # \x01 (afdrukken wat wacht), \x05 (weghalen): niets
                return
            printer = self.printer(args[0])
            who = await self.identify(printer, ip) if printer is not None else None
            if printer is None or who is None:
                writer.write(b"\x01")
                await writer.drain()
                log.info("printserver: LPD-wachtrij %r geweigerd voor %s", args[0], ip)
                return
            writer.write(b"\0")
            await writer.drain()
            control = await self.receive(reader, writer, spooled)
            await self.submit(printer, who, control, spooled, ip)
        except (
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            TimeoutError,
            ConnectionError,
            ValueError,
        ) as e:
            log.info("printserver: LPD van %s afgebroken: %s", ip, e)
        finally:
            for path in spooled.values():
                with contextlib.suppress(OSError):
                    os.unlink(path)
            with contextlib.suppress(Exception):
                writer.close()

    async def receive(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, spooled: dict[str, str]
    ) -> str:
        """De subcommando's van "ontvang een opdracht"; geeft het controlebestand."""
        control = ""
        while True:
            try:
                line = await asyncio.wait_for(reader.readuntil(b"\n"), IDLE_S)
            except asyncio.IncompleteReadError:
                return control  # verbinding dicht: de opdracht is af
            sub = line[:1]
            if sub == b"\x01":  # afbreken
                spooled.clear()
                writer.write(b"\0")
                await writer.drain()
                return ""
            parts = line[1:-1].decode("utf-8", "replace").split(" ", 1)
            if sub not in (b"\x02", b"\x03") or len(parts) != 2 or not parts[0].isdigit():
                writer.write(b"\x01")
                await writer.drain()
                raise ValueError("onbekend subcommando")
            size, fname = int(parts[0]), os.path.basename(parts[1].strip())
            writer.write(b"\0")
            await writer.drain()
            if sub == b"\x02":
                data = await asyncio.wait_for(reader.readexactly(size), IDLE_S)
                await reader.readexactly(1)
                control = data.decode("utf-8", "replace")
                writer.write(b"\0")
                await writer.drain()
                continue
            fd, path = tempfile.mkstemp(prefix="lpd-")
            spooled[fname] = path
            async with await anyio.open_file(fd, "wb") as out:
                if size == 0 or size >= STREAM_UNTIL_EOF:
                    async for chunk in _stream(reader, MAX_FILE):
                        await out.write(chunk)
                    return control  # tot het eind van de verbinding
                if size > MAX_FILE:
                    raise ValueError("te groot")
                left = size
                while left:
                    chunk = await asyncio.wait_for(reader.read(min(left, 256 * 1024)), IDLE_S)
                    if not chunk:
                        raise asyncio.IncompleteReadError(b"", left)
                    await out.write(chunk)
                    left -= len(chunk)
            await reader.readexactly(1)
            writer.write(b"\0")
            await writer.drain()

    async def submit(
        self,
        printer: config.Printer,
        who: config.Who,
        control: str,
        spooled: dict[str, str],
        ip: str,
    ) -> None:
        title = ""
        prints: list[tuple[str, str]] = []  # (soort, bestand)
        for line in control.splitlines():
            if not line:
                continue
            kind, rest = line[0], line[1:].strip()
            if kind == "J":
                title = rest
            elif kind == "N" and not title:
                title = rest
            elif kind in "cdfglnoprtv" and rest in spooled:
                prints.append((kind, rest))
        if not prints:  # geen (geldig) controlebestand: elk databestand één keer
            prints = [("f", name) for name in spooled]
        copies: dict[tuple[str, str], int] = {}
        for item in prints:
            copies[item] = copies.get(item, 0) + 1
        for (kind, fname), count in copies.items():
            fmt = {"l": "application/vnd.cups-raw", "o": "application/postscript"}.get(
                kind, "application/octet-stream"
            )

            async def data(path: str = spooled[fname]) -> AsyncIterator[bytes]:
                async with await anyio.open_file(path, "rb") as f:
                    while chunk := await f.read(256 * 1024):
                        yield chunk

            try:
                job = await self.cups.print_job(
                    printer.name,
                    data(),
                    user=who.ident,
                    title=title or f"LPD van {ip}",
                    fmt=fmt,
                    options={"copies": count} if count > 1 else None,
                )
                log.info("printserver: LPD-opdracht %s op %s van %s", job, printer.name, ip)
            except CupsError as e:
                log.warning("printserver: LPD-opdracht op %s mislukt: %s", printer.name, e)

    async def state(self, writer: asyncio.StreamWriter, args: list[str]) -> None:
        printer = self.printer(args[0]) if args else None
        if printer is None:
            writer.write(b"Onbekende wachtrij\n")
        else:
            try:
                jobs = await self.cups.jobs(name=printer.name)
            except CupsError:
                jobs = []
            if not jobs:
                writer.write(f"{printer.name} is klaar, geen opdrachten\n".encode())
            for j in jobs:
                line = f"{j.get('job-id')}\t{j['state']}\t{j.get('job-name', '')}\n"
                writer.write(line.encode())
        await writer.drain()
