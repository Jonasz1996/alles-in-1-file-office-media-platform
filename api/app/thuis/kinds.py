"""De soorten van Thuis en hun velden (docs/thuis.md).

Elke soort hoort bij één plugin. Velden: naam → type; wat niet in de lijst staat, gaat weg bij
het bewaren (zo blijft data klein en voorspelbaar). Types: text, long (meerregelig), number,
date (JJJJ-MM-DD), bool, list (lijst van teksten), url.

Vaste herinneringen (auto): elke soort kan uit zijn velden en zijn log herinneringen afleiden,
met een vaste sleutel (bv. "keuring" van een voertuig, "water" van een plant). Die houdt de
plugin zelf bij: na elke wijziging van het ding of zijn log opnieuw berekend (store.sync_auto).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

MAX_TEXT = 2000
MAX_LONG = 50_000
MAX_LIST = 300


@dataclass(frozen=True)
class Kind:
    id: str
    plugin: str
    fields: dict[str, str]
    # Soorten van een log en welk veld het getal (value) is
    logs: dict[str, str | None] = field(default_factory=dict)
    # Een herinnering met deze sleutel "gedaan" = een log van deze soort vandaag
    done_logs: dict[str, str] = field(default_factory=dict)


KINDS: dict[str, Kind] = {
    k.id: k
    for k in (
        Kind(
            "vehicle",
            "thuis-voertuigen",
            {
                "merk": "text",
                "model": "text",
                "bouwjaar": "number",
                "nummerplaat": "text",
                "vin": "text",
                "brandstof": "text",
                "kleur": "text",
                "km_start": "number",
                "aankoopdatum": "date",
                "aankoopprijs": "number",
                "verzekeraar": "text",
                "polis": "text",
                "verzekering_tot": "date",
                "keuring_tot": "date",
                "onderhoud_elke_km": "number",
                "onderhoud_elke_maanden": "number",
                "bandenmaat": "text",
                "notities": "long",
                "labels": "list",
            },
            logs={
                "tank": "liters",
                "onderhoud": "kost",
                "herstelling": "kost",
                "upgrade": "kost",
                "kost": "kost",
                "km": "km",
            },
            done_logs={"onderhoud": "onderhoud"},
        ),
        Kind(
            "plant",
            "thuis-planten",
            {
                "soort": "text",
                "latijn": "text",
                "locatie": "text",
                "aangekocht": "date",
                "prijs": "number",
                "winkel": "text",
                "status": "text",
                "einddatum": "date",
                "familie": "text",
                "geslacht": "text",
                "synoniemen": "list",
                "water_dagen": "number",
                "bemest_dagen": "number",
                "sproei_dagen": "number",
                "verpot_maanden": "number",
                "winterrust": "bool",
                "licht": "text",
                "vochtigheid": "number",
                "temp_min": "number",
                "temp_max": "number",
                "ph_min": "number",
                "ph_max": "number",
                "giftig": "text",
                "gids": "text",
                "pot": "text",
                "notities": "long",
                "labels": "list",
                "foto": "text",
            },
            logs={
                "water": None,
                "bemest": None,
                "sproei": None,
                "verpot": None,
                "verplant": None,
                "snoei": None,
                "behandel": None,
                "biostimuleer": None,
                "water_ververs": None,
                "zaai": None,
                "stek": None,
                "observatie": None,
                "meting": "hoogte",
                "notitie": None,
                "foto": None,
            },
            done_logs={
                "water": "water",
                "bemest": "bemest",
                "sproei": "sproei",
                "verpot": "verpot",
            },
        ),
        Kind(
            "thing",
            "thuis-inventaris",
            {
                "categorie": "text",
                "locatie": "text",
                "merk": "text",
                "model": "text",
                "serienummer": "text",
                "aantal": "number",
                "aankoopdatum": "date",
                "prijs": "number",
                "winkel": "text",
                "garantie_tot": "date",
                "waarde": "number",
                "url": "url",
                "notities": "long",
                "labels": "list",
                "foto": "text",
            },
            logs={"onderhoud": "kost", "herstelling": "kost", "notitie": None},
        ),
        Kind(
            "chore",
            "thuis-onderhoud",
            {
                "ruimte": "text",
                "omschrijving": "long",
                "elke": "number",
                "eenheid": "text",
                "start": "date",
                "uitvoerder": "text",
                "kost": "number",
                "labels": "list",
            },
            logs={"gedaan": "kost"},
            done_logs={"taak": "gedaan"},
        ),
        Kind(
            "cost",
            "thuis-kosten",
            {
                "aanbieder": "text",
                "categorie": "text",
                "bedrag": "number",
                "periode": "text",
                "volgende_betaling": "date",
                "contract_einde": "date",
                "opzeg_dagen": "number",
                "betaalwijze": "text",
                "klantnummer": "text",
                "url": "url",
                "notities": "long",
                "actief": "bool",
                "herinner": "bool",
            },
            logs={"betaald": "bedrag", "prijswijziging": "bedrag"},
        ),
        Kind(
            "recipe",
            "thuis-recepten",
            {
                "porties": "number",
                "voorbereiding_min": "number",
                "bereiding_min": "number",
                "totaal_min": "number",
                "ingredienten": "list",
                "stappen": "long",
                "gereedschap": "list",
                "voeding": "list",
                "categorie": "text",
                "labels": "list",
                "bron": "url",
                "foto": "text",
                "foto_url": "url",
                "notities": "long",
                "favoriet": "bool",
                "beoordeling": "number",
            },
            logs={"gekookt": None},
        ),
        Kind(
            "grocery",
            "thuis-recepten",
            {"hoeveelheid": "text", "categorie": "text", "gekocht": "bool", "recept": "text"},
        ),
        Kind(
            "meal",
            "thuis-recepten",
            {"datum": "date", "moment": "text", "recept_id": "text", "notities": "text"},
        ),
        Kind(
            "document",
            "thuis-documenten",
            {
                "categorie": "text",
                "nummer": "text",
                "uitgever": "text",
                "persoon": "text",
                "datum": "date",
                "vervalt": "date",
                "herinner_dagen": "number",
                "notities": "long",
                "labels": "list",
            },
        ),
        Kind(
            "meter",
            "thuis-verbruik",
            {
                "entity_id": "text",
                "soort": "text",
                "eenheid": "text",
                "tarief": "number",
                "kleur": "text",
            },
            logs={"stand": "stand"},
        ),
    )
}

PLUGIN_KINDS: dict[str, tuple[str, ...]] = {}
for _k in KINDS.values():
    PLUGIN_KINDS.setdefault(_k.plugin, ())
    PLUGIN_KINDS[_k.plugin] += (_k.id,)

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Invalid(ValueError):
    pass


def number(value: Any) -> float | None:
    """Een getal uit een veld of een import: "1.234,56", "€ 12,5", 3 → float; leeg = None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    s = re.sub(r"[^\d,.\-]", "", str(value))
    if not s or s in "-.,":
        return None
    if "," in s and "." in s:
        # De laatste is het decimaalteken
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if s.count(",") > 1 else s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def coerce(kind: str, data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """De velden van deze soort, nagekeken en omgezet; Invalid bij een fout."""
    spec = KINDS[kind].fields
    out: dict[str, Any] = {}
    for key, value in (data or {}).items():
        typ = spec.get(key)
        if typ is None:
            continue
        out[key] = _one(key, typ, value)
    if not partial:
        out = {k: v for k, v in out.items() if v not in (None, "", [])}
    return out


def _one(key: str, typ: str, value: Any) -> Any:
    if value is None or value == "":
        return None
    if typ in ("text", "url"):
        s = str(value).strip()[:MAX_TEXT]
        if typ == "url" and s and not re.match(r"^https?://", s, re.I):
            raise Invalid(f"{key}: geen adres")
        return s
    if typ == "long":
        return str(value)[:MAX_LONG]
    if typ == "number":
        n = number(value)
        if n is None:
            raise Invalid(f"{key}: geen getal")
        return int(n) if n.is_integer() and abs(n) < 1e15 else n
    if typ == "date":
        d = parse_date(value)
        if d is None:
            raise Invalid(f"{key}: geen datum")
        return d.isoformat()
    if typ == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "ja", "yes", "waar", "on")
        return bool(value)
    if typ == "list":
        items = value if isinstance(value, list) else str(value).split("\n")
        return [str(x).strip()[:MAX_TEXT] for x in items if str(x).strip()][:MAX_LIST]
    raise Invalid(key)


