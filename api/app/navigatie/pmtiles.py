"""PMTiles v3 lezen, uitsnijden en serveren (plugin navigatie, docs/navigatie.md).

Een eigen implementatie van de specificatie (github.com/protomaps/PMTiles, spec/v3), zonder de
Go-tool `pmtiles`: het platform haalt een regio uit de dagelijkse wereldkaart van Protomaps met
HTTP-range-verzoeken en schrijft één bestand per regio. Daarna serveert het tegels uit die
bestanden (een tegel opzoeken = de wortelmap en hooguit één bladmap, beide in het geheugen).

Indeling van wat we schrijven (de specificatie laat de volgorde van de secties vrij, alleen de
wortelmap moet binnen de eerste 16 KiB liggen):

    [kop 127 B][wortelmap][opvulling tot 16 KiB][tegeldata][metadata][bladmappen]

Zo kan de tegeldata meteen naar het bestand stromen terwijl ze binnenkomt.
"""

from __future__ import annotations

import bisect
import gzip
import json
import math
import os
import struct
import threading
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

HEADER_LEN = 127
ROOT_MAX = 16384
MAGIC = b"PMTiles"

# Compressie (kop, bytes 97 en 98)
C_UNKNOWN, C_NONE, C_GZIP, C_BROTLI, C_ZSTD = 0, 1, 2, 3, 4
# Soort tegel (byte 99)
T_UNKNOWN, T_MVT, T_PNG, T_JPEG, T_WEBP, T_AVIF = 0, 1, 2, 3, 4, 5


class PMTilesFout(Exception):
    """Geen geldig PMTiles v3-bestand (of een soort die we niet kennen)."""


# --- tegel-ID's (Hilbert-curve per zoomniveau) ---


def zxy_to_id(z: int, x: int, y: int) -> int:
    if z < 0 or z > 31:
        raise ValueError("zoom buiten 0-31")
    n = 1 << z
    if not (0 <= x < n and 0 <= y < n):
        raise ValueError("tegel buiten het zoomniveau")
    acc = ((1 << (2 * z)) - 1) // 3
    s = n >> 1
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        acc += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                x = s - 1 - (x & (s - 1))
                y = s - 1 - (y & (s - 1))
            else:
                x, y = x & (s - 1), y & (s - 1)
            x, y = y, x
        else:
            x, y = x & (s - 1), y & (s - 1)
        s >>= 1
    return acc


def id_to_zxy(tile_id: int) -> tuple[int, int, int]:
    z, acc = 0, 0
    while True:
        count = 1 << (2 * z)
        if tile_id < acc + count:
            break
        acc += count
        z += 1
        if z > 31:
            raise ValueError("tegel-ID te groot")
    d = tile_id - acc
    x = y = 0
    s = 1
    n = 1 << z
    while s < n:
        rx = 1 & (d // 2)
        ry = 1 & (d ^ rx)
        if ry == 0:
            if rx == 1:
                x = s - 1 - x
                y = s - 1 - y
            x, y = y, x
        x += s * rx
        y += s * ry
        d //= 4
        s *= 2
    return z, x, y


def zoom_base(z: int) -> int:
    return ((1 << (2 * z)) - 1) // 3


# --- een gebied als bereiken van tegel-ID's ---

BBox = tuple[float, float, float, float]  # west, zuid, oost, noord (graden)


def lon_to_x(lon: float, z: int) -> int:
    n = 1 << z
    return min(n - 1, max(0, int(math.floor((lon + 180.0) / 360.0 * n))))


def lat_to_y(lat: float, z: int) -> int:
    n = 1 << z
    lat = max(-85.0511, min(85.0511, lat))
    r = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(r)) / math.pi) / 2.0 * n
    return min(n - 1, max(0, int(math.floor(y))))


def tile_bbox(z: int, x: int, y: int) -> BBox:
    n = 1 << z

    def lat(yy: int) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))

    return (x / n * 360.0 - 180.0, lat(y + 1), (x + 1) / n * 360.0 - 180.0, lat(y))


