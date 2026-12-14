"""Het Block Exchange Protocol (BEP v1) van Syncthing: de berichten als protobuf, zelf
gecodeerd (geen protobuf-bibliotheek). Alleen de velden die het platform gebruikt; onbekende
velden worden overgeslagen, zoals protobuf het wil.

Veldnummers uit lib/protocol/bep.proto van Syncthing (zie docs/synchroniseren.md).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

HELLO_MAGIC = 0x2EA7D90B
LOCAL_MAGIC = 0x2EA7D90B

# Soorten berichten (Header.type)
CLUSTER_CONFIG, INDEX, INDEX_UPDATE, REQUEST, RESPONSE = 0, 1, 2, 3, 4
DOWNLOAD_PROGRESS, PING, CLOSE = 5, 6, 7
# Header.compression
NONE, LZ4 = 0, 1
# FileInfo.type
FILE, DIRECTORY, SYMLINK_FILE, SYMLINK_DIRECTORY, SYMLINK = 0, 1, 2, 3, 4
# Response.code
NO_ERROR, GENERIC, NO_SUCH_FILE, INVALID_FILE = 0, 1, 2, 3
# Folder.type (v2) / read_only (v1: 1 = alleen verzenden)
SEND_RECEIVE, SEND_ONLY, RECEIVE_ONLY, RECEIVE_ENCRYPTED = 0, 1, 2, 3

U64 = 1 << 64


class ProtoError(ValueError):
    pass


# -- codering ---------------------------------------------------------------------------------


def varint(n: int) -> bytes:
    if n < 0:
        n += U64
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_varint(data: bytes, pos: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        if pos >= len(data) or shift > 63:
            raise ProtoError("varint")
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def signed(v: int) -> int:
    return v - U64 if v >= 1 << 63 else v


class W:
    def __init__(self) -> None:
        self.buf = bytearray()

    def int(self, f: int, v: int | bool) -> W:
        if v:
            self.buf += varint(f << 3) + varint(int(v))
        return self

    def bytes(self, f: int, b: bytes, always: bool = False) -> W:
        if b or always:
            self.buf += varint(f << 3 | 2) + varint(len(b)) + b
        return self

    def str(self, f: int, s: str) -> W:
        return self.bytes(f, s.encode("utf-8", "surrogateescape"))

    def msg(self, f: int, b: bytes) -> W:
        return self.bytes(f, b, always=True)

    def done(self) -> bytes:
        return bytes(self.buf)


class R:
    """Een ontleed bericht: veldnummer → lijst van waarden (int of bytes)."""

    def __init__(self, data: bytes) -> None:
        self.f: dict[int, list] = {}
        pos = 0
        n = len(data)
        while pos < n:
            key, pos = read_varint(data, pos)
            num, wt = key >> 3, key & 7
            if wt == 0:
                v, pos = read_varint(data, pos)
            elif wt == 2:
                size, pos = read_varint(data, pos)
                if pos + size > n:
                    raise ProtoError("lengte")
                v = data[pos : pos + size]
                pos += size
            elif wt == 1:
                v = int.from_bytes(data[pos : pos + 8], "little")
                pos += 8
            elif wt == 5:
                v = int.from_bytes(data[pos : pos + 4], "little")
                pos += 4
            else:
                raise ProtoError(f"draadtype {wt}")
            self.f.setdefault(num, []).append(v)

    def int(self, f: int, default: int = 0) -> int:
        v = self.f.get(f)
        return v[-1] if v and isinstance(v[-1], int) else default

    def sint(self, f: int) -> int:
        return signed(self.int(f))

    def bool(self, f: int) -> bool:
        return bool(self.int(f))

    def bytes(self, f: int) -> bytes:
        v = self.f.get(f)
        return bytes(v[-1]) if v and isinstance(v[-1], (bytes, bytearray)) else b""

    def str(self, f: int) -> str:
        return self.bytes(f).decode("utf-8", "surrogateescape")

    def all(self, f: int) -> list[bytes]:
        return [bytes(v) for v in self.f.get(f, []) if isinstance(v, (bytes, bytearray))]


# -- berichten --------------------------------------------------------------------------------


@dataclass
class Hello:
    device_name: str = ""
    client_name: str = ""
    client_version: str = ""

    def encode(self) -> bytes:
        return (W().str(1, self.device_name).str(2, self.client_name)
                .str(3, self.client_version).done())  # fmt: skip

    @classmethod
    def decode(cls, data: bytes) -> Hello:
        r = R(data)
        return cls(r.str(1), r.str(2), r.str(3))


@dataclass
class Header:
    type: int
    compression: int = NONE

    def encode(self) -> bytes:
        return W().int(1, self.type).int(2, self.compression).done()

    @classmethod
    def decode(cls, data: bytes) -> Header:
        r = R(data)
        return cls(r.int(1), r.int(2))


@dataclass
class Device:
    id: bytes
    name: str = ""
    addresses: list[str] = field(default_factory=list)
    compression: int = 0
    cert_name: str = ""
    max_sequence: int = 0
    introducer: bool = False
    index_id: int = 0
    encryption_password_token: bytes = b""

    def encode(self) -> bytes:
        w = W().bytes(1, self.id).str(2, self.name)
        for a in self.addresses:
            w.str(3, a)
        return (w.int(4, self.compression).str(5, self.cert_name).int(6, self.max_sequence)
                .int(7, self.introducer).int(8, self.index_id)
                .bytes(10, self.encryption_password_token).done())  # fmt: skip

    @classmethod
    def decode(cls, data: bytes) -> Device:
        r = R(data)
        return cls(
            id=r.bytes(1), name=r.str(2), addresses=[a.decode() for a in r.all(3)],
            compression=r.int(4), cert_name=r.str(5), max_sequence=r.sint(6),
            introducer=r.bool(7), index_id=r.int(8), encryption_password_token=r.bytes(10),
        )  # fmt: skip


@dataclass
class Folder:
    id: str
    label: str = ""
    type: int = SEND_RECEIVE  # v1: veld 3 = read_only (1 = alleen verzenden)
    paused: bool = False
    devices: list[Device] = field(default_factory=list)

    def encode(self) -> bytes:
        w = W().str(1, self.id).str(2, self.label).int(3, self.type).int(7, self.paused)
        for d in self.devices:
            w.msg(16, d.encode())
        return w.done()

    @classmethod
    def decode(cls, data: bytes) -> Folder:
        r = R(data)
        return cls(r.str(1), r.str(2), r.int(3), r.bool(7), [Device.decode(d) for d in r.all(16)])


@dataclass
class ClusterConfig:
    folders: list[Folder] = field(default_factory=list)

    def encode(self) -> bytes:
        w = W()
        for f in self.folders:
            w.msg(1, f.encode())
        return w.done()

    @classmethod
    def decode(cls, data: bytes) -> ClusterConfig:
        return cls([Folder.decode(f) for f in R(data).all(1)])


Vector = dict[int, int]  # korte apparaat-ID → teller


def encode_vector(v: Vector) -> bytes:
    w = W()
    for k in sorted(v):
        w.msg(1, W().int(1, k).int(2, v[k]).done())
    return w.done()


def decode_vector(data: bytes) -> Vector:
    out: Vector = {}
    for c in R(data).all(1):
        r = R(c)
        out[r.int(1)] = r.int(2)
    return out


@dataclass
class Block:
    offset: int
    size: int
    hash: bytes
    weak_hash: int = 0

    def encode(self) -> bytes:
        return (W().int(1, self.offset).int(2, self.size).bytes(3, self.hash)
                .int(4, self.weak_hash).done())  # fmt: skip

    @classmethod
    def decode(cls, data: bytes) -> Block:
        r = R(data)
        return cls(r.sint(1), r.sint(2), r.bytes(3), r.int(4))


def blocks_hash(blocks: list[Block]) -> bytes:
    h = hashlib.sha256()
    for b in blocks:
        h.update(b.hash)
    return h.digest()


@dataclass
class FileInfo:
    name: str
    type: int = FILE
    size: int = 0
    permissions: int = 0o644
    modified_s: int = 0
    modified_ns: int = 0
    modified_by: int = 0
    deleted: bool = False
    invalid: bool = False
    no_permissions: bool = True
    version: Vector = field(default_factory=dict)
    sequence: int = 0
    block_size: int = 0
    blocks: list[Block] = field(default_factory=list)
    symlink_target: bytes = b""
    blocks_hash: bytes = b""

    def encode(self) -> bytes:
        w = (W().str(1, self.name).int(2, self.type).int(3, self.size).int(4, self.permissions)
             .int(5, self.modified_s).int(6, self.deleted).int(7, self.invalid)
             .int(8, self.no_permissions))  # fmt: skip
        w.msg(9, encode_vector(self.version))
        w.int(10, self.sequence).int(11, self.modified_ns).int(12, self.modified_by)
        w.int(13, self.block_size)
        for b in self.blocks:
            w.msg(16, b.encode())
        w.bytes(17, self.symlink_target).bytes(18, self.blocks_hash)
        return w.done()

    @classmethod
    def decode(cls, data: bytes) -> FileInfo:
        r = R(data)
        return cls(
            name=r.str(1), type=r.int(2), size=r.sint(3), permissions=r.int(4),
            modified_s=r.sint(5), deleted=r.bool(6), invalid=r.bool(7),
            no_permissions=r.bool(8), version=decode_vector(r.bytes(9)), sequence=r.sint(10),
            modified_ns=r.sint(11), modified_by=r.int(12), block_size=r.sint(13),
            blocks=[Block.decode(b) for b in r.all(16)], symlink_target=r.bytes(17),
            blocks_hash=r.bytes(18),
        )  # fmt: skip

    @property
    def is_dir(self) -> bool:
        return self.type == DIRECTORY

    @property
    def is_symlink(self) -> bool:
        return self.type in (SYMLINK, SYMLINK_FILE, SYMLINK_DIRECTORY)


@dataclass
class Index:
    folder: str
    files: list[FileInfo] = field(default_factory=list)

    def encode(self) -> bytes:
        w = W().str(1, self.folder)
        for f in self.files:
            w.msg(2, f.encode())
        return w.done()

    @classmethod
    def decode(cls, data: bytes) -> Index:
        r = R(data)
        return cls(r.str(1), [FileInfo.decode(f) for f in r.all(2)])


@dataclass
class Request:
    id: int
    folder: str
    name: str
    offset: int
    size: int
    hash: bytes = b""
    from_temporary: bool = False
    weak_hash: int = 0
    block_no: int = 0

    def encode(self) -> bytes:
        return (W().int(1, self.id).str(2, self.folder).str(3, self.name).int(4, self.offset)
                .int(5, self.size).bytes(6, self.hash).int(7, self.from_temporary)
                .int(8, self.weak_hash).int(9, self.block_no).done())  # fmt: skip

    @classmethod
    def decode(cls, data: bytes) -> Request:
        r = R(data)
        return cls(r.sint(1), r.str(2), r.str(3), r.sint(4), r.sint(5), r.bytes(6), r.bool(7),
                   r.int(8), r.sint(9))  # fmt: skip


@dataclass
class Response:
    id: int
    data: bytes = b""
    code: int = NO_ERROR

    def encode(self) -> bytes:
        return W().int(1, self.id).bytes(2, self.data).int(3, self.code).done()

    @classmethod
    def decode(cls, data: bytes) -> Response:
        r = R(data)
        return cls(r.sint(1), r.bytes(2), r.int(3))


@dataclass
class Close:
    reason: str = ""

    def encode(self) -> bytes:
        return W().str(1, self.reason).done()

    @classmethod
    def decode(cls, data: bytes) -> Close:
        return cls(R(data).str(1))


@dataclass
class Announce:
    """Lokale ontdekking (UDP 21027): wie ben ik en waar luister ik."""

    id: bytes
    addresses: list[str] = field(default_factory=list)
    instance_id: int = 0

    def encode(self) -> bytes:
        w = W().bytes(1, self.id)
        for a in self.addresses:
            w.str(2, a)
        return w.int(3, self.instance_id).done()

    @classmethod
    def decode(cls, data: bytes) -> Announce:
        r = R(data)
        return cls(r.bytes(1), [a.decode() for a in r.all(2)], r.sint(3))


# -- versievectoren -----------------------------------------------------------------------------

EQUAL, GREATER, LESSER, CONCURRENT_GREATER, CONCURRENT_LESSER = 0, 1, 2, 3, 4


def compare(a: Vector, b: Vector) -> int:
    """Zoals Vector.Compare van Syncthing (de volgorde van de ID's beslist bij gelijktijdig)."""
    result = EQUAL
    for k in sorted(set(a) | set(b)):
        av, bv = a.get(k, 0), b.get(k, 0)
        if av > bv:
            if result == LESSER:
                return CONCURRENT_LESSER
            result = GREATER
        elif av < bv:
            if result == GREATER:
                return CONCURRENT_GREATER
            result = LESSER
    return result


def concurrent(order: int) -> bool:
    return order in (CONCURRENT_GREATER, CONCURRENT_LESSER)


def updated(v: Vector, me: int, now: int) -> Vector:
    out = dict(v)
    out[me] = max(out.get(me, 0) + 1, now)
    return out


def merged(a: Vector, b: Vector) -> Vector:
    out = dict(a)
    for k, val in b.items():
        out[k] = max(out.get(k, 0), val)
    return out


def wins_conflict(f: FileInfo, other: FileInfo) -> bool:
    """FileInfo.WinsConflict van Syncthing: geldig wint, wijzigen wint van verwijderen, dan de
    nieuwste wijziging, dan de versievector."""
    if f.invalid != other.invalid:
        return not f.invalid
    if not f.deleted and other.deleted:
        return True
    if f.deleted and not other.deleted:
        return False
    mine, theirs = (f.modified_s, f.modified_ns), (other.modified_s, other.modified_ns)
    if mine != theirs:
        return mine > theirs
    return compare(f.version, other.version) == CONCURRENT_GREATER


# -- blokken ----------------------------------------------------------------------------------

MIN_BLOCK = 128 * 1024
MAX_BLOCK = 16 * 1024 * 1024
DESIRED_BLOCKS = 2000


def block_size(size: int) -> int:
    """Zoals Syncthing: de kleinste macht van 2 (128 KiB-16 MiB) met hooguit ±2000 blokken."""
    bs = MIN_BLOCK
    while bs < MAX_BLOCK and size >= DESIRED_BLOCKS * bs:
        bs *= 2
    return bs