def parse_date(value: Any, order: str = "dmy") -> date | None:
    """Een datum uit JJJJ-MM-DD (met of zonder tijd), D/M/JJJJ of M/D/JJJJ (order), of een
    datetime/date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", s)
        if not m:
            return None
        a, b, y = (int(x) for x in m.groups())
        if y < 100:
            y += 2000
        if order == "mdy":
            mo, d = a, b
        else:
            d, mo = a, b
        if mo > 12 and d <= 12:
            d, mo = mo, d
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def guess_order(values: list[str]) -> str:
    """dmy of mdy voor een lijst datums met schuine strepen: een eerste deel boven 12 = dmy, een
    tweede deel boven 12 = mdy; anders dmy (Belgisch)."""
    for v in values:
        m = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}", str(v))
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12:
            return "dmy"
        if b > 12:
            return "mdy"
    return "dmy"


def add_period(d: date, every: int, unit: str) -> date:
    if unit == "day":
        return d + timedelta(days=every)
    if unit == "week":
        return d + timedelta(weeks=every)
    months = every * (12 if unit == "year" else 1)
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


PERIODS = {
    "week": (1, "week"),
    "maand": (1, "month"),
    "kwartaal": (3, "month"),
    "halfjaar": (6, "month"),
    "jaar": (1, "year"),
}
PER_MONTH = {"week": 52 / 12, "maand": 1.0, "kwartaal": 1 / 3, "halfjaar": 1 / 6, "jaar": 1 / 12}


def next_on_or_after(start: date, every: int, unit: str, today: date) -> date:
    d = start
    for _ in range(5000):
        if d >= today:
            return d
        d = add_period(d, every, unit)
    return d


@dataclass
class Auto:
    key: str
    title: str
    due: date
    every: int | None = None
    unit: str = "day"
    lead: int = 0


def autos(
    kind: str, title: str, data: dict[str, Any], last: dict[str, date], today: date
) -> list[Auto]:
    """De vaste herinneringen van een ding: uit zijn velden en de laatste log per soort."""
    out: list[Auto] = []

    def day(key: str) -> date | None:
        v = data.get(key)
        return parse_date(v) if v else None

    if kind == "vehicle":
        if d := day("keuring_tot"):
            out.append(Auto("keuring", f"Keuring {title}", d, lead=30))
        if d := day("verzekering_tot"):
            out.append(Auto("verzekering", f"Verzekering {title} vernieuwen", d, lead=30))
        months = data.get("onderhoud_elke_maanden")
        if months:
            base = last.get("onderhoud") or day("aankoopdatum") or today
            out.append(
                Auto(
                    "onderhoud",
                    f"Onderhoud {title}",
                    add_period(base, int(months), "month"),
                    lead=14,
                )
            )
    elif kind == "plant":
        out.extend(plant_autos(title, data, last, today))
    elif kind == "thing":
        if d := day("garantie_tot"):
            out.append(Auto("garantie", f"Garantie loopt af: {title}", d, lead=30))
    elif kind == "chore":
        every, unit = data.get("elke"), data.get("eenheid") or "month"
        unit = {"dag": "day", "week": "week", "maand": "month", "jaar": "year"}.get(unit, unit)
        if every and unit in ("day", "week", "month", "year"):
            base = last.get("gedaan")
            due = add_period(base, int(every), unit) if base else (day("start") or today)
            out.append(Auto("taak", title, due, int(every), unit, lead=0))
        elif d := day("start"):
            out.append(Auto("taak", title, d))
    elif kind == "cost":
        if data.get("actief", True) is not False:
            period = PERIODS.get(str(data.get("periode") or "maand"))
            start = day("volgende_betaling")
            if start and period and data.get("herinner"):
                due = next_on_or_after(start, period[0], period[1], today)
                out.append(Auto("betaling", f"Betaling {title}", due, period[0], period[1], lead=2))
            if end := day("contract_einde"):
                lead = int(data.get("opzeg_dagen") or 30) + 7
                out.append(Auto("contract", f"Contract {title} loopt af", end, lead=min(lead, 365)))
    elif kind == "document":
        if d := day("vervalt"):
            lead = int(data.get("herinner_dagen") or 30)
            out.append(Auto("vervalt", f"{title} vervalt", d, lead=min(lead, 365)))
    return out


# --- planten --------------------------------------------------------------------------------

# Status van een plant (zoals Plant-it): wie dood of weggeschonken is, krijgt geen herinneringen
PLANT_STATES = ("gekocht", "geplant", "levend", "geschonken", "dood")
PLANT_GONE = ("geschonken", "dood")
# Winterrust: november t/m februari
WINTER_MONTHS = (11, 12, 1, 2)


def in_winter(d: date) -> bool:
    return d.month in WINTER_MONTHS


def after_winter(d: date) -> date:
    """De eerste dag na de winterrust (1 maart) als d in de winter valt, anders d."""
    if not in_winter(d):
        return d
    return date(d.year + (1 if d.month >= 11 else 0), 3, 1)


def plant_autos(title: str, data: dict[str, Any], last: dict[str, date], today: date) -> list[Auto]:
    """Water, bemesten en sproeien om de zoveel dagen, verpotten om de zoveel maanden, vanaf de
    laatste keer. Met winterrust: in de winter water om de dubbele tijd en niet bemesten (dat
    schuift naar 1 maart)."""
    if str(data.get("status") or "") in PLANT_GONE:
        return []
    winter = bool(data.get("winterrust"))
    out: list[Auto] = []
    for key, field_, what in (
        ("water", "water_dagen", "Water geven"),
        ("bemest", "bemest_dagen", "Bemesten"),
        ("sproei", "sproei_dagen", "Sproeien"),
    ):
        n = data.get(field_)
        if not n:
            continue
        days = int(n)
        base = last.get(key) or today
        due = base + timedelta(days=days)
        if winter and key in ("water", "sproei") and in_winter(due):
            due = base + timedelta(days=days * 2)
            days *= 2
        if winter and key == "bemest":
            due = after_winter(due)
        out.append(Auto(key, f"{what}: {title}", due, days, "day"))
    months = data.get("verpot_maanden")
    if months:
        base = last.get("verpot") or last.get("verplant") or today
        out.append(
            Auto(
                "verpot",
                f"Verpotten: {title}",
                add_period(base, int(months), "month"),
                int(months),
                "month",
                lead=7,
            )
        )
    return out
