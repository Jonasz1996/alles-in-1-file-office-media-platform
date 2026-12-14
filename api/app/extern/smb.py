"""Eigen SMB2/3-client voor Externe opslag (MS-SMB2): Windows-shares, Samba, TrueNAS en de eigen
SMB-server (plugin nas-smb). Geen smbprotocol of Samba: alleen wat een bestandsbeheerder nodig
heeft.

- Dialecten 2.0.2, 2.1, 3.0, 3.0.2 en 3.1.1 (de server kiest). 3.1.1 met pre-auth integrity
  (SHA-512) en versleuteling AES-128-GCM of -CCM (bugfixronde 1 van 8/12: TrueNAS met minimaal
  protocol "SMB3" wil alleen 3.1.1, zoals Windows 11 en Dolphin het spreken).
- Inloggen met NTLMv2 in SPNEGO (gebruiker, wachtwoord, optioneel domein). Geen Kerberos.
- Ondertekend: HMAC-SHA256 (2.x) of AES-CMAC (3.x), altijd als de server het vraagt.
- Versleuteld (AES-128-CCM, bij 3.1.1 liefst AES-128-GCM) als de share of de sessie dat eist
  (alleen 3.x).
- Fouten met de naam van de NT-status en de stap (verbinden, kennismaken, inloggen, shares,
  share), zodat de web-app zegt wat er misging (TrueNAS: login of share-lijst geweigerd, of
  "hosts allow" die de verbinding meteen sluit: code closed).
- Eén verzoek tegelijk per verbinding; lezen en schrijven in stukken van max. 1 MB (credits).
- Share leeg = de hele server (Jonas 7-12, zoals smb://server in Dolphin): "/" toont de shares
  (srvsvc NetrShareEnum via DCE/RPC op IPC$), "/<share>/..." is die share. Per share een eigen
  tree; op het niveau van de shares zelf kun je niets maken, wissen of hernoemen.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import posixpath
import struct
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import cmac, hashes
from cryptography.hazmat.primitives.ciphers import algorithms
from cryptography.hazmat.primitives.ciphers.aead import AESCCM, AESGCM
from cryptography.hazmat.primitives.kdf.kbkdf import (
    KBKDFHMAC,
    CounterLocation,
    Mode,
)

from app.extern.base import TIMEOUT, Backend, ExternError, RemoteEntry, file_chunks
from app.nas import ntlm

NEGOTIATE, SESSION_SETUP, LOGOFF, TREE_CONNECT, TREE_DISCONNECT = 0, 1, 2, 3, 4
CREATE, CLOSE, READ, WRITE, QUERY_DIRECTORY, QUERY_INFO, SET_INFO = 5, 6, 8, 9, 0xE, 0x10, 0x11
IOCTL = 0xB
FSCTL_PIPE_TRANSCEIVE = 0x0011C017
DIALECTS = (0x0202, 0x0210, 0x0300, 0x0302, 0x0311)
SMB311 = 0x0311
# Onderhandelcontexten van 3.1.1 (MS-SMB2 2.2.3.1)
PREAUTH_INTEGRITY, ENCRYPTION_CAPS = 0x0001, 0x0002
SHA512 = 0x0001
AES128_CCM, AES128_GCM = 0x0001, 0x0002

OK = 0
PENDING = 0x00000103
MORE_PROCESSING = 0xC0000016
NO_MORE_FILES = 0x80000006
END_OF_FILE = 0xC0000011
BUFFER_OVERFLOW = 0x80000005

_STATUS = {
    0xC0000034: "not_found",  # OBJECT_NAME_NOT_FOUND
    0xC000003A: "not_found",  # OBJECT_PATH_NOT_FOUND
    0xC000000F: "not_found",  # NO_SUCH_FILE
    0xC0000035: "exists",  # OBJECT_NAME_COLLISION
    0xC0000022: "denied",  # ACCESS_DENIED
    0xC0000043: "denied",  # SHARING_VIOLATION
    0xC00000A2: "denied",  # MEDIA_WRITE_PROTECTED
    0xC000006D: "auth",  # LOGON_FAILURE
    0xC000006E: "auth",  # ACCOUNT_RESTRICTION
    0xC000006F: "auth",  # INVALID_LOGON_HOURS
    0xC0000070: "auth",  # INVALID_WORKSTATION
    0xC0000072: "auth",  # ACCOUNT_DISABLED
    0xC0000071: "auth",  # PASSWORD_EXPIRED
    0xC0000064: "auth",  # NO_SUCH_USER
    0xC0000193: "auth",  # ACCOUNT_EXPIRED
    0xC0000224: "auth",  # PASSWORD_MUST_CHANGE
    0xC0000234: "auth",  # ACCOUNT_LOCKED_OUT
    0xC000015B: "auth",  # LOGON_TYPE_NOT_GRANTED
    0xC00000CC: "not_found",  # BAD_NETWORK_NAME (share)
    0xC0000101: "not_empty",  # DIRECTORY_NOT_EMPTY
    0xC00000BA: "is_dir",  # FILE_IS_A_DIRECTORY
    0xC0000103: "not_dir",  # NOT_A_DIRECTORY
    0xC000007F: "no_room",  # DISK_FULL
    0xC0000033: "invalid",  # OBJECT_NAME_INVALID
    0xC00000BB: "unsupported",  # NOT_SUPPORTED
    0xC0000002: "unsupported",  # NOT_IMPLEMENTED
}

# De namen van de NT-statussen die we tonen (MS-ERREF 2.3); de rest als 0x-getal
STATUS_NAMES = {
    0xC000006D: "STATUS_LOGON_FAILURE",
    0xC000006E: "STATUS_ACCOUNT_RESTRICTION",
    0xC000006F: "STATUS_INVALID_LOGON_HOURS",
    0xC0000070: "STATUS_INVALID_WORKSTATION",
    0xC0000071: "STATUS_PASSWORD_EXPIRED",
    0xC0000072: "STATUS_ACCOUNT_DISABLED",
    0xC0000064: "STATUS_NO_SUCH_USER",
    0xC0000193: "STATUS_ACCOUNT_EXPIRED",
    0xC0000224: "STATUS_PASSWORD_MUST_CHANGE",
    0xC0000234: "STATUS_ACCOUNT_LOCKED_OUT",
    0xC000015B: "STATUS_LOGON_TYPE_NOT_GRANTED",
    0xC0000022: "STATUS_ACCESS_DENIED",
    0xC00000CC: "STATUS_BAD_NETWORK_NAME",
    0xC0000034: "STATUS_OBJECT_NAME_NOT_FOUND",
    0xC000003A: "STATUS_OBJECT_PATH_NOT_FOUND",
    0xC000000F: "STATUS_NO_SUCH_FILE",
    0xC0000035: "STATUS_OBJECT_NAME_COLLISION",
    0xC0000043: "STATUS_SHARING_VIOLATION",
    0xC00000A2: "STATUS_MEDIA_WRITE_PROTECTED",
    0xC0000101: "STATUS_DIRECTORY_NOT_EMPTY",
    0xC00000BA: "STATUS_FILE_IS_A_DIRECTORY",
    0xC0000103: "STATUS_NOT_A_DIRECTORY",
    0xC000007F: "STATUS_DISK_FULL",
    0xC0000033: "STATUS_OBJECT_NAME_INVALID",
    0xC00000BB: "STATUS_NOT_SUPPORTED",
    0xC0000002: "STATUS_NOT_IMPLEMENTED",
    0xC000000D: "STATUS_INVALID_PARAMETER",
    0xC0000010: "STATUS_INVALID_DEVICE_REQUEST",
    0xC0000203: "STATUS_USER_SESSION_DELETED",
    0xC000035C: "STATUS_NETWORK_SESSION_EXPIRED",
    0xC00000C9: "STATUS_NETWORK_NAME_DELETED",
    0xC000009A: "STATUS_INSUFFICIENT_RESOURCES",
    0xC0000205: "STATUS_INSUFF_SERVER_RESOURCES",
    0xC00000AC: "STATUS_PIPE_NOT_AVAILABLE",
    0xC00000B0: "STATUS_PIPE_DISCONNECTED",
    0xC0000225: "STATUS_NOT_FOUND",
}


def status_name(status: int) -> str:
    return STATUS_NAMES.get(status, f"0x{status:08X}")


# Toegangsrechten en opties voor CREATE
READ_ACCESS = 0x00120089  # FILE_GENERIC_READ
WRITE_ACCESS = 0x0012019F  # FILE_GENERIC_READ | FILE_GENERIC_WRITE
DELETE = 0x00010000
LIST_ACCESS = 0x00100081  # LIST_DIRECTORY | READ_ATTRIBUTES | SYNCHRONIZE
FILE_OPEN, FILE_CREATE, FILE_OVERWRITE_IF = 1, 2, 5
DIRECTORY_FILE, NON_DIRECTORY_FILE = 0x1, 0x40
SHARE_ALL = 0x7
ATTR_DIRECTORY = 0x10

SIGNED = 0x8
SESSION_ENCRYPT = 0x4
SHARE_ENCRYPT = 0x8
SIGNING_REQUIRED = 0x2
MAX_IO = 1024 * 1024
CREDIT_UNIT = 65536
# DCE/RPC: srvsvc (v3.0) met NDR (v2), MS-SRVS NetrShareEnum = opnum 15
SRVSVC = uuid.UUID("4b324fc8-1670-01d3-1278-5a47bf6ee188").bytes_le + struct.pack("<HH", 3, 0)
NDR = uuid.UUID("8a885d04-1ceb-11c9-9fe8-08002b104860").bytes_le + struct.pack("<I", 2)
RPC_FRAG = 4280
MAX_SHARES = 1000


def _utf16(s: str) -> bytes:
    return s.encode("utf-16-le")


def _filetime_to_dt(value: int) -> datetime | None:
    if value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 10_000_000 - 11644473600, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _kdf(key: bytes, label: bytes, context: bytes) -> bytes:
    """SP800-108 in tellermodus met HMAC-SHA256, 128 bit (MS-SMB2 3.1.4.2)."""
    return KBKDFHMAC(
        algorithm=hashes.SHA256(),
        mode=Mode.CounterMode,
        length=16,
        rlen=4,
        llen=4,
        location=CounterLocation.BeforeFixed,
        label=label,
        context=context,
        fixed=None,
    ).derive(key)


# -- DCE/RPC voor de lijst met shares (MS-RPCE, MS-SRVS) --------------------------------------


def _rpc(ptype: int, call_id: int, body: bytes) -> bytes:
    """Een PDU: versie 5.0, eerste en laatste fragment, little-endian."""
    head = struct.pack("<BBBB4sHHI", 5, 0, ptype, 0x3, b"\x10\0\0\0", 16 + len(body), 0, call_id)
    return head + body


def rpc_bind() -> bytes:
    ctx = struct.pack("<HBB", 0, 1, 0) + SRVSVC + NDR
    return _rpc(11, 1, struct.pack("<HHIB3s", RPC_FRAG, RPC_FRAG, 0, 1, b"") + ctx)


def _ndr_string(text: str) -> bytes:
    data = _utf16(text + "\0")
    n = len(text) + 1
    out = struct.pack("<III", n, 0, n) + data
    return out + b"\0" * (-len(out) % 4)


def rpc_share_enum(host: str) -> bytes:
    """NetrShareEnum(ServerName, level 1, alles, ResumeHandle 0)."""
    stub = (
        struct.pack("<I", 0x00020000) + _ndr_string(f"\\\\{host}")
        + struct.pack("<IIIII", 1, 1, 0x00020004, 0, 0)  # level, switch, container: 0, NULL
        + struct.pack("<III", 0xFFFFFFFF, 0x00020008, 0)
    )  # fmt: skip
    return _rpc(0, 2, struct.pack("<IHH", len(stub), 0, 15) + stub)


def parse_shares(pdu: bytes) -> list[str]:
    """De namen van de gewone schijf-shares uit het antwoord (zonder IPC$, ADMIN$, C$ …)."""
    try:
        ptype = pdu[2]
        if ptype != 2:  # response (3 = fault)
            raise ExternError("denied" if ptype == 3 else "server", "rpc")
        stub = pdu[24:]
        pos = 0

        def u32() -> int:
            nonlocal pos
            value = struct.unpack_from("<I", stub, pos)[0]
            pos += 4
            return value

        def string() -> str:
            nonlocal pos
            _max, _off, actual = struct.unpack_from("<III", stub, pos)
            pos += 12
            text = stub[pos : pos + actual * 2].decode("utf-16-le", "replace").rstrip("\0")
            pos += actual * 2
            pos += -pos % 4
            return text

        u32(), u32()  # level, switch
        if not u32():
            return []
        count = u32()
        if not u32():
            return []
        count = min(u32(), count, MAX_SHARES)
        rows = [(u32(), u32(), u32()) for _ in range(count)]
        out: list[str] = []
        for name_ptr, kind, remark_ptr in rows:
            name = string() if name_ptr else ""
            if remark_ptr:
                string()
            if name and kind & 0xFFFF == 0 and not kind & 0x80000000 and not name.endswith("$"):
                out.append(name)
        return sorted(out, key=str.casefold)
    except (struct.error, IndexError):
        raise ExternError("server", "rpc") from None


# -- onderhandelen (3.1.1) ----------------------------------------------------------------------


def _context(kind: int, data: bytes) -> bytes:
    return struct.pack("<HHI", kind, len(data), 0) + data


def negotiate_contexts(salt: bytes) -> tuple[bytes, int]:
    """De contexten van 3.1.1: pre-auth integrity (SHA-512 met een zout) en versleuteling (GCM
    liefst, anders CCM); elk op 8 bytes uitgelijnd. Geeft (bytes, aantal)."""
    items = [
        _context(PREAUTH_INTEGRITY, struct.pack("<HHH", 1, len(salt), SHA512) + salt),
        _context(ENCRYPTION_CAPS, struct.pack("<HHH", 2, AES128_GCM, AES128_CCM)),
    ]
    out = b""
    for item in items:
        out += b"\0" * (-len(out) % 8) + item
    return out, len(items)


def chosen_cipher(message: bytes, count: int, offset: int) -> int:
    """De versleuteling die de server koos (0: geen), uit de contexten van zijn antwoord."""
    pos = offset
    for _ in range(count):
        if pos + 8 > len(message):
            break
        kind, length = struct.unpack_from("<HH", message, pos)
        data = message[pos + 8 : pos + 8 + length]
        if kind == ENCRYPTION_CAPS and len(data) >= 4:
            n, first = struct.unpack_from("<HH", data, 0)
            return first if n else 0
        pos += 8 + length
        pos += -pos % 8
    return 0


def preauth(previous: bytes, message: bytes) -> bytes:
    """De volgende waarde van de pre-auth integrity-hash (MS-SMB2 3.2.5.2, 3.2.5.3.1)."""
    return hashlib.sha512(previous + message).digest()


# -- NTLM aan de kant van de client ---------------------------------------------------------------

CLIENT_FLAGS = (ntlm.UNICODE | ntlm.REQUEST_TARGET | ntlm.SIGN | ntlm.SEAL | ntlm.NTLM_KEY
                | ntlm.ALWAYS_SIGN | ntlm.EXTENDED | ntlm.TARGET_INFO | ntlm.VERSION
                | ntlm.F128 | ntlm.KEY_EXCH | ntlm.F56)  # fmt: skip


def ntlm_negotiate() -> bytes:
    return (ntlm.NTLMSSP + struct.pack("<II", 1, CLIENT_FLAGS) + struct.pack("<HHI", 0, 0, 40)
            + struct.pack("<HHI", 0, 0, 40) + bytes([10, 0]) + struct.pack("<H", 19041)
            + b"\0\0\0\x0f")  # fmt: skip


def spnego_init(token: bytes) -> bytes:
    mechs = ntlm.der(0xA0, ntlm.der(0x30, ntlm.der(0x06, ntlm.OID_NTLM)))
    body = ntlm.der(0x30, mechs + ntlm.der(0xA2, ntlm.der(0x04, token)))
    return ntlm.der(0x60, ntlm.der(0x06, ntlm.OID_SPNEGO) + ntlm.der(0xA0, body))


def spnego_resp(token: bytes) -> bytes:
    return ntlm.der(0xA1, ntlm.der(0x30, ntlm.der(0xA2, ntlm.der(0x04, token))))


def ntlm_authenticate(
    challenge: bytes, user: str, password: str, domain: str
) -> tuple[bytes, bytes]:
    """Het AUTHENTICATE-bericht (NTLMv2) en de sessiesleutel."""
    if not challenge.startswith(ntlm.NTLMSSP) or struct.unpack_from("<I", challenge, 8)[0] != 2:
        raise ExternError("server", "ntlm")
    flags = struct.unpack_from("<I", challenge, 20)[0]
    server_challenge = challenge[24:32]
    info_len, _, info_off = struct.unpack_from("<HHI", challenge, 40)
    target_info = challenge[info_off : info_off + info_len]
    # Tijd van de server als hij die geeft (anders de eigen)
    timestamp = None
    pos = 0
    while pos + 4 <= len(target_info):
        av_id, av_len = struct.unpack_from("<HH", target_info, pos)
        if av_id == 0:
            break
        if av_id == 7 and av_len == 8:
            timestamp = target_info[pos + 4 : pos + 12]
        pos += 4 + av_len
    if timestamp is None:
        timestamp = struct.pack("<Q", ntlm._filetime())
    nt = ntlm.nt_hash(password)
    key = hmac.new(nt, _utf16(user.upper() + domain), hashlib.md5).digest()
    client_challenge = os.urandom(8)
    temp = (b"\x01\x01\0\0\0\0\0\0" + timestamp + client_challenge + b"\0\0\0\0" + target_info
            + b"\0\0\0\0")  # fmt: skip
    proof = hmac.new(key, server_challenge + temp, hashlib.md5).digest()
    nt_response = proof + temp
    base = hmac.new(key, proof, hashlib.md5).digest()
    lm_response = b"\0" * 24
    if flags & ntlm.KEY_EXCH:
        session_key = os.urandom(16)
        encrypted = ntlm.Rc4(base)(session_key)
    else:
        session_key, encrypted = base, b""
    use = flags & CLIENT_FLAGS | ntlm.UNICODE
    dom, usr, ws = _utf16(domain), _utf16(user), _utf16("PLATFORM")
    head = 72
    fields = [lm_response, nt_response, dom, usr, ws, encrypted]
    offsets = []
    at = head
    for f in fields:
        offsets.append(at)
        at += len(f)
    msg = ntlm.NTLMSSP + struct.pack("<I", 3)
    for f, off in zip(fields[:5], offsets[:5], strict=True):
        msg += struct.pack("<HHI", len(f), len(f), off)
    msg += struct.pack("<HHI", len(encrypted), len(encrypted), offsets[5])
    msg += struct.pack("<I", use) + bytes([10, 0]) + struct.pack("<H", 19041) + b"\0\0\0\x0f"
    msg += b"".join(fields)
    return msg, session_key


# -- de verbinding ----------------------------------------------------------------------------


class _Response:
    def __init__(self, status: int, header: bytes, body: bytes, data: bytes) -> None:
        self.status = status
        self.header = header
        self.body = body  # vanaf de structuur (na de 64 bytes kop)
        self.data = data  # het hele bericht (offsets in de body zijn vanaf de kop)

    @property
    def session_id(self) -> int:
        return struct.unpack_from("<Q", self.header, 40)[0]

    @property
    def tree_id(self) -> int:
        return struct.unpack_from("<I", self.header, 36)[0]


class SmbBackend(Backend):
    def __init__(
        self, host: str, port: int, share: str, username: str, password: str, domain: str = ""
    ) -> None:
        self.host, self.port = host, port or 445
        self.share = share.strip("\\/")
        # Share leeg: de hele server, een tree per share (naam → tree-id)
        self.root = not self.share
        self._trees: dict[str, int] = {}
        self.username, self.password = username, password
        self.domain = domain
        if "\\" in self.username and not domain:
            self.domain, self.username = self.username.split("\\", 1)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self.message_id = 0
        self.credits = 1
        self.dialect = 0
        self.session_id = 0
        self.tree_id = 0
        self.signing_key = b""
        self.sign = False
        self.encrypt = False
        self.enc_key = b""
        self.dec_key = b""
        self.max_read = 65536
        self.max_write = 65536
        self.cipher = AES128_CCM
        self.preauth = b""  # 3.1.1: de hash van de verbinding na NEGOTIATE
        self.step = ""  # waar we zijn (voor de foutmelding)
        self._sent = b""  # het laatste verzoek zoals verstuurd (voor de pre-auth hash)

    # -- transport ----------------------------------------------------------------------------

    async def _recv(self) -> bytes:
        assert self._reader is not None
        head = await asyncio.wait_for(self._reader.readexactly(4), TIMEOUT)
        if head[0] == 0x83:
            # NetBIOS "negatieve sessie": Samba weigert dit adres (hosts allow / hosts deny)
            raise ExternError("closed", "netbios")
        size = int.from_bytes(head[1:], "big")
        data = await asyncio.wait_for(self._reader.readexactly(size), TIMEOUT)
        if data[:4] == b"\xfdSMB":
            data = self._decrypt(data)
        return data

    def _aead(self, key: bytes) -> AESCCM | AESGCM:
        return AESGCM(key) if self.cipher == AES128_GCM else AESCCM(key, tag_length=16)

    def _decrypt(self, data: bytes) -> bytes:
        gcm = self.cipher == AES128_GCM
        signature, nonce = data[4:20], data[20 : 32 if gcm else 31]
        size = struct.unpack_from("<I", data, 36)[0]
        aad = data[20:52]
        try:
            return self._aead(self.dec_key).decrypt(nonce, data[52 : 52 + size] + signature, aad)
        except Exception as e:  # noqa: BLE001
            raise ExternError("server", "decrypt") from e

    def _encrypt(self, msg: bytes) -> bytes:
        nonce = os.urandom(12 if self.cipher == AES128_GCM else 11)
        aad = nonce + b"\0" * (16 - len(nonce))
        aad += struct.pack("<IHHQ", len(msg), 0, 1, self.session_id)
        sealed = self._aead(self.enc_key).encrypt(nonce, msg, aad)
        return b"\xfdSMB" + sealed[-16:] + aad + sealed[:-16]

    def _sign(self, msg: bytearray) -> None:
        msg[48:64] = b"\0" * 16
        if self.dialect >= 0x0300:
            c = cmac.CMAC(algorithms.AES(self.signing_key))
            c.update(bytes(msg))
            sig = c.finalize()
        else:
            sig = hmac.new(self.signing_key, bytes(msg), hashlib.sha256).digest()[:16]
        msg[48:64] = sig[:16]

    async def _call(
        self, command: int, body: bytes, *, payload: int = 0, allow: tuple[int, ...] = ()
    ) -> _Response:
        """Eén verzoek; payload = bytes die gelezen of geschreven worden (voor de credits)."""
        if self._writer is None:
            raise ExternError("unreachable")
        charge = 0 if self.dialect == 0x0202 else max(1, (payload - 1) // CREDIT_UNIT + 1)
        mid = self.message_id
        self.message_id += max(1, charge)
        flags = 0
        header = bytearray(
            struct.pack(
                "<4sHHIHHIIQIIQ16s",
                b"\xfeSMB", 64, charge, 0, command, max(64, charge + 8), flags, 0, mid, 0,
                self.tree_id if command not in (NEGOTIATE, SESSION_SETUP) else 0,
                self.session_id, b"\0" * 16,
            )
        )  # fmt: skip
        msg = header + body
        if self.encrypt and command not in (NEGOTIATE, SESSION_SETUP):
            out = self._encrypt(bytes(msg))
        else:
            if self.sign and command != NEGOTIATE and self.signing_key:
                struct.pack_into("<I", msg, 16, SIGNED)
                self._sign(msg)
            out = bytes(msg)
        self._sent = bytes(msg)
        self._writer.write(len(out).to_bytes(4, "big") + out)
        await self._writer.drain()
        while True:
            data = await self._recv()
            if len(data) < 64 or data[:4] != b"\xfeSMB":
                raise ExternError("server", "kop")
            status, _command, credits, rflags = struct.unpack_from("<IHHI", data, 8)
            rmid = struct.unpack_from("<Q", data, 24)[0]
            if rmid != mid:
                continue  # een laat antwoord (bijv. op een geannuleerd verzoek)
            self.credits += credits
            if status == PENDING and rflags & 0x2:  # ASYNC: het echte antwoord komt nog
                continue
            if status not in (OK, *allow):
                code = _STATUS.get(status, "server")
                raise ExternError(code, f"smb 0x{status:08x}", status=status_name(status))
            return _Response(status, data[:64], data[64:], data)

    # -- verbinden ------------------------------------------------------------------------------

    async def connect(self) -> None:
        self.step = "connect"
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), TIMEOUT
            )
        except (OSError, TimeoutError) as e:
            raise ExternError("unreachable", type(e).__name__, step="connect") from None
        try:
            self.step = "negotiate"
            await self._negotiate()
            self.step = "login"
            await self._session_setup()
            if self.root:
                self.step = "shares"
                await self.shares()  # meteen een test: inloggen en lijst lukken
            else:
                self.step = "share"
                await self._tree_connect()
        except ExternError as e:
            await self.close()
            e.step = e.step or self.step
            raise
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError) as e:
            await self.close()
            # Dicht nog voor het eerste antwoord: de server wil dit adres niet (hosts allow)
            code = "closed" if self.step == "negotiate" else "unreachable"
            raise ExternError(code, type(e).__name__, step=self.step) from None
        except (OSError, TimeoutError, struct.error) as e:
            await self.close()
            raise ExternError("unreachable", type(e).__name__, step=self.step) from None

    async def _negotiate(self) -> None:
        guid = uuid.uuid4().bytes
        dialects = b"".join(struct.pack("<H", d) for d in DIALECTS)
        caps = 0x40 | 0x1  # ENCRYPTION, DFS
        # Met 3.1.1: de contexten na de dialecten (op 8 bytes), hun plek vanaf de kop
        start = 64 + 36 + len(dialects)
        pad = -start % 8
        contexts, count = negotiate_contexts(os.urandom(32))
        body = (
            struct.pack("<HHHHI16sIHH", 36, len(DIALECTS), 0x1, 0, caps, guid, start + pad,
                        count, 0)
            + dialects + b"\0" * pad + contexts
        )  # fmt: skip
        r = await self._call(NEGOTIATE, body)
        (_, security, dialect, _, _, _caps, _transact, max_read, max_write) = struct.unpack_from(
            "<HHHH16sIIII", r.body, 0
        )
        if dialect not in DIALECTS:
            raise ExternError("unsupported", f"dialect 0x{dialect:04x}")
        self.dialect = dialect
        if dialect == SMB311:
            ctx_count = struct.unpack_from("<H", r.body, 6)[0]
            ctx_offset = struct.unpack_from("<I", r.body, 60)[0]
            self.cipher = chosen_cipher(r.data, ctx_count, ctx_offset)
            self.preauth = preauth(preauth(b"\0" * 64, self._sent), r.data)
        self.server_signing_required = bool(security & SIGNING_REQUIRED)
        self.max_read = min(MAX_IO, max_read) if dialect != 0x0202 else min(65536, max_read)
        self.max_write = min(MAX_IO, max_write) if dialect != 0x0202 else min(65536, max_write)

    async def _session_setup(self) -> None:
        def body(token: bytes) -> bytes:
            return struct.pack("<HBBIIHHQ", 25, 0, 0x1, 0, 0, 88, len(token), 0) + token

        first = ntlm_negotiate()
        r = await self._call(SESSION_SETUP, body(spnego_init(first)), allow=(MORE_PROCESSING,))
        if r.status != MORE_PROCESSING:
            raise ExternError("auth", "geen challenge")
        # 3.1.1: elk verzoek en elk antwoord "nog meer" telt mee, het laatste antwoord niet
        hashed = preauth(preauth(self.preauth, self._sent), r.data)
        self.session_id = r.session_id
        offset, length = struct.unpack_from("<HH", r.body, 4)
        blob = r.data[offset : offset + length]
        try:
            challenge = ntlm.unwrap(blob).ntlm
        except ValueError:
            raise ExternError("server", "spnego") from None
        auth, session_key = ntlm_authenticate(challenge, self.username, self.password, self.domain)
        r = await self._call(SESSION_SETUP, body(spnego_resp(auth)))
        hashed = preauth(hashed, self._sent)
        flags = struct.unpack_from("<H", r.body, 2)[0]
        if flags & 0x2:  # IS_NULL
            raise ExternError("auth", "anoniem")
        if self.dialect == SMB311:
            self.signing_key = _kdf(session_key, b"SMBSigningKey\0", hashed)
            self.enc_key = _kdf(session_key, b"SMBC2SCipherKey\0", hashed)
            self.dec_key = _kdf(session_key, b"SMBS2CCipherKey\0", hashed)
        elif self.dialect >= 0x0300:
            self.signing_key = _kdf(session_key, b"SMB2AESCMAC\0", b"SmbSign\0")
            self.enc_key = _kdf(session_key, b"SMB2AESCCM\0", b"ServerIn \0")
            self.dec_key = _kdf(session_key, b"SMB2AESCCM\0", b"ServerOut\0")
        else:
            self.signing_key = session_key
        # Gast-sessies kunnen niet ondertekenen
        self.sign = not flags & 0x1
        if flags & SESSION_ENCRYPT:
            self._need_encryption()

    def _need_encryption(self) -> None:
        if self.dialect < 0x0300 or (self.dialect == SMB311 and not self.cipher):
            raise ExternError("unsupported", "versleuteling")
        self.encrypt = True

    async def _tree_connect(self, share: str | None = None, kind: int = 1) -> int:
        """Verbinden met een share (kind 1 = schijf, 2 = pipe voor IPC$); zet tree_id."""
        name = self.share if share is None else share
        path = _utf16(f"\\\\{self.host}\\{name}")
        self.tree_id = 0
        try:
            r = await self._call(TREE_CONNECT, struct.pack("<HHHH", 9, 0, 72, len(path)) + path)
        except ExternError as e:
            if e.code == "not_found" and not self.root and kind == 1:
                raise ExternError("no_share", "share", status=e.status) from None
            raise
        self.tree_id = r.tree_id
        share_type, _, share_flags = struct.unpack_from("<BBI", r.body, 2)
        if share_type != kind:  # alleen schijven, geen printers of IPC$
            raise ExternError("not_found", "geen schijf")
        if share_flags & SHARE_ENCRYPT and not self.encrypt:
            self._need_encryption()
        self._trees[name] = r.tree_id
        return r.tree_id

    async def _transceive(self, fid: bytes, data: bytes) -> bytes:
        """Eén DCE/RPC-uitwisseling op een pipe (FSCTL_PIPE_TRANSCEIVE), met de rest via READ."""
        body = struct.pack("<HHI", 57, 0, FSCTL_PIPE_TRANSCEIVE) + fid + struct.pack(
            "<IIIIIIII", 120, len(data), 0, 0, 0, RPC_FRAG, 1, 0
        ) + data  # fmt: skip
        r = await self._call(IOCTL, body, payload=RPC_FRAG, allow=(BUFFER_OVERFLOW,))
        off, count = struct.unpack_from("<II", r.body, 32)
        out = r.data[off : off + count]
        size = struct.unpack_from("<H", out, 8)[0] if len(out) >= 10 else 0
        while r.status == BUFFER_OVERFLOW and len(out) < size:
            want = min(self.max_read, size - len(out))
            rd = struct.pack("<HBBIQ", 49, 0x50, 0, want, 0) + fid + struct.pack(
                "<IIIHHB", 0, 0, 0, 0, 0, 0
            )  # fmt: skip
            r = await self._call(READ, rd, payload=want, allow=(BUFFER_OVERFLOW,))
            data_off, _, length = struct.unpack_from("<BBI", r.body, 2)
            if not length:
                break
            out += r.data[data_off : data_off + length]
        return out

    async def shares(self) -> list[str]:
        """De schijf-shares van de server (srvsvc NetrShareEnum op IPC$). Weigert de server
        dat (IPC$, de pipe of de vraag zelf): code no_share_list, met de NT-status."""
        try:
            tree = self._trees.get("IPC$") or await self._tree_connect("IPC$", kind=2)
            self.tree_id = tree
            fid, _ = await self._create("srvsvc", WRITE_ACCESS, FILE_OPEN, 0)
            try:
                ack = await self._transceive(fid, rpc_bind())
                if len(ack) < 3 or ack[2] != 12:  # bind_ack
                    raise ExternError("unsupported", "srvsvc")
                return parse_shares(await self._transceive(fid, rpc_share_enum(self.host)))
            finally:
                await self._close(fid)
        except ExternError as e:
            if e.code in ("auth", "unreachable", "closed"):
                raise
            raise ExternError("no_share_list", str(e), status=e.status, step="shares") from None

    async def _at(self, path: str, *, inside: bool = False) -> str | None:
        """Het pad binnen de juiste share (zet tree_id). Bij de hele server: None voor "/";
        inside = het pad moet in een share liggen, niet de share zelf (maken, wissen …)."""
        if not self.root:
            return path
        share, _, rest = path.strip("/").partition("/")
        if not share:
            if inside:
                raise ExternError("denied", "server")
            return None
        if inside and not rest:
            raise ExternError("denied", "share")
        tree = self._trees.get(share) or await self._tree_connect(share)
        self.tree_id = tree
        return "/" + rest

    async def close(self) -> None:
        writer, self._writer = self._writer, None
        if writer is None:
            return
        try:
            for tree in dict.fromkeys([*self._trees.values(), self.tree_id]):
                if not tree:
                    continue
                self._writer = writer
                self.tree_id = tree
                await asyncio.wait_for(self._call(TREE_DISCONNECT, struct.pack("<HH", 4, 0)), 3)
            self._trees.clear()
            if self.session_id:
                self._writer = writer
                await asyncio.wait_for(self._call(LOGOFF, struct.pack("<HH", 4, 0)), 3)
        except Exception:  # noqa: BLE001 - weg is weg
            pass
        self._writer = None
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass

    # -- bestanden ------------------------------------------------------------------------------

    @staticmethod
    def _name(path: str) -> str:
        return path.strip("/").replace("/", "\\")

    async def _create(
        self, path: str, access: int, disposition: int, options: int, attrs: int = 0
    ) -> tuple[bytes, RemoteEntry]:
        name = _utf16(self._name(path))
        body = struct.pack(
            "<HBBIQQIIIIIHHII", 57, 0, 0, 2, 0, 0, access, attrs, SHARE_ALL, disposition,
            options, 120, len(name), 0, 0,
        ) + (name or b"\0")  # fmt: skip
        r = await self._call(CREATE, body)
        (_, _, _, _action, _ct, _at, wt, _chg, _alloc, eof, fattrs, _) = struct.unpack_from(
            "<HBBIQQQQQQII", r.body, 0
        )
        file_id = r.body[64:80]
        is_dir = bool(fattrs & ATTR_DIRECTORY)
        entry = RemoteEntry(posixpath.basename(path) or "/", is_dir, 0 if is_dir else eof,
                            _filetime_to_dt(wt))  # fmt: skip
        return file_id, entry

    async def _close(self, file_id: bytes) -> None:
        try:
            await self._call(CLOSE, struct.pack("<HHI", 24, 0, 0) + file_id)
        except ExternError:
            pass

    async def list(self, path: str) -> list[RemoteEntry]:
        async with self._lock:
            inner = await self._at(path)
            if inner is None:
                return [RemoteEntry(name, True, 0, None) for name in await self.shares()]
            path = inner
            fid, entry = await self._create(path, LIST_ACCESS, FILE_OPEN, DIRECTORY_FILE)
            try:
                if not entry.is_dir:
                    raise ExternError("not_dir")
                out: list[RemoteEntry] = []
                pattern = _utf16("*")
                flags = 0x1  # RESTART_SCANS
                while True:
                    body = struct.pack("<HBBI", 33, 1, flags, 0) + fid + struct.pack(
                        "<HHI", 96, len(pattern), 65536
                    ) + pattern  # fmt: skip
                    try:
                        r = await self._call(QUERY_DIRECTORY, body, payload=65536,
                                             allow=(NO_MORE_FILES,))  # fmt: skip
                    except ExternError as e:
                        if e.code == "not_found" and out == []:
                            break  # een lege map op sommige servers
                        raise
                    if r.status == NO_MORE_FILES:
                        break
                    flags = 0
                    off, length = struct.unpack_from("<HI", r.body, 2)
                    buf = r.data[off : off + length]
                    pos = 0
                    while pos < len(buf):
                        nxt = struct.unpack_from("<I", buf, pos)[0]
                        _ct, _at, wt, _chg, eof, _alloc, fattrs, nlen = struct.unpack_from(
                            "<QQQQQQII", buf, pos + 8
                        )
                        name = buf[pos + 64 : pos + 64 + nlen].decode("utf-16-le", "replace")
                        if name not in (".", ".."):
                            is_dir = bool(fattrs & ATTR_DIRECTORY)
                            out.append(RemoteEntry(name, is_dir, 0 if is_dir else eof,
                                                   _filetime_to_dt(wt)))  # fmt: skip
                        if nxt == 0:
                            break
                        pos += nxt
                return out
            finally:
                await self._close(fid)

    async def stat(self, path: str) -> RemoteEntry:
        async with self._lock:
            inner = await self._at(path)
            if inner is None:
                return RemoteEntry("/", True, 0, None)
            fid, entry = await self._create(inner, 0x00100080, FILE_OPEN, 0)
            await self._close(fid)
            if inner == "/":
                return RemoteEntry(posixpath.basename(path.rstrip("/")) or "/", True, 0,
                                   entry.mtime)  # fmt: skip
            return entry

    async def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        async with self._lock:
            path = await self._at(path, inside=True) or "/"
            fid, entry = await self._create(path, READ_ACCESS, FILE_OPEN, NON_DIRECTORY_FILE)
            try:
                pos = offset
                while pos < entry.size or entry.size == 0:
                    want = self.max_read
                    body = struct.pack("<HBBIQ", 49, 0x50, 0, want, pos) + fid + struct.pack(
                        "<IIIHHB", 0, 0, 0, 0, 0, 0
                    )  # fmt: skip
                    r = await self._call(READ, body, payload=want, allow=(END_OF_FILE,))
                    if r.status == END_OF_FILE:
                        break
                    data_off, _, length = struct.unpack_from("<BBI", r.body, 2)
                    chunk = r.data[data_off : data_off + length]
                    if not chunk:
                        break
                    pos += len(chunk)
                    yield chunk
            finally:
                await self._close(fid)

    async def write(self, path: str, src: Path) -> None:
        async with self._lock:
            path = await self._at(path, inside=True) or "/"
            fid, _ = await self._create(path, WRITE_ACCESS, FILE_OVERWRITE_IF, NON_DIRECTORY_FILE,
                                        0x80)  # fmt: skip
            try:
                pos = 0
                tail = struct.pack("<IIHHI", 0, 0, 0, 0, 0)
                async for chunk in file_chunks(src, self.max_write):
                    head = struct.pack("<HHIQ", 49, 112, len(chunk), pos)
                    await self._call(WRITE, head + fid + tail + chunk, payload=len(chunk))
                    pos += len(chunk)
            finally:
                await self._close(fid)

    async def mkdir(self, path: str) -> None:
        async with self._lock:
            path = await self._at(path, inside=True) or "/"
            fid, _ = await self._create(path, LIST_ACCESS, FILE_CREATE, DIRECTORY_FILE)
            await self._close(fid)

    async def _set_info(self, fid: bytes, cls: int, data: bytes) -> None:
        body = struct.pack("<HBBIHHI", 33, 1, cls, len(data), 96, 0, 0) + fid + data
        await self._call(SET_INFO, body)

    async def remove(self, path: str, is_dir: bool) -> None:
        async with self._lock:
            path = await self._at(path, inside=True) or "/"
            options = DIRECTORY_FILE if is_dir else NON_DIRECTORY_FILE
            fid, _ = await self._create(path, DELETE | 0x80, FILE_OPEN, options)
            try:
                await self._set_info(fid, 13, b"\x01")  # FileDispositionInformation
            finally:
                await self._close(fid)

    async def rename(self, old: str, new: str) -> None:
        async with self._lock:
            if self.root and old.strip("/").split("/")[0] != new.strip("/").split("/")[0]:
                raise ExternError("unsupported", "andere share")
            new = await self._at(new, inside=True) or "/"
            old = await self._at(old, inside=True) or "/"
            fid, _ = await self._create(old, DELETE | 0x80, FILE_OPEN, 0)
            try:
                target = _utf16(self._name(new))
                data = struct.pack("<B7sQI", 0, b"\0" * 7, 0, len(target)) + target
                await self._set_info(fid, 10, data)  # FileRenameInformation
            finally:
                await self._close(fid)
