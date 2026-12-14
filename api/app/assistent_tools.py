"""De tools van de assistent (plugin `assistent`): acties via de eigen platform-API.

Eén lijst, twee kanten: het model krijgt naam, uitleg en parameters (Ollama-formaat); de web-app
krijgt ook hoe ze de aanvraag maakt (methode, pad, query, body) en of het een schrijfactie is.
De web-app voert de aanvraag uit met de sessie van de gebruiker, en vraagt bij elke schrijfactie
eerst een bevestiging (web/src/assistent/tools.ts). Alleen wat hier staat, kan het model doen.

Pad: `{x}` wordt de parameter x. Is een padparameter leeg, dan `alt_path` (bv. de hoofdmap).
query/body: de namen van de parameters; "x=y" stuurt parameter x als y (bv. `list_id=list`).
Een parameter `id`, `in` of `..._id` is een id (uuid; het model ziet een kort id), al de rest
niet (een getal of een naam, bv. de id van een camera of van TMDB).
pick: wat de web-app van het antwoord houdt (zuinig met het venster): "sleutel", "sleutel:N"
(een lijst hoogstens N lang), "sleutel[a,b]" (alleen die velden; bij een lijst per item); een
lege sleutel is het antwoord zelf ("[id,title]:50").
admin: alleen voor een beheerder (het model krijgt de tool niet, de web-app kent ze niet).
kind: "api" (JSON terug), "text" (de inhoud als tekst), "image" (de afbeelding gaat naar het
model: een bestand, of met `path` een JPEG van het platform, bv. een camera), "navigate" (de
web-app gaat naar een onderdeel of pagina; geen aanvraag), "page" (de web-app geeft wat er nu
op de pagina staat; geen aanvraag).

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
    # Alleen voor een beheerder
    admin: bool = False
    # Alleen als media aan staat (films, series, muziek)
    media: bool = False
    # Wat de web-app van het antwoord houdt (zie boven)
    pick: tuple[str, ...] = ()
    # Waar de bevestiging de naam van het doel opzoekt ({x} = parameter; title, name of summary)
    lookup: str = ""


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
        name="kennisbank",
        description="Zoek in de handleiding en uitleg van het platform, de plugins en de eigen "
        "notities (map Kennisbank). Gebruik dit bij vragen hoe iets werkt of waar iets staat.",
        params=(Param("q", "string", "Trefwoorden, bv. 'map delen link'", True),),
        path="/api/v1/assistent/kennis",
        query=("q",),
        kind="text",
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
    # --- Taken (plugin taken) ---
    Tool(
        name="taken_lijsten",
        description="De takenlijsten (met id) en hoeveel taken er open staan in Mijn dag, "
        "Belangrijk en Gepland.",
        path="/api/v1/taken/overview",
        pick=("today", "counts", "lists[id,name,open,total,permission,is_default]"),
        plugin="taken",
        module="taken",
    ),
    Tool(
        name="taken_bekijken",
        description="Taken van een weergave of een lijst, of zoeken op woorden.",
        params=(
            Param(
                "view", "string", "myday, important, planned, all (alles open), completed of list"
            ),
            Param("list_id", "string", "De lijst (id), bij view=list"),
            Param("q", "string", "Zoeken in titel, notitie en stappen"),
        ),
        path="/api/v1/taken/tasks",
        query=("view", "list_id=list", "q"),
        pick=("[id,title,done,important,due,due_time,reminder,repeat,categories,note,list_id]:80",),
        plugin="taken",
        module="taken",
    ),
    Tool(
        name="taak_info",
        description="Alles van één taak, met de stappen.",
        params=(Param("id", "string", "De taak (id)", True),),
        path="/api/v1/taken/tasks/{id}",
        plugin="taken",
        module="taken",
    ),
    Tool(
        name="taak_maken",
        description="Maak een taak.",
        params=(
            Param("title", "string", "Titel", True),
            Param("list_id", "string", "De lijst (id); leeg = de standaardlijst"),
            Param("due", "string", "Vervaldag, JJJJ-MM-DD"),
            Param("important", "boolean", "Belangrijk"),
            Param("myday", "boolean", "Ook in Mijn dag"),
            Param("note", "string", "Notitie"),
        ),
        method="POST",
        path="/api/v1/taken/tasks",
        body=("title", "list_id", "due", "important", "myday", "note"),
        write=True,
        plugin="taken",
        module="taken",
        confirm="Taak “{title}” maken",
    ),
    Tool(
        name="taak_afvinken",
        description="Vink een taak af (done=true) of zet ze weer open (done=false).",
        params=(
            Param("id", "string", "De taak (id)", True),
            Param("done", "boolean", "true = afgevinkt, false = weer open", True),
        ),
        method="POST",
        path="/api/v1/taken/tasks/{id}/done",
        body=("done",),
        write=True,
        plugin="taken",
        module="taken",
        confirm="Taak afvinken",
        lookup="/api/v1/taken/tasks/{id}",
    ),
    # --- Weer (plugin weer) ---
    Tool(
        name="weer_nu",
        description="Het weer nu op de plaats van de gebruiker: temperatuur, regen binnen het "
        "uur, minimum en maximum van vandaag, waarschuwing.",
        path="/api/v1/weer/huidig",
        plugin="weer",
        module="weer",
    ),
    Tool(
        name="weer_voorspelling",
        description="De voorspelling: de komende uren, de komende dagen, waarschuwingen en "
        "luchtkwaliteit.",
        path="/api/v1/weer/voorspelling",
        pick=(
            "location[name,province]",
            "available",
            "updated",
            "rain",
            "current[temp,feels,text,wind,gusts,wind_dir,humidity,uv,precipitation]",
            "warnings",
            "hourly[time,temp,pop,mm,wind,text]:12",
            "daily[date,min,max,mm,pop,wind,gusts,text,sun_hours,uv]:10",
            "air_text",
        ),
        plugin="weer",
        module="weer",
    ),
    # --- Camera's (plugin camera) ---
    Tool(
        name="cameras",
        description="De camera's die de gebruiker mag zien (id, naam, opnemen, beweging, "
        "onbereikbaar).",
        path="/api/v1/camera/cameras",
        pick=("cameras[id,name,mode,recording,motion,offline,offline_since]",),
        plugin="camera",
        module="camera",
    ),
    Tool(
        name="camera_beeld",
        description="Bekijk het live beeld van een camera.",
        params=(Param("cam", "string", "De id van de camera (uit cameras)", True),),
        path="/api/v1/camera/cameras/{cam}/live.jpg",
        kind="image",
        plugin="camera",
        module="camera",
    ),
    Tool(
        name="camera_tijdlijn",
        description="Opnames en bewegingen van een camera in een periode (hoogstens 3 dagen).",
        params=(
            Param("cam", "string", "De id van de camera", True),
            Param("van", "string", "Begin, ISO 8601 met tijdzone", True),
            Param("tot", "string", "Einde, ISO 8601 met tijdzone", True),
        ),
        path="/api/v1/camera/cameras/{cam}/timeline",
        query=("van=from", "tot=to"),
        pick=("events[start,end,score,open]:40", "segments[start,end]:30"),
        plugin="camera",
        module="camera",
    ),
    # --- Meldingen ---
    Tool(
        name="meldingen",
        description="De meldingen van de gebruiker (het belletje), de nieuwste eerst.",
        path="/api/v1/notifications",
        pick=("unread", "items[at,kind,params,read]:30"),
        module="meldingen",
    ),
    Tool(
        name="meldingscentrum",
        description="Het meldingscentrum: per applicatie of alles in orde is en de open problemen.",
        path="/api/v1/meldingen",
        pick=("unread", "kanalen[name,state,open,top,unread,error]"),
        plugin="meldingen",
        module="meldingen",
    ),
    Tool(
        name="meldingscentrum_problemen",
        description="De problemen in het meldingscentrum (open of dicht), met titel en prioriteit.",
        params=(Param("staat", "string", "open (standaard), dicht of alle"),),
        path="/api/v1/meldingen/problemen",
        query=("staat",),
        pick=("items[id,title,kanaal,priority,count,open,first_at,last_at]:30",),
        plugin="meldingen",
        module="meldingen",
    ),
    # --- Media (films, series, muziek) ---
    Tool(
        name="media_overzicht",
        description="Media: de bibliotheken (met id), verder kijken, volgende aflevering en "
        "net toegevoegd.",
        path="/api/v1/media/home",
        pick=(
            "libraries[id,name,kind,count]",
            "continue[node_id,title,year,kind,progress]:10",
            "next_up[node_id,title,year,kind]:10",
            "recent[node_id,title,year,kind]:15",
        ),
        module="media",
        media=True,
    ),
    Tool(
        name="media_zoeken",
        description="Zoek een film, serie of video in een bibliotheek.",
        params=(
            Param("library_id", "string", "De bibliotheek (id uit media_overzicht)", True),
            Param("q", "string", "Titel of een deel ervan", True),
        ),
        path="/api/v1/media/libraries/{library_id}/items",
        query=("q",),
        pick=("items[node_id,title,year,kind,watched,progress]:30",),
        module="media",
        media=True,
    ),
    Tool(
        name="media_info",
        description="Details van een film of aflevering: samenvatting, duur, audio en ondertitels.",
        params=(Param("node_id", "string", "Het item (id)", True),),
        path="/api/v1/media/items/{node_id}",
        pick=(
            "title",
            "year",
            "kind",
            "overview",
            "duration_ms",
            "watched",
            "progress",
            "streams[type,codec,lang,title]",
            "subtitles",
        ),
        module="media",
        media=True,
    ),
    Tool(
        name="film_online_zoeken",
        description="Zoek een film of serie online (TMDB) om ze aan te vragen.",
        params=(
            Param("kind", "string", "movie of show", True),
            Param("q", "string", "Titel", True),
        ),
        path="/api/v1/arr/requests/lookup",
        query=("kind", "q"),
        pick=("[tmdb_id,kind,title,year,status,overview]:10",),
        plugin="mediabeheer",
        module="media",
        media=True,
    ),
    Tool(
        name="verzoek_doen",
        description="Vraag een film of serie aan (een beheerder keurt goed).",
        params=(
            Param("kind", "string", "movie of show", True),
            Param("tmdb", "integer", "Het TMDB-nummer (uit film_online_zoeken)", True),
            Param("title", "string", "De titel (voor de bevestiging)", True),
            Param("note", "string", "Een opmerking voor de beheerder"),
        ),
        method="POST",
        path="/api/v1/arr/requests",
        body=("kind", "tmdb=tmdb_id", "note"),
        write=True,
        plugin="mediabeheer",
        module="media",
        media=True,
        confirm="“{title}” aanvragen",
    ),
    Tool(
        name="mijn_verzoeken",
        description="De aanvragen van de gebruiker en hoe ver ze staan.",
        path="/api/v1/arr/requests",
        pick=("[title,year,kind,state,reason,created_at,decided_at]:30",),
        plugin="mediabeheer",
        module="media",
        media=True,
    ),
    Tool(
        name="downloads",
        description="De downloads (films, series) van de laatste dagen: hoe ver, snelheid, "
        "klaar of mislukt.",
        path="/api/v1/arr/torrents/downloads",
        pick=("[release,library,state,reason,progress,speed,eta,created_at,done_at]:20",),
        plugin="mediabeheer",
        module="media",
        media=True,
    ),
    # --- Beheer (alleen een beheerder) ---
    Tool(
        name="systeemstatus",
        description="De staat van het platform: onderdelen, meldingen, schijfruimte, versie.",
        path="/api/v1/admin/status",
        module="beheer",
        admin=True,
    ),
    Tool(
        name="achtergrondtaken",
        description="De achtergrondtaken: hoeveel er wachten en lopen, wat er mislukte.",
        path="/api/v1/admin/jobs",
        pick=(
            "counts",
            "oldest_queued_at",
            "running[type,started_at]:10",
            "failed[type,error,finished_at,attempts]:10",
        ),
        module="beheer",
        admin=True,
    ),
    Tool(
        name="plugins_overzicht",
        description="De plugins: aan of uit, staat, versie, fouten.",
        path="/api/v1/admin/plugins",
        pick=("plugins[id,name,enabled,active,state,error,version,available_version]",),
        module="beheer",
        admin=True,
    ),
    Tool(
        name="gebruikers",
        description="De gebruikers van het platform: rol, gebruik, quota, 2FA, geblokkeerd.",
        path="/api/v1/users",
        pick=(
            "[display_name,email,role,used_bytes,quota_bytes,totp_enabled,disabled,created_at]:100",
        ),
        module="beheer",
        admin=True,
    ),
    Tool(
        name="opslag",
        description="De opslag: totalen, per node en per gebruiker.",
        path="/api/v1/admin/storage",
        pick=("totals", "nodes", "users[display_name,files_bytes,trash_bytes,quota_bytes]:50"),
        module="beheer",
        admin=True,
    ),
)


def active(on: set[str] | frozenset[str], admin: bool = False, media: bool = True) -> list[Tool]:
    """De tools die nu kunnen: hun plugin staat aan, beheer alleen voor een beheerder, media
    alleen als media aan staat."""
    return [
        t
        for t in TOOLS
        if (not t.plugin or t.plugin in on) and (admin or not t.admin) and (media or not t.media)
    ]


# --- welke tools per vraag (select) ---------------------------------------------------------------

# Het onderdeel dat open staat (de id van de app, web/src/nav/apps.ts, of van een pagina uit
# web/src/assistent/pages.ts) → module(s)
APP_MODULE: dict[str, str | tuple[str, ...]] = {
    "bestanden": "bestanden",
    "fotos": "bestanden",
    "gedeeld": "bestanden",
    "gedeeldMetMij": "bestanden",
    "gedeeldDoorMij": "bestanden",
    "overdracht": "bestanden",
    "downloader": "bestanden",
    "sync": "bestanden",
    "recent": "bestanden",
    "favorieten": "bestanden",
    "prullenbak": "bestanden",
    "zoeken": "bestanden",
    "albums": "bestanden",
    "agenda": "agenda",
    "taken": "taken",
    "vandaag": ("agenda", "taken", "weer"),
    "dashboard": ("agenda", "taken", "weer"),
    "weer": "weer",
    "thuis": "weer",
    "camera": "camera",
    "meldingscentrum": "meldingen",
    "meldingen": "meldingen",
    "media": "media",
    "films": "media",
    "series": "media",
    "muziek": "media",
    "live": "media",
    "verzoeken": "media",
    "torrents": "media",
    "beheer": "beheer",
    "gebruikers": "beheer",
    "opslag": "beheer",
    "achtergrondtaken": "beheer",
    "groepen": "beheer",
    "beveiliging": "beheer",
    "zoekindex": "beheer",
    "mediabeheer": ("beheer", "media"),
    "downloaden": ("beheer", "media"),
    "plugins": "beheer",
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
        # "Onthoud dat ...": een notitie in de map Kennisbank
        "onthoud*",
        "noteer*",
    ),
    "agenda": (
        "agenda*",
        "afspra*",
        "kalender*",
        "vergader*",
        "verjaardag*",
    ),
    "taken": (
        "taak",
        "taken",
        "todo*",
        "to-do*",
        "afvink*",
        "afgevinkt",
        # "vink de taak af" (een scheidbaar werkwoord); niet "vinkje"
        "vink",
        "mijn dag",
        "deadline*",
        "vervaldag*",
        "herinner*",
        "takenlijst*",
        "klusje*",
    ),
    "weer": (
        "weer",
        "weerbericht*",
        "regen*",
        "regent",
        "temperatuur*",
        "graden",
        "zonnig*",
        "zon",
        "wind*",
        "storm*",
        "vriest",
        "vriezen",
        "vorst*",
        "sneeuw*",
        "onweer*",
        "paraplu*",
        "warm*",
        "koud*",
        "uv",
        "pollen",
        "luchtkwaliteit",
    ),
    "camera": (
        "camera*",
        "voordeur*",
        "achterdeur*",
        "oprit*",
        "tuin",
        "bewaking*",
        "beweging*",
        "deurbel*",
        "aangebeld",
        "iemand aan de deur",
    ),
    "meldingen": (
        "melding*",
        "notificatie*",
        "belletje",
        "probleem*",
        "problemen",
        "storing*",
        "brandje*",
        "ntfy",
        "alarm*",
        "fout*",
    ),
    "media": (
        "film*",
        "serie*",
        "aflevering*",
        "seizoen*",
        "verder kijken",
        "gezien",
        "muziek",
        "liedje*",
        "artiest*",
        "download*",
        "torrent*",
        "verzoek*",
        "aanvra*",
        "ondertitel*",
        "tmdb",
        "bibliothe*",
    ),
    "beheer": (
        "beheer*",
        "plugin*",
        "gebruiker*",
        "account*",
        "server*",
        "systeem*",
        "status",
        "schijf*",
        "opslag",
        "schijfruimte",
        "quota",
        "achtergrond*",
        "wachtrij*",
        "versie",
        "update*",
        "cluster*",
        "node*",
        "2fa",
    ),
}

# Zwakke woorden: alleen als geen ander trefwoord past ("Wat heb ik morgen?" is de agenda, "Hoe is
# het weer morgen?" niet)
WEAK_KEYWORDS: dict[str, tuple[str, ...]] = {
    "agenda": ("morgen", "overmorgen", "volgende week", "vanavond", "deze week"),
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
_WEAK_RE = {m: _pattern(ws) for m, ws in WEAK_KEYWORDS.items()}
_WRITE_RE = _pattern(WRITE_VERBS)
BY_NAME = {t.name: t for t in TOOLS}


def modules_for(app: str, text: str, used: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """De modules voor deze vraag: van het onderdeel dat open staat, van de woorden in de vraag
    en van de tools die het model in dit gesprek al gebruikte."""
    out = {"kern"}
    here = APP_MODULE.get(app)
    if isinstance(here, str):
        out.add(here)
    elif here:
        out.update(here)
    found = {module for module, rx in _KEYWORD_RE.items() if rx.search(text or "")}
    if not found:
        found = {module for module, rx in _WEAK_RE.items() if rx.search(text or "")}
    out |= found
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
            "pick": list(t.pick),
            "lookup": t.lookup,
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
