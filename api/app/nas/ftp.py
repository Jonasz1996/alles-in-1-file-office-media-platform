"""FTP en FTPS (plugin nas-ftp, docs/nas-protocollen.md): de bestanden van het platform via FTP.

Een eigen asyncio-server in het API-proces (RFC 959, 2228, 2389, 3659, 4217): alleen passieve
modus (PASV/EPSV, een vaste kleine poortreeks), geen actieve modus. Inloggen met e-mailadres en
app-wachtwoord; wat iemand mag, staat in Beheer → NAS-toegang (app/nas/access.py).

- FTPS: expliciet met AUTH TLS. Met de instelling "Alleen versleuteld" (standaard aan) weigert de
  server inloggen zonder TLS, en data zonder PROT P. Het certificaat is dat van https
  (DATA_ROOT/tls), of anders een eigen, zelf ondertekend (DATA_ROOT/nas/ftp-*.pem).
- Lezen gaat rechtstreeks uit de blob; STOR schrijft naar een tijdelijk bestand naast de blobs en
  zet het bij het einde neer (vervangen = de oude inhoud wordt een versie).
- PASV geeft het IP uit de instelling "Extern adres", anders dat van de controleverbinding.
  Achter Docker-NAT is dat een intern adres: vul dan het adres van de server of de VIP in.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import ipaddress
import logging
import os
import posixpath
import ssl
from dataclasses import dataclass
from pathlib import Path

import anyio.to_thread
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.nas import access
from app.nas.vfs import Entry, Vfs, VfsError

log = logging.getLogger("app.nas.ftp")

PLUGIN = "nas-ftp"
CHECK_S = 5.0
CHUNK = 256 * 1024
IDLE_S = 600.0
DATA_WAIT_S = 30.0
MAX_LINE = 4096


@dataclass(frozen=True)
class Conf:
    port: int = 2121
    passive: tuple[int, int] = (30000, 30009)
    public_ip: str = ""
    tls_only: bool = True


def conf_of(state: dict) -> Conf:
    o = plugins.options_of(state, PLUGIN)
    try:
        port = int(o.get("port") or 2121)
    except (TypeError, ValueError):
        port = 2121
    lo, hi = 30000, 30009
    text = str(o.get("passive") or "")
    with contextlib.suppress(ValueError):
        a, _, b = text.partition("-")
        lo, hi = int(a), int(b or a)
    if not (1 <= lo <= hi <= 65535) or hi - lo > 1000:
        lo, hi = 30000, 30009
    ip = str(o.get("public_ip") or "").strip()
    with contextlib.suppress(ValueError):
        ipaddress.IPv4Address(ip)
        return Conf(port, (lo, hi), ip, bool(o.get("tls_only", True)))
    return Conf(port, (lo, hi), "", bool(o.get("tls_only", True)))


# -- certificaat ------------------------------------------------------------------------------


def _self_signed(folder: Path) -> tuple[Path, Path]:
    cert, key = folder / "ftp-cert.pem", folder / "ftp-key.pem"
    if cert.exists() and key.exists():
        return cert, key
    folder.mkdir(parents=True, exist_ok=True)
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "platform-ftp")])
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


def tls_context(settings: Settings) -> ssl.SSLContext:
    cert, key = settings.tls_dir / "cert.pem", settings.tls_dir / "key.pem"
    if not (cert.exists() and key.exists()):
        cert, key = _self_signed(plugins.state_dir(settings, "nas"))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


# -- lijsten ----------------------------------------------------------------------------------


def _list_line(e: Entry, writable: bool) -> str:
    mode = ("drwxr-xr-x" if writable else "dr-xr-xr-x") if e.is_dir else (
        "-rw-r--r--" if writable else "-r--r--r--")  # fmt: skip
    local = e.mtime.astimezone()
    recent = abs((dt.datetime.now(dt.UTC) - e.mtime).days) < 180
    when = local.strftime("%b %d %H:%M" if recent else "%b %d  %Y")
    return f"{mode} 1 platform platform {e.size:>12} {when} {e.name}"


def _facts(e: Entry, writable: bool) -> str:
    kind = "dir" if e.is_dir else "file"
    perm = ("elcmfp" if writable else "el") if e.is_dir else ("rwdfa" if writable else "r")
    stamp = e.mtime.astimezone(dt.UTC).strftime("%Y%m%d%H%M%S")
    size = "" if e.is_dir else f"size={e.size};"
    return f"type={kind};{size}modify={stamp};perm={perm}; {e.name}"


# -- taal -------------------------------------------------------------------------------------

# De antwoorden in het Engels (op de Nederlandse tekst). Engels als de standaardtaal van het
# platform Engels is, of na het inloggen als de gebruiker Engels koos. Een tekst zonder regel
# hier (bv. een fout van de API zonder code) blijft zoals hij is.
_EN: dict[str, str] = {
    "Platform FTP klaar": "Platform FTP ready",
    "Te lang niets gedaan": "Idle too long",
    "Te lang": "Too long",
    "Niet ondersteund": "Not supported",
    "Log eerst in": "Log in first",
    "Alleen AUTH TLS": "Only AUTH TLS",
    "Al versleuteld": "Already encrypted",
    "TLS aan": "TLS on",
    "Data versleuteld": "Data encrypted",
    "Data onversleuteld": "Data not encrypted",
    "Kan niet": "Not possible",
    "Alleen met TLS (FTPS): zet versleuteling aan in je programma": (
        "TLS (FTPS) only: turn on encryption in your FTP program"
    ),
    "Wachtwoord (een app-wachtwoord)": "Password (an app password)",
    "Eerst USER": "USER first",
    "Inloggen mislukt": "Login failed",
    "Ingelogd": "Logged in",
    "Tot ziens": "Goodbye",
    "Type gezet": "Type set",
    "Modus": "Mode",
    "Structuur": "Structure",
    "Geen map": "Not a folder",
    "Naar de prullenbak": "Moved to the trash",
    "Nu RNTO": "RNTO next",
    "Eerst RNFR": "RNFR first",
    "Hernoemd": "Renamed",
    "Een map": "A folder",
    "Geen vrije poort": "No free port",
    "Gebruik EPSV": "Use EPSV",
    "Alleen passief (PASV of EPSV)": "Passive only (PASV or EPSV)",
    "Eerst PASV of EPSV": "PASV or EPSV first",
    "Alleen versleuteld: eerst PROT P": "Encrypted only: PROT P first",
    "Geen dataverbinding": "No data connection",
    "Klaar": "Done",
    "Verbinding verbroken": "Connection lost",
    "Alleen lezen": "Read only",
    "Opgeslagen": "Stored",
    "Afgebroken": "Aborted",
    "Extra:": "Extensions:",
    "Lijst komt": "Here comes the listing",
    "Bestand komt": "Here comes the file",
    "Stuur maar": "Ready to receive",
    "Gegevens": "Facts",
    # Fouten van nas/vfs.py en overdracht_nas.py
    "Dit account kan niet meer": "This account can no longer be used",
    "De hoofdmap kan niet weg": "The top folder cannot be removed",
    "De hoofdmap kan niet": "Not possible for the top folder",
    "Deze overdracht kan niet meer": "This transfer can no longer be used",
    "Deze overdracht is op of verlopen": "This transfer is used up or expired",
    "Deze overdracht is al zo vaak gedownload als toegestaan": (
        "This transfer has been downloaded as often as allowed"
    ),
}

# Antwoorden met een pad of poort erin: alleen het vaste begin of einde (nooit in een bestandsnaam)
_EN_START = (("Passief (", "Passive ("),)
_EN_END = (('" is de huidige map', '" is the current folder'), ('" gemaakt', '" created'))


def english(text: str) -> str:
    """De tekst van een antwoord in het Engels, regel per regel."""
    out = []
    for line in text.split("\n"):
        line = _EN.get(line, line)
        for nl, en in _EN_START:
            if line.startswith(nl):
                line = en + line[len(nl) :]
        for nl, en in _EN_END:
            if line.endswith(nl):
                line = line[: -len(nl)] + en
        out.append(line)
    return "\n".join(out)


# -- de sessie --------------------------------------------------------------------------------


class _Session:
    def __init__(
        self,
        server: _Server,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self.server = server
        self.reader, self.writer = reader, writer
        self.peer = str((writer.get_extra_info("peername") or ("?",))[0])
        self.local = str((writer.get_extra_info("sockname") or ("0.0.0.0",))[0])
        self.tls = False
        self.prot_p = False
        self.login: str | None = None
        self.vfs: Vfs | None = None
        self.cwd = "/"
        self.rename_from: str | None = None
        self.passive: asyncio.Server | None = None
        self.data: asyncio.Future[tuple[asyncio.StreamReader, asyncio.StreamWriter]] | None = None
        # De taal van de antwoorden: die van het platform, na het inloggen die van de gebruiker
        self.en = server.settings.default_locale == "en"

    async def reply(self, code: int, text: str) -> None:
        if self.en:
            text = english(text)
        lines = text.split("\n")
        out = "".join(f"{code}-{line}\r\n" for line in lines[:-1]) + f"{code} {lines[-1]}\r\n"
        self.writer.write(out.encode("utf-8", "replace"))
        await self.writer.drain()

    def path(self, arg: str) -> str:
        arg = arg.strip() or "."
        joined = arg if arg.startswith("/") else posixpath.join(self.cwd, arg)
        return posixpath.normpath(joined) if joined != "/" else "/"

    async def run(self) -> None:
        await self.reply(220, "Platform FTP klaar")
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(self.reader.readline(), IDLE_S)
                except TimeoutError:
                    await self.reply(421, "Te lang niets gedaan")
                    return
                if not raw:
                    return
                if len(raw) > MAX_LINE:
                    await self.reply(500, "Te lang")
                    continue
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                cmd, _, arg = line.partition(" ")
                cmd = cmd.upper()
                handler = getattr(self, f"cmd_{cmd}", None)
                if handler is None:
                    await self.reply(502, "Niet ondersteund")
                    continue
                if self.vfs is None and cmd not in _BEFORE_LOGIN:
                    await self.reply(530, "Log eerst in")
                    continue
                try:
                    if await handler(arg) is False:
                        return
                except VfsError as e:
                    await self.reply(*_vfs_reply(e, self.en))
        except (ConnectionError, ssl.SSLError, asyncio.IncompleteReadError):
            return
        finally:
            await self._close_passive()
            with contextlib.suppress(Exception):
                self.writer.close()

    # -- inloggen en TLS ----------------------------------------------------------------------

    async def cmd_AUTH(self, arg: str) -> None:
        if arg.strip().upper() not in ("TLS", "TLS-C", "SSL"):
            await self.reply(504, "Alleen AUTH TLS")
            return
        if self.tls:
            await self.reply(503, "Al versleuteld")
            return
        await self.reply(234, "TLS aan")
        await self.writer.start_tls(self.server.tls)
        self.tls = True

    async def cmd_PBSZ(self, arg: str) -> None:
        await self.reply(200, "PBSZ=0")

    async def cmd_PROT(self, arg: str) -> None:
        level = arg.strip().upper()
        if level == "P" and self.tls:
            self.prot_p = True
            await self.reply(200, "Data versleuteld")
        elif level == "C" and not self.server.conf.tls_only:
            self.prot_p = False
            await self.reply(200, "Data onversleuteld")
        else:
            await self.reply(536, "Kan niet")

    async def cmd_USER(self, arg: str) -> None:
        if self.server.conf.tls_only and not self.tls:
            await self.reply(530, "Alleen met TLS (FTPS): zet versleuteling aan in je programma")
            return
        self.login, self.vfs = arg.strip(), None
        await self.reply(331, "Wachtwoord (een app-wachtwoord)")

    async def cmd_PASS(self, arg: str) -> None:
        if self.login is None:
            await self.reply(503, "Eerst USER")
            return
        maker = async_sessionmaker(get_engine(self.server.settings), expire_on_commit=False)
        from app import overdracht_nas

        if overdracht_nas.is_login(self.login):
            async with maker() as session:
                t = await overdracht_nas.login(session, self.login, arg, self.peer)
            if t is None:
                log.info("ftp: overdracht %s geweigerd vanaf %s", self.login, self.peer)
                await asyncio.sleep(1)
                await self.reply(530, "Inloggen mislukt")
                return
            self.vfs = overdracht_nas.TransferVfs(self.server.settings, t, self.peer, "ftp")
            log.info("ftp: overdracht %s ingelogd vanaf %s", self.login, self.peer)
            await self.reply(230, "Ingelogd")
            return
        async with maker() as session:
            got = await access.login(session, self.login, arg, self.peer, "ftp")
        if got is None:
            log.info("ftp: inloggen geweigerd voor %s vanaf %s", self.login, self.peer)
            await asyncio.sleep(1)
            await self.reply(530, "Inloggen mislukt")
            return
        user, level = got
        if user.locale in ("nl", "en"):
            self.en = user.locale == "en"
        self.vfs = Vfs(self.server.settings, user.id, level == "write")
        log.info("ftp: %s ingelogd vanaf %s (%s)", user.email, self.peer, level)
        await self.reply(230, "Ingelogd")

    async def cmd_QUIT(self, arg: str) -> bool:
        await self.reply(221, "Tot ziens")
        return False

    async def cmd_NOOP(self, arg: str) -> None:
        await self.reply(200, "OK")

    async def cmd_SYST(self, arg: str) -> None:
        await self.reply(215, "UNIX Type: L8")

    async def cmd_FEAT(self, arg: str) -> None:
        feats = ["AUTH TLS", "PBSZ", "PROT", "EPSV", "MDTM", "MLST type*;size*;modify*;perm*;",
                 "SIZE", "UTF8"]  # fmt: skip
        await self.reply(211, "Extra:\n" + "\n".join(f" {f}" for f in feats) + "\nKlaar")

    async def cmd_OPTS(self, arg: str) -> None:
        await self.reply(200, "OK")

    async def cmd_TYPE(self, arg: str) -> None:
        await self.reply(200, "Type gezet")

    async def cmd_MODE(self, arg: str) -> None:
        await self.reply(200 if arg.strip().upper() == "S" else 504, "Modus")

    async def cmd_STRU(self, arg: str) -> None:
        await self.reply(200 if arg.strip().upper() == "F" else 504, "Structuur")

    # -- mappen -------------------------------------------------------------------------------

    async def cmd_PWD(self, arg: str) -> None:
        await self.reply(257, '"' + self.cwd.replace('"', '""') + '" is de huidige map')

    cmd_XPWD = cmd_PWD

    async def cmd_CWD(self, arg: str) -> None:
        assert self.vfs is not None
        target = self.path(arg)
        entry = await self.vfs.stat(target)
        if not entry.is_dir:
            await self.reply(550, "Geen map")
            return
        self.cwd = target
        await self.reply(250, "OK")

    async def cmd_CDUP(self, arg: str) -> None:
        await self.cmd_CWD("..")

    async def cmd_MKD(self, arg: str) -> None:
        assert self.vfs is not None
        target = self.path(arg)
        await self.vfs.mkdir(target)
        await self.reply(257, '"' + target.replace('"', '""') + '" gemaakt')

    async def cmd_RMD(self, arg: str) -> None:
        assert self.vfs is not None
        await self.vfs.remove(self.path(arg), folder=True)
        await self.reply(250, "Naar de prullenbak")

    async def cmd_DELE(self, arg: str) -> None:
        assert self.vfs is not None
        await self.vfs.remove(self.path(arg), folder=False)
        await self.reply(250, "Naar de prullenbak")

    async def cmd_RNFR(self, arg: str) -> None:
        assert self.vfs is not None
        source = self.path(arg)
        await self.vfs.stat(source)
        self.rename_from = source
        await self.reply(350, "Nu RNTO")

    async def cmd_RNTO(self, arg: str) -> None:
        assert self.vfs is not None
        if self.rename_from is None:
            await self.reply(503, "Eerst RNFR")
            return
        source, self.rename_from = self.rename_from, None
        await self.vfs.rename(source, self.path(arg), overwrite=True)
        await self.reply(250, "Hernoemd")

    async def cmd_SIZE(self, arg: str) -> None:
        assert self.vfs is not None
        entry = await self.vfs.stat(self.path(arg))
        if entry.is_dir:
            await self.reply(550, "Een map")
            return
        await self.reply(213, str(entry.size))

    async def cmd_MDTM(self, arg: str) -> None:
        assert self.vfs is not None
        entry = await self.vfs.stat(self.path(arg))
        await self.reply(213, entry.mtime.astimezone(dt.UTC).strftime("%Y%m%d%H%M%S"))

    async def cmd_MLST(self, arg: str) -> None:
        assert self.vfs is not None
        target = self.path(arg)
        entry = await self.vfs.stat(target)
        shown = Entry(target, entry.is_dir, entry.size, entry.mtime, entry.id)
        await self.reply(250, f"Gegevens\n {_facts(shown, self.vfs.writable)}\nKlaar")

    # -- data ---------------------------------------------------------------------------------

    async def _close_passive(self) -> None:
        if self.passive is not None:
            self.passive.close()
            self.passive = None
        if self.data is not None and self.data.done() and not self.data.cancelled():
            with contextlib.suppress(Exception):
                self.data.result()[1].close()
        self.data = None

    async def _open_passive(self) -> int | None:
        await self._close_passive()
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()

        async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            peer = str((writer.get_extra_info("peername") or ("?",))[0])
            if future.done() or peer != self.peer:
                writer.close()  # alleen de client zelf, één keer
                return
            future.set_result((reader, writer))

        lo, hi = self.server.conf.passive
        for port in self.server.next_ports(lo, hi):
            try:
                self.passive = await asyncio.start_server(accept, self.local, port)
            except OSError:
                continue
            self.data = future
            return port
        return None

    async def cmd_PASV(self, arg: str) -> None:
        port = await self._open_passive()
        if port is None:
            await self.reply(425, "Geen vrije poort")
            return
        ip = self.server.conf.public_ip or self.local
        if ":" in ip:
            await self.reply(522, "Gebruik EPSV")
            return
        h = ip.replace(".", ",")
        await self.reply(227, f"Passief ({h},{port // 256},{port % 256})")

    async def cmd_EPSV(self, arg: str) -> None:
        if arg.strip().upper() == "ALL":
            await self.reply(200, "OK")
            return
        port = await self._open_passive()
        if port is None:
            await self.reply(425, "Geen vrije poort")
            return
        await self.reply(229, f"Passief (|||{port}|)")

    async def cmd_PORT(self, arg: str) -> None:
        await self.reply(502, "Alleen passief (PASV of EPSV)")

    cmd_EPRT = cmd_PORT

    async def _data(self, preface: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        """De dataverbinding: wachten tot de client verbindt, dan 150 (preface), dan pas TLS
        (de client begint de handshake pas na de 150)."""
        if self.data is None:
            await self.reply(425, "Eerst PASV of EPSV")
            return None
        if self.server.conf.tls_only and not self.prot_p:
            await self.reply(521, "Alleen versleuteld: eerst PROT P")
            await self._close_passive()
            return None
        try:
            reader, writer = await asyncio.wait_for(asyncio.shield(self.data), DATA_WAIT_S)
        except TimeoutError:
            await self.reply(425, "Geen dataverbinding")
            await self._close_passive()
            return None
        if self.passive is not None:
            self.passive.close()
            self.passive = None
        await self.reply(150, preface)
        if self.prot_p:
            await writer.start_tls(self.server.tls)
        return reader, writer

    async def _finish(self, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        self.data = None

    async def _listing(self, arg: str, kind: str) -> None:
        assert self.vfs is not None
        # Opties van ls (bv. LIST -la) negeren
        words = [w for w in arg.split() if not w.startswith("-")]
        target = self.path(" ".join(words))
        entry = await self.vfs.stat(target)
        entries = await self.vfs.listdir(target) if entry.is_dir else [entry]
        if kind == "MLSD" and not entry.is_dir:
            await self.reply(501, "Geen map")
            return
        got = await self._data("Lijst komt")
        if got is None:
            return
        _, writer = got
        for e in entries:
            if kind == "NLST":
                line = e.name
            elif kind == "MLSD":
                line = _facts(e, self.vfs.writable)
            else:
                line = _list_line(e, self.vfs.writable)
            writer.write((line + "\r\n").encode("utf-8", "replace"))
        await self._finish(writer)
        await self.reply(226, "Klaar")

    async def cmd_LIST(self, arg: str) -> None:
        await self._listing(arg, "LIST")

    async def cmd_NLST(self, arg: str) -> None:
        await self._listing(arg, "NLST")

    async def cmd_MLSD(self, arg: str) -> None:
        await self._listing(arg, "MLSD")

    async def cmd_RETR(self, arg: str) -> None:
        assert self.vfs is not None
        blob, _ = await self.vfs.content(self.path(arg))
        got = await self._data("Bestand komt")
        if got is None:
            return
        _, writer = got
        f = await anyio.to_thread.run_sync(open, blob, "rb")
        try:
            while chunk := await anyio.to_thread.run_sync(f.read, CHUNK):
                writer.write(chunk)
                await writer.drain()
        except ConnectionError:
            await self.reply(426, "Verbinding verbroken")
            return
        finally:
            f.close()
        await self._finish(writer)
        await self.reply(226, "Klaar")

    async def cmd_STOR(self, arg: str) -> None:
        assert self.vfs is not None
        if not self.vfs.writable:
            await self.reply(550, "Alleen lezen")
            return
        target = self.path(arg)
        got = await self._data("Stuur maar")
        if got is None:
            return
        reader, writer = got
        tmp = self.vfs.new_temp()
        f = await anyio.to_thread.run_sync(open, tmp, "wb")
        try:
            try:
                while chunk := await reader.read(CHUNK):
                    await anyio.to_thread.run_sync(f.write, chunk)
            finally:
                f.close()
            await self._finish(writer)
            await self.vfs.put(target, tmp)
        except VfsError:
            raise
        except (ConnectionError, ssl.SSLError):
            await anyio.Path(tmp).unlink(missing_ok=True)
            await self.reply(426, "Verbinding verbroken")
            return
        await self.reply(226, "Opgeslagen")

    async def cmd_ABOR(self, arg: str) -> None:
        await self._close_passive()
        await self.reply(226, "Afgebroken")


_BEFORE_LOGIN = {"AUTH", "PBSZ", "PROT", "USER", "PASS", "QUIT", "NOOP", "SYST", "FEAT", "OPTS"}


def _vfs_reply(e: VfsError, en: bool = False) -> tuple[int, str]:
    codes = {"no_room": 552, "invalid": 553, "denied": 550}
    # In het Engels: de tekst op code als de fout van de API kwam (de rest via english())
    return codes.get(e.kind, 550), (e.english if en and e.english else str(e) or e.kind)


class _Server:
    def __init__(self, settings: Settings, conf: Conf, tls: ssl.SSLContext) -> None:
        self.settings, self.conf, self.tls = settings, conf, tls
        self._next = 0
        self.sessions: set[asyncio.Task] = set()

    def next_ports(self, lo: int, hi: int) -> list[int]:
        ports = list(range(lo, hi + 1))
        self._next = (self._next + 1) % len(ports)
        return ports[self._next :] + ports[: self._next]

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self.sessions.add(task)
        try:
            await _Session(self, reader, writer).run()
        finally:
            if task is not None:
                self.sessions.discard(task)


async def start(settings: Settings, conf: Conf, host: str = "") -> tuple[asyncio.Server, _Server]:
    tls = await anyio.to_thread.run_sync(tls_context, settings)
    server = _Server(settings, conf, tls)
    listener = await asyncio.start_server(server.handle, host or None, conf.port)
    return listener, server


async def serve(settings: Settings) -> None:
    """De taak van de plugin: luisteren met de instellingen van nu, en opnieuw starten als die
    veranderen. Stopt (geannuleerd) als de plugin uit gaat."""
    listener: asyncio.Server | None = None
    server: _Server | None = None
    current: Conf | None = None
    try:
        while True:
            maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            wanted = conf_of(state)
            if wanted != current:
                if listener is not None:
                    listener.close()
                listener, server = await start(settings, wanted)
                current = wanted
                log.info("ftp: luistert op poort %s", wanted.port)
            await asyncio.sleep(CHECK_S)
    finally:
        if listener is not None:
            listener.close()
        if server is not None:
            for task in list(server.sessions):
                task.cancel()
