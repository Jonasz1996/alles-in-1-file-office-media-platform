"""NFS (plugin nas-nfs, docs/nas-protocollen.md): de bestanden van het platform via NFSv3.

Een eigen NFSv3-server in user space, in het API-proces (RFC 1813, ONC RPC RFC 5531, XDR RFC
4506), want de NFS-server van de kernel kan niet in een unprivileged LXC. MOUNT (100005 v3) en
NFS (100003 v3) luisteren op dezelfde TCP-poort, dus zonder portmapper:

    mount -t nfs -o vers=3,proto=tcp,port=2049,mountport=2049,mountproto=tcp,nolock \\
        <server>:/<e-mailadres> /mnt/platform

NFS kent geen wachtwoorden. Toegang gaat per **client**: de instelling "Clients" van de plugin
koppelt een IP-adres of subnet aan een platformgebruiker (`192.168.10.0/24 jonas@example.be`).
Die client mag dan de export `/<e-mailadres>` koppelen (of `/` als er voor dat adres maar één
gebruiker is), met het recht uit NAS-toegang (lezen, of lezen en schrijven). Andere clients krijgen
niets.

Een file handle is het id van de node (16 bytes) plus dat van de gebruiker (16 bytes). Schrijven
gaat naar een tijdelijk bestand per handle (de oude inhoud eerst erin); COMMIT, of een paar
seconden niets, zet het neer (vervangen = de oude inhoud wordt een versie). Verwijderen gaat naar
de prullenbak. Symlinks, hard links en apparaten bestaan niet (NOTSUPP).
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import shutil
import struct
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import anyio.to_thread
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.models import User
from app.nas import access, shares
from app.nas.vfs import Entry, IdVfs, VfsError
from app.routers import files

log = logging.getLogger("app.nas.nfs")

PLUGIN = "nas-nfs"
DEFAULT_PORT = 2049
CHECK_S = 5.0
FLUSH_IDLE_S = 3.0
MAX_RECORD = 2 * 1024 * 1024
RTMAX = 1024 * 1024
MOUNT_PROG, NFS_PROG = 100005, 100003
# Bug 6 van 6/12 (Proxmox): de portmapper (rpcbind, poort 111, TCP en UDP) zodat showmount, de
# opslag-wizard van Proxmox en een gewone `mount -t nfs server:/export` (die eerst NFSv4 probeert
# en dan via de portmapper NFSv3 vindt) zonder extra opties werken; en NLM (lockd) dat elk slot
# toestaat, zodat koppelen zonder `nolock` werkt (vzdump, qemu en Proxmox zetten sloten).
PMAP_PROG, NLM_PROG = 100000, 100021
DEFAULT_PMAP_PORT = 111
FSID = 0x504C4154  # "PLAT"
VERF = b"platform"  # schrijfverifier: verandert niet zolang het proces draait
BOOT = struct.pack(">Q", int(time.time()))

# nfsstat3
OK, PERM, NOENT, IO, ACCES, EXIST, NOTDIR, ISDIR, INVAL = 0, 1, 2, 5, 13, 17, 20, 21, 22
NOSPC, ROFS, NAMETOOLONG, NOTEMPTY, STALE = 28, 30, 63, 66, 70
BADHANDLE, NOTSUPP, SERVERFAULT = 10001, 10004, 10006
_VFS_STATUS = {
    "not_found": NOENT,
    "exists": EXIST,
    "not_dir": NOTDIR,
    "is_dir": ISDIR,
    "not_empty": NOTEMPTY,
    "denied": ACCES,
    "no_room": NOSPC,
    "invalid": INVAL,
}
# Hoeveel "geen attributen" (een uint32 0) een fout per procedure nog meekrijgt: post_op_attr = 1,
# wcc_data = 2 (pre en post), RENAME twee keer wcc_data, LINK post_op_attr + wcc_data
_FAIL_TAIL = {1: 0, 2: 2, 3: 1, 4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 2, 11: 2, 12: 2, 13: 2,
              14: 4, 15: 3, 16: 1, 17: 1, 18: 1, 19: 1, 20: 1, 21: 2}  # fmt: skip
ACCESS_READ, ACCESS_LOOKUP, ACCESS_MODIFY, ACCESS_EXTEND, ACCESS_DELETE, ACCESS_EXECUTE = (
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20)  # fmt: skip


class NfsError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class Garbage(Exception):
    pass


# -- XDR -------------------------------------------------------------------------------------


class Reader:
    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 0

    def _take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise Garbage
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def u32(self) -> int:
        return struct.unpack(">I", self._take(4))[0]

    def u64(self) -> int:
        return struct.unpack(">Q", self._take(8))[0]

    def opaque(self, limit: int = MAX_RECORD) -> bytes:
        n = self.u32()
        if n > limit:
            raise Garbage
        out = self._take(n)
        self._take((4 - n % 4) % 4)
        return out

    def fixed(self, n: int) -> bytes:
        out = self._take(n)
        self._take((4 - n % 4) % 4)
        return out

    def string(self, limit: int = 1024) -> str:
        return self.opaque(limit).decode("utf-8", "surrogateescape")

    def boolean(self) -> bool:
        return self.u32() != 0

    def rest(self) -> bytes:
        return self.data[self.pos :]


class Writer:
    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def u32(self, v: int) -> Writer:
        self.parts.append(struct.pack(">I", v & 0xFFFFFFFF))
        return self

    def u64(self, v: int) -> Writer:
        self.parts.append(struct.pack(">Q", v & 0xFFFFFFFFFFFFFFFF))
        return self

    def opaque(self, b: bytes) -> Writer:
        self.u32(len(b))
        self.parts.append(b + b"\0" * ((4 - len(b) % 4) % 4))
        return self

    def fixed(self, b: bytes) -> Writer:
        self.parts.append(b + b"\0" * ((4 - len(b) % 4) % 4))
        return self

    def string(self, s: str) -> Writer:
        return self.opaque(s.encode("utf-8", "surrogateescape"))

    def raw(self, b: bytes) -> Writer:
        self.parts.append(b)
        return self

    def bytes(self) -> bytes:
        return b"".join(self.parts)


# -- toegang ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Client:
    net: ipaddress.IPv4Network | ipaddress.IPv6Network
    login: str


def pmap_port_of(state: dict) -> int:
    """De poort van de portmapper (standaard 111; 0 = uit)."""
    raw = plugins.options_of(state, PLUGIN).get("portmapper")
    try:
        port = int(DEFAULT_PMAP_PORT if raw in (None, "") else raw)
    except (TypeError, ValueError):
        return DEFAULT_PMAP_PORT
    return port if 0 <= port <= 65535 else DEFAULT_PMAP_PORT


def address_of(state: dict) -> str:
    """Het IPv4-adres dat de portmapper meldt (de VIP of het IP van de server); leeg = het adres
    waarop de vraag binnenkwam."""
    raw = str(plugins.options_of(state, PLUGIN).get("address") or "").strip()
    try:
        return str(ipaddress.IPv4Address(raw)) if raw else ""
    except ValueError:
        return ""


def clients_of(state: dict) -> list[Client]:
    """De regels "IP-of-subnet e-mailadres" uit de instelling clients."""
    text = str(plugins.options_of(state, PLUGIN).get("clients") or "")
    out: list[Client] = []
    for line in text.replace(",", "\n").replace(";", "\n").splitlines():
        words = line.split()
        if len(words) != 2:
            continue
        with contextlib.suppress(ValueError):
            out.append(Client(ipaddress.ip_network(words[0], strict=False), words[1].lower()))
    return out


def port_of(state: dict) -> int:
    try:
        port = int(plugins.options_of(state, PLUGIN).get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


def _allowed(clients: list[Client], ip: str, login: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    login = login.lower()
    return any(c.login == login and addr in c.net for c in clients)


# -- attributen ------------------------------------------------------------------------------


def _fileid(node_id: uuid.UUID) -> int:
    return node_id.int & 0x7FFFFFFFFFFFFFFF


def fattr(w: Writer, e: Entry, writable: bool, size: int | None = None, mtime: float | None = None):
    is_dir = e.is_dir
    mode = (0o755 if writable else 0o555) if is_dir else (0o644 if writable else 0o444)
    n = e.size if size is None else size
    seconds = int(e.mtime.timestamp()) if mtime is None else int(mtime)
    w.u32(2 if is_dir else 1).u32(mode).u32(2 if is_dir else 1).u32(1000).u32(1000)
    w.u64(n).u64(n).u32(0).u32(0).u64(FSID).u64(_fileid(e.id))
    for _ in range(3):  # atime, mtime, ctime
        w.u32(seconds).u32(0)


@dataclass
class Pending:
    """Wat er via WRITE binnenkomt voor één bestand, tot het neergezet wordt."""

    tmp: Path
    fd: int
    size: int
    touched: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# -- de server -------------------------------------------------------------------------------


class Server:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.clients: list[Client] = []
        self.pending: dict[tuple[uuid.UUID, uuid.UUID], Pending] = {}
        self._flusher: asyncio.Task | None = None
        self._maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        # user-id → (e-mail, recht, tot wanneer geldig)
        self._users: dict[uuid.UUID, tuple[str, access.Level, float]] = {}
        # Wat de portmapper meldt: de poort van NFS en van zichzelf op de host, en het adres
        # waarop clients het platform bereiken (achter Docker ziet de app alleen zijn eigen IP)
        self.port = DEFAULT_PORT
        self.pmap_port = DEFAULT_PMAP_PORT
        self.address = ""
        self._pmap_tcp: asyncio.Server | None = None
        self._pmap_udp: asyncio.DatagramTransport | None = None

    async def _user(self, user_id: uuid.UUID) -> tuple[str, access.Level]:
        hit = self._users.get(user_id)
        if hit is not None and hit[2] > time.monotonic():
            return hit[0], hit[1]
        async with self._maker() as session:
            user = await session.get(User, user_id)
            if user is None or user.disabled_at is not None or user.role == "guest":
                level: access.Level = "off"
                email = ""
            else:
                level = access.level(await access.load(session), user.id, "nfs")
                email = user.email
        self._users[user_id] = (email, level, time.monotonic() + CHECK_S)
        return email, level

    # -- RPC ----------------------------------------------------------------------------------

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = str((writer.get_extra_info("peername") or ("?",))[0])
        local = str((writer.get_extra_info("sockname") or ("",))[0])
        try:
            while True:
                record = b""
                while True:
                    header = struct.unpack(">I", await reader.readexactly(4))[0]
                    size = header & 0x7FFFFFFF
                    if len(record) + size > MAX_RECORD:
                        return
                    record += await reader.readexactly(size)
                    if header & 0x80000000:
                        break
                reply = await self.call(record, peer, local)
                if reply is not None:
                    writer.write(struct.pack(">I", 0x80000000 | len(reply)) + reply)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            return
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    async def call(
        self, record: bytes, peer: str, local: str = "", udp: bool = False
    ) -> bytes | None:
        r = Reader(record)
        try:
            xid, mtype = r.u32(), r.u32()
            if mtype != 0:
                return None
            rpcvers, prog, vers, proc = r.u32(), r.u32(), r.u32(), r.u32()
            r.u32()  # cred flavor
            r.opaque(400)
            r.u32()  # verf flavor
            r.opaque(400)
        except Garbage:
            return None
        head = Writer().u32(xid).u32(1)  # REPLY
        if rpcvers != 2:
            return head.u32(1).u32(0).u32(2).u32(2).bytes()  # MSG_DENIED, RPC_MISMATCH
        head.u32(0).u32(0).opaque(b"")  # MSG_ACCEPTED, verf AUTH_NONE
        if prog == PMAP_PROG:
            if vers not in (2, 3, 4):
                return head.u32(2).u32(2).u32(4).bytes()  # PROG_MISMATCH 2..4
            try:
                body = self.portmap(vers, proc, r, local)
            except Garbage:
                return head.u32(4).bytes()
            if body is None:
                return head.u32(3).bytes()  # PROC_UNAVAIL
            return head.u32(0).raw(body).bytes()
        if udp:  # over UDP alleen de portmapper
            return head.u32(1).bytes()
        if prog == NLM_PROG:
            if vers not in (1, 3, 4):
                return head.u32(2).u32(1).u32(4).bytes()  # PROG_MISMATCH 1..4
            try:
                body = self.nlm(proc, r)
            except Garbage:
                return head.u32(4).bytes()
            if body is None:
                return head.u32(3).bytes()
            return head.u32(0).raw(body).bytes()
        if prog not in (MOUNT_PROG, NFS_PROG):
            return head.u32(1).bytes()  # PROG_UNAVAIL
        if vers != 3:
            return head.u32(2).u32(3).u32(3).bytes()  # PROG_MISMATCH 3..3
        table = self.MOUNT if prog == MOUNT_PROG else self.NFS
        name = table.get(proc)
        if name is None:
            return head.u32(3).bytes()  # PROC_UNAVAIL
        body = Writer()
        try:
            await getattr(self, name)(r, body, peer)
        except Garbage:
            return head.u32(4).bytes()  # GARBAGE_ARGS
        except NfsError as e:
            body = Writer().u32(e.status)
            for _ in range(_FAIL_TAIL.get(proc, 0) if prog == NFS_PROG else 0):
                body.u32(0)
        except Exception:
            log.exception("nfs: fout in %s", name)
            body = Writer().u32(SERVERFAULT)
            for _ in range(_FAIL_TAIL.get(proc, 0) if prog == NFS_PROG else 0):
                body.u32(0)
        return head.u32(0).raw(body.bytes()).bytes()  # SUCCESS

    # -- portmapper en NLM (bug 6 van 6/12) -----------------------------------------------------

    def portmap(self, vers: int, proc: int, r: Reader, local: str) -> bytes | None:
        """PMAP v2 (GETPORT, DUMP) en RPCBIND v3/v4 (GETADDR, DUMP): MOUNT, NFS v3 en NLM op de
        TCP-poort van NFS; UDP en NFSv4 bestaan niet (poort 0, lege adres)."""
        port = self.port
        local = self.address or local
        served = {(MOUNT_PROG, 3), (NFS_PROG, 3), (NLM_PROG, 1), (NLM_PROG, 3), (NLM_PROG, 4)}
        served |= {(PMAP_PROG, 2), (PMAP_PROG, 3), (PMAP_PROG, 4)}
        if proc == 0:  # NULL
            return b""
        if proc in (1, 2):  # SET, UNSET: niemand registreert hier
            return Writer().u32(0).bytes()
        if vers == 2 and proc == 3:  # GETPORT(prog, vers, prot, port)
            prog, pvers, prot = r.u32(), r.u32(), r.u32()
            r.u32()
            if prog == PMAP_PROG:
                return Writer().u32(self.pmap_port).bytes()
            return Writer().u32(port if (prog, pvers) in served and prot == 6 else 0).bytes()
        if vers == 2 and proc == 4:  # DUMP
            w = Writer()
            for prog, pvers in sorted(served):
                p = self.pmap_port if prog == PMAP_PROG else port
                w.u32(1).u32(prog).u32(pvers).u32(6).u32(p)
            return w.u32(0).bytes()
        if vers in (3, 4) and proc == 3:  # GETADDR(rpcb)
            prog, pvers = r.u32(), r.u32()
            netid = r.string(64)
            r.string(256)
            r.string(256)
            ok = netid == "tcp" and ((prog, pvers) in served) and local and ":" not in local
            if not ok:
                return Writer().string("").bytes()
            p = self.pmap_port if prog == PMAP_PROG else port
            return Writer().string(f"{local}.{p >> 8}.{p & 0xFF}").bytes()
        if vers in (3, 4) and proc == 4:  # DUMP: rpcblist
            w = Writer()
            if local and ":" not in local:
                for prog, pvers in sorted(served):
                    p = self.pmap_port if prog == PMAP_PROG else port
                    w.u32(1).u32(prog).u32(pvers).string("tcp")
                    w.string(f"{local}.{p >> 8}.{p & 0xFF}").string("platform")
            return w.u32(0).bytes()
        return None

    def nlm(self, proc: int, r: Reader) -> bytes | None:
        """NLM: elk slot is toegestaan (het platform zet zelf neer bij COMMIT; één schrijver per
        bestand is de gewone praktijk). Het antwoord is het koekje terug + granted (0)."""
        if proc == 0:
            return b""
        if proc in (1, 2, 3, 4, 5):  # TEST, LOCK, CANCEL, UNLOCK, GRANTED
            cookie = r.opaque(1024)
            return Writer().opaque(cookie).u32(0).bytes()
        if proc in (20, 21):  # SHARE, UNSHARE
            cookie = r.opaque(1024)
            return Writer().opaque(cookie).u32(0).u32(0).bytes()
        if proc in (6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 23):  # _MSG/_RES en FREE_ALL: geen antwoord
            return b""
        return None

    MOUNT = {0: "m_null", 1: "m_mnt", 2: "m_dump", 3: "m_umnt", 4: "m_umntall", 5: "m_export"}
    NFS = {0: "n_null", 1: "n_getattr", 2: "n_setattr", 3: "n_lookup", 4: "n_access",
           5: "n_notsupp", 6: "n_read", 7: "n_write", 8: "n_create", 9: "n_mkdir",
           10: "n_notsupp", 11: "n_notsupp", 12: "n_remove", 13: "n_rmdir", 14: "n_rename",
           15: "n_notsupp", 16: "n_readdir", 17: "n_readdirplus", 18: "n_fsstat",
           19: "n_fsinfo", 20: "n_pathconf", 21: "n_commit"}  # fmt: skip

    # -- MOUNT --------------------------------------------------------------------------------

    async def m_null(self, r: Reader, w: Writer, peer: str) -> None:
        return

    async def _share(self, path: str, peer: str) -> tuple[uuid.UUID, User] | None:
        """Een share (plugin nas-shares) met deze naam: de map en de gebruiker van deze client
        die erbij mag (NFS-recht en de map zien), of None."""
        if not shares.active() or "/" in path or "@" in path:
            return None
        logins = sorted({c.login for c in self.clients if _allowed(self.clients, peer, c.login)})
        async with self._maker() as session:
            found = shares.by_name(await shares.load(session), path)
            if found is None or not shares.usable(found, peer):
                return None
            node_id = uuid.UUID(found["node_id"])
            value = await access.load(session)
            for login in logins:
                user = await session.scalar(
                    select(User).where(func.lower(User.email) == login.lower())
                )
                if user is None or user.disabled_at is not None:
                    continue
                level = access.level(value, user.id, "nfs")
                # Alleen lezen: NFS kan dat niet per share afdwingen, dus alleen voor wie via NFS
                # sowieso alleen mag lezen
                if level == "off" or (found.get("read_only") and level == "write"):
                    continue
                try:
                    await files.get_tree_access(session, user, node_id, "read")
                except HTTPException:
                    continue
                return node_id, user
        return None

    async def _transfer(self, path: str, peer: str):
        """Een overdracht met deze login (/o-xxxxxx), als dit IP-adres hem mag koppelen."""
        from app import overdracht_nas

        if not overdracht_nas.is_login(path):
            return None
        async with self._maker() as session:
            t = await overdracht_nas.by_login(session, path)
        return t if t is not None and overdracht_nas.nfs_allowed(t, peer) else None

    async def m_mnt(self, r: Reader, w: Writer, peer: str) -> None:
        path = r.string(1024).strip("/")
        transfer = await self._transfer(path, peer) if path else None
        if transfer is not None:
            log.info("nfs: %s koppelt overdracht /%s", peer, path)
            w.u32(OK).opaque(transfer.folder_id.bytes + transfer.id.bytes)
            w.u32(1).u32(1)
            return
        share = await self._share(path, peer) if path else None
        if share is not None:
            node_id, owner = share
            log.info("nfs: %s koppelt share /%s als %s", peer, path, owner.email)
            w.u32(OK).opaque(node_id.bytes + owner.id.bytes)
            w.u32(1).u32(1)
            return
        if shares.only_shares():  # plugin nas-shares, "Alleen shares": niet de hele boom
            log.info("nfs: koppelen van /%s geweigerd voor %s (alleen shares)", path, peer)
            w.u32(ACCES)
            return
        if path.lower() == "platform":  # /platform = / (bug 6 van 6/12)
            path = ""
        if not path:  # "/" = de enige gebruiker van deze client
            mine = {c.login for c in self.clients if _allowed(self.clients, peer, c.login)}
            path = mine.pop() if len(mine) == 1 else ""
        async with self._maker() as session:
            user = await session.scalar(select(User).where(func.lower(User.email) == path.lower()))
            level = access.level(await access.load(session), user.id, "nfs") if user else "off"
        if (
            user is None
            or user.root_id is None
            or user.disabled_at is not None
            or level == "off"
            or not _allowed(self.clients, peer, user.email)
        ):
            log.info("nfs: koppelen van /%s geweigerd voor %s", path, peer)
            w.u32(ACCES)
            return
        log.info("nfs: %s koppelt /%s (%s)", peer, user.email, level)
        w.u32(OK).opaque(user.root_id.bytes + user.id.bytes)
        w.u32(1).u32(1)  # auth_flavors: [AUTH_UNIX]

    async def m_dump(self, r: Reader, w: Writer, peer: str) -> None:
        w.u32(0)

    async def m_umnt(self, r: Reader, w: Writer, peer: str) -> None:
        r.string(1024)

    async def m_umntall(self, r: Reader, w: Writer, peer: str) -> None:
        return

    async def m_export(self, r: Reader, w: Writer, peer: str) -> None:
        logins = {c.login for c in self.clients if _allowed(self.clients, peer, c.login)}
        if shares.active() and logins:
            async with self._maker() as session:
                names = [str(s["name"]) for s in await shares.load(session)]
            for name in sorted(names):
                if await self._share(name, peer) is not None:
                    w.u32(1).string("/" + name).u32(0)
        if shares.only_shares():
            w.u32(0)
            return
        for login in sorted(logins):
            w.u32(1).string("/" + login).u32(0)
        if len(logins) == 1:  # een eenvoudig pad voor Proxmox en co: /platform
            w.u32(1).string("/platform").u32(0)
        w.u32(0)

    # -- handles ------------------------------------------------------------------------------

    async def _vfs(self, r: Reader, peer: str) -> tuple[IdVfs, uuid.UUID, uuid.UUID]:
        fh = r.opaque(64)
        if len(fh) != 32:
            raise NfsError(BADHANDLE)
        node_id, user_id = uuid.UUID(bytes=fh[:16]), uuid.UUID(bytes=fh[16:])
        email, level = await self._user(user_id)
        if not email:
            # Geen gebruiker: misschien een overdracht (handle = bestand + overdracht-id)
            vfs = await self._transfer_vfs(user_id, peer)
            if vfs is not None:
                return vfs, node_id, user_id
        if level == "off" or not _allowed(self.clients, peer, email):
            raise NfsError(ACCES)
        return IdVfs(self.settings, user_id, level == "write"), node_id, user_id

    async def _transfer_vfs(self, transfer_id: uuid.UUID, peer: str) -> IdVfs | None:
        from app import overdracht_nas
        from app.models import Transfer

        if not overdracht_nas.active():
            return None
        async with self._maker() as session:
            t = await session.get(Transfer, transfer_id)
        if t is None or not overdracht_nas.nfs_allowed(t, peer):
            return None
        return overdracht_nas.TransferIdVfs(self.settings, t, peer, "nfs")

    @staticmethod
    def _fh(w: Writer, node_id: uuid.UUID, user_id: uuid.UUID) -> None:
        w.opaque(node_id.bytes + user_id.bytes)

    async def _do(self, coro):
        try:
            return await coro
        except VfsError as e:
            raise NfsError(_VFS_STATUS.get(e.kind, IO)) from None

    async def _attr(self, vfs: IdVfs, node_id: uuid.UUID, user_id: uuid.UUID) -> Entry:
        return await self._do(vfs.entry(node_id))

    def _post(self, w: Writer, e: Entry | None, vfs: IdVfs, user_id: uuid.UUID) -> None:
        if e is None:
            w.u32(0)
            return
        w.u32(1)
        p = self.pending.get((user_id, e.id))
        if p is not None:
            fattr(w, e, vfs.writable, size=p.size, mtime=time.time())
        else:
            fattr(w, e, vfs.writable)

    async def _post_of(self, w: Writer, vfs: IdVfs, node_id: uuid.UUID, user_id: uuid.UUID):
        try:
            e = await vfs.entry(node_id)
        except VfsError:
            e = None
        self._post(w, e, vfs, user_id)

    def _write_ok(self, vfs: IdVfs) -> None:
        if not vfs.writable:
            raise NfsError(ROFS)

    # -- NFS ----------------------------------------------------------------------------------

    async def n_null(self, r: Reader, w: Writer, peer: str) -> None:
        return

    async def n_notsupp(self, r: Reader, w: Writer, peer: str) -> None:
        raise NfsError(NOTSUPP)

    async def n_getattr(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        e = await self._attr(vfs, node_id, user_id)
        w.u32(OK)
        p = self.pending.get((user_id, node_id))
        fattr(w, e, vfs.writable, size=p.size if p else None, mtime=time.time() if p else None)

    async def n_setattr(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        # sattr3: mode, uid, gid, size, atime, mtime (alleen size doet iets)
        for _ in range(3):
            if r.boolean():
                r.u32()
        size = r.u64() if r.boolean() else None
        for _ in range(2):
            how = r.u32()
            if how == 2:  # SET_TO_CLIENT_TIME
                r.u32()
                r.u32()
        if r.boolean():  # guard
            r.u32()
            r.u32()
        e = await self._attr(vfs, node_id, user_id)
        if size is not None:
            self._write_ok(vfs)
            if e.is_dir:
                raise NfsError(ISDIR)
            p = await self._pending(vfs, e, user_id, keep=size > 0)
            async with p.lock:
                await anyio.to_thread.run_sync(os.ftruncate, p.fd, size)
                p.size, p.touched = size, time.monotonic()
        w.u32(OK).u32(0)
        self._post(w, e, vfs, user_id)

    async def n_lookup(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, dir_id, user_id = await self._vfs(r, peer)
        name = r.string(255)
        e = await self._do(vfs.lookup(dir_id, name))
        w.u32(OK)
        self._fh(w, e.id, user_id)
        self._post(w, e, vfs, user_id)
        await self._post_of(w, vfs, dir_id, user_id)

    async def n_access(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        wanted = r.u32()
        e = await self._attr(vfs, node_id, user_id)
        allowed = ACCESS_READ | ACCESS_LOOKUP | ACCESS_EXECUTE
        if vfs.writable:
            allowed |= ACCESS_MODIFY | ACCESS_EXTEND | ACCESS_DELETE
        w.u32(OK)
        self._post(w, e, vfs, user_id)
        w.u32(wanted & allowed)

    async def n_read(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        offset, count = r.u64(), min(r.u32(), RTMAX)
        e = await self._attr(vfs, node_id, user_id)
        if e.is_dir:
            raise NfsError(ISDIR)
        p = self.pending.get((user_id, node_id))
        if p is not None:
            async with p.lock:
                data = await anyio.to_thread.run_sync(os.pread, p.fd, count, offset)
            size = p.size
        else:
            blob, size = await self._do(vfs.content_of(node_id))
            data = await anyio.to_thread.run_sync(_pread, blob, count, offset)
        w.u32(OK)
        self._post(w, e, vfs, user_id)
        w.u32(len(data)).u32(1 if offset + len(data) >= size else 0).opaque(data)

    async def _pending(self, vfs: IdVfs, e: Entry, user_id: uuid.UUID, keep: bool) -> Pending:
        key = (user_id, e.id)
        p = self.pending.get(key)
        if p is not None:
            return p
        tmp = vfs.new_temp()
        if keep and e.size:
            blob, _ = await self._do(vfs.content_of(e.id))
            await anyio.to_thread.run_sync(shutil.copyfile, blob, tmp)
        fd = await anyio.to_thread.run_sync(os.open, str(tmp), os.O_RDWR)
        size = os.fstat(fd).st_size
        p = self.pending.setdefault(key, Pending(tmp, fd, size))
        if p.fd != fd:  # tegelijk aangemaakt: de andere wint
            os.close(fd)
            await anyio.Path(tmp).unlink(missing_ok=True)
        return p

    async def n_write(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        offset, count, stable = r.u64(), r.u32(), r.u32()
        data = r.opaque(RTMAX)[:count]
        self._write_ok(vfs)
        e = await self._attr(vfs, node_id, user_id)
        if e.is_dir:
            raise NfsError(ISDIR)
        p = await self._pending(vfs, e, user_id, keep=True)
        async with p.lock:
            await anyio.to_thread.run_sync(os.pwrite, p.fd, data, offset)
            if stable:  # DATA_SYNC of FILE_SYNC: op schijf voor we ja zeggen
                await anyio.to_thread.run_sync(os.fsync, p.fd)
            p.size = max(p.size, offset + len(data))
            p.touched = time.monotonic()
        w.u32(OK).u32(0)
        self._post(w, e, vfs, user_id)
        w.u32(len(data)).u32(stable).fixed(VERF)

    async def flush(self, key: tuple[uuid.UUID, uuid.UUID]) -> None:
        p = self.pending.get(key)
        if p is None:
            return
        async with p.lock:
            if self.pending.get(key) is not p:
                return
            del self.pending[key]
            os.close(p.fd)
        user_id, node_id = key
        _, level = await self._user(user_id)
        vfs = IdVfs(self.settings, user_id, level == "write")
        try:
            await vfs.replace(node_id, p.tmp)
        except VfsError as e:
            log.warning("nfs: neerzetten van %s mislukt: %s", node_id, e)
            raise NfsError(_VFS_STATUS.get(e.kind, IO)) from None

    async def n_commit(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        r.u64()
        r.u32()
        await self.flush((user_id, node_id))
        w.u32(OK).u32(0)
        await self._post_of(w, vfs, node_id, user_id)
        w.fixed(VERF)

    async def flusher(self) -> None:
        """Zet neer wat een tijdje geen WRITE meer kreeg (een client die geen COMMIT stuurt)."""
        while True:
            await asyncio.sleep(1.0)
            now = time.monotonic()
            for key, p in list(self.pending.items()):
                if now - p.touched >= FLUSH_IDLE_S and not p.lock.locked():
                    with contextlib.suppress(NfsError):
                        await self.flush(key)

    async def n_create(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, dir_id, user_id = await self._vfs(r, peer)
        name = r.string(255)
        how = r.u32()
        if how in (0, 1):  # UNCHECKED, GUARDED: sattr3 volgt
            for _ in range(3):
                if r.boolean():
                    r.u32()
            size = r.u64() if r.boolean() else None
            for _ in range(2):
                if r.u32() == 2:
                    r.u32()
                    r.u32()
        else:  # EXCLUSIVE: createverf3
            r.fixed(8)
            size = None
        self._write_ok(vfs)
        e = await self._do(vfs.create_in(dir_id, name, exclusive=how == 1))
        if size == 0 and e.size:
            p = await self._pending(vfs, e, user_id, keep=False)
            p.touched = time.monotonic()
        w.u32(OK).u32(1)
        self._fh(w, e.id, user_id)
        self._post(w, e, vfs, user_id)
        w.u32(0)
        await self._post_of(w, vfs, dir_id, user_id)

    async def n_mkdir(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, dir_id, user_id = await self._vfs(r, peer)
        name = r.string(255)
        self._write_ok(vfs)
        e = await self._do(vfs.mkdir_in(dir_id, name))
        w.u32(OK).u32(1)
        self._fh(w, e.id, user_id)
        self._post(w, e, vfs, user_id)
        w.u32(0)
        await self._post_of(w, vfs, dir_id, user_id)

    async def _remove(self, r: Reader, w: Writer, peer: str, folder: bool) -> None:
        vfs, dir_id, user_id = await self._vfs(r, peer)
        name = r.string(255)
        self._write_ok(vfs)
        with contextlib.suppress(VfsError):
            gone = await vfs.lookup(dir_id, name)
            p = self.pending.pop((user_id, gone.id), None)
            if p is not None:
                os.close(p.fd)
                await anyio.Path(p.tmp).unlink(missing_ok=True)
        await self._do(vfs.remove_in(dir_id, name, folder=folder))
        w.u32(OK).u32(0)
        await self._post_of(w, vfs, dir_id, user_id)

    async def n_remove(self, r: Reader, w: Writer, peer: str) -> None:
        await self._remove(r, w, peer, folder=False)

    async def n_rmdir(self, r: Reader, w: Writer, peer: str) -> None:
        await self._remove(r, w, peer, folder=True)

    async def n_rename(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, from_dir, user_id = await self._vfs(r, peer)
        name = r.string(255)
        vfs2, to_dir, user2 = await self._vfs(r, peer)
        new_name = r.string(255)
        if user2 != user_id:
            raise NfsError(INVAL)
        self._write_ok(vfs)
        with contextlib.suppress(VfsError):
            moving = await vfs.lookup(from_dir, name)
            await self.flush((user_id, moving.id))
        await self._do(vfs.rename_in(from_dir, name, to_dir, new_name))
        w.u32(OK).u32(0)
        await self._post_of(w, vfs, from_dir, user_id)
        w.u32(0)
        await self._post_of(w, vfs, to_dir, user_id)

    async def _readdir(self, r: Reader, w: Writer, peer: str, plus: bool) -> None:
        vfs, dir_id, user_id = await self._vfs(r, peer)
        cookie = r.u64()
        r.fixed(8)  # cookieverf
        if plus:
            r.u32()  # dircount
        maxcount = r.u32()
        here = await self._attr(vfs, dir_id, user_id)
        if not here.is_dir:
            raise NfsError(NOTDIR)
        entries = await self._do(vfs.children(dir_id))
        listing: list[tuple[str, Entry]] = [(".", here)]
        try:
            parent = await vfs.lookup(dir_id, "..")
        except VfsError:
            parent = here
        listing.append(("..", parent))
        listing += [(e.name, e) for e in entries]
        w.u32(OK)
        self._post(w, here, vfs, user_id)
        w.fixed(BOOT)
        budget = max(512, maxcount) - 200
        used = 0
        eof = True
        for i in range(cookie, len(listing)):
            name, e = listing[i]
            item = Writer().u32(1).u64(_fileid(e.id)).string(name).u64(i + 1)
            if plus:
                self._post(item, e, vfs, user_id)
                item.u32(1)
                self._fh(item, e.id, user_id)
            chunk = item.bytes()
            if used + len(chunk) > budget:
                eof = False
                break
            w.raw(chunk)
            used += len(chunk)
        w.u32(0).u32(1 if eof else 0)

    async def n_readdir(self, r: Reader, w: Writer, peer: str) -> None:
        await self._readdir(r, w, peer, plus=False)

    async def n_readdirplus(self, r: Reader, w: Writer, peer: str) -> None:
        await self._readdir(r, w, peer, plus=True)

    async def n_fsstat(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        e = await self._attr(vfs, node_id, user_id)
        stat = await anyio.to_thread.run_sync(shutil.disk_usage, self.settings.data_dir)
        w.u32(OK)
        self._post(w, e, vfs, user_id)
        w.u64(stat.total).u64(stat.free).u64(stat.free)
        w.u64(1 << 30).u64(1 << 30).u64(1 << 30).u32(0)

    async def n_fsinfo(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        e = await self._attr(vfs, node_id, user_id)
        w.u32(OK)
        self._post(w, e, vfs, user_id)
        w.u32(RTMAX).u32(RTMAX).u32(4096)  # rtmax, rtpref, rtmult
        w.u32(RTMAX).u32(RTMAX).u32(4096)  # wtmax, wtpref, wtmult
        w.u32(64 * 1024)  # dtpref
        w.u64(1 << 46)  # maxfilesize
        w.u32(1).u32(0)  # time_delta
        w.u32(0x0008)  # FSF3_HOMOGENEOUS

    async def n_pathconf(self, r: Reader, w: Writer, peer: str) -> None:
        vfs, node_id, user_id = await self._vfs(r, peer)
        e = await self._attr(vfs, node_id, user_id)
        w.u32(OK)
        self._post(w, e, vfs, user_id)
        # linkmax, name_max, no_trunc, chown_restricted, case_insensitive, case_preserving
        w.u32(1).u32(255).u32(1).u32(1).u32(1).u32(1)

    async def close(self) -> None:
        for key in list(self.pending):
            with contextlib.suppress(Exception):
                await self.flush(key)


def _pread(path: Path, count: int, offset: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(count)


class _PortmapUdp(asyncio.DatagramProtocol):
    """De portmapper over UDP (rpcinfo en showmount vragen vaak eerst zo)."""

    def __init__(self, server: Server) -> None:
        self.server = server
        self.transport: asyncio.DatagramTransport | None = None
        self.tasks: set[asyncio.Task] = set()

    def connection_made(self, transport) -> None:  # type: ignore[override]
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
        task = asyncio.create_task(self._answer(data, addr))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _answer(self, data: bytes, addr) -> None:
        reply = await self.server.call(data, str(addr[0]), "", udp=True)
        if reply is not None and self.transport is not None:
            self.transport.sendto(reply, addr)


async def start(
    settings: Settings,
    port: int,
    clients: list[Client],
    host: str = "",
    pmap_port: int = 0,
    address: str = "",
):
    """NFS (met MOUNT en NLM) op port; met pmap_port ook de portmapper op TCP en UDP. Lukt die
    poort niet (al bezet), dan draait NFS zonder portmapper verder (met de mount-opties)."""
    server = Server(settings)
    server.clients = clients
    server.port = port
    server.pmap_port = pmap_port or DEFAULT_PMAP_PORT
    server.address = address
    listener = await asyncio.start_server(server.handle, host or None, port)
    server._flusher = asyncio.create_task(server.flusher(), name="nfs-neerzetten")
    if pmap_port:
        try:
            server._pmap_tcp = await asyncio.start_server(server.handle, host or None, pmap_port)
            loop = asyncio.get_running_loop()
            server._pmap_udp, _ = await loop.create_datagram_endpoint(
                lambda: _PortmapUdp(server), local_addr=(host or "0.0.0.0", pmap_port)
            )
        except OSError as exc:
            log.warning("nfs: portmapper op poort %s lukt niet (%s); NFS werkt alleen met "
                        "port= en mountport= in de mount-opties", pmap_port, exc)  # fmt: skip
    return listener, server


async def stop(listener: asyncio.Server, server: Server) -> None:
    listener.close()
    if server._pmap_tcp is not None:
        server._pmap_tcp.close()
    if server._pmap_udp is not None:
        server._pmap_udp.close()
    if server._flusher is not None:
        server._flusher.cancel()
    await server.close()


async def serve(settings: Settings) -> None:
    """De taak van de plugin: luisteren op de poort uit de instellingen (MOUNT en NFS samen),
    de clients bijwerken, en opnieuw starten als de poort verandert."""
    listener: asyncio.Server | None = None
    server: Server | None = None
    port = 0
    current: tuple[int, str] = (0, "")
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    try:
        while True:
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            wanted, clients = port_of(state), clients_of(state)
            extra = (pmap_port_of(state), address_of(state))
            if (wanted, extra) != (port, current):
                if listener is not None and server is not None:
                    await stop(listener, server)
                listener, server = await start(
                    settings, wanted, clients, pmap_port=extra[0], address=extra[1]
                )
                port, current = wanted, extra
                log.info("nfs: luistert op poort %s", port)
            elif server is not None:
                server.clients = clients
            await asyncio.sleep(CHECK_S)
    finally:
        if listener is not None and server is not None:
            with contextlib.suppress(Exception):
                await stop(listener, server)
