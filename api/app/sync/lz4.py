"""LZ4 (blokformaat) uitpakken, voor berichten die een Syncthing-apparaat gecomprimeerd stuurt
(standaard: de indexen). Zelf geschreven; het platform stuurt zelf alles ongecomprimeerd."""

from __future__ import annotations


class Lz4Error(ValueError):
    pass


def decompress(src: bytes, size: int) -> bytes:
    """Een LZ4-blok uitpakken; size = de grootte erna (Syncthing zet die ervoor)."""
    dst = bytearray()
    i, n = 0, len(src)
    try:
        while i < n:
            token = src[i]
            i += 1
            lit = token >> 4
            if lit == 15:
                while True:
                    b = src[i]
                    i += 1
                    lit += b
                    if b != 255:
                        break
            dst += src[i : i + lit]
            i += lit
            if i >= n:
                break
            offset = src[i] | src[i + 1] << 8
            i += 2
            if offset == 0 or offset > len(dst):
                raise Lz4Error("offset")
            ml = token & 0xF
            if ml == 15:
                while True:
                    b = src[i]
                    i += 1
                    ml += b
                    if b != 255:
                        break
            ml += 4
            start = len(dst) - offset
            if ml <= offset:
                dst += dst[start : start + ml]
            else:  # overlappend: het stuk herhaalt zich
                piece = bytes(dst[start:])
                dst += (piece * (ml // offset + 1))[:ml]
            if len(dst) > size:
                raise Lz4Error("te groot")
    except IndexError:
        raise Lz4Error("afgebroken") from None
    if len(dst) != size:
        raise Lz4Error("grootte")
    return bytes(dst)


def compress_literal(data: bytes) -> bytes:
    """Een geldig LZ4-blok zonder compressie (alleen letterlijk), voor de tests."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    out = bytearray([0xF0])
    rest = n - 15
    while rest >= 255:
        out.append(255)
        rest -= 255
    out.append(rest)
    return bytes(out) + data
