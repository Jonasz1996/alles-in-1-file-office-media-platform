"""FTP- en FTPS-client voor Externe opslag (ftplib uit de standaardbibliotheek, in een thread).

FTPS is expliciet (AUTH TLS) met versleutelde data (PROT P). Het certificaat van de server wordt
de eerste keer onthouden (sha256, zoals de sleutel bij SFTP), vóór er een wachtwoord over gaat;
een ander certificaat daarna: code host_key. Gewoon FTP stuurt het wachtwoord onversleuteld: de
web-app zegt dat bij het kiezen.
"""

from __future__ import annotations

import asyncio
import ftplib
import hashlib
import posixpath
import queue
import re
import ssl
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

from app.extern.base import CHUNK, TIMEOUT, Backend, ExternError, RemoteEntry

_MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTHS = {m: i + 1 for i, m in enumerate(_MONTH_NAMES)}
_UNIX = re.compile(
    r"^([\-dlbcps])[\S]{9}\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\w{3})\s+(\d{1,2})\s+"
    r"(\d{1,2}:\d{2}|\d{4})\s(.+)$"
)
_DOS = re.compile(r"^(\d{2})-(\d{2})-(\d{2,4})\s+(\d{1,2}):(\d{2})(AM|PM)?\s+(<DIR>|\d+)\s+(.+)$")


def _err(e: Exception) -> ExternError:
    if isinstance(e, ftplib.error_perm):
        text = str(e)
        if text.startswith("530"):
            return ExternError("auth")
        if text.startswith("550"):
            return ExternError("not_found", text[:3])
        if text.startswith("553"):
            return ExternError("invalid", text[:3])
        if text.startswith("552"):
            return ExternError("no_room", text[:3])
        return ExternError("server", text[:3])
    if isinstance(e, ExternError):
        return e
    if isinstance(e, ssl.SSLError):
        return ExternError("unreachable", "tls")
    if isinstance(e, (OSError, EOFError, ftplib.Error)):
        return ExternError("unreachable", type(e).__name__)
    return ExternError("server", type(e).__name__)


def parse_list_line(line: str, now: datetime | None = None) -> RemoteEntry | None:
    """Eén regel van LIST (unix- of DOS-stijl), of None."""
    now = now or datetime.now(UTC)
    m = _UNIX.match(line)
    if m:
        kind, size, mon, day, when, name = m.groups()
        if kind == "l":
            name = name.split(" -> ", 1)[0]
        month = _MONTHS.get(mon.lower(), 1)
        try:
            if ":" in when:
                hh, mm = (int(x) for x in when.split(":"))
                mtime = datetime(now.year, month, int(day), hh, mm, tzinfo=UTC)
                if mtime > now:
                    mtime = mtime.replace(year=now.year - 1)
            else:
                mtime = datetime(int(when), month, int(day), tzinfo=UTC)
        except ValueError:
            mtime = None
        is_dir = kind == "d"
        return RemoteEntry(name, is_dir, 0 if is_dir else int(size), mtime)
    m = _DOS.match(line)
    if m:
        mo, dd, yy, hh, mi, ampm, size, name = m.groups()
        year = int(yy) + (2000 if len(yy) == 2 and int(yy) < 70 else 1900 if len(yy) == 2 else 0)
        hour = int(hh) % 12 + (12 if ampm == "PM" else 0) if ampm else int(hh)
        try:
            mtime = datetime(year, int(mo), int(dd), hour, int(mi), tzinfo=UTC)
        except ValueError:
            mtime = None
        is_dir = size == "<DIR>"
        return RemoteEntry(name, is_dir, 0 if is_dir else int(size), mtime)
    return None


def _mlsd_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value[:14], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


class _TofuFtpTls(ftplib.FTP_TLS):
    """FTP_TLS die het certificaat van de server controleert tegen een onthouden vingerafdruk."""

    expected: str = ""
    seen: str = ""

    def auth(self):  # type: ignore[override]
        resp = super().auth()
        der = self.sock.getpeercert(binary_form=True) or b""  # type: ignore[union-attr]
        self.seen = hashlib.sha256(der).hexdigest()
        if self.expected and self.expected != self.seen:
            self.close()
            raise ExternError("host_key")
        return resp


