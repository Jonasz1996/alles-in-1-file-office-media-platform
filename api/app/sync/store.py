"""De index van Synchroniseren in de database (tabellen sync_*, migratie 0052).

Per gedeelde map en per apparaat één regel per pad (SyncFile); device "" (LOCAL) is het platform
zelf. De motor (app/sync/engine.py) is de enige die schrijft; de web-app leest alleen.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SyncFile, SyncRemote
from app.sync import proto

LOCAL = ""
HASH_LEN = 32
EMPTY_HASH = hashlib.sha256(b"").digest()
BATCH = 400


def i64(u: int) -> int:
    """uint64 (protocol) → int64 (BigInteger in de database)."""
    u &= (1 << 64) - 1
    return u - (1 << 64) if u >= 1 << 63 else u


def u64(i: int) -> int:
    return i + (1 << 64) if i < 0 else i


def key_of(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()[:32]


def pack_blocks(blocks: Iterable[proto.Block]) -> bytes:
    out = bytearray()
    for b in blocks:
        if len(b.hash) != HASH_LEN:
            raise proto.ProtoError("bloksom")
        out += b.hash
    return bytes(out)


def hashes_of(packed: bytes) -> list[bytes]:
    return [packed[i : i + HASH_LEN] for i in range(0, len(packed), HASH_LEN)]


def unpack_blocks(packed: bytes, size: int, block_size: int) -> list[proto.Block]:
    """De blokken terug: elk block_size groot, het laatste de rest. Een leeg bestand heeft één
    blok van 0 bytes (zoals Syncthing)."""
    hashes = hashes_of(packed)
    if size <= 0:
        return [proto.Block(0, 0, hashes[0] if hashes else EMPTY_HASH)]
    bs = block_size or proto.MIN_BLOCK
    out = []
    for i, h in enumerate(hashes):
        offset = i * bs
        out.append(proto.Block(offset, max(0, min(bs, size - offset)), h))
    return out


def blocks_regular(fi: proto.FileInfo) -> bool:
    """Kloppen de blokken met block_size (zo bewaren we ze)? Anders is het bestand niet te
    gebruiken."""
    if fi.type != proto.FILE or fi.deleted or fi.invalid:
        return True
    if fi.size == 0:
        return len(fi.blocks) <= 1
    bs = fi.block_size or (fi.blocks[0].size if fi.blocks else proto.MIN_BLOCK)
    expected = (fi.size + bs - 1) // bs
    if len(fi.blocks) != expected:
        return False
    return all(b.offset == i * bs for i, b in enumerate(fi.blocks))


def block_size_of(fi: proto.FileInfo) -> int:
    if fi.block_size:
        return fi.block_size
    if fi.blocks and fi.blocks[0].size and len(fi.blocks) > 1:
        return fi.blocks[0].size
    return proto.MIN_BLOCK


@dataclass
class Row:
    """Een regel zonder de blokken (genoeg om te vergelijken)."""

    device: str
    name: str
    type: int
    size: int
    modified_s: int
    modified_ns: int
    modified_by: int
    version: proto.Vector
    deleted: bool
    invalid: bool
    sequence: int
    block_size: int
    blocks_hash: bytes
    node_id: uuid.UUID | None = None
    blob: str | None = None
    local_changed: bool = False
    permissions: int = 0
    no_permissions: bool = True

    @property
    def is_dir(self) -> bool:
        return self.type == proto.DIRECTORY

    @property
    def is_file(self) -> bool:
        return self.type == proto.FILE

    @property
    def valid(self) -> bool:
        return not self.invalid and not self.local_changed


ROW_COLUMNS = (
    SyncFile.device,
    SyncFile.name,
    SyncFile.type,
    SyncFile.size,
    SyncFile.modified_s,
    SyncFile.modified_ns,
    SyncFile.modified_by,
    SyncFile.version,
    SyncFile.deleted,
    SyncFile.invalid,
    SyncFile.sequence,
    SyncFile.block_size,
    SyncFile.blocks_hash,
    SyncFile.node_id,
    SyncFile.blob,
    SyncFile.local_changed,
    SyncFile.permissions,
    SyncFile.no_permissions,
)


def _row(r) -> Row:
    return Row(
        device=r[0], name=r[1], type=r[2], size=r[3], modified_s=r[4], modified_ns=r[5],
        modified_by=u64(r[6]), version=proto.decode_vector(r[7] or b""), deleted=bool(r[8]),
        invalid=bool(r[9]), sequence=r[10], block_size=r[11], blocks_hash=r[12] or b"",
        node_id=r[13], blob=r[14], local_changed=bool(r[15]), permissions=r[16] or 0,
        no_permissions=bool(r[17]),
    )  # fmt: skip


async def rows(
    session: AsyncSession, folder_pk: uuid.UUID, devices: Iterable[str] | None = None
) -> list[Row]:
    """Alle regels van de map (zonder blokken), van deze apparaten (None = alle)."""
    query = select(*ROW_COLUMNS).where(SyncFile.folder_id == folder_pk)
    if devices is not None:
        query = query.where(SyncFile.device.in_(list(devices)))
    out: list[Row] = []
    async for part in (await session.stream(query)).partitions(1000):
        out.extend(_row(r) for r in part)
    return out


async def full(
    session: AsyncSession, folder_pk: uuid.UUID, device: str, name: str
) -> SyncFile | None:
    return await session.get(SyncFile, (folder_pk, device, key_of(name)))


async def since(
    session: AsyncSession, folder_pk: uuid.UUID, device: str, after: int, limit: int
) -> list[SyncFile]:
    found = await session.scalars(
        select(SyncFile)
        .where(
            SyncFile.folder_id == folder_pk,
            SyncFile.device == device,
            SyncFile.sequence > after,
        )
        .order_by(SyncFile.sequence)
        .limit(limit)
    )
    return list(found)


async def max_sequence(session: AsyncSession, folder_pk: uuid.UUID, device: str) -> int:
    value = await session.scalar(
        select(func.max(SyncFile.sequence)).where(
            SyncFile.folder_id == folder_pk, SyncFile.device == device
        )
    )
    return int(value or 0)


def values(
    folder_pk: uuid.UUID,
    device: str,
    fi: proto.FileInfo,
    *,
    node_id: uuid.UUID | None = None,
    blob: str | None = None,
    local_changed: bool = False,
    packed: bytes | None = None,
) -> dict:
    blocks = packed if packed is not None else pack_blocks(fi.blocks)
    if fi.type != proto.FILE or fi.deleted:
        blocks = b""
    return {
        "folder_id": folder_pk,
        "device": device,
        "key": key_of(fi.name),
        "name": fi.name,
        "type": fi.type,
        "size": fi.size,
        "permissions": fi.permissions,
        "modified_s": fi.modified_s,
        "modified_ns": fi.modified_ns,
        "modified_by": i64(fi.modified_by),
        "deleted": fi.deleted,
        "invalid": fi.invalid,
        "no_permissions": fi.no_permissions,
        "version": proto.encode_vector(fi.version),
        "sequence": fi.sequence,
        "block_size": block_size_of(fi) if fi.type == proto.FILE and not fi.deleted else 0,
        "blocks": blocks,
        # Altijd zelf berekend (sha256 van de sterke bloksommen achter elkaar): wat de andere
        # kant stuurt, kan zijn zwakke sommen meetellen, en dan is gelijke inhoud niet gelijk
        "blocks_hash": hashlib.sha256(blocks).digest() if blocks else b"",
        "symlink_target": fi.symlink_target or b"",
        "node_id": node_id,
        "blob": blob,
        "local_changed": local_changed,
    }


async def put(session: AsyncSession, items: list[dict]) -> None:
    """Regels erin (een bestaande met dezelfde sleutel wordt vervangen). Zonder commit."""
    for i in range(0, len(items), BATCH):
        part = items[i : i + BATCH]
        by_place: dict[tuple, list[str]] = {}
        for item in part:
            by_place.setdefault((item["folder_id"], item["device"]), []).append(item["key"])
        for (folder_pk, device), keys in by_place.items():
            await session.execute(
                delete(SyncFile).where(
                    SyncFile.folder_id == folder_pk,
                    SyncFile.device == device,
                    SyncFile.key.in_(keys),
                )
            )
        # Twee keer dezelfde sleutel in één lading: de laatste telt
        last = {(it["folder_id"], it["device"], it["key"]): it for it in part}
        await session.execute(insert(SyncFile), list(last.values()))


async def change(
    session: AsyncSession, folder_pk: uuid.UUID, device: str, name: str, **columns
) -> None:
    """Alleen deze kolommen van één regel (de blokken blijven). Zonder commit."""
    if "version" in columns and isinstance(columns["version"], dict):
        columns["version"] = proto.encode_vector(columns["version"])
    await session.execute(
        update(SyncFile)
        .where(
            SyncFile.folder_id == folder_pk,
            SyncFile.device == device,
            SyncFile.key == key_of(name),
        )
        .values(**columns)
    )


async def drop(session: AsyncSession, folder_pk: uuid.UUID, device: str) -> None:
    await session.execute(
        delete(SyncFile).where(SyncFile.folder_id == folder_pk, SyncFile.device == device)
    )


async def remote_index(session: AsyncSession, folder_pk: uuid.UUID, device: str) -> int:
    row = await session.get(SyncRemote, (folder_pk, device))
    return u64(row.index_id) if row is not None else 0


async def set_remote_index(
    session: AsyncSession, folder_pk: uuid.UUID, device: str, index_id: int
) -> None:
    row = await session.get(SyncRemote, (folder_pk, device))
    if row is None:
        session.add(SyncRemote(folder_id=folder_pk, device=device, index_id=i64(index_id)))
    else:
        row.index_id = i64(index_id)


def to_info(f: SyncFile, *, for_wire: bool = True) -> proto.FileInfo:
    fi = proto.FileInfo(
        name=f.name,
        type=f.type,
        size=f.size,
        permissions=f.permissions,
        modified_s=f.modified_s,
        modified_ns=f.modified_ns,
        modified_by=u64(f.modified_by),
        deleted=f.deleted,
        invalid=f.invalid or (for_wire and f.local_changed),
        no_permissions=f.no_permissions,
        version=proto.decode_vector(f.version or b""),
        sequence=f.sequence,
        block_size=f.block_size if f.type == proto.FILE and not f.deleted else 0,
        symlink_target=f.symlink_target or b"",
        blocks_hash=f.blocks_hash or b"",
    )
    if f.type == proto.FILE and not f.deleted:
        fi.blocks = unpack_blocks(f.blocks or b"", f.size, f.block_size)
    return fi


@dataclass
class Summary:
    """Wat de web-app per map toont."""

    global_files: int = 0
    global_dirs: int = 0
    global_deleted: int = 0
    global_bytes: int = 0
    local_files: int = 0
    local_dirs: int = 0
    local_bytes: int = 0
    need_items: int = 0
    need_bytes: int = 0
    need_deletes: int = 0
    local_changes: int = 0
    completion: dict[str, float] = field(default_factory=dict)
    remote_need: dict[str, int] = field(default_factory=dict)

    def public(self) -> dict:
        return {
            "global": {
                "files": self.global_files,
                "dirs": self.global_dirs,
                "deleted": self.global_deleted,
                "bytes": self.global_bytes,
            },
            "local": {
                "files": self.local_files,
                "dirs": self.local_dirs,
                "bytes": self.local_bytes,
            },
            "need": {
                "items": self.need_items,
                "bytes": self.need_bytes,
                "deletes": self.need_deletes,
            },
            "local_changes": self.local_changes,
            "completion": self.completion,
            "remote_need": self.remote_need,
        }
