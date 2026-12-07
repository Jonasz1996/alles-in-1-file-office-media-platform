"""De tools van de assistent (plugin `assistent`): acties via de eigen platform-API.

Eén lijst, twee kanten: het model krijgt naam, uitleg en parameters (Ollama-formaat); de web-app
krijgt ook hoe ze de aanvraag maakt (methode, pad, query, body) en of het een schrijfactie is.
De web-app voert de aanvraag uit met de sessie van de gebruiker, en vraagt bij elke schrijfactie
eerst een bevestiging (web/src/assistent/tools.ts). Alleen wat hier staat, kan het model doen.

Pad: `{x}` wordt de parameter x. Is een padparameter leeg, dan `alt_path` (bv. de hoofdmap).
kind: "api" (JSON terug), "text" (de inhoud als tekst), "image" (de afbeelding gaat naar het
model), "navigate" (de web-app gaat naar een pagina; geen aanvraag).
"""

from __future__ import annotations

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
    kind: Literal["api", "text", "image", "navigate"] = "api"
    plugin: str = ""  # alleen als deze plugin aan staat
    # Wat de bevestiging toont (web-app; {x} = parameter)
    confirm: str = ""
    # Deze parameter is de hele body (platte tekst), niet JSON
    raw_body: str = ""


_ID = "Het id (uuid) van een map of bestand, uit zoeken of map_inhoud."

TOOLS: tuple[Tool, ...] = (
    Tool(
        name="zoeken",
        description="Zoek in de bestanden van de gebruiker (naam, inhoud, foto's).",
        params=(
            Param("q", "string", "Waarop zoeken", True),
            Param("in", "string", "Alleen in deze map (id), optioneel"),
        ),
        path="/api/v1/search",
        query=("q", "in"),
    ),
    Tool(
        name="map_inhoud",
        description="Toon wat er in een map staat (met id's). Zonder map_id: de hoofdmap.",
        params=(Param("map_id", "string", _ID + " Leeg = hoofdmap."),),
        path="/api/v1/files/{map_id}/children",
        alt_path="/api/v1/files/root",
    ),
    Tool(
        name="bestand_info",
        description="Gegevens van één bestand of map (naam, grootte, datum, pad).",
        params=(Param("id", "string", _ID, True),),
        path="/api/v1/files/{id}",
    ),
    Tool(
        name="tekst_lezen",
        description="Lees de tekst van een tekstbestand (txt, md, csv, json, code).",
        params=(Param("id", "string", _ID, True),),
        path="/api/v1/files/{id}/content",
        kind="text",
    ),
    Tool(
        name="bekijk_bestand",
        description="Bekijk een foto, pdf of document als afbeelding (de eerste pagina).",
        params=(Param("id", "string", _ID, True),),
        kind="image",
    ),
    Tool(
        name="ga_naar",
        description="Open een pagina in het platform voor de gebruiker, bv. '/', '/map/<id>', "
        "'/fotos', '/media', '/agenda', '/zoeken?q=…', of een bestand met "
        "'/map/<map_id>?bestand=<id>'.",
        params=(Param("pad", "string", "Het pad, begint met /", True),),
        kind="navigate",
    ),
    Tool(
        name="map_maken",
        description="Maak een nieuwe map in een map.",
        params=(
            Param("map_id", "string", "In welke map (id)", True),
            Param("name", "string", "Naam van de nieuwe map", True),
        ),
        method="POST",
        path="/api/v1/files/{map_id}/folders",
        body=("name",),
        write=True,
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
        confirm="Hernoemen naar “{name}”",
    ),
    Tool(
        name="verplaatsen",
        description="Verplaats een bestand of map naar een andere map.",
        params=(
            Param("id", "string", _ID, True),
            Param("parent_id", "string", "De doelmap (id)", True),
        ),
        method="PATCH",
        path="/api/v1/files/{id}",
        body=("parent_id",),
        write=True,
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
        confirm="Kopiëren naar een andere map",
    ),
    Tool(
        name="naar_prullenbak",
        description="Gooi een bestand of map weg (naar de prullenbak; terug te halen).",
        params=(Param("id", "string", _ID, True),),
        method="DELETE",
        path="/api/v1/files/{id}",
        write=True,
        confirm="Naar de prullenbak",
    ),
    Tool(
        name="tekstbestand_maken",
        description="Maak een nieuw tekstbestand met inhoud in een map.",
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
        confirm="Tekstbestand “{name}” maken",
    ),
    Tool(
        name="agenda_overzicht",
        description="De agenda's van de gebruiker (met calendar_id).",
        path="/api/v1/agenda",
        plugin="agenda",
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
        confirm="Afspraak “{summary}” op {start}",
    ),
)


def active(on: set[str] | frozenset[str]) -> list[Tool]:
    return [t for t in TOOLS if not t.plugin or t.plugin in on]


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
