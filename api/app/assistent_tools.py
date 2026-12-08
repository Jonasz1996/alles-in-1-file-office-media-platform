"""De tools van de assistent (plugin `assistent`): acties via de eigen platform-API.

Eén lijst, twee kanten: het model krijgt naam, uitleg en parameters (Ollama-formaat); de web-app
krijgt ook hoe ze de aanvraag maakt (methode, pad, query, body) en of het een schrijfactie is.
De web-app voert de aanvraag uit met de sessie van de gebruiker, en vraagt bij elke schrijfactie
eerst een bevestiging (web/src/assistent/tools.ts). Alleen wat hier staat, kan het model doen.

Pad: `{x}` wordt de parameter x. Is een padparameter leeg, dan `alt_path` (bv. de hoofdmap).
kind: "api" (JSON terug), "text" (de inhoud als tekst), "image" (de afbeelding gaat naar het
model), "navigate" (de web-app gaat naar een onderdeel of pagina; geen aanvraag), "page" (de
web-app geeft wat er nu op de pagina staat; geen aanvraag).

Zuinig (Jonas 8-12): Ollama draait op een GPU van 8 GB standaard met een venster van 4096 tokens,
en elke tool kost daarvan. Het model krijgt daarom per vraag alleen de tools van `kern` en van de
modules die erbij horen (select(): het onderdeel dat open staat, woorden uit de vraag, tools die
het al gebruikte). De web-app kent ze altijd allemaal. Ids zijn voor het model kort (n1, n2, ...;
web/src/assistent/refs.ts): de web-app zet ze om voor ze een aanvraag doet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class Param:
    name: str
    type: Literal["string", "integer", "boolean"]
    description: str
    required: bool = False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: tuple[Param, ...] = ()
    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"] = "GET"
    path: str = ""
    alt_path: str = ""
    query: tuple[str, ...] = ()
    body: tuple[str, ...] = ()
    write: bool = False
    kind: Literal["api", "text", "image", "navigate", "page"] = "api"
    plugin: str = ""  # alleen als deze plugin aan staat
    # Bij welke module de tool hoort (select()); "kern" gaat altijd mee
    module: str = "kern"
    # Wat de bevestiging toont (web-app; {x} = parameter)
    confirm: str = ""
    # Deze parameter is de hele body (platte tekst), niet JSON
    raw_body: str = ""


_ID = "Id van een map of bestand (bv. n3), uit de pagina of een tool."

TOOLS: tuple[Tool, ...] = (
    Tool(
        name="huidige_pagina",
        description="Alles wat nu op de pagina van de gebruiker staat: adres, onderdeel, "
        "tabblad, selectie en de gegevens die de pagina geladen heeft.",
        kind="page",
    ),
    Tool(
        name="ga_naar",
        description="Open een onderdeel voor de gebruiker. Geef de naam (bv. 'Agenda', "
        "'Bestanden', 'Films') of een map of bestand (id).",
        params=(Param("pagina", "string", "Naam van het onderdeel, of een id", True),),
        kind="navigate",
    ),
    Tool(
        name="zoeken",
        description="Zoek in de bestanden van de gebruiker (naam, inhoud, foto's).",
        params=(
            Param("q", "string", "Waarop zoeken", True),
            Param("in", "string", "Alleen in deze map (id)"),
        ),
        path="/api/v1/search",
        query=("q", "in"),
    ),
    Tool(
        name="map_inhoud",
        description="Wat er in een map staat. Zonder map_id: de hoofdmap.",
        params=(Param("map_id", "string", _ID),),
        path="/api/v1/files/{map_id}/children",
        alt_path="/api/v1/files/root",
        module="bestanden",
    ),
    Tool(
        name="bestand_info",
        description="Gegevens van een bestand of map (naam, grootte, datum, pad).",
        params=(Param("id", "string", _ID, True),),
        path="/api/v1/files/{id}",
        module="bestanden",
    ),
    Tool(
        name="tekst_lezen",
        description="Lees een tekstbestand (txt, md, csv, json, code).",
        params=(Param("id", "string", _ID, True),),
        path="/api/v1/files/{id}/content",
        kind="text",
        module="bestanden",
    ),
    Tool(
        name="bekijk_bestand",
        description="Bekijk een foto, pdf of document als afbeelding.",
        params=(Param("id", "string", _ID, True),),
        kind="image",
        module="bestanden",
    ),
    Tool(
        name="map_maken",
        description="Maak een map in een map.",
        params=(
            Param("map_id", "string", "In welke map (id)", True),
            Param("name", "string", "Naam van de nieuwe map", True),
        ),
        method="POST",
        path="/api/v1/files/{map_id}/folders",
        body=("name",),
        write=True,
        module="bestanden_schrijven",
        confirm="Map “{name}” maken",
    ),
    Tool(
        name="hernoemen",
        description="Geef een bestand of map een nieuwe naam.",
        params=(Param("id", "string", _ID, True), Param("name", "string", "De nieuwe naam", True)),
        method="PATCH",
        path="/api/v1/files/{id}",
        body=("name",),
        write=True,
        module="bestanden_schrijven",
        confirm="Hernoemen naar “{name}”",
    ),
    Tool(
        name="verplaatsen",
        description="Verplaats een bestand of map naar een map.",
        params=(
            Param("id", "string", _ID, True),
            Param("parent_id", "string", "De doelmap (id)", True),
        ),
        method="PATCH",
        path="/api/v1/files/{id}",
        body=("parent_id",),
        write=True,
        module="bestanden_schrijven",
        confirm="Verplaatsen naar een andere map",
    ),
    Tool(
        name="kopieren",
        description="Kopieer een bestand of map naar een map.",
        params=(
            Param("id", "string", _ID, True),
            Param("parent_id", "string", "De doelmap (id)", True),
        ),
        method="POST",
        path="/api/v1/files/{id}/copy",
        body=("parent_id",),
        write=True,
        module="bestanden_schrijven",
        confirm="Kopiëren naar een andere map",
    ),
    Tool(
        name="naar_prullenbak",
        description="Bestand of map naar de prullenbak (terug te halen).",
        params=(Param("id", "string", _ID, True),),
        method="DELETE",
        path="/api/v1/files/{id}",
        write=True,
        module="bestanden_schrijven",
        confirm="Naar de prullenbak",
    ),
    Tool(
        name="tekstbestand_maken",
        description="Maak een tekstbestand met inhoud in een map.",
        params=(
            Param("map_id", "string", "In welke map (id)", True),
            Param("name", "string", "Bestandsnaam, bv. notities.txt", True),
            Param("tekst", "string", "De inhoud", True),
        ),
        method="PUT",
        path="/api/v1/files/{map_id}/upload",
        query=("name",),
        raw_body="tekst",
        write=True,
        module="bestanden_schrijven",
        confirm="Tekstbestand “{name}” maken",
    ),
    Tool(
        name="agenda_overzicht",
        description="De agenda's van de gebruiker (met id).",
        path="/api/v1/agenda",
        plugin="agenda",
        module="agenda",
    ),
    Tool(
        name="agenda_afspraken",
        description="Afspraken in een periode (hoogstens 62 dagen).",
        params=(
            Param("start", "string", "Begin, ISO 8601 met tijdzone", True),
            Param("end", "string", "Einde, ISO 8601 met tijdzone", True),
        ),
        path="/api/v1/agenda/events",
        query=("start", "end"),
        plugin="agenda",
        module="agenda",
    ),
    Tool(
        name="agenda_afspraak_maken",
        description="Zet een afspraak in een agenda.",
        params=(
            Param("calendar_id", "string", "De agenda (id uit agenda_overzicht)", True),
            Param("summary", "string", "Titel", True),
            Param("start", "string", "Begin, ISO 8601 met tijdzone", True),
            Param("end", "string", "Einde, ISO 8601 met tijdzone", True),
            Param("all_day", "boolean", "Hele dag"),
            Param("location", "string", "Plaats"),
            Param("description", "string", "Beschrijving"),
        ),
        method="POST",
        path="/api/v1/agenda/events",
        body=("calendar_id", "summary", "start", "end", "all_day", "location", "description"),
        write=True,
        plugin="agenda",
        module="agenda",
        confirm="Afspraak “{summary}” op {start}",
    ),
)


def active(on: set[str] | frozenset[str]) -> list[Tool]:
    return [t for t in TOOLS if not t.plugin or t.plugin in on]


# --- welke tools per vraag (select) ---------------------------------------------------------------

# Het onderdeel dat open staat (de id van de app, web/src/nav/apps.ts) → module
APP_MODULE = {
    "bestanden": "bestanden",
    "fotos": "bestanden",
    "gedeeld": "bestanden",
    "overdracht": "bestanden",
    "sync": "bestanden",
    "recent": "bestanden",
    "agenda": "agenda",
}

# Woorden in de vraag → module (kleine letters, op een woordgrens; een * = alles erachter)
KEYWORDS: dict[str, tuple[str, ...]] = {
    "bestanden": (
        "bestand*",
        "map",
        "mappen",
        "document*",
        "pdf*",
        "foto*",
        "afbeelding*",
        "txt",
        "notitie*",
    ),
    # Wijzigen in Bestanden: alleen als de vraag erom vraagt (zes tools, veel plaats)
    "bestanden_schrijven": (
        "hernoem*",
        "verplaats*",
        "verhuis*",
        "kopieer*",
        "kopi*",
        "prullenbak",
        "verwijder*",
        "wis",
        "gooi*",
        "opruim*",
        "sorteer*",
    ),
    "agenda": (
        "agenda*",
        "afspra*",
        "kalender*",
        "vergader*",
        "verjaardag*",
        "morgen",
        "overmorgen",
        "volgende week",
    ),
}

# Een werkwoord dat iets maakt of bewaart: wijzigen in Bestanden als de vraag over bestanden gaat
WRITE_VERBS = (
    "maak",
    "maken",
    "aanmaken",
    "nieuw*",
    "zet",
    "opslaan",
    "sla",
    "bewaar*",
    "schrijf*",
)
# Een module die een andere nodig heeft (om eerst op te zoeken)
NEEDS = {"bestanden_schrijven": "bestanden"}


def _pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    alts = [re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) for w in words]
    return re.compile(r"\b(?:" + "|".join(alts) + r")\b", re.IGNORECASE)


_KEYWORD_RE = {m: _pattern(ws) for m, ws in KEYWORDS.items()}
_WRITE_RE = _pattern(WRITE_VERBS)
BY_NAME = {t.name: t for t in TOOLS}


def modules_for(app: str, text: str, used: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """De modules voor deze vraag: van het onderdeel dat open staat, van de woorden in de vraag
    en van de tools die het model in dit gesprek al gebruikte."""
    out = {"kern"}
    if app in APP_MODULE:
        out.add(APP_MODULE[app])
    for module, rx in _KEYWORD_RE.items():
        if rx.search(text or ""):
            out.add(module)
    for name in used:
        tool = BY_NAME.get(name)
        if tool is not None:
            out.add(tool.module)
    if "bestanden" in out and _WRITE_RE.search(text or ""):
        out.add("bestanden_schrijven")
    for module, needed in NEEDS.items():
        if module in out:
            out.add(needed)
    return out


def select(tools: list[Tool], modules: set[str]) -> list[Tool]:
    return [t for t in tools if t.module in modules]


def for_model(tools: list[Tool]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        p.name: {"type": p.type, "description": p.description} for p in t.params
                    },
                    "required": [p.name for p in t.params if p.required],
                },
            },
        }
        for t in tools
    ]


def for_web(tools: list[Tool]) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "method": t.method,
            "path": t.path,
            "alt_path": t.alt_path,
            "query": list(t.query),
            "body": list(t.body),
            "raw_body": t.raw_body,
            "write": t.write,
            "kind": t.kind,
            "confirm": t.confirm,
            "params": [p.name for p in t.params],
        }
        for t in tools
    ]
