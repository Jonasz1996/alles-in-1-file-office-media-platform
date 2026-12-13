"""FIT-bestanden lezen (het binaire formaat van Garmin, Wahoo, Coros, Suunto, Zwift, ...).

Zelf geschreven naar de openbare beschrijving van het protocol (FIT SDK, "Flexible and
Interoperable Data Transfer"), zonder bibliotheek. Alleen wat Sport nodig heeft:

- ``record`` (20): per punt tijd, plek, hoogte, hartslag, cadans, afstand en vermogen;
- ``session`` (18): de totalen van het apparaat (tijd, afstand, calorieën, hartslag, ...), de
  sport en de subsport. Bij een multisport (triatlon) worden de sessies opgeteld;
- ``sport`` (12): sport, subsport en naam (als er geen session is);
- ``event`` (21): de timer stopt en start weer = een nieuw stuk (de pauzeknop).

Een bestand zonder punten met een plek (de rollers, de loopband, een zwembad) geeft geen punten
maar wel de totalen (``Summary``): Sport maakt er een activiteit zonder kaart van.

Opbouw van een FIT-bestand: een kop (12 of 14 bytes, met ".FIT"), dan berichten, dan een CRC.
Een bericht begint met één byte: een definitie (welke velden, hoe groot, little of big endian)
voor een lokaal berichttype 0-15, een databericht volgens de laatste definitie van dat type, of
een databericht met een korte tijdstempel (5 bits, ten opzichte van de vorige). Ontwikkelaarsvelden
(Connect IQ) slaan we over. Meerdere FIT-bestanden achter elkaar (chained) worden allemaal gelezen.
Een afgekapt bestand (batterij leeg) geeft wat er tot dan in stond.
"""

from __future__ import annotations

import struct
from datetime import UTC, datetime, timedelta

from app.sport.parse import MAX_POINTS, Parsed, ParseError, Point, Summary

# 31-12-1989 00:00 UTC: het nulpunt van de tijd in FIT
FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
SEMI = 180.0 / 2**31

# Basistypes (onderste 5 bits): (struct-code, grootte, ongeldige waarde)
_TYPES: dict[int, tuple[str, int, int | None]] = {
    0: ("B", 1, 0xFF),  # enum
    1: ("b", 1, 0x7F),
    2: ("B", 1, 0xFF),
    3: ("h", 2, 0x7FFF),
    4: ("H", 2, 0xFFFF),
    5: ("i", 4, 0x7FFFFFFF),
    6: ("I", 4, 0xFFFFFFFF),
    8: ("f", 4, None),  # float32: NaN-bits
    9: ("d", 8, None),
    10: ("B", 1, 0x00),  # uint8z
    11: ("H", 2, 0x0000),
    12: ("I", 4, 0x00000000),
    13: ("B", 1, 0xFF),  # byte
    14: ("q", 8, 0x7FFFFFFFFFFFFFFF),
    15: ("Q", 8, 0xFFFFFFFFFFFFFFFF),
    16: ("Q", 8, 0),
}
STRING = 7

MSG_FILE_ID = 0
MSG_SPORT = 12
MSG_SESSION = 18
MSG_RECORD = 20
MSG_EVENT = 21

# FIT "sport" en "sub_sport" → de sporten van Sport (app/sport/track.SPORTS)
_SPORT = {
    1: "run",
    2: "ride",
    5: "swim",
    7: "football",
    8: "tennis",
    10: "fitness",
    11: "walk",
    12: "xcski",
    13: "ski",
    14: "ski",
    15: "row",
    16: "mountain",
    17: "hike",
    18: "tri",
    19: "kayak",
    20: "glide",
    21: "ebike",
    25: "golf",
    26: "glide",
    30: "inline",
    31: "climb",
    33: "skate",
    35: "snowshoe",
    37: "sup",
    41: "kayak",
    43: "windsurf",
    44: "windsurf",
    48: "climb",
    64: "padel",
}
# (sport, sub_sport) en alleen sub_sport (sport None)
_SUB = {
    (1, 1): "vrun",  # treadmill
    (1, 3): "trail",
    (1, 45): "vrun",  # indoor_running
    (1, 58): "vrun",  # virtual_activity
    (2, 5): "vride",  # spin
    (2, 6): "vride",  # indoor_cycling
    (2, 8): "mtb",  # mountain
    (2, 9): "mtb",  # downhill
    (2, 28): "ebike",  # e_bike_fitness
    (2, 46): "gravel",
    (2, 47): "emtb",  # e_bike_mountain
    (2, 58): "vride",  # virtual_activity
    (21, 47): "emtb",
    (5, 18): "oswim",  # open_water
    (10, 20): "fitness",  # strength_training
    (10, 43): "yoga",
    (10, 44): "yoga",  # pilates
    (15, 14): "row",  # indoor_rowing
    (19, 41): "kayak",
    (31, 68): "climb",
    (31, 69): "climb",
}


