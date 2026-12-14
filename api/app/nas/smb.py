"""SMB (plugin nas-smb, docs/nas-protocollen.md): de bestanden van het platform als Windows-share.

Een eigen SMB2-server in het API-proces (MS-SMB2, dialect 2.1), zonder Samba en zonder FUSE: niets
extra in de LXC, alleen poort 445. Windows 10/11, macOS en Linux (`mount -t cifs`) spreken 2.1.
Ondertekenen is verplicht (HMAC-SHA256), zoals Windows 11 vraagt; versleutelen (SMB 3) niet: de
poort is alleen voor het LAN.

Inloggen (bug 5 van 6/12): NTLMv2 met het e-mailadres, de naam (zoals "Jonas") of het deel vóór
de @, en het **gewone wachtwoord** of een **app-wachtwoord**. Het gewone wachtwoord werkt nadat je
één keer op de website aanmeldt met SMB aan (haak `password_verified`: de NT-hash, gebonden aan je
huidige wachtwoord; na een nieuw wachtwoord eerst weer aanmelden).
Vroeger: NTLMv2 met het e-mailadres en een **app-wachtwoord**. SMB stuurt het wachtwoord niet
mee, dus de server bewaart bij het maken van een app-wachtwoord ook de NT-hash (haak
`app_password_created`, alleen als deze plugin aan staat; setting `nas_smb`). Een app-wachtwoord
van vóór het aanzetten werkt dus niet voor SMB: maak een nieuw. Het recht (lezen, of lezen en
schrijven) komt uit NAS-toegang.

Eén share: `\\\\<server>\\platform` (elke naam behalve IPC$ werkt) = de eigen bestanden. Schrijven
gaat naar een tijdelijk bestand en staat in Bestanden bij CLOSE (overschrijven = oude inhoud als
versie); verwijderen gaat naar de prullenbak. Geen named streams, geen oplocks; CHANGE_NOTIFY
blijft hangen tot de client hem annuleert (geen meldingen).

Printen (plugin printserver, haak `smb_printer`): een printer met SMB aan is een print-share met
zijn naam. Wat erin geschreven wordt, gaat bij CLOSE als opdracht naar CUPS. Wie alleen mag
printen (geen NAS-toegang), logt in met het recht "print": geen bestanden, alleen printers.
"""

from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import hashlib
import hmac
import logging
import os
import shutil
import struct
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import anyio.to_thread
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import plugins
from app.config import Settings
from app.db import get_engine
from app.models import AppPassword, Setting, User
from app.nas import access, ntlm
from app.nas.shares import only_shares as shares_only
from app.nas.vfs import Entry, IdVfs, VfsError
from app.nc.auth import dav_limiter
from app.security import password_print

log = logging.getLogger("app.nas.smb")

PLUGIN = "nas-smb"
KEY = "nas_smb"
DEFAULT_PORT = 445
CHECK_S = 5.0
DIALECT = 0x0210
MAX_IO = 1024 * 1024
MAX_FRAME = MAX_IO + 64 * 1024
SERVER_GUID = uuid.uuid5(uuid.NAMESPACE_DNS, "platform-smb").bytes_le
STARTED = time.time()
ALL_ONES = 0xFFFFFFFFFFFFFFFF

# Commando's
(NEGOTIATE, SESSION_SETUP, LOGOFF, TREE_CONNECT, TREE_DISCONNECT, CREATE, CLOSE, FLUSH, READ,
 WRITE, LOCK, IOCTL, CANCEL, ECHO, QUERY_DIRECTORY, CHANGE_NOTIFY, QUERY_INFO, SET_INFO,
 OPLOCK_BREAK) = range(19)  # fmt: skip

# Header-vlaggen
TO_REDIR, ASYNC, RELATED, SIGNED = 0x1, 0x2, 0x4, 0x8

# NTSTATUS
OK = 0
PENDING = 0x00000103
NOTIFY_CLEANUP = 0x0000010B
BUFFER_OVERFLOW = 0x80000005
NO_MORE_FILES = 0x80000006
INVALID_INFO_CLASS = 0xC0000003
INFO_LENGTH_MISMATCH = 0xC0000004
INVALID_PARAMETER = 0xC000000D
NO_SUCH_FILE = 0xC000000F
INVALID_DEVICE_REQUEST = 0xC0000010
END_OF_FILE = 0xC0000011
MORE_PROCESSING = 0xC0000016
ACCESS_DENIED = 0xC0000022
OBJECT_NAME_INVALID = 0xC0000033
OBJECT_NAME_NOT_FOUND = 0xC0000034
OBJECT_NAME_COLLISION = 0xC0000035
OBJECT_PATH_NOT_FOUND = 0xC000003A
LOGON_FAILURE = 0xC000006D
DISK_FULL = 0xC000007F
FILE_IS_A_DIRECTORY = 0xC00000BA
NOT_SUPPORTED = 0xC00000BB
BAD_NETWORK_NAME = 0xC00000CC
DIRECTORY_NOT_EMPTY = 0xC0000101
NOT_A_DIRECTORY = 0xC0000103
CANCELLED = 0xC0000120
FILE_CLOSED = 0xC0000128
FS_DRIVER_REQUIRED = 0xC000019C
USER_SESSION_DELETED = 0xC0000203
NETWORK_NAME_DELETED = 0xC00000C9

_VFS_STATUS = {
    "not_found": OBJECT_NAME_NOT_FOUND,
    "exists": OBJECT_NAME_COLLISION,
    "not_dir": NOT_A_DIRECTORY,
    "is_dir": FILE_IS_A_DIRECTORY,
    "not_empty": DIRECTORY_NOT_EMPTY,
    "denied": ACCESS_DENIED,
    "no_room": DISK_FULL,
    "invalid": OBJECT_NAME_INVALID,
}

# Toegang (DesiredAccess) die schrijven betekent
WRITE_DATA, APPEND_DATA, DELETE = 0x2, 0x4, 0x10000
GENERIC_ALL, GENERIC_WRITE = 0x10000000, 0x40000000
_WRITES = WRITE_DATA | APPEND_DATA | DELETE | GENERIC_ALL | GENERIC_WRITE
FULL_ACCESS, READ_ACCESS = 0x001F01FF, 0x001200A9
MAXIMUM_ALLOWED = 0x02000000

# CREATE
SUPERSEDE, OPEN, CREATE_NEW, OPEN_IF, OVERWRITE, OVERWRITE_IF = range(6)
DIRECTORY_FILE, NON_DIRECTORY_FILE, DELETE_ON_CLOSE = 0x1, 0x40, 0x1000

# Bestandsattributen
ATTR_READONLY, ATTR_DIRECTORY, ATTR_ARCHIVE = 0x1, 0x10, 0x20


class SmbError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(hex(status))
        self.status = status


def _filetime(when: datetime | float) -> int:
    t = when.timestamp() if isinstance(when, datetime) else when
    return int((t + 11644473600) * 10_000_000)


def _fileid(node_id: uuid.UUID) -> int:
    return node_id.int & 0x7FFFFFFFFFFFFFFF


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-le", "surrogatepass")


def _pad8(data: bytes) -> bytes:
    return data + b"\0" * ((8 - len(data) % 8) % 8)


