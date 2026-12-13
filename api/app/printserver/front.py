"""IPP en AirPrint (plugin printserver): de voordeur op poort 631, eigen code voor CUPS.

Elk toestel (Windows, macOS, iPhone, Android, Linux) spreekt IPP over http, en ipps (TLS) op
dezelfde poort: de eerste byte zegt welke (0x16 = een TLS-handdruk). Per verzoek:

1. de kop en de attributen lezen (het document blijft een stroom);
2. kijken wie het is (Basic-auth: e-mailadres of naam met wachtwoord of app-wachtwoord) en wat
   die op deze printer mag (`config.may_print`); lezen (Get-Printer-Attributes en dergelijke) mag
   iedereen, printen en opdrachten alleen wie mag, een opdracht van een ander alleen de beheerder;
3. `requesting-user-name` vervangen door wie het echt is (de eigenaar van de opdracht in CUPS);
4. doorgeven aan CUPS via zijn socket, en in het antwoord de adressen en de manier van inloggen
   zetten zoals wij ze aanbieden (CUPS zelf vraagt niets).

Alles wat er niet bij hoort (beheer van CUPS over IPP) wordt geweigerd: printers beheer je in de
web-app.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import os
import re
import socket
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.config import Settings
from app.printserver import auth, config, ipp
from app.printserver.cups import Cups, CupsError, Unreachable

log = logging.getLogger("app.printserver.front")

IDLE_S = 60.0
HEAD_MAX = 1024 * 1024
HEADER_MAX = 32 * 1024
REALM = "Printers"
_HOST_OK = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$|^\[[0-9A-Fa-f:.]+\](:\d{1,5})?$")
_PRINTER_PATH = re.compile(r"^/(?:printers|ipp/print|classes)/([^/?#]+)")
_REWRITE = frozenset({ipp.GET_PRINTER_ATTRIBUTES, ipp.CUPS_GET_PRINTERS, ipp.CUPS_GET_DEFAULT})
# Een vraag naar een groep geeft (ook) alle beschrijvende attributen van de printer
_ALL = frozenset({"all", "printer-description"})


def _wanted(msg: ipp.Message) -> set[str] | None:
    """De attributen waar de client om vroeg; None = alles."""
    asked = msg.get("requested-attributes")
    if asked is None:
        return None
    names = set(asked.texts())
    return None if names & _ALL else names


class BadRequest(Exception):
    pass


@dataclass
class Request:
    method: str
    path: str
    version: str
    headers: dict[str, str]


class Body:
    """De inhoud van een verzoek als stroom (Content-Length of chunked)."""

    def __init__(self, reader: asyncio.StreamReader, headers: dict[str, str]) -> None:
        self.reader = reader
        self.chunked = "chunked" in headers.get("transfer-encoding", "").lower()
        try:
            self.left = int(headers.get("content-length", "0") or 0)
        except ValueError:
            raise BadRequest("content-length") from None
        self.done = not self.chunked and self.left == 0

    async def read(self) -> bytes:
        """Het volgende stuk, b"" aan het eind."""
        if self.done:
            return b""
        if not self.chunked:
            data = await self.reader.read(min(self.left, 256 * 1024))
            if not data:
                raise asyncio.IncompleteReadError(b"", self.left)
            self.left -= len(data)
            self.done = self.left == 0
            return data
        line = await self.reader.readuntil(b"\r\n")
        try:
            size = int(line.split(b";", 1)[0].strip() or b"0", 16)
        except ValueError:
            raise BadRequest("chunk") from None
        if size == 0:
            while (await self.reader.readuntil(b"\r\n")) != b"\r\n":  # trailers
                pass
            self.done = True
            return b""
        data = await self.reader.readexactly(size)
        await self.reader.readexactly(2)
        return data

    async def rest(self, first: bytes) -> AsyncIterator[bytes]:
        if first:
            yield first
        while True:
            chunk = await self.read()
            if not chunk:
                return
            yield chunk


async def read_request(reader: asyncio.StreamReader) -> Request | None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE_S)
    except (asyncio.IncompleteReadError, TimeoutError):
        return None
    except asyncio.LimitOverrunError:
        raise BadRequest("kop te groot") from None
    if len(head) > HEADER_MAX:
        raise BadRequest("kop te groot")
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        raise BadRequest("verzoekregel")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        k, sep, v = line.partition(":")
        if not sep:
            raise BadRequest("kopregel")
        headers[k.strip().lower()] = v.strip()
    return Request(parts[0].upper(), parts[1], parts[2], headers)


def _reply(status: str, headers: dict[str, str], body: bytes = b"", close: bool = False) -> bytes:
    lines = [f"HTTP/1.1 {status}", f"Content-Length: {len(body)}", "Server: platform-printserver"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    lines.append("Connection: close" if close else "Connection: keep-alive")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body


def printer_of(path: str, msg: ipp.Message) -> str | None:
    """De naam van de printer uit het pad of uit printer-uri."""
    m = _PRINTER_PATH.match(path)
    if m:
        return m.group(1)
    uri = msg.get("printer-uri")
    if uri is not None:
        m = _PRINTER_PATH.match("/" + uri.text().split("://", 1)[-1].split("/", 1)[-1])
        if m:
            return m.group(1)
    return None


def job_id_of(msg: ipp.Message) -> int | None:
    found = msg.get("job-id")
    if found is not None:
        return found.int()
    uri = msg.get("job-uri")
    if uri is not None:
        tail = uri.text().rstrip("/").rsplit("/", 1)[-1]
        if tail.isdigit():
            return int(tail)
    return None


# -- certificaat (ipps) --------------------------------------------------------------------------


def _self_signed(folder: Path) -> tuple[Path, Path]:
    cert, key = folder / "ipp-cert.pem", folder / "ipp-key.pem"
    if cert.exists() and key.exists():
        return cert, key
    folder.mkdir(parents=True, exist_ok=True)
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "platform-printserver")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .sign(private, hashes.SHA256())
    )
    key.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    os.chmod(key, 0o600)
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return cert, key


def tls_context(settings: Settings) -> ssl.SSLContext | None:
    """Het certificaat van het platform (Let's Encrypt), anders een eigen zelfondertekend; een
    printer controleert dat niet (AirPrint vertrouwt bij het eerste gebruik)."""
    try:
        cert, key = settings.tls_dir / "cert.pem", settings.tls_dir / "key.pem"
        if not (cert.exists() and key.exists()):
            cert, key = _self_signed(plugins.state_dir(settings, "printserver"))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        return context
    except (OSError, ssl.SSLError, ValueError) as e:
        log.warning("printserver: geen TLS voor ipps (%s)", e)
        return None


# -- de server -----------------------------------------------------------------------------------


class Front:
    def __init__(
        self, settings: Settings, cups: Cups, maker: async_sessionmaker, tls: ssl.SSLContext | None
    ) -> None:
        self.settings = settings
        self.cups = cups
        self.maker = maker
        self.tls = tls
        self.config = config.Config()
        # De optie "Toestellen zonder login" (IP → gebruiker): Windows vraagt bij IPP geen
        # wachtwoord (401 blijft hangen), een printer of scanner ook niet
        self.clients: list = []
        self.tasks: set[asyncio.Task] = set()

    # Wie is het?

    async def who(self, req: Request, ip: str) -> config.Who | None:
        """De aangemelde gebruiker, een anonieme Who zonder Authorization (of de gebruiker van dit
        IP uit "Toestellen zonder login"), of None bij een fout wachtwoord."""
        header = req.headers.get("authorization")
        if not header:
            email = config.client_email(self.clients, ip)
            if email is not None:
                async with self.maker() as session:
                    found = await config.who_by_email(session, email, ip)
                if found is not None:
                    return found
            return config.Who(ip=ip)
        creds = auth.basic(header)
        if creds is None:
            return None
        async with self.maker() as session:
            return await auth.login(session, creds[0], creds[1], ip)

    def host_of(self, req: Request) -> str:
        host = req.headers.get("host", "")
        if _HOST_OK.match(host):
            return host
        return plugins.lan_host(self.settings, plugins.current()) or "localhost"

    # Een verzoek

    async def handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, ip: str, secure: bool
    ) -> None:
        try:
            while True:
                try:
                    req = await read_request(reader)
                except BadRequest:
                    writer.write(_reply("400 Bad Request", {}, close=True))
                    await writer.drain()
                    return
                if req is None:
                    return
                if not await self.one(req, reader, writer, ip, secure):
                    return
        except (
            asyncio.IncompleteReadError,
            ConnectionError,
            TimeoutError,
            ssl.SSLError,
            asyncio.LimitOverrunError,
            BadRequest,
        ):
            return
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    async def one(
        self,
        req: Request,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        ip: str,
        secure: bool,
    ) -> bool:
        """Eén verzoek; True als de verbinding open mag blijven."""
        if req.method == "GET":
            return await self.get(req, writer)
        if req.method != "POST":
            writer.write(_reply("405 Method Not Allowed", {"Allow": "GET, POST"}, close=True))
            await writer.drain()
            return False
        body = Body(reader, req.headers)
        if req.headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        buf = bytearray()
        while True:
            try:
                msg, used = ipp.parse(bytes(buf))
                break
            except ipp.Incomplete:
                chunk = await body.read()
                if not chunk or len(buf) > HEAD_MAX:
                    writer.write(_reply("400 Bad Request", {}, close=True))
                    await writer.drain()
                    return False
                buf += chunk
            except ipp.BadVersion as e:
                answer = ipp.response(
                    ipp.VERSION_NOT_SUPPORTED, e.request_id, "Alleen IPP 1.x en 2.x"
                ).encode()
                writer.write(_reply("200 OK", {"Content-Type": "application/ipp"}, answer, True))
                await writer.drain()
                return False
            except ipp.Malformed:
                writer.write(_reply("400 Bad Request", {}, close=True))
                await writer.drain()
                return False
        rest = bytes(buf[used:])
        who = await self.who(req, ip)
        if who is None:
            return await self.unauthorized(writer)
        verdict = await self.decide(req, msg, who)
        if verdict == "login":
            return await self.unauthorized(writer)
        if isinstance(verdict, tuple):
            status, text = verdict
            answer = ipp.response(status, msg.request_id, text).encode()
            close = not body.done
            writer.write(_reply("200 OK", {"Content-Type": "application/ipp"}, answer, close))
            await writer.drain()
            return not close
        host = self.host_of(req)
        want = _wanted(msg) if msg.code in _REWRITE else None
        if want is not None and "printer-name" not in want:
            # We herkennen een printer in het antwoord aan zijn naam (een statusvraag van macOS
            # of Windows vraagt er vaak niet om); rewrite() haalt hem er weer uit
            asked = msg.get("requested-attributes")
            assert asked is not None
            msg.set("requested-attributes", [*asked.values, ipp.keyword("printer-name")])
        try:
            raw = await self.cups.forward(req.path, msg.encode(), body.rest(rest), host)
        except Unreachable:
            answer = ipp.response(
                ipp.SERVICE_UNAVAILABLE, msg.request_id, "De printserver (CUPS) draait niet"
            ).encode()
            writer.write(_reply("200 OK", {"Content-Type": "application/ipp"}, answer, True))
            await writer.drain()
            return False
        except CupsError:
            writer.write(_reply("502 Bad Gateway", {}, close=True))
            await writer.drain()
            return False
        if msg.code in _REWRITE:
            raw = self.rewrite(raw, host, secure, who, msg.code, want)
        if msg.code in ipp.SUBMIT:
            log.info("printserver: opdracht van %s (%s) via IPP", who.ident, ip)
        writer.write(_reply("200 OK", {"Content-Type": "application/ipp"}, raw, not body.done))
        await writer.drain()
        return body.done

    async def unauthorized(self, writer: asyncio.StreamWriter) -> bool:
        writer.write(
            _reply("401 Unauthorized", {"WWW-Authenticate": f'Basic realm="{REALM}"'}, close=True)
        )
        await writer.drain()
        return False

    async def decide(
        self, req: Request, msg: ipp.Message, who: config.Who
    ) -> str | tuple[int, str] | None:
        """None = doorgeven (msg is al aangepast), "login" = 401, (status, tekst) = weigeren."""
        op = msg.code
        name = printer_of(req.path, msg)
        printer = self.config.by_name(name) if name else None
        if name and (printer is None or not printer.ipp):
            return ipp.NOT_FOUND, "Deze printer bestaat niet"
        anonymous = who.user_id is None
        user_name = [ipp.name(who.ident)]
        # cupsd neemt deze over van "localhost" (dat zijn wij, via de socket): de client kiest
        # ze dus niet zelf, anders zet hij andermans naam op een opdracht
        for g in msg.groups:
            g.drop("job-originating-user-name")
            g.drop("job-originating-host-name")
        if op in ipp.READ_OPS:
            return None
        if op in ipp.SUBMIT or op == ipp.IDENTIFY_PRINTER:
            if printer is None:
                printer = self.config.default_printer()
                if printer is None or not printer.ipp:
                    return ipp.NOT_FOUND, "Geen printer gekozen"
            if not config.may_print(printer, who):
                if anonymous:
                    return "login"
                return ipp.FORBIDDEN, "Je mag niet printen op deze printer"
            msg.set("requesting-user-name", user_name)
            if op in ipp.SUBMIT and who.ip:
                # Anders staat bij elke opdracht "localhost"
                msg.set("job-originating-host-name", [ipp.name(who.ip)])
            return None
        if op in ipp.JOB_OPS:
            job_id = job_id_of(msg)
            if job_id is None:
                return ipp.BAD_REQUEST, "Geen opdracht"
            found = await self.cups.job_owner(job_id)
            if found is not None and not who.admin and found[0] != who.ident:
                if anonymous:
                    return "login"
                return ipp.FORBIDDEN, "Dit is niet jouw opdracht"
            msg.set("requesting-user-name", user_name)
            return None
        if op == ipp.GET_JOBS:
            msg.set("requesting-user-name", user_name)
            if not who.admin:
                msg.set("my-jobs", [ipp.boolean(True)])
            return None
        if op == ipp.CANCEL_MY_JOBS:
            if anonymous:
                return "login"
            msg.set("requesting-user-name", user_name)
            return None
        return ipp.FORBIDDEN, "Printers beheer je in de web-app van het platform"

    def rewrite(
        self,
        raw: bytes,
        host: str,
        secure: bool,
        who: config.Who,
        op: int,
        want: set[str] | None = None,
    ) -> bytes:
        """De adressen en de manier van inloggen zoals wij ze aanbieden; printers die er voor
        deze persoon niet zijn, gaan uit een lijst. `want`: de gevraagde attributen (None =
        alles); wat de client niet vroeg, voegen we niet toe."""

        def wanted(name: str) -> bool:
            return want is None or name in want

        try:
            answer, used = ipp.parse(raw)
        except (ipp.Incomplete, ipp.Malformed):
            return raw
        if answer.code >= 0x0400:
            # Een fout van CUPS zelf (geen standaardprinter, wachtrij nog niet klaar): zoals ze is
            return raw
        keep: list[ipp.Group] = []
        for g in answer.groups:
            if g.tag != ipp.PRINTER:
                keep.append(g)
                continue
            found = g.get("printer-name")
            printer = self.config.by_name(found.text()) if found else None
            if printer is None or not printer.ipp:
                continue
            if op == ipp.CUPS_GET_PRINTERS and not (
                config.may_print(printer, who) or who.user_id is None
            ):
                continue
            # CUPS geeft een standaard die ook in de PPD staat (media, sides) twee keer: de
            # laatste (die van Beheer) houden, anders weigeren strikte clients het antwoord
            last = {a.name: a for a in g.attrs}
            g.attrs = [a for a in g.attrs if last[a.name] is a]
            if not wanted("printer-name"):
                g.drop("printer-name")
            login = config.needs_login(printer)
            # Eén adres, met het schema van deze verbinding, zoals cupsd het doet: libcups
            # (lp, lpstat, CUPS-clients op Linux en macOS) plakt meerdere waarden met een
            # komma aan elkaar en gebruikt dat dan als adres
            scheme = "ipps" if secure else "ipp"
            ours = {
                "printer-uri-supported": [ipp.uri(f"{scheme}://{host}/printers/{printer.name}")],
                "uri-authentication-supported": [ipp.keyword("basic" if login else "none")],
                "uri-security-supported": [ipp.keyword("tls" if secure else "none")],
                "auth-info-required": [ipp.keyword("username"), ipp.keyword("password")]
                if login
                else [ipp.keyword("none")],
            }
            for name, values in ours.items():
                if wanted(name):
                    g.set(name, values)
            keep.append(g)
        if not any(g.tag == ipp.PRINTER for g in keep) and op != ipp.CUPS_GET_PRINTERS:
            return ipp.response(
                ipp.NOT_FOUND, answer.request_id, "Deze printer bestaat niet"
            ).encode()
        answer.groups = keep
        return answer.encode() + raw[used:]

    async def get(self, req: Request, writer: asyncio.StreamWriter) -> bool:
        """Pictogrammen van printers (macOS en iOS tonen ze); verder niets."""
        path = req.path.split("?", 1)[0]
        m = re.match(r"^/icons/([A-Za-z0-9_-]{1,64})\.png$", path)
        if m and (p := self.config.by_name(m.group(1))) is not None and p.ipp:
            try:
                res = await self.cups.get(path)
            except Unreachable:
                res = None
            if res is not None and res.status_code == 200:
                writer.write(_reply("200 OK", {"Content-Type": "image/png"}, res.content))
                await writer.drain()
                return True
        if path == "/":
            text = b"Printserver van het platform: voeg een printer toe met ipp://<server>/printers/<naam>\n"
            writer.write(_reply("200 OK", {"Content-Type": "text/plain; charset=utf-8"}, text))
            await writer.drain()
            return True
        writer.write(_reply("404 Not Found", {}))
        await writer.drain()
        return True

    # Luisteren (met ipps op dezelfde poort)

    async def accept(self, conn: socket.socket, addr) -> None:
        loop = asyncio.get_running_loop()
        ip = str(addr[0])
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        try:
            ready = loop.create_future()
            loop.add_reader(conn.fileno(), lambda: ready.done() or ready.set_result(None))
            try:
                await asyncio.wait_for(ready, IDLE_S)
            finally:
                loop.remove_reader(conn.fileno())
            first = conn.recv(1, socket.MSG_PEEK)
            secure = first == b"\x16" and self.tls is not None
            reader = asyncio.StreamReader(limit=HEADER_MAX * 2)
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol,
                conn,
                ssl=self.tls if secure else None,
                ssl_handshake_timeout=15 if secure else None,
            )
            writer = asyncio.StreamWriter(transport, protocol, reader, loop)
        except (OSError, TimeoutError, ssl.SSLError):
            with contextlib.suppress(OSError):
                conn.close()
            return
        await self.handle(reader, writer, ip, secure)


async def listen(front: Front, port: int, host: str = "") -> tuple[socket.socket, asyncio.Task]:
    """Een luisterende socket (IPv6 met IPv4 erbij, anders IPv4) en de taak die aanneemt."""
    try:
        sock = socket.create_server(
            (host or "::", port), family=socket.AF_INET6, dualstack_ipv6=True, reuse_port=False
        )
    except (OSError, ValueError):
        sock = socket.create_server((host or "0.0.0.0", port))
    sock.setblocking(False)
    loop = asyncio.get_running_loop()

    async def loop_accept() -> None:
        while True:
            conn, addr = await loop.sock_accept(sock)
            conn.setblocking(False)
            task = asyncio.create_task(front.accept(conn, addr))
            front.tasks.add(task)
            task.add_done_callback(front.tasks.discard)

    return sock, asyncio.create_task(loop_accept())


async def close(sock: socket.socket, task: asyncio.Task, front: Front) -> None:
    task.cancel()
    with contextlib.suppress(BaseException):
        await task
    sock.close()
    for t in list(front.tasks):
        t.cancel()
