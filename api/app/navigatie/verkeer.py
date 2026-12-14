"""Verkeersinfo voor de plugin navigatie: een adapterlaag met bronnen per land.

Nu één bron: het Vlaams Verkeerscentrum (open data, DATEX II v3, elke minuut ververst):
ongevallen, files, wegenwerken, afsluitingen en evenementen op de snelwegen en een deel van de
gewestwegen. Later kunnen er bronnen bij (NDW in Nederland, een TomTom- of HERE-sleutel voor
wereldwijd) zonder iets anders te veranderen: een bron geeft een lijst `Melding`.

De server haalt alleen op als iemand erom vraagt en de cache ouder is dan EVERY (geen verkeer
naar buiten als niemand navigeert), en hooguit één ophaling tegelijk.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol
from xml.etree import ElementTree as ET

import httpx

from app.navigatie import net

log = logging.getLogger("platform.navigatie")

EVERY_S = 120.0
KEEP_S = 3600.0
MAX_BYTES = 60_000_000
VVC_URL = "https://www.verkeerscentrum.be/uitwisseling/datex2v3full"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"

# DATEX II-soort → (soort voor de app, Nederlandse naam)
SOORTEN: dict[str, tuple[str, str]] = {
    "Accident": ("ongeval", "Ongeval"),
    "AbnormalTraffic": ("file", "File"),
    "MaintenanceWorks": ("werken", "Wegenwerken"),
    "ConstructionWorks": ("werken", "Werken"),
    "RoadOrCarriagewayOrLaneManagement": ("afsluiting", "Rijstrook of weg dicht"),
    "SpeedManagement": ("snelheid", "Snelheidsbeperking"),
    "VehicleObstruction": ("hindernis", "Voertuig op de weg"),
    "GeneralObstruction": ("hindernis", "Hindernis"),
    "AnimalPresenceObstruction": ("hindernis", "Dieren op de weg"),
    "EnvironmentalObstruction": ("hindernis", "Hindernis"),
    "InfrastructureDamageObstruction": ("hindernis", "Schade aan de weg"),
    "PoorEnvironmentConditions": ("weer", "Slecht weer"),
    "WeatherRelatedRoadConditions": ("weer", "Gladheid of weer"),
    "NonWeatherRelatedRoadConditions": ("hindernis", "Wegdek"),
    "PublicEvent": ("evenement", "Evenement"),
    "DisturbanceActivity": ("evenement", "Verstoring"),
    "ReroutingManagement": ("omleiding", "Omleiding"),
    "GeneralNetworkManagement": ("info", "Verkeersmaatregel"),
    "AuthorityOperation": ("info", "Politie of hulpdiensten"),
    "TransitInformation": ("info", "Info"),
    "Roadworks": ("werken", "Wegenwerken"),
}
CLOSED = {
    "roadClosed",
    "carriagewayClosures",
    "allCarriagewaysClosed",
    "closedPermanentlyForTheWinter",
}
FIELDS = (
    "accidentType",
    "abnormalTrafficType",
    "roadMaintenanceType",
    "constructionWorkType",
    "roadOrCarriagewayOrLaneManagementType",
    "obstructionType",
    "vehicleObstructionType",
    "publicEventType",
    "poorEnvironmentType",
    "trafficTrendType",
    "queueLength",
)


@dataclass
class Melding:
    id: str
    soort: str
    titel: str
    tekst: str = ""
    weg: str = ""
    # [lon, lat]; een lijn als er meer punten zijn
    punten: list[list[float]] = field(default_factory=list)
    dicht: bool = False
    ernst: str = ""
    vertraging_s: int | None = None
    begin: str | None = None
    einde: str | None = None
    bron: str = ""

    def public(self) -> dict[str, Any]:
        return asdict(self)


class Bron(Protocol):
    id: str
    naam: str
    vermelding: str

    async def meldingen(self, c: httpx.AsyncClient) -> list[Melding]: ...


# --- DATEX II (v3, ook v2: we kijken alleen naar lokale namen) ---


def _local(tag: object) -> str:
    t = str(tag)
    return t.rsplit("}", 1)[-1]


def _texts(el: ET.Element, name: str) -> list[str]:
    return [(e.text or "").strip() for e in el.iter() if _local(e.tag) == name and e.text]


def _first(el: ET.Element, name: str) -> str:
    for e in el.iter():
        if _local(e.tag) == name and e.text and e.text.strip():
            return e.text.strip()
    return ""


def _comment(el: ET.Element) -> str:
    """generalPublicComment → comment → values → value, Nederlands eerst."""
    best: dict[str, str] = {}
    for c in el.iter():
        if _local(c.tag) != "generalPublicComment":
            continue
        for v in c.iter():
            if _local(v.tag) == "value" and v.text and v.text.strip():
                lang = v.get("lang") or v.get("{http://www.w3.org/XML/1998/namespace}lang") or ""
                best.setdefault(lang.lower()[:2], v.text.strip())
    return best.get("nl") or best.get("") or next(iter(best.values()), "")


def _points(el: ET.Element) -> list[list[float]]:
    pts: list[list[float]] = []
    lat: float | None = None
    for e in el.iter():
        name = _local(e.tag)
        try:
            if name == "latitude" and e.text:
                lat = float(e.text)
            elif name == "longitude" and e.text and lat is not None:
                pts.append([round(float(e.text), 6), round(lat, 6)])
                lat = None
            elif name == "posList" and e.text:
                nums = [float(n) for n in e.text.split()]
                for i in range(0, len(nums) - 1, 2):
                    # GML in DATEX II: "lat lon lat lon ..."
                    pts.append([round(nums[i + 1], 6), round(nums[i], 6)])
        except ValueError:
            continue
    out: list[list[float]] = []
    for p in pts:
        if -180 <= p[0] <= 180 and -90 <= p[1] <= 90 and (not out or out[-1] != p):
            out.append(p)
    return out[:200]


def parse_datex(source: Iterable[bytes] | bytes, bron: str = "vvc") -> list[Melding]:
    """Alle situationRecords uit een DATEX II-publicatie (stroomsgewijs: ook een groot bestand
    past zo in weinig geheugen)."""
    parser = ET.XMLPullParser(events=("end",))
    out: list[Melding] = []
    severity = ""  # overallSeverity van de situatie (staat vóór haar records)
    chunks = [source] if isinstance(source, bytes) else source
    for chunk in chunks:
        parser.feed(chunk)
        for _ev, el in parser.read_events():
            name = _local(el.tag)
            if name == "overallSeverity":
                severity = (el.text or "").strip()
            elif name == "situationRecord":
                m = _record(el, bron)
                if m is not None:
                    m.ernst = m.ernst or severity
                    out.append(m)
                el.clear()
            elif name in ("situation", "measuredValue", "siteMeasurements"):
                severity = ""
                el.clear()
    parser.close()
    return out


def _record(el: ET.Element, bron: str) -> Melding | None:
    kind = _local(el.get(XSI_TYPE, "")).split(":")[-1]
    status = _first(el, "validityStatus")
    if status == "suspended":
        return None
    soort, titel = SOORTEN.get(kind, ("info", kind or "Melding"))
    extra = {f: _first(el, f) for f in FIELDS}
    mgmt = extra.get("roadOrCarriagewayOrLaneManagementType") or ""
    dicht = mgmt in CLOSED
    if dicht:
        titel = "Weg afgesloten"
    elif mgmt == "laneClosures" or mgmt == "narrowLanes":
        titel = "Rijstrook dicht"
    if extra.get("abnormalTrafficType") == "stationaryTraffic":
        titel = "File (stilstaand)"
    elif extra.get("abnormalTrafficType") == "slowTraffic":
        titel = "Traag verkeer"
    pts = _points(el)
    if not pts:
        return None
    delay = None
    for t in _texts(el, "delayTimeValue"):
        try:
            delay = int(float(t))
            break
        except ValueError:
            continue
    roads = _texts(el, "roadNumber") or _texts(el, "roadName")
    return Melding(
        id=f"{bron}:{el.get('id') or ''}:{el.get('version') or ''}",
        soort=soort,
        titel=titel,
        tekst=_comment(el)[:500],
        weg=", ".join(dict.fromkeys(r for r in roads if r))[:80],
        punten=pts,
        dicht=dicht,
        ernst=_first(el, "severity"),
        vertraging_s=delay,
        begin=_first(el, "overallStartTime") or None,
        einde=_first(el, "overallEndTime") or None,
        bron=bron,
    )


class VerkeerscentrumVlaanderen:
    id = "vvc"
    naam = "Vlaams Verkeerscentrum"
    vermelding = "Verkeersinfo: Vlaams Verkeerscentrum (open data)"

    def __init__(self, url: str = "") -> None:
        self.url = url.strip() or VVC_URL

    async def meldingen(self, c: httpx.AsyncClient) -> list[Melding]:
        async with c.stream("GET", self.url, headers={"Accept": "application/xml"}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"{self.naam}: HTTP {r.status_code}")
            seen = 0
            chunks: list[bytes] = []
            async for chunk in r.aiter_bytes(1 << 16):
                seen += len(chunk)
                if seen > MAX_BYTES:
                    raise RuntimeError(f"{self.naam}: antwoord te groot")
                chunks.append(chunk)
        import anyio

        return await anyio.to_thread.run_sync(parse_datex, chunks, self.id)


def bronnen(opts: dict[str, Any]) -> list[Bron]:
    """De bronnen uit Beheer → Plugins → Navigatie ("Verkeersbronnen": komma's, bv. "vvc")."""
    wanted = [s.strip() for s in str(opts.get("verkeer_bronnen") or "vvc").split(",") if s.strip()]
    out: list[Bron] = []
    for w in wanted:
        if w == "vvc":
            out.append(VerkeerscentrumVlaanderen(str(opts.get("vvc_url") or "")))
        # Later: "ndw" (Nederland), "tomtom" en "here" met een sleutel (sleutelronde)
    return out


# --- cache ---

_cache: dict[str, Any] = {"at": 0.0, "items": [], "errors": {}, "ok_at": {}}
_lock = asyncio.Lock()


async def current(opts: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    if not opts.get("verkeer", True):
        return {"items": [], "errors": {}, "ok_at": {}, "attribution": []}
    if force or time.monotonic() - _cache["at"] >= EVERY_S:
        async with _lock:
            if force or time.monotonic() - _cache["at"] >= EVERY_S:
                await _refresh(opts)
    srcs = bronnen(opts)
    return {
        "items": _cache["items"],
        "errors": _cache["errors"],
        "ok_at": _cache["ok_at"],
        "attribution": [b.vermelding for b in srcs],
    }


_QUERY = re.compile(r"(https?://[^\s'\"?#]+)\?[^\s'\"#]*")
_SECRET = re.compile(r"(?i)\b(key|apikey|api_key|token|access_token|secret)=[^\s&'\"]+")


def safe_error(text: str) -> str:
    """Een foutmelding zonder geheimen: geen querystring in adressen (een TomTom- of HERE-sleutel
    staat daar, sleutelronde) en geen key=/token=-waarden. Iedereen met een login ziet ze in
    /verkeer en /route."""
    text = _QUERY.sub(r"\1?…", text)
    return _SECRET.sub(r"\1=…", text)[:200]


async def _refresh(opts: dict[str, Any]) -> None:
    from datetime import UTC, datetime

    items: list[Melding] = []
    errors: dict[str, str] = {}
    async with net.client(30.0) as c:
        for b in bronnen(opts):
            try:
                items.extend(await b.meldingen(c))
                _cache["ok_at"][b.id] = datetime.now(UTC).isoformat()
            except Exception as exc:  # noqa: BLE001 - de laatste goede data blijft staan
                log.warning("navigatie: verkeersbron %s: %s", b.id, safe_error(str(exc)))
                errors[b.id] = safe_error(str(exc))
    _cache["at"] = time.monotonic()
    _cache["errors"] = errors
    if items or not errors:
        _cache["items"] = [m.public() for m in items]
        _cache["items_at"] = time.monotonic()
    elif time.monotonic() - _cache.get("items_at", 0.0) > KEEP_S:
        _cache["items"] = []


def forget() -> None:
    _cache.update({"at": 0.0, "items": [], "errors": {}, "ok_at": {}})


def in_bbox(items: list[dict[str, Any]], bbox: tuple[float, float, float, float]) -> list:
    w, s, e, n = bbox
    return [m for m in items if any(w <= p[0] <= e and s <= p[1] <= n for p in m["punten"])]


# --- langs een route ---


def _meters(a: list[float], b: list[float]) -> tuple[float, float]:
    lat = math.radians((a[1] + b[1]) / 2)
    return (b[0] - a[0]) * 111_320 * math.cos(lat), (b[1] - a[1]) * 110_540


def _dist_to_segment(p: list[float], a: list[float], b: list[float]) -> tuple[float, float]:
    """(afstand tot het segment, meters vanaf a tot het dichtste punt)."""
    bx, by = _meters(a, b)
    px, py = _meters(a, p)
    ll = bx * bx + by * by
    t = 0.0 if ll == 0 else max(0.0, min(1.0, (px * bx + py * by) / ll))
    dx, dy = px - t * bx, py - t * by
    return math.hypot(dx, dy), t * math.sqrt(ll)


def along(
    items: list[dict[str, Any]], line: list[list[float]], within_m: float = 120.0
) -> list[dict[str, Any]]:
    """Meldingen binnen `within_m` meter van de route, in de volgorde van de route, met de
    afstand vanaf het begin (m)."""
    if len(line) < 2:
        return []
    pad = within_m / 100_000 * 2
    w = min(p[0] for p in line) - pad
    e = max(p[0] for p in line) + pad
    s = min(p[1] for p in line) - pad
    n = max(p[1] for p in line) + pad
    cum = [0.0]
    for i in range(1, len(line)):
        cum.append(cum[-1] + math.hypot(*_meters(line[i - 1], line[i])))
    # Rasterindex van de segmenten (± 1 km), zodat lange routes snel blijven
    cell = 0.01
    grid: dict[tuple[int, int], list[int]] = {}
    for i in range(len(line) - 1):
        a, b = line[i], line[i + 1]
        for gx in range(int(min(a[0], b[0]) // cell) - 1, int(max(a[0], b[0]) // cell) + 2):
            for gy in range(int(min(a[1], b[1]) // cell) - 1, int(max(a[1], b[1]) // cell) + 2):
                grid.setdefault((gx, gy), []).append(i)
    out = []
    for m in items:
        best: tuple[float, float] | None = None
        for p in m["punten"]:
            if not (w <= p[0] <= e and s <= p[1] <= n):
                continue
            for i in grid.get((int(p[0] // cell), int(p[1] // cell)), ()):
                d, from_a = _dist_to_segment(p, line[i], line[i + 1])
                if d <= within_m and (best is None or cum[i] + from_a < best[1]):
                    best = (d, cum[i] + from_a)
        if best is not None:
            out.append({**m, "op_route_m": round(best[1])})
    out.sort(key=lambda m: m["op_route_m"])
    return out