def port_of(state: dict) -> int:
    try:
        port = int(plugins.options_of(state, PLUGIN).get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


# -- NT-hashes van app-wachtwoorden ---------------------------------------------------------------


async def remember(session: AsyncSession, user: User, row: AppPassword, secret: str) -> None:
    """Haak app_password_created: de NT-hash van een nieuw app-wachtwoord bewaren."""
    stored = await session.get(Setting, KEY, populate_existing=True)
    value = dict(stored.value) if stored is not None and isinstance(stored.value, dict) else {}
    hashes = dict(value.get("hashes") or {})
    hashes[str(row.id)] = ntlm.nt_hash(secret).hex()
    value["hashes"] = hashes
    if stored is None:
        session.add(Setting(key=KEY, value=value))
    else:
        stored.value = value
    await session.commit()


async def remember_account(session: AsyncSession, user: User, password: str) -> None:
    """Haak password_verified: de NT-hash van het gewone wachtwoord, gebonden aan de huidige
    wachtwoordhash (een nieuw wachtwoord of een reset maakt hem ongeldig). Alleen schrijven als
    er iets verandert."""
    nt = ntlm.nt_hash(password).hex()
    pw = password_print(user.password_hash)
    stored = await session.get(Setting, KEY, populate_existing=True)
    value = dict(stored.value) if stored is not None and isinstance(stored.value, dict) else {}
    accounts = dict(value.get("accounts") or {})
    if accounts.get(str(user.id)) == {"nt": nt, "pw": pw}:
        return
    accounts[str(user.id)] = {"nt": nt, "pw": pw}
    value["accounts"] = accounts
    if stored is None:
        session.add(Setting(key=KEY, value=value))
    else:
        stored.value = value
    await session.commit()


async def _hashes_of(session: AsyncSession, user: User) -> list[bytes]:
    stored = await session.get(Setting, KEY)
    value = (stored.value or {}) if stored is not None else {}
    hashes = value.get("hashes", {})
    rows = await session.scalars(select(AppPassword.id).where(AppPassword.user_id == user.id))
    out = [bytes.fromhex(hashes[str(i)]) for i in rows if str(i) in hashes]
    account = (value.get("accounts") or {}).get(str(user.id))
    if (
        isinstance(account, dict)
        and account.get("nt")
        and account.get("pw") == password_print(user.password_hash)
    ):
        out.append(bytes.fromhex(account["nt"]))
    return out


async def _find_user(session: AsyncSession, name: str, domain: str) -> User | None:
    """Het e-mailadres, de naam (display name, zoals "Jonas") of het deel vóór de @; een naam of
    deel dat bij meer dan één account past, telt niet."""
    name = name.strip()
    if "\\" in name:
        name = name.split("\\", 1)[1]
    if not name:
        return None
    candidates = [name] + ([f"{name}@{domain}"] if domain and "@" not in name else [])
    for login in candidates:
        user = await session.scalar(select(User).where(func.lower(User.email) == login.lower()))
        if user is not None:
            return user
    if "@" in name:
        return None
    by_name = list(
        await session.scalars(
            select(User).where(func.lower(User.display_name) == name.lower()).limit(2)
        )
    )
    if len(by_name) == 1:
        return by_name[0]
    by_local = list(
        await session.scalars(
            select(User)
            .where(func.lower(User.email).like(f"{_like(name.lower())}@%", escape="\\"))
            .limit(2)
        )
    )
    return by_local[0] if len(by_local) == 1 else None


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# -- toestand -----------------------------------------------------------------------------------


@dataclass
class Pending:
    tmp: Path
    fd: int
    size: int


@dataclass
class SmbSession:
    id: int
    challenge: ntlm.Challenge | None = None
    token: ntlm.Token | None = None
    user_id: uuid.UUID | None = None
    key: bytes | None = None
    level: str = "off"
    checked: float = 0.0
    trees: dict[int, str] = field(default_factory=dict)  # tree-id → "disk" of "ipc"
    # Ingelogd met de login van een overdracht (app/overdracht_nas.py): alleen die map, lezen
    transfer: Any = None


@dataclass
class Spool:
    """Een print-opdracht die binnenkomt (print-share, plugin printserver)."""

    path: Path
    fd: int
    printer: str
    title: str
    size: int = 0


def _print_hook() -> Any:
    """De haak smb_printer van de plugin printserver, of None als die uit staat."""
    found = plugins.hooks(plugins.current(), "smb_printer")
    return found[0][1] if found else None


@dataclass
class Handle:
    fid: int
    session_id: int
    tree_id: int
    entry: Entry
    parent_id: uuid.UUID | None
    writable: bool
    delete_on_close: bool = False
    dirty: bool = False
    blob: tuple[Path, int] | None = None
    listing: list[tuple[str, Entry]] | None = None
    pos: int = 0
    notifies: list[int] = field(default_factory=list)
    spool: Spool | None = None


@dataclass
class Message:
    data: bytes  # dit bericht (tot NextCommand)
    command: int
    flags: int
    message_id: int
    tree_id: int
    session_id: int
    credit_charge: int
    credit_request: int
    async_id: int = 0

    @classmethod
    def parse(cls, data: bytes) -> Message:
        if len(data) < 64 or data[:4] != b"\xfeSMB":
            raise SmbError(INVALID_PARAMETER)
        (credit_charge, _, command, credit_request, flags, _, message_id) = struct.unpack_from(
            "<HIHHIIQ", data, 6
        )
        if flags & ASYNC:
            async_id = struct.unpack_from("<Q", data, 32)[0]
            tree_id = 0
        else:
            async_id = 0
            tree_id = struct.unpack_from("<I", data, 36)[0]
        session_id = struct.unpack_from("<Q", data, 40)[0]
        return cls(data, command, flags, message_id, tree_id, session_id, credit_charge,
                   credit_request, async_id)  # fmt: skip

    @property
    def body(self) -> bytes:
        return self.data[64:]


def _header(m: Message, status: int, credits: int, *, async_id: int = 0) -> bytearray:
    flags = TO_REDIR | (m.flags & RELATED)
    h = bytearray(64)
    h[0:4] = b"\xfeSMB"
    struct.pack_into("<HHIHHIIQ", h, 4, 64, m.credit_charge, status, m.command, credits, flags,
                     0, m.message_id)  # fmt: skip
    if async_id:
        struct.pack_into("<I", h, 16, flags | ASYNC)
        struct.pack_into("<Q", h, 32, async_id)
    else:
        struct.pack_into("<II", h, 32, 0xFEFF, m.tree_id)
    struct.pack_into("<Q", h, 40, m.session_id)
    return h


def _error_body() -> bytes:
    return struct.pack("<HBBI", 9, 0, 0, 0) + b"\0"


def _sign(key: bytes, msg: bytearray) -> None:
    struct.pack_into("<I", msg, 16, struct.unpack_from("<I", msg, 16)[0] | SIGNED)
    msg[48:64] = b"\0" * 16
    msg[48:64] = hmac.new(key, bytes(msg), hashlib.sha256).digest()[:16]


def _signature_ok(key: bytes, data: bytes) -> bool:
    msg = bytearray(data)
    got = bytes(msg[48:64])
    msg[48:64] = b"\0" * 16
    return hmac.compare_digest(hmac.new(key, bytes(msg), hashlib.sha256).digest()[:16], got)


# -- informatieklassen ----------------------------------------------------------------------------


def _attrs(e: Entry, writable: bool) -> int:
    if e.is_dir:
        return ATTR_DIRECTORY
    return ATTR_ARCHIVE | (0 if writable else ATTR_READONLY)


def _alloc(size: int) -> int:
    return (size + 4095) // 4096 * 4096


def _times(e: Entry, mtime: float | None = None) -> bytes:
    t = _filetime(mtime if mtime is not None else e.mtime)
    return struct.pack("<QQQQ", t, t, t, t)


def dir_entry(cls: int, name: str, e: Entry, size: int, attrs: int) -> bytes | None:
    """Eén ingang van QUERY_DIRECTORY zonder NextEntryOffset (die zet de lus)."""
    raw = _utf16(name)
    common = _times(e) + struct.pack("<QQI", size, _alloc(size), attrs)
    if cls == 1:  # FileDirectoryInformation
        return struct.pack("<II", 0, 0) + common + struct.pack("<I", len(raw)) + raw
    if cls == 2:  # FileFullDirectoryInformation
        return struct.pack("<II", 0, 0) + common + struct.pack("<II", len(raw), 0) + raw
    if cls == 3:  # FileBothDirectoryInformation
        return (struct.pack("<II", 0, 0) + common + struct.pack("<IIBB", len(raw), 0, 0, 0)
                + b"\0" * 24 + raw)  # fmt: skip
    if cls == 37:  # FileIdBothDirectoryInformation
        return (struct.pack("<II", 0, 0) + common + struct.pack("<IIBB", len(raw), 0, 0, 0)
                + b"\0" * 24 + struct.pack("<HQ", 0, _fileid(e.id)) + raw)  # fmt: skip
    if cls == 38:  # FileIdFullDirectoryInformation
        return (struct.pack("<II", 0, 0) + common + struct.pack("<IIIQ", len(raw), 0, 0,
                _fileid(e.id)) + raw)  # fmt: skip
    if cls == 12:  # FileNamesInformation
        return struct.pack("<III", 0, 0, len(raw)) + raw
    return None


def _pattern(raw: str) -> str:
    # DOS-jokers van Windows: < = *, > = ?, " = .
    return raw.replace("<", "*").replace(">", "?").replace('"', ".") or "*"


def _matches(pattern: str, name: str) -> bool:
    if pattern in ("*", "*.*"):
        return True
    return fnmatch.fnmatchcase(name.casefold(), pattern.casefold())


def security_descriptor(is_dir: bool, writable: bool) -> bytes:
    """Een eenvoudige descriptor: eigenaar en groep Everyone, één ACE voor Everyone."""
    everyone = bytes([1, 1, 0, 0, 0, 0, 0, 1]) + struct.pack("<I", 0)
    mask = FULL_ACCESS if writable else READ_ACCESS
    ace = struct.pack("<BBHI", 0, 3 if is_dir else 0, 8 + len(everyone), mask) + everyone
    acl = struct.pack("<BBHHH", 2, 0, 8 + len(ace), 1, 0) + ace
    head = 20
    owner_at = head
    group_at = owner_at + len(everyone)
    dacl_at = group_at + len(everyone)
    return (struct.pack("<BBHIIII", 1, 0, 0x8004, owner_at, group_at, 0, dacl_at)
            + everyone + everyone + acl)  # fmt: skip


# -- de verbinding --------------------------------------------------------------------------------


class Connection:
    def __init__(self, server: Server, writer: asyncio.StreamWriter, peer: str) -> None:
        self.server = server
        self.settings = server.settings
        self.writer = writer
        self.peer = peer
        self.sessions: dict[int, SmbSession] = {}
        self.handles: dict[int, Handle] = {}
        self.pending: dict[uuid.UUID, Pending] = {}
        self.notifies: dict[int, tuple[Message, int]] = {}  # async-id → (bericht, fid)
        self._ids = iter(range(1, 1 << 62))
        self.negotiated = False
        self.write_lock = asyncio.Lock()

    def next_id(self) -> int:
        return next(self._ids)

    # -- frames -----------------------------------------------------------------------------

    async def send(self, parts: list[tuple[bytearray, SmbSession | None]]) -> None:
        """Eén of meer antwoorden (een compound) in één frame, elk ondertekend."""
        out = []
        for i, (msg, sess) in enumerate(parts):
            last = i == len(parts) - 1
            if not last:
                msg += b"\0" * ((8 - len(msg) % 8) % 8)
                struct.pack_into("<I", msg, 20, len(msg))
            if sess is not None and sess.key is not None:
                _sign(sess.key, msg)
            out.append(bytes(msg))
        frame = b"".join(out)
        async with self.write_lock:
            self.writer.write(struct.pack(">I", len(frame)) + frame)
            await self.writer.drain()

    async def frame(self, data: bytes) -> None:
        if data[:4] == b"\xffSMB":  # SMB1-NEGOTIATE: antwoord met SMB2 en dialect 2.???
            if data[4] == 0x72 and b"SMB 2." in data:
                fake = Message(b"\xfeSMB" + b"\0" * 60, NEGOTIATE, 0, 0, 0, 0, 0, 1)
                body = self._negotiate_body(0x02FF)
                await self.send([(_header(fake, OK, 1) + body, None)])
            return
        replies: list[tuple[bytearray, SmbSession | None]] = []
        pos = 0
        prev: dict[str, Any] = {"session": 0, "tree": 0, "fid": None, "status": OK}
        while True:
            if len(data) - pos < 64:
                return
            next_cmd = struct.unpack_from("<I", data, pos + 20)[0]
            end = pos + next_cmd if next_cmd else len(data)
            if end > len(data) or (next_cmd and next_cmd < 64):
                return
            m = Message.parse(data[pos:end])
            if m.flags & RELATED:
                if m.session_id == ALL_ONES:
                    m.session_id = prev["session"]
                if m.tree_id == 0xFFFFFFFF:
                    m.tree_id = prev["tree"]
            reply = await self.one(m, prev)
            if reply is not None:
                replies.append(reply)
            prev["session"], prev["tree"] = m.session_id, m.tree_id
            if not next_cmd:
                break
            pos = end
        if replies:
            await self.send(replies)

    async def one(self, m: Message, prev: dict) -> tuple[bytearray, SmbSession | None] | None:
        """Eén bericht: (antwoord, sessie om mee te ondertekenen), of None (CANCEL)."""
        sess = self.sessions.get(m.session_id)
        credits = max(1, min(max(m.credit_request, m.credit_charge, 1), 512))
        if m.command == CANCEL:
            await self.cancel(m)
            return None
        try:
            if m.command not in (NEGOTIATE, SESSION_SETUP, ECHO):
                if sess is None or sess.key is None:
                    raise SmbError(USER_SESSION_DELETED)
            if sess is not None and sess.key is not None and m.command != NEGOTIATE:
                if not (m.flags & SIGNED) or not _signature_ok(sess.key, m.data):
                    if m.command != SESSION_SETUP:
                        raise SmbError(ACCESS_DENIED)
            if m.flags & RELATED and prev["status"] != OK and prev["fid"] is None:
                raise SmbError(prev["status"])
            status, body, sign_with = await self.dispatch(m, sess, prev)
        except SmbError as e:
            status, body, sign_with = e.status, _error_body(), sess
            if m.command == CREATE:
                prev["fid"] = None
        except VfsError as e:
            status, body, sign_with = _VFS_STATUS.get(e.kind, ACCESS_DENIED), _error_body(), sess
        except Exception:
            log.exception("smb: fout in commando %s", m.command)
            status, body, sign_with = 0xC0000001, _error_body(), sess  # UNSUCCESSFUL
        prev["status"] = status
        if body is None:  # al apart verstuurd (CHANGE_NOTIFY)
            return None
        if sign_with is not None and sign_with.key is None:
            sign_with = None
        return _header(m, status, credits) + body, sign_with

    async def dispatch(self, m: Message, sess: SmbSession | None, prev: dict):
        c = m.command
        if c == NEGOTIATE:
            return OK, self.negotiate(m), None
        if c == SESSION_SETUP:
            return await self.session_setup(m, sess)
        if c == ECHO:
            return OK, struct.pack("<HH", 4, 0), sess
        assert sess is not None
        if c == LOGOFF:
            await self.close_session(sess)
            return OK, struct.pack("<HH", 4, 0), sess
        if c == TREE_CONNECT:
            return OK, await self.tree_connect(m, sess), sess
        if m.tree_id not in sess.trees:
            raise SmbError(NETWORK_NAME_DELETED)
        if c == TREE_DISCONNECT:
            for h in [h for h in self.handles.values() if h.tree_id == m.tree_id]:
                await self.close_handle(h)
            sess.trees.pop(m.tree_id, None)
            return OK, struct.pack("<HH", 4, 0), sess
        if c == CREATE:
            body, fid = await self.create(m, sess)
            prev["fid"] = fid
            return OK, body, sess
        if c == IOCTL:
            return await self.ioctl(m, sess, prev)
        handlers = {
            CLOSE: self.close, FLUSH: self.flush_cmd, READ: self.read, WRITE: self.write,
            LOCK: self.lock, QUERY_DIRECTORY: self.query_directory,
            CHANGE_NOTIFY: self.change_notify, QUERY_INFO: self.query_info,
            SET_INFO: self.set_info,
        }  # fmt: skip
        handler = handlers.get(c)
        if handler is None:
            raise SmbError(NOT_SUPPORTED)
        out = await handler(m, sess, prev)
        if isinstance(out, tuple):
            return out[0], out[1], sess
        return OK, out, sess

    # -- NEGOTIATE en inloggen --------------------------------------------------------------

    def _negotiate_body(self, dialect: int) -> bytes:
        token = ntlm.neg_token_init()
        now = _filetime(time.time())
        return struct.pack(
            "<HHHH16sIIIIQQHHI", 65, 0x3, dialect, 0, SERVER_GUID, 0x4, MAX_IO, MAX_IO, MAX_IO,
            now, 0, 128, len(token), 0,
        ) + token  # fmt: skip

    def negotiate(self, m: Message) -> bytes:
        count = struct.unpack_from("<H", m.body, 2)[0]
        dialects = struct.unpack_from(f"<{count}H", m.body, 36)
        if DIALECT not in dialects and 0x02FF not in dialects:
            raise SmbError(NOT_SUPPORTED)
        self.negotiated = True
        return self._negotiate_body(DIALECT)

    async def session_setup(self, m: Message, sess: SmbSession | None):
        _, _, _, _, _, offset, length, _ = struct.unpack_from("<HBBIIHHQ", m.body, 0)
        blob = m.data[offset : offset + length]
        try:
            token = ntlm.unwrap(blob)
        except ValueError:
            raise SmbError(LOGON_FAILURE) from None
        msg_type = struct.unpack_from("<I", token.ntlm, 8)[0] if len(token.ntlm) >= 12 else 0
        if msg_type == 1:
            if sess is None or sess.key is not None:
                sess = SmbSession(self.next_id())
                self.sessions[sess.id] = sess
            m.session_id = sess.id
            try:
                sess.challenge = ntlm.challenge(token.ntlm)
            except (ValueError, struct.error):
                raise SmbError(LOGON_FAILURE) from None
            sess.token = token
            out = sess.challenge.message
            if token.spnego:
                out = ntlm.neg_token_resp(1, out)
            body = struct.pack("<HHHH", 9, 0, 72, len(out)) + out
            return MORE_PROCESSING, body, None
        if msg_type != 3 or sess is None or sess.challenge is None:
            raise SmbError(LOGON_FAILURE)
        try:
            auth = ntlm.parse_authenticate(token.ntlm)
        except (ValueError, struct.error):
            raise SmbError(LOGON_FAILURE) from None
        found = await self.server.login(auth, sess.challenge.server_challenge, self.peer)
        if found is None:
            self.sessions.pop(sess.id, None)
            raise SmbError(LOGON_FAILURE)
        user_id, level, key, transfer = found
        sess.user_id, sess.level, sess.key, sess.checked = user_id, level, key, time.monotonic()
        sess.transfer = transfer
        out = b""
        if sess.token is not None and sess.token.spnego:
            mic = None
            if sess.token.mech_types is not None:
                mic = ntlm.Signer(key, auth.flags).mic(sess.token.mech_types)
            out = ntlm.neg_token_resp(0, None, mic)
        sess.challenge = None
        log.info("smb: %s ingelogd vanaf %s (%s)", auth.user, self.peer, level)
        return OK, struct.pack("<HHHH", 9, 0, 72, len(out)) + out, sess

    async def refresh(self, sess: SmbSession) -> None:
        if time.monotonic() - sess.checked < CHECK_S or sess.user_id is None:
            return
        if sess.transfer is not None:  # een overdracht: TransferIdVfs controleert elke keer
            return
        sess.level = await self.server.level_of(sess.user_id)
        sess.checked = time.monotonic()

    async def vfs(self, sess: SmbSession, tree_id: int | None = None) -> IdVfs:
        await self.refresh(sess)
        if sess.level in ("off", "print") or sess.user_id is None:
            raise SmbError(ACCESS_DENIED)
        if sess.transfer is not None:
            from app.overdracht_nas import TransferIdVfs

            return TransferIdVfs(self.settings, sess.transfer, self.peer, "smb")
        tree = sess.trees.get(tree_id) if tree_id is not None else None
        root = None
        writable = sess.level == "write"
        if tree and tree.startswith(("share:", "share-ro:")):
            kind, _, raw = tree.partition(":")
            root = uuid.UUID(raw)
            writable = writable and kind == "share"  # share met "alleen lezen"
        return IdVfs(self.settings, sess.user_id, writable, root)

    async def tree_connect(self, m: Message, sess: SmbSession) -> bytes:
        _, _, offset, length = struct.unpack_from("<HHHH", m.body, 0)
        path = m.data[offset : offset + length].decode("utf-16-le", "replace")
        share = path.rstrip("\\").rsplit("\\", 1)[-1]
        tree_id = self.next_id() & 0xFFFFFFF
        if share.upper() == "IPC$":
            sess.trees[tree_id] = "ipc"
            kind, access_mask = 2, READ_ACCESS
        else:
            if not share or sess.user_id is None:
                raise SmbError(BAD_NETWORK_NAME)
            writable = sess.level == "write"
            printer = None
            if sess.transfer is None:
                # Een printer (plugin printserver): een print-share met de naam van de printer
                printer = await self.server.printer(sess.user_id, share)
            if printer is not None:
                sess.trees[tree_id] = f"print:{printer}"
                m.tree_id = tree_id
                return struct.pack("<HBBIII", 16, 3, 0, 0x30, 0, FULL_ACCESS)
            if sess.level == "print":
                raise SmbError(BAD_NETWORK_NAME)
            if sess.transfer is not None:
                # Een overdracht: elke naam geeft zijn map, alleen lezen
                sess.trees[tree_id] = "transfer"
                writable = False
            else:
                # Een share (plugin nas-shares): die map als "\\"; anders de hele eigen boom,
                # behalve met de optie "Alleen shares"
                found = await self.server.share_root(sess.user_id, share, self.peer)
                if found is not None:
                    root, read_only = found
                    sess.trees[tree_id] = f"share-ro:{root}" if read_only else f"share:{root}"
                    writable = writable and not read_only
                elif shares_only():
                    raise SmbError(BAD_NETWORK_NAME)
                else:
                    sess.trees[tree_id] = "disk"
            kind, access_mask = 1, FULL_ACCESS if writable else READ_ACCESS
        m.tree_id = tree_id
        return struct.pack("<HBBIII", 16, kind, 0, 0x30, 0, access_mask)

    # -- handles ----------------------------------------------------------------------------

    def handle_of(self, raw: bytes, prev: dict) -> Handle:
        persistent, volatile = struct.unpack("<QQ", raw)
        if persistent == ALL_ONES and volatile == ALL_ONES:
            if prev.get("fid") is None:
                raise SmbError(FILE_CLOSED)
            volatile = prev["fid"]
        h = self.handles.get(volatile)
        if h is None:
            raise SmbError(FILE_CLOSED)
        return h

    @staticmethod
    def _fid_bytes(fid: int) -> bytes:
        return struct.pack("<QQ", fid, fid)

    def size_of(self, h: Handle) -> int:
        if h.spool is not None:
            return h.spool.size
        p = self.pending.get(h.entry.id)
        return p.size if p is not None else h.entry.size

    async def _resolve(self, vfs: IdVfs, parts: list[str]) -> tuple[Entry | None, Entry, str]:
        """(het doel of None, de map erboven, de laatste naam). Geen map erboven = fout."""
        here = await vfs.root()
        if not parts:
            return here, here, ""
        for name in parts[:-1]:
            try:
                here = await vfs.lookup(here.id, name)
            except VfsError:
                raise SmbError(OBJECT_PATH_NOT_FOUND) from None
            if not here.is_dir:
                raise SmbError(OBJECT_PATH_NOT_FOUND)
        try:
            target: Entry | None = await vfs.lookup(here.id, parts[-1])
        except VfsError as e:
            if e.kind != "not_found":
                raise
            target = None
        return target, here, parts[-1]

    @staticmethod
    def _parts(raw: str) -> list[str]:
        parts = [p for p in raw.replace("/", "\\").split("\\") if p]
        for p in parts:
            if ":" in p:
                stream = p.split(":", 1)[1]
                if stream not in ("", "$DATA", ":$DATA"):
                    raise SmbError(OBJECT_NAME_NOT_FOUND)
        return [p.split(":", 1)[0] for p in parts]

    async def create(self, m: Message, sess: SmbSession) -> tuple[bytes, int]:
        (_, _, _, _, _, _, desired, _, _, disposition, options, name_off, name_len, _, _) = (
            struct.unpack_from("<HBBIQQIIIIIHHII", m.body, 0)
        )
        if sess.trees.get(m.tree_id) == "ipc":
            raise SmbError(OBJECT_NAME_NOT_FOUND)
        raw = m.data[name_off : name_off + name_len].decode("utf-16-le", "replace")
        tree = sess.trees.get(m.tree_id, "")
        if tree.startswith("print:"):
            if options & DIRECTORY_FILE:
                raise SmbError(NOT_A_DIRECTORY)
            return await self.create_print(m, sess, tree[6:], raw)
        parts = self._parts(raw)
        vfs = await self.vfs(sess, m.tree_id)
        target, parent, name = await self._resolve(vfs, parts)
        wants_write = bool(desired & _WRITES) or bool(options & DELETE_ON_CLOSE)
        action = 1  # OPENED
        if target is not None:
            if disposition == CREATE_NEW:
                raise SmbError(OBJECT_NAME_COLLISION)
            if options & DIRECTORY_FILE and not target.is_dir:
                raise SmbError(NOT_A_DIRECTORY)
            if options & NON_DIRECTORY_FILE and target.is_dir:
                raise SmbError(FILE_IS_A_DIRECTORY)
            if disposition in (SUPERSEDE, OVERWRITE, OVERWRITE_IF):
                if target.is_dir:
                    raise SmbError(FILE_IS_A_DIRECTORY)
                wants_write = True
                action = 0 if disposition == SUPERSEDE else 3
        else:
            if disposition in (OPEN, OVERWRITE) or not parts:
                raise SmbError(OBJECT_NAME_NOT_FOUND)
            if not vfs.writable:
                raise SmbError(ACCESS_DENIED)
            if options & DIRECTORY_FILE:
                target = await vfs.mkdir_in(parent.id, name)
            else:
                target = await vfs.create_in(parent.id, name, exclusive=False)
            action = 2  # CREATED
            wants_write = True
        if wants_write and not vfs.writable:
            raise SmbError(ACCESS_DENIED)
        if options & DELETE_ON_CLOSE and not parts:
            raise SmbError(ACCESS_DENIED)
        fid = self.next_id()
        h = Handle(fid, sess.id, m.tree_id, target, parent.id if parts else None,
                   writable=wants_write or bool(desired & MAXIMUM_ALLOWED and vfs.writable),
                   delete_on_close=bool(options & DELETE_ON_CLOSE),
                   )  # fmt: skip
        self.handles[fid] = h
        if action in (0, 3):
            await self._pending(vfs, h, keep=False)
            h.dirty = True
        size = self.size_of(h)
        e = h.entry
        body = struct.pack(
            "<HBBI32sQQII16sII", 89, 0, 0, action, _times(e), _alloc(size), size,
            _attrs(e, vfs.writable), 0, self._fid_bytes(fid), 0, 0,
        )  # fmt: skip
        return body, fid

    async def create_print(self, m: Message, sess: SmbSession, printer: str,
                           raw: str) -> tuple[bytes, int]:  # fmt: skip
        """Elke CREATE op een print-share is een nieuwe opdracht (een spoolbestand)."""
        fd, name = await anyio.to_thread.run_sync(
            lambda: tempfile.mkstemp(prefix="smbprint-"))  # fmt: skip
        title = raw.replace("\\", "/").rsplit("/", 1)[-1]
        entry = Entry(name=title or printer, is_dir=False, size=0,
                      mtime=datetime.now().astimezone(), id=uuid.uuid4())  # fmt: skip
        fid = self.next_id()
        h = Handle(fid, sess.id, m.tree_id, entry, None, writable=True,
                   spool=Spool(Path(name), fd, printer, title))  # fmt: skip
        self.handles[fid] = h
        body = struct.pack(
            "<HBBI32sQQII16sII", 89, 0, 0, 2, _times(entry), 0, 0, ATTR_ARCHIVE, 0,
            self._fid_bytes(fid), 0, 0,
        )  # fmt: skip
        return body, fid

    async def finish_print(self, sess: SmbSession, h: Handle, send: bool) -> None:
        """Het spoolbestand dicht; met inhoud en `send` naar de printserver (op de achtergrond:
        CLOSE wacht niet op CUPS), anders weg."""
        spool = h.spool
        assert spool is not None
        h.spool = None
        os.close(spool.fd)
        hook = _print_hook()
        if not send or spool.size == 0 or hook is None or sess.user_id is None:
            await anyio.Path(spool.path).unlink(missing_ok=True)
            return
        user_id = sess.user_id

        async def go() -> None:
            async with self.server._maker() as session:
                await hook.submit(session, user_id, spool.printer, spool.path, spool.title,
                                  self.peer)  # fmt: skip

        task = asyncio.create_task(go())
        self.server.print_tasks.add(task)
        task.add_done_callback(self.server.print_tasks.discard)

    async def _pending(self, vfs: IdVfs, h: Handle, keep: bool) -> Pending:
        p = self.pending.get(h.entry.id)
        if p is not None:
            if not keep:
                await anyio.to_thread.run_sync(os.ftruncate, p.fd, 0)
                p.size = 0
            return p
        tmp = vfs.new_temp()
        if keep and h.entry.size:
            blob, _ = await vfs.content_of(h.entry.id)
            await anyio.to_thread.run_sync(shutil.copyfile, blob, tmp)
        else:
            await anyio.Path(tmp).touch()
        fd = await anyio.to_thread.run_sync(os.open, str(tmp), os.O_RDWR)
        p = Pending(tmp, fd, os.fstat(fd).st_size)
        self.pending[h.entry.id] = p
        h.blob = None
        return p

    async def flush_handle(self, sess: SmbSession, h: Handle) -> None:
        p = self.pending.pop(h.entry.id, None)
        if p is None:
            return
        os.close(p.fd)
        if sess.user_id is None:
            await anyio.Path(p.tmp).unlink(missing_ok=True)
            return
        vfs = IdVfs(self.settings, sess.user_id, sess.level == "write")
        try:
            h.entry = await vfs.replace(h.entry.id, p.tmp)
        except VfsError as e:
            log.warning("smb: neerzetten van %s mislukt: %s", h.entry.name, e)
            raise
        for other in self.handles.values():
            if other.entry.id == h.entry.id:
                other.entry, other.blob, other.dirty = h.entry, None, False

    async def close_handle(self, h: Handle, send: bool = False) -> None:
        self.handles.pop(h.fid, None)
        sess = self.sessions.get(h.session_id)
        for async_id in list(h.notifies):
            await self.finish_notify(async_id, NOTIFY_CLEANUP)
        if h.spool is not None:
            if sess is None:
                os.close(h.spool.fd)
                await anyio.Path(h.spool.path).unlink(missing_ok=True)
                h.spool = None
            else:
                await self.finish_print(sess, h, send)
            return
        if sess is None:
            return
        try:
            if h.delete_on_close and h.parent_id is not None:
                p = self.pending.pop(h.entry.id, None)
                if p is not None:
                    os.close(p.fd)
                    await anyio.Path(p.tmp).unlink(missing_ok=True)
                vfs = await self.vfs(sess)
                with contextlib.suppress(VfsError):
                    await vfs.remove_in(h.parent_id, h.entry.name, folder=h.entry.is_dir)
                return
            still_open = any(o.entry.id == h.entry.id for o in self.handles.values())
            if h.dirty or (not still_open and h.entry.id in self.pending):
                await self.flush_handle(sess, h)
        finally:
            if not any(o.entry.id == h.entry.id for o in self.handles.values()):
                p = self.pending.pop(h.entry.id, None)
                if p is not None:  # niet neergezet (fout): opruimen
                    os.close(p.fd)
                    await anyio.Path(p.tmp).unlink(missing_ok=True)

    async def close_session(self, sess: SmbSession) -> None:
        for h in [h for h in self.handles.values() if h.session_id == sess.id]:
            with contextlib.suppress(Exception):
                await self.close_handle(h)
        self.sessions.pop(sess.id, None)

    async def close_all(self) -> None:
        for sess in list(self.sessions.values()):
            await self.close_session(sess)

    # -- bestandscommando's -----------------------------------------------------------------

    async def close(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        flags = struct.unpack_from("<H", m.body, 2)[0]
        h = self.handle_of(m.body[8:24], prev)
        await self.close_handle(h, send=True)
        if flags & 1 and not h.delete_on_close:
            e = h.entry
            size = e.size
            return struct.pack("<HHI32sQQI", 60, 1, 0, _times(e), _alloc(size), size,
                               _attrs(e, sess.level == "write"))  # fmt: skip
        return struct.pack("<HHI32sQQI", 60, 0, 0, b"\0" * 32, 0, 0, 0)

    async def flush_cmd(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        h = self.handle_of(m.body[8:24], prev)
        if h.entry.id in self.pending:
            await self.flush_handle(sess, h)
        return struct.pack("<HH", 4, 0)

    async def read(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        if self.handle_of(m.body[16:32], prev).spool is not None:
            raise SmbError(ACCESS_DENIED)
        return await self._read(m, sess, prev)

    async def _read(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        _, _, _, length, offset = struct.unpack_from("<HBBIQ", m.body, 0)
        h = self.handle_of(m.body[16:32], prev)
        if h.entry.is_dir:
            raise SmbError(INVALID_DEVICE_REQUEST)
        length = min(length, MAX_IO)
        p = self.pending.get(h.entry.id)
        if p is not None:
            if offset >= p.size and length:
                raise SmbError(END_OF_FILE)
            data = await anyio.to_thread.run_sync(os.pread, p.fd, length, offset)
        else:
            if h.blob is None:
                vfs = await self.vfs(sess)
                h.blob = await vfs.content_of(h.entry.id)
            blob, size = h.blob
            if offset >= size and length:
                raise SmbError(END_OF_FILE)
            data = await anyio.to_thread.run_sync(_pread, blob, length, offset)
        return struct.pack("<HBBIII", 17, 80, 0, len(data), 0, 0) + data

    async def write(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        _, data_off, length, offset = struct.unpack_from("<HHIQ", m.body, 0)
        h = self.handle_of(m.body[16:32], prev)
        if h.entry.is_dir:
            raise SmbError(INVALID_DEVICE_REQUEST)
        if not h.writable:
            raise SmbError(ACCESS_DENIED)
        data = m.data[data_off : data_off + length]
        if h.spool is not None:
            spool = h.spool
            await anyio.to_thread.run_sync(os.pwrite, spool.fd, data, offset)
            spool.size = max(spool.size, offset + len(data))
            return struct.pack("<HHIIHH", 17, 0, len(data), 0, 0, 0)
        vfs = await self.vfs(sess)
        p = await self._pending(vfs, h, keep=True)
        await anyio.to_thread.run_sync(os.pwrite, p.fd, data, offset)
        p.size = max(p.size, offset + len(data))
        h.dirty = True
        return struct.pack("<HHIIHH", 17, 0, len(data), 0, 0, 0)

    async def lock(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        self.handle_of(m.body[8:24], prev)
        return struct.pack("<HH", 4, 0)

    async def ioctl(self, m: Message, sess: SmbSession, prev: dict):
        code = struct.unpack_from("<I", m.body, 4)[0]
        if code == 0x00060194:  # FSCTL_DFS_GET_REFERRALS: geen DFS
            raise SmbError(FS_DRIVER_REQUIRED)
        raise SmbError(NOT_SUPPORTED)

    async def query_directory(self, m: Message, sess: SmbSession, prev: dict):
        _, cls, flags, _ = struct.unpack_from("<HBBI", m.body, 0)
        h = self.handle_of(m.body[8:24], prev)
        name_off, name_len, out_len = struct.unpack_from("<HHI", m.body, 24)
        if not h.entry.is_dir:
            raise SmbError(INVALID_PARAMETER)
        pattern = _pattern(m.data[name_off : name_off + name_len].decode("utf-16-le", "replace"))
        if dir_entry(cls, "x", h.entry, 0, 0) is None:
            raise SmbError(INVALID_INFO_CLASS)
        first = h.listing is None or flags & 0x11  # RESTART_SCANS of REOPEN
        if first:
            vfs = await self.vfs(sess)
            here = await vfs.entry(h.entry.id)
            try:
                up = await vfs.lookup(here.id, "..")
            except VfsError:
                up = here
            items = [(".", here), ("..", up)] + [(e.name, e) for e in await vfs.children(here.id)]
            h.listing = [(n, e) for n, e in items if _matches(pattern, n)]
            h.pos = 0
            if not h.listing:
                raise SmbError(NO_SUCH_FILE)
        assert h.listing is not None
        if h.pos >= len(h.listing):
            raise SmbError(NO_MORE_FILES)
        writable = sess.level == "write"
        chunks: list[tuple[bytes, bytes]] = []
        used = 0
        while h.pos < len(h.listing):
            name, e = h.listing[h.pos]
            size = 0 if e.is_dir else (self.pending[e.id].size if e.id in self.pending else e.size)
            raw = dir_entry(cls, name, e, size, _attrs(e, writable))
            assert raw is not None
            padded = _pad8(raw)
            if used + len(raw) > out_len:
                if not chunks:
                    raise SmbError(INFO_LENGTH_MISMATCH)
                break
            chunks.append((raw, padded))
            used += len(padded)
            h.pos += 1
            if flags & 0x02:  # RETURN_SINGLE_ENTRY
                break
        out = bytearray()
        for i, (raw, padded) in enumerate(chunks):
            start = len(out)
            if i < len(chunks) - 1:
                out += padded
                struct.pack_into("<I", out, start, len(padded))
            else:
                out += raw
        return struct.pack("<HHI", 9, 72, len(out)) + bytes(out)

    async def change_notify(self, m: Message, sess: SmbSession, prev: dict):
        h = self.handle_of(m.body[8:24], prev)
        async_id = self.next_id()
        h.notifies.append(async_id)
        self.notifies[async_id] = (m, h.fid)
        credits = max(1, min(max(m.credit_request, m.credit_charge, 1), 512))
        interim = _header(m, PENDING, credits, async_id=async_id) + _error_body()
        await self.send([(interim, sess)])
        return OK, None

    async def finish_notify(self, async_id: int, status: int) -> None:
        found = self.notifies.pop(async_id, None)
        if found is None:
            return
        m, fid = found
        h = self.handles.get(fid)
        if h is not None and async_id in h.notifies:
            h.notifies.remove(async_id)
        sess = self.sessions.get(m.session_id)
        msg = _header(m, status, 0, async_id=async_id) + _error_body()
        await self.send([(msg, sess)])

    async def cancel(self, m: Message) -> None:
        for async_id, (pending, _) in list(self.notifies.items()):
            if (m.flags & ASYNC and async_id == m.async_id) or (
                not m.flags & ASYNC and pending.message_id == m.message_id
            ):
                await self.finish_notify(async_id, CANCELLED)

    async def query_info(self, m: Message, sess: SmbSession, prev: dict):
        _, info_type, cls, out_len, _, _, _, _, _ = struct.unpack_from("<HBBIHHIII", m.body, 0)
        h = self.handle_of(m.body[24:40], prev)
        writable = sess.level == "write"
        e = h.entry
        if info_type == 1:
            data = self.file_info(cls, h, writable)
        elif info_type == 2:
            data = await self.fs_info(cls)
        elif info_type == 3:
            data = security_descriptor(e.is_dir, writable)
        else:
            raise SmbError(INVALID_INFO_CLASS)
        status = OK
        if len(data) > out_len:
            if info_type == 1 and cls in (18, 22, 48) or info_type == 3:
                if info_type == 3:
                    return 0xC0000023, struct.pack("<HBBI", 9, 0, 0, 4) + struct.pack(
                        "<I", len(data)
                    )  # BUFFER_TOO_SMALL met de nodige grootte
                data, status = data[:out_len], BUFFER_OVERFLOW
            else:
                raise SmbError(INFO_LENGTH_MISMATCH)
        return status, struct.pack("<HHI", 9, 72, len(data)) + data

    def file_info(self, cls: int, h: Handle, writable: bool) -> bytes:
        e = h.entry
        size = 0 if e.is_dir else self.size_of(h)
        attrs = _attrs(e, writable)
        basic = _times(e) + struct.pack("<II", attrs, 0)
        delete = 1 if h.delete_on_close else 0
        standard = struct.pack("<QQIBBH", _alloc(size), size, 1, delete, int(e.is_dir), 0)
        internal = struct.pack("<Q", _fileid(e.id))
        granted = FULL_ACCESS if h.writable else READ_ACCESS
        name = _utf16("\\" + e.name if h.parent_id is not None else "\\")
        if cls == 4:
            return basic
        if cls == 5:
            return standard
        if cls == 6:
            return internal
        if cls == 7:
            return struct.pack("<I", 0)
        if cls == 8:
            return struct.pack("<I", granted)
        if cls == 14:
            return struct.pack("<Q", 0)
        if cls in (16, 17):
            return struct.pack("<I", 0)
        if cls == 18:  # FileAllInformation
            return (basic + standard + internal + struct.pack("<IIQII", 0, granted, 0, 0, 0)
                    + struct.pack("<I", len(name)) + name)  # fmt: skip
        if cls == 22:  # FileStreamInformation
            if e.is_dir:
                return b""
            stream = _utf16("::$DATA")
            return struct.pack("<IIQQ", 0, len(stream), size, _alloc(size)) + stream
        if cls == 28:
            return struct.pack("<QHBBB3s", size, 0, 0, 0, 0, b"\0\0\0")
        if cls == 34:  # FileNetworkOpenInformation
            return _times(e) + struct.pack("<QQII", _alloc(size), size, attrs, 0)
        if cls == 35:
            return struct.pack("<II", attrs, 0)
        if cls == 48:
            return struct.pack("<I", len(name)) + name
        if cls == 21:
            raise SmbError(OBJECT_NAME_NOT_FOUND)
        raise SmbError(INVALID_INFO_CLASS)

    async def fs_info(self, cls: int) -> bytes:
        if cls == 1:  # FileFsVolumeInformation
            label = _utf16("Platform")
            return struct.pack("<QIIBB", _filetime(STARTED), 0x504C4154, len(label), 0,
                               0) + label  # fmt: skip
        if cls in (3, 7):
            usage = await anyio.to_thread.run_sync(shutil.disk_usage, self.settings.data_dir)
            total, free = usage.total // 4096, usage.free // 4096
            if cls == 3:
                return struct.pack("<QQII", total, free, 8, 512)
            return struct.pack("<QQQII", total, free, free, 8, 512)
        if cls == 4:
            return struct.pack("<II", 7, 0x20)  # FILE_DEVICE_DISK, FILE_DEVICE_IS_MOUNTED
        if cls == 5:  # FileFsAttributeInformation: hoofdletters bewaard, unicode
            fs = _utf16("NTFS")
            return struct.pack("<III", 0x2 | 0x4, 255, len(fs)) + fs
        if cls == 8:
            return b"\0" * 64
        if cls == 11:
            return struct.pack("<IIIIIII", 512, 4096, 4096, 4096, 0x3, 0, 0)
        raise SmbError(INVALID_INFO_CLASS)

    async def set_info(self, m: Message, sess: SmbSession, prev: dict) -> bytes:
        _, info_type, cls, length, offset, _, _ = struct.unpack_from("<HBBIHHI", m.body, 0)
        h = self.handle_of(m.body[16:32], prev)
        data = m.data[offset : offset + length]
        done = struct.pack("<H", 2)
        if info_type == 3:  # beveiliging: negeren
            return done
        if info_type != 1:
            raise SmbError(NOT_SUPPORTED)
        if cls in (4, 19, 14, 16) or h.spool is not None:  # tijden, allocatie, positie, modus
            return done
        vfs = await self.vfs(sess, h.tree_id)
        if not vfs.writable:
            raise SmbError(ACCESS_DENIED)
        if cls in (13, 64):  # FileDispositionInformation(Ex)
            flag = data[0] if cls == 13 else struct.unpack_from("<I", data, 0)[0] & 1
            if h.parent_id is None:
                raise SmbError(ACCESS_DENIED)
            if flag and h.entry.is_dir and await vfs.children(h.entry.id):
                raise SmbError(DIRECTORY_NOT_EMPTY)
            h.delete_on_close = bool(flag)
            return done
        if cls == 20:  # FileEndOfFileInformation
            if h.entry.is_dir:
                raise SmbError(INVALID_PARAMETER)
            size = struct.unpack_from("<Q", data, 0)[0]
            p = await self._pending(vfs, h, keep=size > 0)
            await anyio.to_thread.run_sync(os.ftruncate, p.fd, size)
            p.size = size
            h.dirty = True
            return done
        if cls == 10:  # FileRenameInformation
            replace = data[0] != 0
            n = struct.unpack_from("<I", data, 16)[0]
            target = data[20 : 20 + n].decode("utf-16-le", "replace")
            if h.parent_id is None:
                raise SmbError(ACCESS_DENIED)
            parts = self._parts(target)
            if not parts:
                raise SmbError(OBJECT_NAME_INVALID)
            existing, new_parent, new_name = await self._resolve(vfs, parts)
            if existing is not None and existing.id != h.entry.id and not replace:
                raise SmbError(OBJECT_NAME_COLLISION)
            if h.entry.id in self.pending:
                await self.flush_handle(sess, h)
            await vfs.rename_in(h.parent_id, h.entry.name, new_parent.id, new_name)
            h.entry = await vfs.entry(h.entry.id)
            h.parent_id = new_parent.id
            return done
        raise SmbError(NOT_SUPPORTED)


def _pread(path: Path, count: int, offset: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(count)


# -- de server ------------------------------------------------------------------------------------


class Server:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        self.connections: set[Connection] = set()
        self.print_tasks: set[asyncio.Task] = set()

    async def login(
        self, auth: ntlm.Authenticate, server_challenge: bytes, ip: str
    ) -> tuple[uuid.UUID, str, bytes, Any] | None:
        try:
            dav_limiter.refuse(ip)
        except HTTPException:
            return None
        from app import overdracht_nas

        if overdracht_nas.is_login(auth.user):
            async with self._maker() as session:
                t = await overdracht_nas.by_login(session, auth.user)
                owner = await session.get(User, t.owner_id) if t is not None else None
            key = (
                ntlm.verify(auth, server_challenge, bytes.fromhex(t.nas_nt))
                if t and t.nas_nt
                else None
            )
            if t is None or key is None or owner is None or owner.disabled_at is not None:
                dav_limiter.add(ip)
                log.info("smb: overdracht %r vanaf %s mislukt", auth.user, ip)
                return None
            if not overdracht_nas.usable(t, ip):
                return None
            return t.owner_id, "read", key, t
        async with self._maker() as session:
            user = await _find_user(session, auth.user, auth.domain)
            key = None
            if user is not None and user.disabled_at is None:
                for nt in await _hashes_of(session, user):
                    key = ntlm.verify(auth, server_challenge, nt)
                    if key is not None:
                        break
            if user is None or key is None:
                dav_limiter.add(ip)
                log.info("smb: inloggen als %r vanaf %s mislukt", auth.user, ip)
                return None
            if user.role == "guest" or user.root_id is None:
                return None
            level = access.level(await access.load(session), user.id, "smb")
            if level == "off":
                hook = _print_hook()
                if hook is None or not await hook.any_printer(session, user.id):
                    return None
                level = "print"  # alleen printers (plugin printserver), geen bestanden
            return user.id, level, key, None

    async def printer(self, user_id: uuid.UUID, share: str) -> str | None:
        """De printer achter deze share (plugin printserver), als deze gebruiker er via SMB op
        mag printen; anders None."""
        hook = _print_hook()
        if hook is None:
            return None
        async with self._maker() as session:
            return await hook.printer(session, user_id, share)

    async def share_root(
        self, user_id: uuid.UUID, name: str, ip: str = ""
    ) -> tuple[uuid.UUID, bool] | None:
        """De map van de share met deze naam (plugin nas-shares) en of hij alleen lezen is, als
        deze gebruiker erbij mag (en de share niet verlopen is, en dit IP-adres mag); anders
        None."""
        from app.nas import shares
        from app.routers import files

        if not shares.active():
            return None
        async with self._maker() as session:
            found = shares.by_name(await shares.load(session), name)
            user = await session.get(User, user_id)
            if found is None or user is None:
                return None
            node_id = uuid.UUID(found["node_id"])
            if not shares.usable(found, ip):
                return None
            try:
                await files.get_tree_access(session, user, node_id, "read")
            except HTTPException:
                return None
            return node_id, bool(found.get("read_only"))

    async def level_of(self, user_id: uuid.UUID) -> str:
        async with self._maker() as session:
            user = await session.get(User, user_id)
            if user is None or user.disabled_at is not None or user.role == "guest":
                return "off"
            level = access.level(await access.load(session), user.id, "smb")
            if level == "off":
                hook = _print_hook()
                if hook is not None and await hook.any_printer(session, user.id):
                    return "print"
            return level

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = str((writer.get_extra_info("peername") or ("?",))[0])
        conn = Connection(self, writer, peer)
        self.connections.add(conn)
        try:
            while True:
                head = await reader.readexactly(4)
                size = int.from_bytes(head[1:], "big")
                if head[0] != 0 or size > MAX_FRAME:
                    return
                data = await reader.readexactly(size)
                try:
                    await conn.frame(data)
                except SmbError:
                    return
        except (asyncio.IncompleteReadError, ConnectionError):
            return
        finally:
            self.connections.discard(conn)
            with contextlib.suppress(Exception):
                await conn.close_all()
            with contextlib.suppress(Exception):
                writer.close()

    async def close(self) -> None:
        for conn in list(self.connections):
            with contextlib.suppress(Exception):
                await conn.close_all()
            conn.writer.close()


async def start(settings: Settings, port: int, host: str = ""):
    server = Server(settings)
    listener = await asyncio.start_server(server.handle, host or None, port)
    return listener, server


async def stop(listener: asyncio.Server, server: Server) -> None:
    listener.close()
    await server.close()


async def serve(settings: Settings) -> None:
    """De taak van de plugin: luisteren op de poort uit de instellingen, en opnieuw starten als
    die verandert."""
    listener: asyncio.Server | None = None
    server: Server | None = None
    port = 0
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    try:
        while True:
            state = await plugins.read_or_none(maker)
            if state is None:
                await asyncio.sleep(CHECK_S)
                continue
            wanted = port_of(state)
            if wanted != port:
                if listener is not None and server is not None:
                    await stop(listener, server)
                listener, server = await start(settings, wanted)
                port = wanted
                log.info("smb: luistert op poort %s", port)
            await asyncio.sleep(CHECK_S)
    finally:
        if listener is not None and server is not None:
            with contextlib.suppress(Exception):
                await stop(listener, server)
