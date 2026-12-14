"""De bronnen van de plugin weer, achter een kleine adapterlaag (specificatie §0).

- Weer: `Bron` (standaard Open-Meteo, gratis en zonder sleutel). Een andere dienst (met een
  eigen sleutel uit Beheer → Plugins → Weer, nooit uit de code of de browser) is een nieuwe
  klasse in BRONNEN, zonder herbouw van de rest: alles hierna werkt op de vorm die `kort`,
  `dagen`, `lucht` en `zoek` teruggeven.
- Radar: RainViewer (`radar_index`), alleen het verleden (~2 uur, om de 10 minuten), zoom ≤ 7.
- Waarschuwingen: MeteoAlarm-feed van België (`waarschuwingen`), server-side (CORS).

Alle aanroepen gaan via `fetch_json`/`fetch_bytes` (tests vervangen die), met een timeout, een
grens op de grootte en een eigen User-Agent zonder gegevens van de gebruiker.
"""

from __future__ import annotations

import logging
import unicodedata
from typing import Any, Protocol

import httpx

log = logging.getLogger("platform.weer")

TIMEOUT_S = 15.0
MAX_BYTES = 4_000_000
HEADERS = {"User-Agent": "media-platform-weer/1", "Accept": "application/json"}
ZONE = "Europe/Brussels"

FORECAST = "https://api.open-meteo.com/v1/forecast"
GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
RAINVIEWER = "https://api.rainviewer.com/public/weather-maps.json"
TILECACHE = "https://tilecache.rainviewer.com"
METEOALARM = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-belgium"
# De domeinen die de firewall moet toelaten (docs/weer.md, updatenota)
DOMAINS = (
    "api.open-meteo.com",
    "geocoding-api.open-meteo.com",
    "air-quality-api.open-meteo.com",
    "api.rainviewer.com",
    "tilecache.rainviewer.com",
    "feeds.meteoalarm.org",
)


class BronFout(Exception):
    """Een bron antwoordde niet of niet zoals verwacht (de cache houdt de laatste goede data)."""


async def fetch_json(url: str, params: dict[str, Any] | None = None) -> Any:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, headers=HEADERS) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise BronFout(f"{type(exc).__name__}") from exc
    if r.status_code != 200:
        raise BronFout(f"HTTP {r.status_code}")
    if len(r.content) > MAX_BYTES:
        raise BronFout("antwoord te groot")
    try:
        return r.json()
    except ValueError as exc:
        raise BronFout("geen JSON") from exc


async def fetch_bytes(url: str) -> bytes:
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_S, headers={"User-Agent": HEADERS["User-Agent"]}
        ) as client:
            r = await client.get(url)
    except httpx.HTTPError as exc:
        raise BronFout(f"{type(exc).__name__}") from exc
    if r.status_code != 200:
        raise BronFout(f"HTTP {r.status_code}")
    if len(r.content) > MAX_BYTES:
        raise BronFout("antwoord te groot")
    return r.content


def _rows(block: Any, keep: tuple[str, ...]) -> list[dict[str, Any]]:
    """Open-Meteo geeft per veld een lijst ({"time": [...], "x": [...]}); wij een lijst van
    rijen. Een veld dat ontbreekt of te kort is, wordt None (de oude app crashte daarop)."""
    if not isinstance(block, dict) or not isinstance(block.get("time"), list):
        return []
    times = block["time"]
    out = []
    for i, t in enumerate(times):
        row: dict[str, Any] = {"time": t}
        for k in keep:
            col = block.get(k)
            row[k] = col[i] if isinstance(col, list) and i < len(col) else None
        out.append(row)
    return out


def _one(block: Any, keep: tuple[str, ...]) -> dict[str, Any]:
    block = block if isinstance(block, dict) else {}
    return {"time": block.get("time"), **{k: block.get(k) for k in keep}}


