"""Weercodes (WMO, zoals Open-Meteo ze geeft) naar Nederlandse tekst en een eigen icoon, en de
kleine rekendingen die geen bron nodig hebben: windroos, maanfase, graaddagen."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

from app.weer import taal

# Uit de specificatie van Jonas (referentie/weercodes-nl.json, 8/12)
CODES: dict[int, tuple[str, str]] = {
    0: ("heldere lucht", "zon"),
    1: ("overwegend helder", "zon-wolk"),
    2: ("gedeeltelijk bewolkt", "zon-wolk"),
    3: ("bewolkt", "wolk"),
    45: ("mist", "mist"),
    48: ("rijpmist", "mist"),
    51: ("lichte motregen", "motregen"),
    53: ("motregen", "motregen"),
    55: ("dichte motregen", "motregen"),
    56: ("lichte ijzelmotregen", "ijzel"),
    57: ("ijzelmotregen", "ijzel"),
    61: ("lichte regen", "regen"),
    63: ("regen", "regen"),
    65: ("zware regen", "regen"),
    66: ("lichte ijzel", "ijzel"),
    67: ("ijzel", "ijzel"),
    71: ("lichte sneeuw", "sneeuw"),
    73: ("sneeuw", "sneeuw"),
    75: ("zware sneeuw", "sneeuw"),
    77: ("sneeuwkorrels", "sneeuw"),
    80: ("lichte regenbuien", "buien"),
    81: ("regenbuien", "buien"),
    82: ("hevige regenbuien", "buien"),
    85: ("lichte sneeuwbuien", "sneeuw"),
    86: ("zware sneeuwbuien", "sneeuw"),
    95: ("onweer", "onweer"),
    96: ("onweer met lichte hagel", "onweer"),
    99: ("onweer met zware hagel", "onweer"),
}
UNKNOWN = ("onbekend", "wolk")
# Dezelfde codes in het Engels (tweetaligheid, webcheck 14/12 ronde 2)
CODES_EN: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "rime fog",
    51: "light drizzle",
    53: "drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "rain showers",
    82: "violent rain showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with light hail",
    99: "thunderstorm with heavy hail",
}
# Iconen met een nachtversie (de web-app tekent maan in plaats van zon)
NIGHT = {"zon": "maan", "zon-wolk": "maan-wolk"}


def describe(code: object, is_day: object = 1) -> tuple[str, str]:
    """(tekst, icoon) voor een weercode; 's nachts (is_day 0) een maan in plaats van de zon.
    Een ontbrekende of onbekende code geeft "onbekend" (nooit een fout)."""
    try:
        n = int(code)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        n = -1
    text, icon = CODES.get(n, UNKNOWN)
    if taal.en():
        text = CODES_EN.get(n, "unknown")
    if is_day in (0, False, "0"):
        icon = NIGHT.get(icon, icon)
    return text, icon


WINDROOS = (
    "N",
    "NNO",
    "NO",
    "ONO",
    "O",
    "OZO",
    "ZO",
    "ZZO",
    "Z",
    "ZZW",
    "ZW",
    "WZW",
    "W",
    "WNW",
    "NW",
    "NNW",
)
COMPASS = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)


def wind_dir(degrees: object) -> str:
    """Graden (waar de wind vandaan komt) naar de windroos in het Nederlands: 218 → "ZW"."""
    try:
        d = float(degrees)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(d):
        return ""
    return (COMPASS if taal.en() else WINDROOS)[int((d % 360) / 22.5 + 0.5) % 16]


def beaufort(kmh: object) -> int | None:
    try:
        v = float(kmh)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    for bft, limit in enumerate((1, 6, 12, 20, 29, 39, 50, 62, 75, 89, 103, 118)):
        if v < limit:
            return bft
    return 12


# Een bekende nieuwe maan (6 januari 2000, 18:14 UTC) en de synodische maand
_NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=UTC)
_SYNODIC = 29.530588853
FASES = (
    (1.84566, "nieuwe maan"),
    (5.53699, "wassende sikkel"),
    (9.22831, "eerste kwartier"),
    (12.91963, "wassende maan"),
    (16.61096, "volle maan"),
    (20.30228, "afnemende maan"),
    (23.99361, "laatste kwartier"),
    (27.68493, "afnemende sikkel"),
    (99.0, "nieuwe maan"),
)
FASES_EN = {
    "nieuwe maan": "new moon",
    "wassende sikkel": "waxing crescent",
    "eerste kwartier": "first quarter",
    "wassende maan": "waxing gibbous",
    "volle maan": "full moon",
    "afnemende maan": "waning gibbous",
    "laatste kwartier": "last quarter",
    "afnemende sikkel": "waning crescent",
}


def moon(when: datetime | None = None) -> dict[str, object]:
    """De maanfase: leeftijd in dagen, verlicht deel (0-1) en de naam."""
    when = when or datetime.now(UTC)
    age = ((when - _NEW_MOON).total_seconds() / 86400.0) % _SYNODIC
    lit = (1 - math.cos(2 * math.pi * age / _SYNODIC)) / 2
    name = next(n for limit, n in FASES if age < limit)
    if taal.en():
        name = FASES_EN[name]
    return {"age": round(age, 1), "lit": round(lit, 2), "name": name}


# Graaddagen zoals in België (Synergrid): basis 16,5 °C op de gemiddelde dagtemperatuur
GRAADDAG_BASIS = 16.5


def degree_days(tmin: object, tmax: object) -> float | None:
    try:
        mean = (float(tmin) + float(tmax)) / 2  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return round(max(0.0, GRAADDAG_BASIS - mean), 1)


def feels_like_text(temp: object, feels: object, wind: object, humidity: object) -> str:
    """Een korte uitleg waarom de gevoelstemperatuur anders is."""
    try:
        t, f = float(temp), float(feels)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    diff = f - t
    if abs(diff) < 1.5:
        return taal.tr(
            "Voelt ongeveer aan zoals de echte temperatuur.",
            "Feels about like the real temperature.",
        )
    if diff < 0:
        try:
            windy = float(wind) >= 10  # type: ignore[arg-type]
        except (TypeError, ValueError):
            windy = False
        if taal.en():
            why = "because of the wind" if windy else "because of damp and little sun"
            return f"Feels {abs(diff):.0f}° colder {why}."
        why = "door de wind" if windy else "door vocht en weinig zon"
        return f"Voelt {abs(diff):.0f}° kouder aan {why}."
    try:
        humid = float(humidity) >= 60  # type: ignore[arg-type]
    except (TypeError, ValueError):
        humid = False
    if taal.en():
        why = "because of the high humidity" if humid else "because of the sun and little wind"
        return f"Feels {diff:.0f}° warmer {why}."
    why = "door de hoge luchtvochtigheid" if humid else "door de zon en weinig wind"
    return f"Voelt {diff:.0f}° warmer aan {why}."


def today_local(now: datetime | None = None) -> date:
    from zoneinfo import ZoneInfo

    return (now or datetime.now(UTC)).astimezone(ZoneInfo("Europe/Brussels")).date()