def ranges_for(bboxes: Iterable[BBox], minzoom: int, maxzoom: int) -> list[tuple[int, int]]:
    """De tegel-ID's die een of meer gebieden raken, als gesorteerde, samengevoegde bereiken
    [begin, eind). Per zoomniveau via de quadtree: een knoop die helemaal binnen een gebied ligt,
    is op elk dieper niveau één aaneengesloten stuk van de Hilbert-curve. Zo blijft ook Europa op
    zoom 15 een lijst van duizenden bereiken in plaats van tientallen miljoenen tegels."""
    rects: list[tuple[int, int, int, int]] = []  # in tegels op maxzoom: x0, y0, x1, y1 (incl.)
    for w, s, e, n in bboxes:
        if e < w:
            raise ValueError("oost ligt west van west")
        rects.append(
            (lon_to_x(w, maxzoom), lat_to_y(n, maxzoom), lon_to_x(e, maxzoom), lat_to_y(s, maxzoom))
        )
    out: list[tuple[int, int]] = []
    for z in range(minzoom, maxzoom + 1):
        shift = maxzoom - z
        zr = [(a >> shift, b >> shift, c >> shift, d >> shift) for a, b, c, d in rects]
        _cover(0, 0, 0, z, zr, out)
    return merge_ranges(out)


def _cover(
    k: int, x: int, y: int, z: int, rects: list[tuple[int, int, int, int]], out: list
) -> None:
    # De knoop (k, x, y) beslaat op niveau z de tegels x<<(z-k) .. ((x+1)<<(z-k))-1
    shift = z - k
    x0, y0 = x << shift, y << shift
    x1, y1 = ((x + 1) << shift) - 1, ((y + 1) << shift) - 1
    hit = False
    for a, b, c, d in rects:
        if a <= x0 and b <= y0 and c >= x1 and d >= y1:
            first = zxy_to_id(k, x, y) - zoom_base(k)
            base = zoom_base(z) + first * (1 << (2 * shift))
            out.append((base, base + (1 << (2 * shift))))
            return
        if not (c < x0 or a > x1 or d < y0 or b > y1):
            hit = True
    if not hit:
        return
    if k == z:
        tid = zxy_to_id(z, x, y)
        out.append((tid, tid + 1))
        return
    for dx, dy in ((0, 0), (0, 1), (1, 0), (1, 1)):
        _cover(k + 1, 2 * x + dx, 2 * y + dy, z, rects, out)