def is_fit(data: bytes) -> bool:
    return len(data) >= 12 and data[0] in (12, 14) and data[8:12] == b".FIT"


def sport_of(sport: int | None, sub: int | None) -> str | None:
    if sport is None:
        return None
    return _SUB.get((sport, sub or 0)) or _SPORT.get(sport) or ("other" if sport else None)


def _when(v: int | None) -> datetime | None:
    # Onder 0x10000000 is het een tijd sinds het aanzetten van het apparaat, geen datum
    if v is None or v < 0x10000000:
        return None
    return FIT_EPOCH + timedelta(seconds=v)


class _Reader:
    def __init__(self) -> None:
        self.points: list[Point] = []
        self.sessions: list[dict[int, object]] = []
        self.sport_msg: dict[int, object] | None = None
        self.paused = False
        self.first_ts: int | None = None
        self.last_ts: int | None = None

    def message(self, gnum: int, v: dict[int, object], ts: int | None) -> None:
        if ts is not None and self.first_ts is None:
            self.first_ts = ts
        if gnum == MSG_RECORD:
            self._record(v, ts)
        elif gnum == MSG_SESSION:
            self.sessions.append(v)
        elif gnum == MSG_SPORT and self.sport_msg is None:
            self.sport_msg = v
        elif gnum == MSG_EVENT and v.get(0) == 0:
            # timer: 0 start, 1 stop, 4 stop_all
            kind = v.get(1)
            if kind in (1, 4):
                self.paused = True

    def _record(self, v: dict[int, object], ts: int | None) -> None:
        lat, lon = v.get(0), v.get(1)
        if not isinstance(lat, int) or not isinstance(lon, int):
            return
        la, lo = lat * SEMI, lon * SEMI
        if not (-90 <= la <= 90 and -180 <= lo <= 180) or (la == 0 and lo == 0):
            return
        ele = v.get(78) if v.get(78) is not None else v.get(2)
        pt = Point(
            lat=la,
            lon=lo,
            ele=(ele / 5.0 - 500.0) if isinstance(ele, int) else None,
            time=_when(ts),
            hr=_f(v.get(3)),
            cad=_f(v.get(4)),
            power=_f(v.get(7)),
        )
        pt.seg_start = self.paused and bool(self.points)
        self.paused = False
        self.points.append(pt)
        if len(self.points) > MAX_POINTS:
            raise ParseError("te veel punten")


def _f(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) else None


def _value(raw: bytes, base: int, endian: str) -> object:
    bt = base & 0x1F
    if bt == STRING:
        text = raw.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
        return text or None
    spec = _TYPES.get(bt)
    if spec is None:
        return None
    code, size, invalid = spec
    if len(raw) < size:
        return None
    # Een rij (array): alleen de eerste waarde
    (val,) = struct.unpack_from(endian + code, raw, 0)
    if code in ("f", "d"):
        return None if val != val else val  # NaN
    return None if val == invalid else val


def _decode(data: bytes, start: int, end: int, reader: _Reader) -> None:
    defs: dict[int, tuple[int, str, list[tuple[int, int, int]], int]] = {}
    p = start
    while p < end:
        h = data[p]
        p += 1
        if h & 0x80:
            # Databericht met een korte tijdstempel (5 bits, ten opzichte van de vorige)
            local = (h >> 5) & 0x03
            offset = h & 0x1F
            ts = None
            last = reader.last_ts
            if last is not None:
                ts = (last & ~0x1F) + offset
                if offset < (last & 0x1F):
                    ts += 0x20
            p = _data(data, p, end, defs, local, reader, ts)
            continue
        local = h & 0x0F
        if not h & 0x40:
            p = _data(data, p, end, defs, local, reader, None)
            continue
        # Een definitie: gereserveerd, architectuur, globaal nummer, velden (, ontwikkelaarsvelden)
        if p + 5 > end:
            return
        endian = ">" if data[p + 1] == 1 else "<"
        (gnum,) = struct.unpack_from(endian + "H", data, p + 2)
        nf = data[p + 4]
        p += 5
        if p + 3 * nf > end:
            return
        fields = [(data[p + 3 * i], data[p + 3 * i + 1], data[p + 3 * i + 2]) for i in range(nf)]
        p += 3 * nf
        dev = 0
        if h & 0x20:
            if p >= end:
                return
            nd = data[p]
            p += 1
            if p + 3 * nd > end:
                return
            dev = sum(data[p + 3 * i + 1] for i in range(nd))
            p += 3 * nd
        defs[local] = (gnum, endian, fields, dev)


