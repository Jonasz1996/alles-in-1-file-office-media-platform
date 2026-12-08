"""Weercodes (WMO, zoals Open-Meteo ze geeft) naar Nederlandse tekst en een eigen icoon, en de
kleine rekendingen die geen bron nodig hebben: windroos, maanfase, graaddagen."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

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
# Iconen met een nachtversie (de web-app tekent maan in plaats van zon)
NIGHT = {"zon": "maan", "zon-wolk": "maan-wolk"}


def describe(code: object, is_day: object = 1) -> tuple[str, str]:
    """(tekst, icoon) voor een weercode; 's nachts (is_day 0) een maan in plaats van de zon.
    Een ontbrekende of onbekende code geeft "onbekend" (nooit een fout)."""
    try:
        text, icon = CODES.get(int(code), UNKNOWN)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        text, icon = UNKNOWN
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


def wind_dir(degrees: object) -> str:
    """Graden (waar de wind vandaan komt) naar de windroos in het Nederlands: 218 → "ZW"."""
    try:
        d = float(degrees)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(d):
        return ""
    return WINDROOS[int((d % 360) / 22.5 + 0.5) % 16]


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


def moon(when: datetime | None = None) -> dict[str, object]:
    """De maanfase: leeftijd in dagen, verlicht deel (0-1) en de naam."""
    when = when or datetime.now(UTC)
    age = ((when - _NEW_MOON).total_seconds() / 86400.0) % _SYNODIC
    lit = (1 - math.cos(2 * math.pi * age / _SYNODIC)) / 2
    name = next(n for limit, n in FASES if age < limit)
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
        return "Voelt ongeveer aan zoals de echte temperatuur."
    if diff < 0:
        try:
            windy = float(wind) >= 10  # type: ignore[arg-type]
        except (TypeError, ValueError):
            windy = False
        why = "door de wind" if windy else "door vocht en weinig zon"
        return f"Voelt {abs(diff):.0f}° kouder aan {why}."
    try:
        humid = float(humidity) >= 60  # type: ignore[arg-type]
    except (TypeError, ValueError):
        humid = False
    why = "door de hoge luchtvochtigheid" if humid else "door de zon en weinig wind"
    return f"Voelt {diff:.0f}° warmer aan {why}."


def today_local(now: datetime | None = None) -> date:
    from zoneinfo import ZoneInfo

    return (now or datetime.now(UTC)).astimezone(ZoneInfo("Europe/Brussels")).date()
