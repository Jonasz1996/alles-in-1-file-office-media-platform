"""Een klein FIT-bestand maken voor de tests (de andere kant van app/sport/fit.py).

Volgens de openbare beschrijving van FIT: een kop van 14 bytes, definities en databerichten,
een CRC op het einde. Alleen de velden die Sport leest.
"""

from __future__ import annotations

import struct
from datetime import datetime

from app.sport.fit import FIT_EPOCH

_CRC = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
        0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]  # fmt: skip


def crc(data: bytes) -> int:
    c = 0
    for byte in data:
        tmp = _CRC[c & 0xF]
        c = (c >> 4) & 0x0FFF
        c = c ^ tmp ^ _CRC[byte & 0xF]
        tmp = _CRC[c & 0xF]
        c = (c >> 4) & 0x0FFF
        c = c ^ tmp ^ _CRC[(byte >> 4) & 0xF]
    return c


def ts(when: datetime) -> int:
    return int((when - FIT_EPOCH).total_seconds())


# (veldnummer, struct-code, basistype)
RECORD = [(253, "I", 0x86), (0, "i", 0x85), (1, "i", 0x85), (2, "H", 0x84), (3, "B", 0x02),
          (4, "B", 0x02), (5, "I", 0x86), (7, "H", 0x84)]  # fmt: skip
SESSION = [(253, "I", 0x86), (2, "I", 0x86), (5, "B", 0x00), (6, "B", 0x00), (7, "I", 0x86),
           (8, "I", 0x86), (9, "I", 0x86), (11, "H", 0x84), (16, "B", 0x02), (17, "B", 0x02),
           (22, "H", 0x84), (23, "H", 0x84)]  # fmt: skip
EVENT = [(253, "I", 0x86), (0, "B", 0x00), (1, "B", 0x00)]
FILE_ID = [(0, "B", 0x00), (4, "I", 0x86)]


class Writer:
    def __init__(self) -> None:
        self.body = bytearray()
        self.defined: dict[int, int] = {}

    def define(self, local: int, gnum: int, fields, *, big: bool = False) -> None:
        e = ">" if big else "<"
        self.body += bytes([0x40 | local, 0, 1 if big else 0]) + struct.pack(e + "H", gnum)
        self.body += bytes([len(fields)])
        for num, code, base in fields:
            self.body += bytes([num, struct.calcsize(code), base])
        self.defined[local] = gnum

    def data(self, local: int, fields, values, *, big: bool = False) -> None:
        e = ">" if big else "<"
        self.body += bytes([local])
        for (_num, code, _base), v in zip(fields, values, strict=True):
            self.body += struct.pack(e + code, v)

    def compressed(self, local: int, offset: int, fields, values) -> None:
        """Een databericht met een korte tijdstempel (zonder veld 253)."""
        self.body += bytes([0x80 | (local << 5) | (offset & 0x1F)])
        for (_num, code, _base), v in zip(fields, values, strict=True):
            self.body += struct.pack("<" + code, v)

    def bytes(self) -> bytes:
        head = bytes([14, 0x20]) + struct.pack("<H", 2132) + struct.pack("<I", len(self.body))
        head += b".FIT"
        head += struct.pack("<H", crc(head))
        out = head + bytes(self.body)
        return out + struct.pack("<H", crc(out))


def semi(deg: float) -> int:
    return round(deg * 2**31 / 180.0)


def activity(
    start: datetime,
    points: list[tuple[float, float, float | None, int, int | None]],
    *,
    sport: int = 1,
    sub: int = 0,
    calories: int = 321,
    pause_after: int | None = None,
    big: bool = False,
) -> bytes:
    """Een activiteit met (lat, lon, ele, seconden, hr) per punt; lat None = geen plek."""
    w = Writer()
    t0 = ts(start)
    w.define(0, 0, FILE_ID)
    w.data(0, FILE_ID, [4, t0])
    w.define(1, 20, RECORD, big=big)
    w.define(2, 21, EVENT)
    dist = 0.0
    last = None
    for i, (lat, lon, ele, sec, hr) in enumerate(points):
        if last is not None and lat is not None and last[0] is not None:
            dist += abs(lat - last[0]) * 111_195.0
        last = (lat, lon)
        w.data(
            1,
            RECORD,
            [
                t0 + sec,
                semi(lat) if lat is not None else 0x7FFFFFFF,
                semi(lon) if lon is not None else 0x7FFFFFFF,
                round((ele + 500) * 5) if ele is not None else 0xFFFF,
                hr if hr is not None else 0xFF,
                80,
                round(dist * 100),
                200,
            ],
            big=big,
        )
        if pause_after is not None and i == pause_after:
            w.data(2, EVENT, [t0 + sec, 0, 4])
    total = points[-1][3] if points else 0
    w.define(3, 18, SESSION)
    w.data(
        3,
        SESSION,
        [t0 + total, t0, sport, sub, total * 1000, total * 1000, round(dist * 100), calories,
         140, 170, 12, 11],
    )  # fmt: skip
    return w.bytes()


def indoor(start: datetime, *, seconds: int, meters: float, sport: int = 2, sub: int = 6) -> bytes:
    """Een rit op de rollers: records zonder plek, alleen de sessie telt."""
    w = Writer()
    t0 = ts(start)
    w.define(1, 20, RECORD)
    for sec in range(0, seconds, 60):
        w.data(1, RECORD, [t0 + sec, 0x7FFFFFFF, 0x7FFFFFFF, 0xFFFF, 130, 85, 0, 180])
    w.define(3, 18, SESSION)
    w.data(
        3,
        SESSION,
        [t0 + seconds, t0, sport, sub, seconds * 1000, (seconds - 60) * 1000,
         round(meters * 100), 500, 135, 160, 0, 0],
    )  # fmt: skip
    return w.bytes()