CURRENT = (
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "is_day",
    "precipitation",
    "weather_code",
    "cloud_cover",
    "pressure_msl",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "uv_index",
)
HOURLY = (
    "temperature_2m",
    "apparent_temperature",
    "precipitation_probability",
    "precipitation",
    "weather_code",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "is_day",
    "visibility",
    "uv_index",
)
DAILY = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "wind_gusts_10m_max",
    "wind_direction_10m_dominant",
    "sunrise",
    "sunset",
    "uv_index_max",
    "sunshine_duration",
)
AIRQ = (
    "european_aqi",
    "pm10",
    "pm2_5",
    "ozone",
    "nitrogen_dioxide",
    "alder_pollen",
    "birch_pollen",
    "grass_pollen",
    "mugwort_pollen",
    "ragweed_pollen",
)


class Bron(Protocol):
    id: str
    naam: str
    vermelding: str

    async def kort(self, lat: float, lon: float) -> dict[str, Any]: ...
    async def dagen(self, lat: float, lon: float) -> dict[str, Any]: ...
    async def lucht(self, lat: float, lon: float) -> dict[str, Any]: ...
    async def zoek(self, q: str) -> list[dict[str, Any]]: ...


class OpenMeteo:
    """Open-Meteo: gratis, zonder sleutel, niet-commercieel (ruim onder 10.000 aanroepen/dag)."""

    id = "open-meteo"
    naam = "Open-Meteo"
    vermelding = "Weerdata: Open-Meteo.com (CC BY 4.0)"

    def __init__(self, key: str = "") -> None:
        self.key = key  # Open-Meteo heeft er geen nodig; voor een betaald plan later

    def _base(self, lat: float, lon: float) -> dict[str, Any]:
        p: dict[str, Any] = {
            "latitude": f"{lat:.2f}",
            "longitude": f"{lon:.2f}",
            "timezone": ZONE,
            "wind_speed_unit": "kmh",
            "temperature_unit": "celsius",
            "precipitation_unit": "mm",
        }
        if self.key:
            p["apikey"] = self.key
        return p

    async def kort(self, lat: float, lon: float) -> dict[str, Any]:
        """Nu, per kwartier (3 uur) en per uur (24 u terug, 48 u vooruit)."""
        data = await fetch_json(
            FORECAST,
            {
                **self._base(lat, lon),
                "current": ",".join(CURRENT),
                "hourly": ",".join(HOURLY),
                "minutely_15": "precipitation",
                "forecast_minutely_15": 12,
                "past_hours": 24,
                "forecast_hours": 48,
            },
        )
        if not isinstance(data, dict) or "current" not in data:
            raise BronFout("onverwacht antwoord")
        return {
            "current": _one(data.get("current"), CURRENT),
            "hourly": _rows(data.get("hourly"), HOURLY),
            "minutely": _rows(data.get("minutely_15"), ("precipitation",)),
            "elevation": data.get("elevation"),
        }

    async def dagen(self, lat: float, lon: float) -> dict[str, Any]:
        """14 dagen vooruit en gisteren (voor graaddagen, zonuren en gevallen regen)."""
        data = await fetch_json(
            FORECAST,
            {**self._base(lat, lon), "daily": ",".join(DAILY), "forecast_days": 14, "past_days": 1},
        )
        if not isinstance(data, dict) or "daily" not in data:
            raise BronFout("onverwacht antwoord")
        return {"daily": _rows(data.get("daily"), DAILY)}

    async def lucht(self, lat: float, lon: float) -> dict[str, Any]:
        p = self._base(lat, lon)
        for k in ("wind_speed_unit", "temperature_unit", "precipitation_unit"):
            p.pop(k)
        data = await fetch_json(AIR, {**p, "current": ",".join(AIRQ)})
        if not isinstance(data, dict) or "current" not in data:
            raise BronFout("onverwacht antwoord")
        return {"air": _one(data.get("current"), AIRQ)}

    async def zoek(self, q: str) -> list[dict[str, Any]]:
        data = await fetch_json(
            GEOCODING, {"name": q, "count": 8, "language": "nl", "format": "json"}
        )
        out = []
        for r in (data or {}).get("results") or []:
            try:
                lat, lon = float(r["latitude"]), float(r["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            out.append(
                {
                    "name": str(r.get("name") or "")[:100],
                    "lat": round(lat, 4),
                    "lon": round(lon, 4),
                    "country": str(r.get("country_code") or "")[:2].upper(),
                    "admin1": str(r.get("admin1") or "")[:100],
                    "admin2": str(r.get("admin2") or "")[:100],
                    "province": province_of(lat, lon, r.get("admin2"), r.get("admin1"))
                    if str(r.get("country_code") or "").upper() == "BE"
                    else "",
                }
            )
        return out


BRONNEN: dict[str, type] = {"open-meteo": OpenMeteo}


def bron(bron_id: str = "", key: str = "") -> Bron:
    return BRONNEN.get(bron_id or "open-meteo", OpenMeteo)(key)


# --- provincies (voor de waarschuwingen van MeteoAlarm) ---

# naam → (namen in andere talen/vormen, middelpunt)
PROVINCIES: dict[str, tuple[tuple[str, ...], tuple[float, float]]] = {
    "Antwerpen": (("antwerpen", "anvers", "antwerp"), (51.22, 4.65)),
    "Limburg": (("limburg", "limbourg"), (51.0, 5.4)),
    "Oost-Vlaanderen": (
        ("oost-vlaanderen", "flandre-orientale", "east flanders", "oost vlaanderen"),
        (51.0, 3.8),
    ),
    "Vlaams-Brabant": (("vlaams-brabant", "brabant flamand", "flemish brabant"), (50.88, 4.55)),
    "West-Vlaanderen": (("west-vlaanderen", "flandre-occidentale", "west flanders"), (51.0, 3.05)),
    "Brussel": (("brussel", "bruxelles", "brussels"), (50.84, 4.37)),
    "Waals-Brabant": (("waals-brabant", "brabant wallon", "walloon brabant"), (50.66, 4.6)),
    "Henegouwen": (("henegouwen", "hainaut"), (50.45, 3.95)),
    "Luik": (("luik", "liege", "liège", "lüttich"), (50.5, 5.72)),
    "Luxemburg": (("luxemburg", "luxembourg"), (49.95, 5.5)),
    "Namen": (("namen", "namur"), (50.3, 4.85)),
}


def _norm(text: object) -> str:
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(s.lower().replace("-", " ").split())


def province_named(text: object) -> str:
    """De provincie in een naam ("Provincie Oost-Vlaanderen", "Flandre-Orientale"), of ""."""
    t = _norm(text)
    if not t:
        return ""
    # Langste eerst: "Vlaams-Brabant" mag niet als "Brabant" van een ander tellen
    pairs = sorted(
        ((alias, name) for name, (aliases, _) in PROVINCIES.items() for alias in aliases),
        key=lambda p: -len(p[0]),
    )
    for alias, name in pairs:
        if _norm(alias) in t:
            # "Limburg"/"Luxemburg" bestaan ook buiten België: de oproeper kent het land
            return name
    return ""


def province_of(lat: float, lon: float, *names: object) -> str:
    """De provincie van een Belgische plek: uit de namen van de geocoder, anders de dichtste
    provincie (middelpunt). Schendelbeke (50.799/3.899) → Oost-Vlaanderen."""
    for n in names:
        if found := province_named(n):
            return found
    best, dist = "", 1e9
    for name, (_, (plat, plon)) in PROVINCIES.items():
        d = (plat - lat) ** 2 + ((plon - lon) * 0.63) ** 2
        if d < dist:
            best, dist = name, d
    return best


# --- MeteoAlarm ---

LEVELS = {
    "2": "yellow",
    "3": "orange",
    "4": "red",
    "yellow": "yellow",
    "orange": "orange",
    "red": "red",
}
LEVEL_NL = {"yellow": "geel", "orange": "oranje", "red": "rood"}
LEVEL_EN = {"yellow": "yellow", "orange": "orange", "red": "red"}
TYPES = {
    "1": "wind",
    "2": "sneeuw-ijzel",
    "3": "onweer",
    "4": "mist",
    "5": "hitte",
    "6": "koude",
    "7": "kust",
    "8": "bosbrand",
    "9": "lawine",
    "10": "regen",
    "12": "overstroming",
    "13": "regen-overstroming",
}
TYPE_NL = {
    "wind": "wind",
    "sneeuw-ijzel": "sneeuw of ijzel",
    "onweer": "onweer",
    "mist": "mist",
    "hitte": "hitte",
    "koude": "koude",
    "kust": "kust",
    "bosbrand": "bosbrand",
    "lawine": "lawines",
    "regen": "regen",
    "overstroming": "overstroming",
    "regen-overstroming": "regen en overstroming",
}
TYPE_EN = {
    "wind": "wind",
    "sneeuw-ijzel": "snow or ice",
    "onweer": "thunderstorms",
    "mist": "fog",
    "hitte": "heat",
    "koude": "cold",
    "kust": "coastal events",
    "bosbrand": "forest fire",
    "lawine": "avalanches",
    "regen": "rain",
    "overstroming": "flooding",
    "regen-overstroming": "rain and flooding",
}


def _param(info: dict[str, Any], name: str) -> str:
    for p in info.get("parameter") or []:
        if isinstance(p, dict) and p.get("valueName") == name:
            return str(p.get("value") or "")
    return ""


def parse_meteoalarm(data: Any) -> list[dict[str, Any]]:
    """De waarschuwingen (geel, oranje, rood) uit de feed van België, één rij per info-blok in
    het Nederlands (anders het eerste), zonder geannuleerde of groene."""
    out: list[dict[str, Any]] = []
    for w in (data or {}).get("warnings") or [] if isinstance(data, dict) else []:
        alert = (w or {}).get("alert") if isinstance(w, dict) else None
        if not isinstance(alert, dict) or str(alert.get("msgType") or "").lower() == "cancel":
            continue
        infos = [i for i in alert.get("info") or [] if isinstance(i, dict)]
        if not infos:
            continue
        info = next(
            (i for i in infos if str(i.get("language") or "").lower().startswith("nl")), infos[0]
        )
        # Tweetaligheid (webcheck 14/12 ronde 2): de Engelse tekst erbij, als de feed hem heeft
        info_en = next(
            (i for i in infos if str(i.get("language") or "").lower().startswith("en")), info
        )
        level_raw = _param(info, "awareness_level")
        level = LEVELS.get(level_raw.split(";")[0].strip().lower(), "")
        if not level:
            level = (
                LEVELS.get(level_raw.split(";")[1].strip().lower(), "") if ";" in level_raw else ""
            )
        if not level:
            continue
        kind = TYPES.get(_param(info, "awareness_type").split(";")[0].strip(), "")
        areas = []
        for i in infos:
            for a in i.get("area") or []:
                if isinstance(a, dict) and a.get("areaDesc"):
                    areas.append(str(a["areaDesc"])[:100])
        out.append(
            {
                "id": str(alert.get("identifier") or w.get("uuid") or "")[:200],
                "level": level,
                "kind": kind or "weer",
                "event": str(info.get("event") or "")[:200],
                "headline": str(info.get("headline") or "")[:300],
                "event_en": str(info_en.get("event") or "")[:200],
                "headline_en": str(info_en.get("headline") or "")[:300],
                "description": str(info.get("description") or "")[:2000],
                "onset": info.get("onset") or info.get("effective"),
                "expires": info.get("expires"),
                "areas": sorted(set(areas)),
            }
        )
    return out


def for_province(warnings: list[dict[str, Any]], province: str) -> list[dict[str, Any]]:
    """Alleen de waarschuwingen voor deze provincie (een gebied met haar naam in een taal)."""
    if not province:
        return []
    return [w for w in warnings if any(province_named(a) == province for a in w.get("areas") or [])]


def parse_radar(data: Any) -> dict[str, Any]:
    """De index van RainViewer: host en de frames van de afgelopen ~2 uur (tijd, pad)."""
    if not isinstance(data, dict):
        raise BronFout("onverwacht antwoord")
    host = str(data.get("host") or "")
    if not host.startswith("https://"):
        raise BronFout("geen host")
    frames = []
    for f in (data.get("radar") or {}).get("past") or []:
        if (
            isinstance(f, dict)
            and isinstance(f.get("time"), int)
            and isinstance(f.get("path"), str)
        ):
            if f["path"].startswith("/v2/radar/"):
                frames.append({"time": f["time"], "path": f["path"]})
    return {"host": host, "frames": frames[-13:]}
