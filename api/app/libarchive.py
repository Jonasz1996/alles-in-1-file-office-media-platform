"""7z en rar lezen (en 7z schrijven) met libarchive, via ctypes: geen extra Python-pakket, alleen
de systeembibliotheek libarchive.so.13 (in het image via het Debian-pakket libarchive-tools).

Bewust smal:
- Lezen kent alleen de formaten 7z, rar en rar5, en tar met zstd (.tar.zst). Zip en de andere
  tar-soorten leest archive_tools met de standaardbibliotheek. Nooit support_format_all: het
  formaat mtree leest bijvoorbeeld bestanden van de schijf van de server, en sommige filters
  starten een extern programma als ze niet ingebouwd zijn.
- Een naam uit het archief komt hier alleen als tekst terug; wie leest, schrijft de inhoud naar
  een eigen tijdelijke naam (archive_tools.unpack).
- Schrijven: alleen 7z, met gewone mappen en bestanden.

Zonder libarchive op de server geeft available() False; dan zegt archive_tools dat het archief
niet gelezen kan worden, en kan inpakken als 7z niet.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import functools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

OK, EOF, WARN = 0, 1, -20
AE_IFREG, AE_IFDIR = 0o100000, 0o040000
BLOCK = 1024 * 1024


class ArchiveError(Exception):
    """Het archief is kapot, versleuteld of in een formaat dat hier niet mag."""


@functools.cache
def _lib() -> ctypes.CDLL | None:
    for name in (ctypes.util.find_library("archive"), "libarchive.so.13", "libarchive.dylib"):
        if not name:
            continue
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        _declare(lib)
        return lib
    return None


def available() -> bool:
    return _lib() is not None


def _declare(lib: ctypes.CDLL) -> None:
    p, i, s, i64 = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int64
    sig: dict[str, tuple[type | None, list]] = {
        "archive_read_new": (p, []),
        "archive_read_support_format_7zip": (i, [p]),
        "archive_read_support_format_rar": (i, [p]),
        "archive_read_support_format_rar5": (i, [p]),
        "archive_read_support_format_tar": (i, [p]),
        "archive_read_support_filter_zstd": (i, [p]),
        "archive_read_open_filename": (i, [p, s, ctypes.c_size_t]),
        "archive_read_open_filenames": (i, [p, ctypes.POINTER(s), ctypes.c_size_t]),
        "archive_read_support_format_zip": (i, [p]),
        "archive_read_next_header": (i, [p, ctypes.POINTER(p)]),
        "archive_read_data": (ctypes.c_ssize_t, [p, p, ctypes.c_size_t]),
        "archive_read_data_skip": (i, [p]),
        "archive_read_free": (i, [p]),
        "archive_error_string": (s, [p]),
        "archive_entry_pathname_utf8": (s, [p]),
        "archive_entry_pathname": (s, [p]),
        "archive_entry_filetype": (ctypes.c_uint, [p]),
        "archive_entry_size": (i64, [p]),
        "archive_entry_mtime": (ctypes.c_long, [p]),
        "archive_entry_mtime_is_set": (i, [p]),
        "archive_entry_is_encrypted": (i, [p]),
        "archive_write_new": (p, []),
        "archive_write_set_format_7zip": (i, [p]),
        "archive_write_set_options": (i, [p, s]),
        "archive_write_open_filename": (i, [p, s]),
        "archive_write_header": (i, [p, p]),
        "archive_write_data": (ctypes.c_ssize_t, [p, p, ctypes.c_size_t]),
        "archive_write_close": (i, [p]),
        "archive_write_free": (i, [p]),
        "archive_entry_new": (p, []),
        "archive_entry_free": (None, [p]),
        "archive_entry_update_pathname_utf8": (i, [p, s]),
        "archive_entry_set_filetype": (None, [p, ctypes.c_uint]),
        "archive_entry_set_perm": (None, [p, ctypes.c_uint]),
        "archive_entry_set_size": (None, [p, i64]),
        "archive_entry_set_mtime": (None, [p, ctypes.c_long, ctypes.c_long]),
    }
    for name, (res, args) in sig.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args


def _error(lib, a, fallback: str) -> ArchiveError:
    msg = lib.archive_error_string(a)
    return ArchiveError(msg.decode("utf-8", "replace") if msg else fallback)


@dataclass
class Entry:
    name: str
    is_dir: bool
    is_file: bool
    size: int
    mtime: float | None


class _Data:
    """De inhoud van het huidige item als bestand-achtig object (read(n))."""

    def __init__(self, lib, a):
        self._lib, self._a = lib, a
        self._buf = ctypes.create_string_buffer(BLOCK)

    def read(self, n: int = BLOCK) -> bytes:
        got = self._lib.archive_read_data(self._a, self._buf, min(n, BLOCK))
        if got < 0:
            raise _error(self._lib, self._a, "lezen mislukt")
        return self._buf.raw[:got]

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def read(
    path: Path | list[Path], on_entry: Callable[[Entry, _Data], None], zip_too: bool = False
) -> None:
    """Loopt de items van een 7z, rar of tar.zst af; on_entry krijgt elk item en een lezer voor
    zijn inhoud (alleen geldig tijdens die aanroep). ArchiveError als het niet lukt. Een lijst
    paden is één archief in delen (rar in volumes: .part1.rar, .part2.rar of .rar, .r00, ...),
    in volgorde. zip_too: ook zip (de downloads van torrents, bug 7 van 6/12)."""
    lib = _lib()
    if lib is None:
        raise ArchiveError("libarchive ontbreekt")
    a = lib.archive_read_new()
    if not a:
        raise MemoryError
    try:
        for fn in (
            lib.archive_read_support_format_7zip,
            lib.archive_read_support_format_rar,
            lib.archive_read_support_format_rar5,
            lib.archive_read_support_format_tar,
            lib.archive_read_support_filter_zstd,
        ):
            fn(a)  # een formaat dat niet ingebouwd is, geeft WARN of FAILED: dan niet
        if zip_too:
            lib.archive_read_support_format_zip(a)
        if isinstance(path, list):
            names = (ctypes.c_char_p * (len(path) + 1))(*[str(x).encode() for x in path], None)
            opened = lib.archive_read_open_filenames(a, names, 64 * 1024)
        else:
            opened = lib.archive_read_open_filename(a, str(path).encode(), 64 * 1024)
        if opened != OK:
            raise _error(lib, a, "openen mislukt")
        entry = ctypes.c_void_p()
        while True:
            r = lib.archive_read_next_header(a, ctypes.byref(entry))
            if r == EOF:
                return
            if r not in (OK, WARN):
                raise _error(lib, a, "kapot archief")
            e = entry.value
            raw = lib.archive_entry_pathname_utf8(e) or lib.archive_entry_pathname(e) or b""
            kind = lib.archive_entry_filetype(e) & 0o170000
            if lib.archive_entry_is_encrypted(e):
                raise ArchiveError("versleuteld")
            item = Entry(
                name=raw.decode("utf-8", "replace"),
                is_dir=kind == AE_IFDIR,
                is_file=kind == AE_IFREG,
                size=max(0, lib.archive_entry_size(e)),
                mtime=(
                    float(lib.archive_entry_mtime(e)) if lib.archive_entry_mtime_is_set(e) else None
                ),
            )
            on_entry(item, _Data(lib, a))
    finally:
        lib.archive_read_free(a)


@dataclass
class WriteItem:
    path: str  # het pad in het archief, met /
    is_dir: bool
    source: Path | None
    mtime: float


def write_7z(target: Path, items: list[WriteItem], store: bool = False) -> None:
    """Schrijft een 7z naar target. store: zonder compressie (voor foto's en video, al klein
    genoeg); anders LZMA2 op een lage stand, zodat grote bestanden niet uren duren. Een bron die
    op schijf ontbreekt, slaat hij over."""
    lib = _lib()
    if lib is None:
        raise ArchiveError("libarchive ontbreekt")
    a = lib.archive_write_new()
    if not a:
        raise MemoryError
    buf = ctypes.create_string_buffer(BLOCK)
    try:
        lib.archive_write_set_format_7zip(a)
        opts = b"compression=store" if store else b"compression=lzma2,compression-level=3"
        if lib.archive_write_set_options(a, opts) != OK:
            raise _error(lib, a, "opties")
        if lib.archive_write_open_filename(a, str(target).encode()) != OK:
            raise _error(lib, a, "schrijven mislukt")
        for item in items:
            size = 0
            if not item.is_dir:
                if item.source is None or not item.source.exists():
                    continue
                size = item.source.stat().st_size
            e = lib.archive_entry_new()
            try:
                lib.archive_entry_update_pathname_utf8(e, item.path.encode())
                lib.archive_entry_set_filetype(e, AE_IFDIR if item.is_dir else AE_IFREG)
                lib.archive_entry_set_perm(e, 0o755 if item.is_dir else 0o644)
                lib.archive_entry_set_size(e, size)
                lib.archive_entry_set_mtime(e, int(item.mtime), 0)
                if lib.archive_write_header(a, e) != OK:
                    raise _error(lib, a, "schrijven mislukt")
            finally:
                lib.archive_entry_free(e)
            if item.is_dir or item.source is None:
                continue
            with open(item.source, "rb") as f:
                while n := f.readinto(buf):
                    if lib.archive_write_data(a, buf, n) < 0:
                        raise _error(lib, a, "schrijven mislukt")
        if lib.archive_write_close(a) != OK:
            raise _error(lib, a, "afsluiten mislukt")
    finally:
        lib.archive_write_free(a)