class FtpBackend(Backend):
    def __init__(
        self, host: str, port: int, username: str, password: str, tls: bool, host_key: str = ""
    ) -> None:
        self.host, self.port = host, port or 21
        self.username, self.password = username or "anonymous", password
        self.tls = tls
        self.host_key = host_key
        self.seen_host_key = ""
        self._ftp: ftplib.FTP | None = None
        self._lock = asyncio.Lock()
        self._mlsd = True

    async def _run(self, fn, *args):
        async with self._lock:
            try:
                return await asyncio.to_thread(fn, *args)
            except Exception as e:  # noqa: BLE001 - een vaste code
                raise _err(e) from None

    def _connect(self) -> None:
        if self.tls:
            context = ssl.create_default_context()
            # Zelf ondertekend is in een LAN gewoon: we onthouden de vingerafdruk (zie boven)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            c = _TofuFtpTls(context=context, timeout=TIMEOUT)
            c.expected = self.host_key
            c.connect(self.host, self.port)
            c.auth()
            self.seen_host_key = c.seen
            c.login(self.username, self.password, secure=False)
            c.prot_p()
            ftp: ftplib.FTP = c
        else:
            ftp = ftplib.FTP(timeout=TIMEOUT)
            ftp.connect(self.host, self.port)
            ftp.login(self.username, self.password)
        ftp.encoding = "utf-8"
        try:
            ftp.sendcmd("OPTS UTF8 ON")
        except ftplib.Error:
            pass
        ftp.voidcmd("TYPE I")
        self._ftp = ftp

    async def connect(self) -> None:
        await self._run(self._connect)

    async def close(self) -> None:
        ftp, self._ftp = self._ftp, None
        if ftp is not None:
            try:
                await asyncio.to_thread(ftp.quit)
            except Exception:  # noqa: BLE001 - weg is weg
                ftp.close()

    @property
    def ftp(self) -> ftplib.FTP:
        if self._ftp is None:
            raise ExternError("unreachable")
        return self._ftp

    def _list(self, path: str) -> list[RemoteEntry]:
        if self._mlsd:
            try:
                out = []
                for name, facts in self.ftp.mlsd(path, ["type", "size", "modify"]):
                    kind = facts.get("type", "file").lower()
                    if kind in ("cdir", "pdir") or name in (".", ".."):
                        continue
                    is_dir = kind == "dir"
                    size = 0 if is_dir else int(facts.get("size") or 0)
                    out.append(RemoteEntry(name, is_dir, size, _mlsd_time(facts.get("modify"))))
                return out
            except ftplib.error_perm as e:
                if not str(e).startswith(("500", "501", "502", "504")):
                    raise
                self._mlsd = False
        lines: list[str] = []
        self.ftp.cwd(path)
        self.ftp.retrlines("LIST", lines.append)
        out = []
        for line in lines:
            entry = parse_list_line(line)
            if entry and entry.name not in (".", ".."):
                out.append(entry)
        return out

    async def list(self, path: str) -> list[RemoteEntry]:
        return await self._run(self._list, path)

    def _stat(self, path: str) -> RemoteEntry:
        if path == "/":
            return RemoteEntry("/", True, 0, None)
        parent, name = posixpath.split(path)
        for e in self._list(parent or "/"):
            if e.name == name:
                return e
        raise ExternError("not_found")

    async def stat(self, path: str) -> RemoteEntry:
        return await self._run(self._stat, path)

    async def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        q: queue.Queue = queue.Queue(maxsize=8)
        stop = threading.Event()

        class _Stop(Exception):
            pass

        def put(chunk: bytes) -> None:
            if stop.is_set():
                raise _Stop
            q.put(chunk)

        skip = [0]

        def skipping(chunk: bytes) -> None:
            if skip[0]:
                cut = min(skip[0], len(chunk))
                skip[0] -= cut
                chunk = chunk[cut:]
            if chunk:
                put(chunk)

        def worker() -> None:
            try:
                try:
                    self.ftp.retrbinary(f"RETR {path}", put, blocksize=CHUNK, rest=offset or None)
                except ftplib.error_perm as e:
                    # Een server zonder REST: van het begin lezen en overslaan
                    if not offset or not str(e).startswith(("500", "501", "502", "504")):
                        raise
                    skip[0] = offset
                    self.ftp.retrbinary(f"RETR {path}", skipping, blocksize=CHUNK)
                q.put(None)
            except _Stop:
                q.put(None)
            except Exception as e:  # noqa: BLE001 - door naar de lezer
                q.put(e)

        async with self._lock:
            task = asyncio.create_task(asyncio.to_thread(worker))
            try:
                while True:
                    item = await asyncio.to_thread(q.get)
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        raise _err(item)
                    yield item
            finally:
                stop.set()
                while not q.empty():
                    q.get_nowait()
                try:
                    await task
                except Exception:  # noqa: BLE001 - al gemeld
                    pass

    def _write(self, path: str, src: Path) -> None:
        with open(src, "rb") as f:
            self.ftp.storbinary(f"STOR {path}", f, blocksize=CHUNK)

    async def write(self, path: str, src: Path) -> None:
        await self._run(self._write, path, src)

    def _mkdir(self, path: str) -> None:
        try:
            self.ftp.mkd(path)
        except ftplib.error_perm:
            try:
                self._stat(path)
            except ExternError:
                raise
            raise ExternError("exists") from None

    async def mkdir(self, path: str) -> None:
        await self._run(self._mkdir, path)

    def _remove(self, path: str, is_dir: bool) -> None:
        try:
            if is_dir:
                self.ftp.rmd(path)
            else:
                self.ftp.delete(path)
        except ftplib.error_perm as e:
            if is_dir and self._list(path):
                raise ExternError("not_empty") from None
            raise _err(e) from None

    async def remove(self, path: str, is_dir: bool) -> None:
        await self._run(self._remove, path, is_dir)

    def _rename(self, old: str, new: str) -> None:
        try:
            self._stat(new)
        except ExternError as e:
            if e.code != "not_found":
                raise
        else:
            raise ExternError("exists")
        self.ftp.rename(old, new)

    async def rename(self, old: str, new: str) -> None:
        await self._run(self._rename, old, new)