def _data(data, p, end, defs, local, reader: _Reader, ts: int | None) -> int:
    """Eén databericht lezen; geeft de positie erna (end als het bestand hier stuk is)."""
    d = defs.get(local)
    if d is None:
        return end
    gnum, endian, fields, dev = d
    size = sum(f[1] for f in fields) + dev
    if p + size > end:
        return end
    values: dict[int, object] = {}
    q = p
    for num, fsize, base in fields:
        values[num] = _value(data[q : q + fsize], base, endian)
        q += fsize
    stamp = values.get(253)
    if isinstance(stamp, int):
        ts = stamp
    if ts is not None:
        reader.last_ts = ts
    reader.message(gnum, values, ts)
    return p + size


def _num(v: object, scale: float = 1.0) -> float | None:
    return v / scale if isinstance(v, (int, float)) else None


def _summary(r: _Reader) -> tuple[Summary | None, str | None]:
    if not r.sessions:
        sport = None
        if r.sport_msg:
            s, sub = r.sport_msg.get(0), r.sport_msg.get(1)
            sport = sport_of(
                s if isinstance(s, int) else None, sub if isinstance(sub, int) else None
            )
        return None, sport
    s = Summary()
    best = None
    best_d = -1.0
    hr_w = cad_w = pw_w = 0.0
    hr_s = cad_s = pw_s = 0.0
    for v in r.sessions:
        start = _when(v.get(2) if isinstance(v.get(2), int) else None)  # type: ignore[arg-type]
        if start and (s.start is None or start < s.start):
            s.start = start
        el = _num(v.get(7), 1000)
        tm = _num(v.get(8), 1000)
        dist = _num(v.get(9), 100)
        s.elapsed = (s.elapsed or 0) + (el or 0) if el is not None else s.elapsed
        s.moving = (s.moving or 0) + (tm or 0) if tm is not None else s.moving
        s.distance = (s.distance or 0) + (dist or 0) if dist is not None else s.distance
        cal = _num(v.get(11))
        if cal is not None:
            s.calories = (s.calories or 0) + cal
        up, down = _num(v.get(22)), _num(v.get(23))
        if up is not None:
            s.gain = (s.gain or 0) + up
        if down is not None:
            s.loss = (s.loss or 0) + down
        w = tm or el or 0.0
        for key, acc in ((16, "hr"), (18, "cad"), (20, "pw")):
            x = _num(v.get(key))
            if x is None or w <= 0:
                continue
            if acc == "hr":
                hr_s, hr_w = hr_s + x * w, hr_w + w
            elif acc == "cad":
                cad_s, cad_w = cad_s + x * w, cad_w + w
            else:
                pw_s, pw_w = pw_s + x * w, pw_w + w
        mx = _num(v.get(17))
        if mx is not None:
            s.max_hr = max(s.max_hr or 0, mx)
        vmax = _num(v.get(125), 1000)
        if vmax is None:
            vmax = _num(v.get(15), 1000)
        if vmax is not None:
            s.max_speed = max(s.max_speed or 0, vmax)
        sp = v.get(5) if isinstance(v.get(5), int) else None
        sub = v.get(6) if isinstance(v.get(6), int) else None
        if (dist or 0) > best_d:
            best_d = dist or 0
            best = sport_of(sp, sub)  # type: ignore[arg-type]
    s.avg_hr = hr_s / hr_w if hr_w else None
    s.avg_cad = cad_s / cad_w if cad_w else None
    s.avg_power = pw_s / pw_w if pw_w else None
    if len(r.sessions) > 1:
        best = "tri" if best in ("swim", "oswim", "ride", "run") else best
    if r.sport_msg and best is None:
        sp, sub = r.sport_msg.get(0), r.sport_msg.get(1)
        best = sport_of(sp if isinstance(sp, int) else None, sub if isinstance(sub, int) else None)
    if s.start is None and r.first_ts is not None:
        s.start = _when(r.first_ts)
    return s, best


def parse_fit(data: bytes) -> Parsed:
    if not is_fit(data):
        raise ParseError("geen FIT-bestand")
    reader = _Reader()
    pos = 0
    first = True
    while pos + 12 <= len(data):
        hsize = data[pos]
        if hsize not in (12, 14) or data[pos + 8 : pos + 12] != b".FIT":
            if first:
                raise ParseError("geen FIT-bestand")
            break
        (size,) = struct.unpack_from("<I", data, pos + 4)
        start = pos + hsize
        end = min(len(data), start + size)
        _decode(data, start, end, reader)
        pos = start + size + 2
        first = False
    summary, sport = _summary(reader)
    name = None
    if reader.sport_msg and isinstance(reader.sport_msg.get(3), str):
        name = reader.sport_msg.get(3)  # type: ignore[assignment]
    return Parsed(
        points=reader.points,
        name=name,
        sport_hint=sport,
        fmt="fit",
        summary=summary,
    )
