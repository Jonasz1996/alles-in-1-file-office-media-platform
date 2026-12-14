"""NTLM en SPNEGO voor de SMB-server (plugin nas-smb): net genoeg om NTLMv2 te controleren en
een sessiesleutel af te leiden (MS-NLMP, RFC 4178). Geen Kerberos, geen NTLMv1.

MD4 en RC4 staan hier zelf in: OpenSSL 3 kent MD4 niet meer, en NTLM heeft ze allebei nodig.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
import time
from dataclasses import dataclass

NTLMSSP = b"NTLMSSP\0"
OID_SPNEGO = bytes.fromhex("2b0601050502")  # 1.3.6.1.5.5.2
OID_NTLM = bytes.fromhex("2b06010401823702020a")  # 1.3.6.1.4.1.311.2.2.10

UNICODE, REQUEST_TARGET, SIGN, SEAL = 0x1, 0x4, 0x10, 0x20
NTLM_KEY, ALWAYS_SIGN, TARGET_TYPE_SERVER = 0x200, 0x8000, 0x20000
EXTENDED, TARGET_INFO, VERSION = 0x80000, 0x800000, 0x2000000
F128, KEY_EXCH, F56 = 0x20000000, 0x40000000, 0x80000000
SUPPORTED = (UNICODE | REQUEST_TARGET | SIGN | SEAL | NTLM_KEY | ALWAYS_SIGN | EXTENDED
             | TARGET_INFO | VERSION | F128 | KEY_EXCH | F56)  # fmt: skip


# -- MD4 (RFC 1320) en RC4 ----------------------------------------------------------------------


def _rol(x: int, n: int) -> int:
    x &= 0xFFFFFFFF
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF


def md4(data: bytes) -> bytes:
    msg = data + b"\x80" + b"\0" * ((55 - len(data)) % 64) + struct.pack("<Q", len(data) * 8)
    a, b, c, d = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476
    for i in range(0, len(msg), 64):
        x = struct.unpack("<16I", msg[i : i + 64])
        aa, bb, cc, dd = a, b, c, d
        for k in range(16):
            s = (3, 7, 11, 19)[k % 4]
            f = (b & c) | (~b & d)
            a, b, c, d = d, _rol(a + f + x[k], s), b, c
        for k in range(16):
            s = (3, 5, 9, 13)[k % 4]
            g = (b & c) | (b & d) | (c & d)
            a, b, c, d = d, _rol(a + g + x[(k % 4) * 4 + k // 4] + 0x5A827999, s), b, c
        for k in range(16):
            s = (3, 9, 11, 15)[k % 4]
            h = b ^ c ^ d
            idx = (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)[k]
            a, b, c, d = d, _rol(a + h + x[idx] + 0x6ED9EBA1, s), b, c
        a, b, c, d = (
            (a + aa) & 0xFFFFFFFF,
            (b + bb) & 0xFFFFFFFF,
            (c + cc) & 0xFFFFFFFF,
            (d + dd) & 0xFFFFFFFF,
        )
    return struct.pack("<4I", a, b, c, d)


class Rc4:
    def __init__(self, key: bytes) -> None:
        s = list(range(256))
        j = 0
        for i in range(256):
            j = (j + s[i] + key[i % len(key)]) % 256
            s[i], s[j] = s[j], s[i]
        self.s, self.i, self.j = s, 0, 0

    def __call__(self, data: bytes) -> bytes:
        s, i, j = self.s, self.i, self.j
        out = bytearray(len(data))
        for n, byte in enumerate(data):
            i = (i + 1) % 256
            j = (j + s[i]) % 256
            s[i], s[j] = s[j], s[i]
            out[n] = byte ^ s[(s[i] + s[j]) % 256]
        self.i, self.j = i, j
        return bytes(out)


def nt_hash(password: str) -> bytes:
    """De NT-hash van een wachtwoord: MD4 van UTF-16LE."""
    return md4(password.encode("utf-16-le"))


def _hmac_md5(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.md5).digest()


# -- DER (alleen wat SPNEGO nodig heeft) ---------------------------------------------------------


def der(tag: int, value: bytes) -> bytes:
    n = len(value)
    if n < 0x80:
        size = bytes([n])
    elif n < 0x100:
        size = bytes([0x81, n])
    elif n < 0x10000:
        size = bytes([0x82]) + struct.pack(">H", n)
    else:
        size = bytes([0x84]) + struct.pack(">I", n)
    return bytes([tag]) + size + value


def der_items(data: bytes) -> list[tuple[int, bytes, bytes]]:
    """(tag, inhoud, het hele element) van de elementen na elkaar; fout = ValueError."""
    out = []
    pos = 0
    while pos < len(data):
        start = pos
        tag = data[pos]
        n = data[pos + 1]
        pos += 2
        if n & 0x80:
            k = n & 0x7F
            if k == 0 or k > 4 or pos + k > len(data):
                raise ValueError("der")
            n = int.from_bytes(data[pos : pos + k], "big")
            pos += k
        if pos + n > len(data):
            raise ValueError("der")
        out.append((tag, data[pos : pos + n], data[start : pos + n]))
        pos += n
    return out


@dataclass
class Token:
    ntlm: bytes  # het NTLMSSP-bericht
    mech_types: bytes | None  # de DER van mechTypes (voor de mechListMIC)
    spnego: bool  # in SPNEGO verpakt (dan antwoorden we ook zo)


def unwrap(blob: bytes) -> Token:
    """Het NTLMSSP-bericht uit een security buffer (SPNEGO NegTokenInit of NegTokenResp, of
    kaal NTLMSSP)."""
    if blob.startswith(NTLMSSP):
        return Token(blob, None, False)
    mech_types: bytes | None = None
    ntlm: bytes | None = None

    def walk(data: bytes, depth: int) -> None:
        nonlocal mech_types, ntlm
        if depth > 8:
            return
        for tag, value, _whole in der_items(data):
            if tag == 0x04 and value.startswith(NTLMSSP) and ntlm is None:
                ntlm = value
            elif tag == 0xA0 and depth >= 1 and mech_types is None and value[:1] == b"\x30":
                # [0] mechTypes in NegTokenInit: SEQUENCE OF OID
                inner = der_items(value)
                if (
                    inner
                    and inner[0][0] == 0x30
                    and all(t == 0x06 for t, _, _ in der_items(inner[0][1]))
                ):
                    mech_types = inner[0][2]
                    continue
                walk(value, depth + 1)
            elif tag & 0x20 or tag in (0x60,):
                walk(value, depth + 1)
            elif tag == 0x06:
                continue

    try:
        walk(blob, 0)
    except (ValueError, IndexError):
        raise ValueError("spnego") from None
    if ntlm is None:
        raise ValueError("geen ntlm")
    return Token(ntlm, mech_types, True)


def neg_token_init() -> bytes:
    """De security buffer van NEGOTIATE: alleen NTLMSSP."""
    mechs = der(0x30, der(0x06, OID_NTLM))
    init = der(0xA0, der(0x30, der(0xA0, mechs)))
    return der(0x60, der(0x06, OID_SPNEGO) + init)


def neg_token_resp(state: int, token: bytes | None = None, mic: bytes | None = None) -> bytes:
    """NegTokenResp; state 0 = klaar, 1 = nog een ronde, 2 = geweigerd."""
    body = der(0xA0, der(0x0A, bytes([state])))
    if state == 1:
        body += der(0xA1, der(0x06, OID_NTLM))
    if token is not None:
        body += der(0xA2, der(0x04, token))
    if mic is not None:
        body += der(0xA3, der(0x04, mic))
    return der(0xA1, der(0x30, body))


# -- NTLM ---------------------------------------------------------------------------------------


def _filetime(t: float | None = None) -> int:
    return int(((time.time() if t is None else t) + 11644473600) * 10_000_000)


def _field(msg: bytes, at: int) -> bytes:
    n, _, offset = struct.unpack_from("<HHI", msg, at)
    if offset + n > len(msg):
        raise ValueError("ntlm")
    return msg[offset : offset + n]


@dataclass
class Challenge:
    flags: int
    server_challenge: bytes
    message: bytes


def challenge(negotiate: bytes, name: str = "PLATFORM") -> Challenge:
    """Het CHALLENGE-bericht op een NEGOTIATE van de client."""
    if not negotiate.startswith(NTLMSSP) or struct.unpack_from("<I", negotiate, 8)[0] != 1:
        raise ValueError("ntlm")
    client = struct.unpack_from("<I", negotiate, 12)[0]
    flags = (client & SUPPORTED) | TARGET_TYPE_SERVER | TARGET_INFO | UNICODE | NTLM_KEY
    if client & EXTENDED:
        flags |= EXTENDED
    flags |= VERSION
    target = name.encode("utf-16-le")
    info = b""
    for av_id, value in (
        (2, target), (1, target), (4, name.lower().encode("utf-16-le")),
        (3, name.lower().encode("utf-16-le")),
    ):  # fmt: skip
        info += struct.pack("<HH", av_id, len(value)) + value
    info += struct.pack("<HHQ", 7, 8, _filetime()) + struct.pack("<HH", 0, 0)
    server_challenge = os.urandom(8)
    head = 56
    msg = (
        NTLMSSP
        + struct.pack("<I", 2)
        + struct.pack("<HHI", len(target), len(target), head)
        + struct.pack("<I", flags)
        + server_challenge
        + b"\0" * 8
        + struct.pack("<HHI", len(info), len(info), head + len(target))
        + bytes([10, 0]) + struct.pack("<H", 19041) + b"\0\0\0\x0f"  # versie (ter info)
        + target
        + info
    )  # fmt: skip
    return Challenge(flags, server_challenge, msg)


@dataclass
class Authenticate:
    user: str
    domain: str
    workstation: str
    nt_response: bytes
    encrypted_key: bytes
    flags: int


def parse_authenticate(msg: bytes) -> Authenticate:
    if not msg.startswith(NTLMSSP) or struct.unpack_from("<I", msg, 8)[0] != 3:
        raise ValueError("ntlm")
    flags = struct.unpack_from("<I", msg, 60)[0]

    def text(at: int) -> str:
        raw = _field(msg, at)
        return raw.decode("utf-16-le" if flags & UNICODE else "latin-1", "replace")

    return Authenticate(
        user=text(36),
        domain=text(28),
        workstation=text(44),
        nt_response=_field(msg, 20),
        encrypted_key=_field(msg, 52),
        flags=flags,
    )


def verify(auth: Authenticate, server_challenge: bytes, nt: bytes) -> bytes | None:
    """De sessiesleutel als het NTLMv2-antwoord bij deze NT-hash hoort, anders None."""
    if len(auth.nt_response) < 48:  # NTLMv1 of anoniem: niet
        return None
    proof, blob = auth.nt_response[:16], auth.nt_response[16:]
    key = _hmac_md5(nt, (auth.user.upper() + auth.domain).encode("utf-16-le"))
    if not hmac.compare_digest(_hmac_md5(key, server_challenge + blob), proof):
        return None
    base = _hmac_md5(key, proof)
    if auth.flags & KEY_EXCH and len(auth.encrypted_key) == 16:
        return Rc4(base)(auth.encrypted_key)
    return base


class Signer:
    """NTLM-ondertekening van server naar client (voor de mechListMIC van SPNEGO)."""

    def __init__(self, session_key: bytes, flags: int) -> None:
        magic = b"session key to server-to-client signing key magic constant\0"
        self.sign_key = hashlib.md5(session_key + magic).digest()
        seal = b"session key to server-to-client sealing key magic constant\0"
        self.seal = Rc4(hashlib.md5(session_key + seal).digest())
        self.flags = flags
        self.seq = 0

    def mic(self, data: bytes) -> bytes:
        seq = struct.pack("<I", self.seq)
        self.seq += 1
        digest = _hmac_md5(self.sign_key, seq + data)[:8]
        if self.flags & KEY_EXCH:
            digest = self.seal(digest)
        return struct.pack("<I", 1) + digest + seq