def merge_ranges(ranges: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            if b > out[-1][1]:
                out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


class Ranges:
    """Snel nagaan of een stuk [a, b) van de ID's een van de bereiken raakt."""

    def __init__(self, ranges: list[tuple[int, int]]) -> None:
        self.ranges = ranges
        self.starts = [r[0] for r in ranges]

    def overlaps(self, a: int, b: int) -> bool:
        i = bisect.bisect_right(self.starts, b - 1) - 1
        return i >= 0 and self.ranges[i][1] > a

    def clip(self, a: int, b: int) -> Iterator[tuple[int, int]]:
        i = max(0, bisect.bisect_right(self.starts, a) - 1)
        while i < len(self.ranges) and self.ranges[i][0] < b:
            ra, rb = self.ranges[i]
            lo, hi = max(a, ra), min(b, rb)
            if lo < hi:
                yield lo, hi
            i += 1

    def count(self) -> int:
        return sum(b - a for a, b in self.ranges)


# --- kop en mappen ---


@dataclass
class Header:
    root_offset: int = 0
    root_length: int = 0
    metadata_offset: int = 0
    metadata_length: int = 0
    leaf_offset: int = 0
    leaf_length: int = 0
    data_offset: int = 0
    data_length: int = 0
    addressed_tiles: int = 0
    tile_entries: int = 0
    tile_contents: int = 0
    clustered: bool = False
    internal_compression: int = C_GZIP
    tile_compression: int = C_GZIP
    tile_type: int = T_MVT
    min_zoom: int = 0
    max_zoom: int = 0
    min_lon: float = -180.0
    min_lat: float = -85.0
    max_lon: float = 180.0
    max_lat: float = 85.0
    center_zoom: int = 0
    center_lon: float = 0.0
    center_lat: float = 0.0

    @classmethod
    def parse(cls, b: bytes) -> Header:
        if len(b) < HEADER_LEN or b[:7] != MAGIC:
            raise PMTilesFout("geen PMTiles-bestand")
        if b[7] != 3:
            raise PMTilesFout(f"PMTiles-versie {b[7]} wordt niet ondersteund (alleen 3)")
        q = struct.unpack_from("<11Q", b, 8)
        c = struct.unpack_from("<BBBBBB", b, 96)
        e = struct.unpack_from("<iiii", b, 102)
        cz = b[118]
        clon, clat = struct.unpack_from("<ii", b, 119)
        return cls(
            *q,
            clustered=bool(c[0]),
            internal_compression=c[1],
            tile_compression=c[2],
            tile_type=c[3],
            min_zoom=c[4],
            max_zoom=c[5],
            min_lon=e[0] / 1e7,
            min_lat=e[1] / 1e7,
            max_lon=e[2] / 1e7,
            max_lat=e[3] / 1e7,
            center_zoom=cz,
            center_lon=clon / 1e7,
            center_lat=clat / 1e7,
        )

    def serialize(self) -> bytes:
        b = bytearray(MAGIC + b"\x03")
        b += struct.pack(
            "<11Q",
            self.root_offset,
            self.root_length,
            self.metadata_offset,
            self.metadata_length,
            self.leaf_offset,
            self.leaf_length,
            self.data_offset,
            self.data_length,
            self.addressed_tiles,
            self.tile_entries,
            self.tile_contents,
        )
        b += struct.pack(
            "<BBBBBB",
            int(self.clustered),
            self.internal_compression,
            self.tile_compression,
            self.tile_type,
            self.min_zoom,
            self.max_zoom,
        )
        b += struct.pack(
            "<iiii",
            round(self.min_lon * 1e7),
            round(self.min_lat * 1e7),
            round(self.max_lon * 1e7),
            round(self.max_lat * 1e7),
        )
        b += struct.pack(
            "<Bii", self.center_zoom, round(self.center_lon * 1e7), round(self.center_lat * 1e7)
        )
        assert len(b) == HEADER_LEN
        return bytes(b)


@dataclass(frozen=True, slots=True)
class Entry:
    tile_id: int
    offset: int
    length: int
    run_length: int  # 0 = verwijst naar een bladmap


def _varint(b: bytes, pos: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        if pos >= len(b):
            raise PMTilesFout("map afgekapt")
        byte = b[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise PMTilesFout("ongeldig getal in map")


def _put_varint(out: bytearray, n: int) -> None:
    while True:
        byte = n & 0x7F
        n >>= 7
        if n:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return


def decompress(data: bytes, compression: int) -> bytes:
    if compression in (C_NONE, C_UNKNOWN):
        return data
    if compression == C_GZIP:
        return gzip.decompress(data)
    raise PMTilesFout("alleen gzip of geen compressie wordt ondersteund")


def compress(data: bytes, compression: int) -> bytes:
    if compression == C_NONE:
        return data
    if compression == C_GZIP:
        return gzip.compress(data, compresslevel=6, mtime=0)
    raise PMTilesFout("alleen gzip of geen compressie wordt ondersteund")


def parse_directory(raw: bytes) -> list[Entry]:
    n, pos = _varint(raw, 0)
    ids, runs, lens = [], [], []
    last = 0
    for _ in range(n):
        d, pos = _varint(raw, pos)
        last += d
        ids.append(last)
    for _ in range(n):
        v, pos = _varint(raw, pos)
        runs.append(v)
    for _ in range(n):
        v, pos = _varint(raw, pos)
        lens.append(v)
    out: list[Entry] = []
    for i in range(n):
        v, pos = _varint(raw, pos)
        if v == 0 and i > 0:
            off = out[i - 1].offset + out[i - 1].length
        else:
            off = v - 1
        out.append(Entry(ids[i], off, lens[i], runs[i]))
    return out


def serialize_directory(entries: list[Entry]) -> bytes:
    out = bytearray()
    _put_varint(out, len(entries))
    last = 0
    for e in entries:
        _put_varint(out, e.tile_id - last)
        last = e.tile_id
    for e in entries:
        _put_varint(out, e.run_length)
    for e in entries:
        _put_varint(out, e.length)
    for i, e in enumerate(entries):
        if i > 0 and e.offset == entries[i - 1].offset + entries[i - 1].length:
            _put_varint(out, 0)
        else:
            _put_varint(out, e.offset + 1)
    return bytes(out)


def build_directories(
    entries: list[Entry], compression: int, room: int = ROOT_MAX - HEADER_LEN
) -> tuple[bytes, bytes]:
    """(wortelmap, bladmappen), gecomprimeerd. Past alles in de wortel, dan geen bladmappen;
    anders bladen van `size` vermeldingen, dubbel zo groot tot de wortel past."""
    root = compress(serialize_directory(entries), compression)
    if len(root) <= room:
        return root, b""
    size = 4096
    while True:
        leaves = bytearray()
        root_entries: list[Entry] = []
        for i in range(0, len(entries), size):
            chunk = entries[i : i + size]
            leaf = compress(serialize_directory(chunk), compression)
            root_entries.append(Entry(chunk[0].tile_id, len(leaves), len(leaf), 0))
            leaves += leaf
        root = compress(serialize_directory(root_entries), compression)
        if len(root) <= room:
            return root, bytes(leaves)
        size *= 2


def find_entry(entries: list[Entry], tile_id: int) -> Entry | None:
    """De vermelding voor een tegel (of de bladmap waarin hij moet staan)."""
    lo, hi = 0, len(entries) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        c = entries[mid].tile_id - tile_id
        if c < 0:
            lo = mid + 1
        elif c > 0:
            hi = mid - 1
        else:
            return entries[mid]
    if hi >= 0:
        e = entries[hi]
        if e.run_length == 0 or tile_id - e.tile_id < e.run_length:
            return e
    return None


# --- lezen uit een bron (bestand of HTTP) ---


class Reader(Protocol):
    async def read(self, offset: int, length: int) -> bytes: ...


class FileReader:
    def __init__(self, path: Path) -> None:
        self.path = path

    async def read(self, offset: int, length: int) -> bytes:
        import anyio

        return await anyio.to_thread.run_sync(_pread, self.path, offset, length)


def _pread(path: Path, offset: int, length: int) -> bytes:
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(length)


async def read_header(src: Reader) -> tuple[Header, list[Entry], bytes]:
    head = await src.read(0, ROOT_MAX)
    h = Header.parse(head)
    if h.root_offset + h.root_length <= len(head):
        raw = head[h.root_offset : h.root_offset + h.root_length]
    else:
        raw = await src.read(h.root_offset, h.root_length)
    root = parse_directory(decompress(raw, h.internal_compression))
    return h, root, head


async def metadata(src: Reader, h: Header) -> dict[str, Any]:
    if not h.metadata_length:
        return {}
    raw = await src.read(h.metadata_offset, h.metadata_length)
    try:
        out = json.loads(decompress(raw, h.internal_compression))
    except (ValueError, OSError):
        return {}
    return out if isinstance(out, dict) else {}


# --- uitsnijden ---


@dataclass
class Plan:
    """Wat een uitsnede wordt: de vermeldingen (met offsets in de BRON) en de stukken data."""

    header: Header
    meta: dict[str, Any]
    entries: list[Entry]
    # Unieke stukken (offset, lengte) in de bron, gesorteerd
    blobs: list[tuple[int, int]]
    bbox: BBox
    maxzoom: int

    @property
    def data_bytes(self) -> int:
        return sum(n for _o, n in self.blobs)

    def estimate_file(self) -> int:
        # Mappen: ruwweg 3 bytes per vermelding na gzip; plus kop en metadata
        return self.data_bytes + ROOT_MAX + 3 * len(self.entries) + 4096


async def plan(
    src: Reader,
    bboxes: list[BBox],
    maxzoom: int | None = None,
    *,
    parallel: int = 8,
    progress: Callable[[str, int, int], Awaitable[None]] | None = None,
) -> Plan:
    """Leest de mappen van de bron en bepaalt welke tegels in de uitsnede komen (zonder de
    tegeldata zelf). Na dit plan weet je de exacte grootte."""
    import anyio

    h, root, _ = await read_header(src)
    if h.internal_compression not in (C_GZIP, C_NONE):
        raise PMTilesFout("de mappen van de bron gebruiken een onbekende compressie")
    meta = await metadata(src, h)
    top = min(h.max_zoom, maxzoom if maxzoom is not None else h.max_zoom)
    want = Ranges(ranges_for(bboxes, h.min_zoom, top))
    found: list[Entry] = []
    pending: list[tuple[int, int]] = []  # bladmappen (offset, lengte) die we nog moeten lezen

    def scan(entries: list[Entry], end: int | None) -> None:
        for i, e in enumerate(entries):
            nxt = entries[i + 1].tile_id if i + 1 < len(entries) else end
            if e.run_length == 0:
                if want.overlaps(e.tile_id, nxt if nxt is not None else 1 << 62):
                    pending.append((h.leaf_offset + e.offset, e.length))
                continue
            for a, b in want.clip(e.tile_id, e.tile_id + e.run_length):
                found.append(Entry(a, e.offset, e.length, b - a))

    scan(root, None)
    done = 0
    while pending:
        batch, pending = pending, []
        results: list[bytes | None] = [None] * len(batch)
        limiter = anyio.Semaphore(parallel)

        async def get(
            i: int, off: int, ln: int, results: list[bytes | None] = results, limiter=limiter
        ) -> None:
            async with limiter:
                results[i] = await src.read(off, ln)

        async with anyio.create_task_group() as tg:
            for i, (off, ln) in enumerate(batch):
                tg.start_soon(get, i, off, ln)
        for raw in results:
            assert raw is not None
            # Het einde van een blad is niet bekend; de ID's in het blad zelf zijn genoeg, want
            # de laatste vermelding is altijd een tegel (of een volgend blad dat we ook lezen)
            scan(parse_directory(decompress(raw, h.internal_compression)), None)
        done += len(batch)
        if progress:
            await progress("mappen", done, done + len(pending))
    found.sort(key=lambda e: e.tile_id)
    blobs = sorted({(e.offset, e.length) for e in found})
    w = min(b[0] for b in bboxes)
    s = min(b[1] for b in bboxes)
    e_ = max(b[2] for b in bboxes)
    n = max(b[3] for b in bboxes)
    return Plan(h, meta, found, blobs, (w, s, e_, n), top)


def batches(
    blobs: list[tuple[int, int]], gap: int = 256 * 1024, limit: int = 8 * 1024 * 1024
) -> list[tuple[int, int, list[tuple[int, int]]]]:
    """Stukken die dicht bij elkaar liggen in één range-verzoek: (begin, lengte, stukken)."""
    out: list[tuple[int, int, list[tuple[int, int]]]] = []
    cur: list[tuple[int, int]] = []
    start = end = 0
    for off, ln in blobs:
        if cur and off - end <= gap and off + ln - start <= limit:
            cur.append((off, ln))
            end = max(end, off + ln)
            continue
        if cur:
            out.append((start, end - start, cur))
        cur, start, end = [(off, ln)], off, off + ln
    if cur:
        out.append((start, end - start, cur))
    return out


async def write_extract(
    src: Reader,
    p: Plan,
    out_path: Path,
    *,
    parallel: int = 4,
    progress: Callable[[str, int, int], Awaitable[None]] | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> int:
    """Schrijft de uitsnede naar out_path (via out_path.part, pas op het eind hernoemd). Geeft
    het aantal bytes terug."""
    import anyio

    tmp = out_path.with_name(out_path.name + ".part")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    groups = batches(p.blobs)
    total = p.data_bytes
    new_off: dict[tuple[int, int], int] = {}
    written = 0
    lock = threading.Lock()

    f = await anyio.to_thread.run_sync(open, tmp, "wb")
    try:
        f.write(b"\0" * ROOT_MAX)
        # Verzoeken parallel, schrijven in volgorde van de bron (zo blijft het bestand
        # geclusterd als de bron dat was). Eén schrijver tegelijk (lock).
        results: dict[int, bytes] = {}
        limiter = anyio.Semaphore(parallel)
        next_write = 0

        def flush() -> None:
            nonlocal next_write, written
            with lock:
                while next_write in results:
                    data = results.pop(next_write)
                    start, _ln, pieces = groups[next_write]
                    for off, ln in pieces:
                        key = (off, ln)
                        if key in new_off:
                            continue
                        new_off[key] = written
                        f.write(data[off - start : off - start + ln])
                        written += ln
                    next_write += 1

        async def fetch(i: int) -> None:
            start, ln, _pieces = groups[i]
            async with limiter:
                data = await src.read(p.header.data_offset + start, ln)
            if len(data) != ln:
                raise PMTilesFout("de bron gaf minder data dan gevraagd")
            results[i] = data
            await anyio.to_thread.run_sync(flush)
            if progress:
                await progress("tegels", written, total)

        # In blokken, zodat er nooit tientallen grote antwoorden tegelijk in het geheugen staan
        window = max(parallel * 2, 4)
        for base in range(0, len(groups), window):
            async with anyio.create_task_group() as tg:
                for i in range(base, min(base + window, len(groups))):
                    tg.start_soon(fetch, i)
        await anyio.to_thread.run_sync(flush)
        if len(new_off) != len(p.blobs):
            raise PMTilesFout("niet alle tegels zijn binnengekomen")

        size = await anyio.to_thread.run_sync(_finish, f, p, new_off, written, extra_meta or {})
    finally:
        f.close()
    os.replace(tmp, out_path)
    return size


def _finish(
    f, p: Plan, new_off: dict[tuple[int, int], int], written: int, extra_meta: dict[str, Any]
) -> int:
    """Mappen, metadata en kop achter de tegeldata schrijven (in een thread)."""
    entries: list[Entry] = []
    for e in p.entries:
        off = new_off[(e.offset, e.length)]
        if (
            entries
            and entries[-1].offset == off
            and entries[-1].length == e.length
            and entries[-1].tile_id + entries[-1].run_length == e.tile_id
        ):
            last = entries[-1]
            entries[-1] = Entry(last.tile_id, off, e.length, last.run_length + e.run_length)
        else:
            entries.append(Entry(e.tile_id, off, e.length, e.run_length))

    comp = p.header.internal_compression if p.header.internal_compression else C_GZIP
    root, leaves = build_directories(entries, comp)
    meta = dict(p.meta)
    meta.update(extra_meta)
    meta_raw = compress(json.dumps(meta, separators=(",", ":")).encode(), comp)
    data_offset = ROOT_MAX
    meta_offset = data_offset + written
    f.write(meta_raw)
    leaf_offset = meta_offset + len(meta_raw)
    f.write(leaves)
    w, s, e_, n = p.bbox
    h = Header(
        root_offset=HEADER_LEN,
        root_length=len(root),
        metadata_offset=meta_offset,
        metadata_length=len(meta_raw),
        leaf_offset=leaf_offset,
        leaf_length=len(leaves),
        data_offset=data_offset,
        data_length=written,
        addressed_tiles=sum(e.run_length for e in entries),
        tile_entries=len(entries),
        tile_contents=len(new_off),
        clustered=p.header.clustered,
        internal_compression=comp,
        tile_compression=p.header.tile_compression,
        tile_type=p.header.tile_type,
        min_zoom=p.header.min_zoom,
        max_zoom=p.maxzoom,
        min_lon=max(-180.0, w),
        min_lat=max(-85.0, s),
        max_lon=min(180.0, e_),
        max_lat=min(85.0, n),
        center_zoom=min(p.maxzoom, max(p.header.min_zoom, 8)),
        center_lon=(w + e_) / 2,
        center_lat=(s + n) / 2,
    )
    f.seek(0)
    f.write(h.serialize())
    f.write(root)
    f.flush()
    os.fsync(f.fileno())
    return f.seek(0, os.SEEK_END)


# --- serveren uit lokale bestanden ---


class Archive:
    """Eén lokaal PMTiles-bestand om tegels uit te lezen. Kop en wortel in het geheugen, de
    laatst gebruikte bladmappen in een kleine LRU. Draadveilig (de route leest in een thread)."""

    LEAVES = 64

    def __init__(self, path: Path) -> None:
        self.path = path
        st = path.stat()
        self.stamp = (st.st_size, st.st_mtime_ns)
        with open(path, "rb") as f:
            head = f.read(ROOT_MAX)
            self.header = Header.parse(head)
            h = self.header
            f.seek(h.root_offset)
            self.root = parse_directory(decompress(f.read(h.root_length), h.internal_compression))
        self._leaves: OrderedDict[int, list[Entry]] = OrderedDict()
        self._lock = threading.Lock()

    def _leaf(self, f, offset: int, length: int) -> list[Entry]:
        with self._lock:
            hit = self._leaves.get(offset)
            if hit is not None:
                self._leaves.move_to_end(offset)
                return hit
        f.seek(self.header.leaf_offset + offset)
        entries = parse_directory(decompress(f.read(length), self.header.internal_compression))
        with self._lock:
            self._leaves[offset] = entries
            while len(self._leaves) > self.LEAVES:
                self._leaves.popitem(last=False)
        return entries

    def contains(self, z: int, x: int, y: int) -> bool:
        h = self.header
        if z < h.min_zoom or z > h.max_zoom:
            return False
        w, s, e, n = tile_bbox(z, x, y)
        return not (e < h.min_lon or w > h.max_lon or n < h.min_lat or s > h.max_lat)

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        if not self.contains(z, x, y):
            return None
        tid = zxy_to_id(z, x, y)
        with open(self.path, "rb") as f:
            entries = self.root
            for _depth in range(4):
                e = find_entry(entries, tid)
                if e is None:
                    return None
                if e.run_length > 0:
                    f.seek(self.header.data_offset + e.offset)
                    return f.read(e.length)
                entries = self._leaf(f, e.offset, e.length)
        return None
