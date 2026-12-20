"""Met de analyse uit is golf 6 onzichtbaar (fase 6, de samenvoeging van golf 6; de FEITEN van
golf 6): elke route van 0.8.0 antwoordt zoals in 0.8.0, en er komt geen job, Setting, rij met
inhoud of bestand bij die 0.8.0 niet had.

De wandeling staat in wandel.py; antwoorden_080.json is dezelfde wandeling op de code van 0.8.0
(`3fca440`). Gezichten (X2b) en zoeken op beeld (X3b) geven met de analyse uit dus 501
not_built("X2") en ("X3"), zoals de stubs van Z0b in 0.8.0. De wandeling draait in een nieuw
proces, net als de opname: wat eerdere tests in het proces van pytest achterlieten, telt zo niet
mee (wandel.in_een_nieuw_proces).

Op precies ERBIJ_082 na: velden die 0.8.2 bewust aan de API toevoegt en die niet bij de analyse
horen. De test legt ze op de antwoorden van 0.8.0 (en haalt ze uit de OpenAPI van nu); elk ander
verschil faalt nog steeds.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, NamedTuple

from tests.uit080 import wandel

OUD = json.loads((Path(__file__).parent / "antwoorden_080.json").read_text())
# De tabellen van 0011 en 0012 (A0, vast). Met de analyse uit geen gezicht en geen vector; alleen
# de triggers van A0 houden beeld_owner.gen bij (BUMP, Keuze 76: Eva's foto) en node_origin (de
# herkomst van Eva's twee bestanden), zonder iets uit een foto.
NIEUW = {
    "beeld_owner": 1,
    "blob_embed": 0,
    "face": 0,
    "face_owner": 0,
    "face_person": 0,
    "face_scan": 0,
    "node_origin": 2,
    # De tabellen van fase 11 (0016): de wandeling maakt er geen rijen in
    "arr_cleanup": 0,
    "arr_grab": 0,
    "arr_request": 0,
    "arr_subtitle": 0,
    "arr_upscale": 0,
    "arr_wanted": 0,
    "media_facts": 0,
    "media_intro": 0,
    "media_profile": 0,
    "media_sub_offset": 0,
    # Het logboek van account resetten (0018): de wandeling reset niemand
    "account_reset": 0,
    "reset_request": 0,
    # Live tv (0022): de wandeling stelt geen kanaallijst in
    "iptv_channel": 0,
    "iptv_programme": 0,
    "iptv_favorite": 0,
    # Sport (0021): de wandeling importeert geen activiteiten
    "sport_activity": 0,
    # Fase 7, migratie 0023 (de Nextcloud-apps): de wandeling koppelt niets
    "app_password": 0,
    "nc_login_flow": 0,
    # De pagina Torrents (0024): de wandeling zoekt en downloadt niets
    "torrent_request": 0,
    "torrent_download": 0,
    # Whisper-ondertitels (0025): de wandeling zet niets in de rij
    "arr_whisper": 0,
    # De teller van foute wachtwoorden per account (0026)
    "login_guard": 0,
    # Het beveiligingslog (0027): de wandeling maakt de accounts en meldt zich aan
    "security_event": 4,
    # Agenda's en adresboeken (0028): GET /api/v1/agenda maakt de eerste keer een agenda en een
    # adresboek aan, voor elk van de drie accounts die de wandeling aanmeldt
    "dav_collection": 6,
    "dav_object": 0,
    # Meldingen (0029): de wandeling deelt (melding voor wie het krijgt) en logt opnieuw in
    "notification": 0,
    # Passkeys (0030): de wandeling voegt er geen toe
    "passkey": 0,
    # Favorieten (0031): de wandeling zet geen ster
    "favorite": 0,
    # Activiteit (0032): de mappen en bestanden die de wandeling maakt
    "activity": 3,
    # Opmerkingen (0033): de wandeling schrijft er geen
    "comment": 0,
    # Agenda's delen (0035): de wandeling deelt er geen
    "dav_share": 0,
    # NAS-sync (0039): de wandeling zet niemand aan
    "nas_user": 0,
    "nas_entry": 0,
    # NAS-map (0040): de wandeling zet geen bibliotheek op de NAS
    "nas_map": 0,
    "nas_map_entry": 0,
    # Inzichten (0041): de wandeling maakt geen dashboard en de meter draait niet
    "insight_sample": 0,
    "insight_dashboard": 0,
    # Virusscan per bestand (0044): de wandeling scant niets
    "virus_result": 0,
    # De plugins van 7 en 8/12 (0045 tot 0059): met alles uit maakt de wandeling er geen rijen in
    "ntfy_message": 0,  # 0045 ntfy
    "web_watch": 0,  # 0046 websites
    "web_snapshot": 0,
    "transfer": 0,  # 0048 overdracht
    "transfer_log": 0,
    "home_item": 0,  # 0049 thuis en netwerk testen
    "home_log": 0,
    "home_reminder": 0,
    "net_result": 0,
    "chat_room": 0,  # 0050 gesprekken
    "chat_member": 0,
    "chat_message": 0,
    "budget_account": 0,  # 0051 budget
    "budget_book": 0,
    "budget_category": 0,
    "budget_group": 0,
    "budget_month": 0,
    "budget_payee": 0,
    "budget_rule": 0,
    "budget_schedule": 0,
    "budget_tx": 0,
    "shop_list": 0,  # 0052 boodschappen
    "shop_item": 0,
    "shop_known": 0,
    "shop_member": 0,
    "sync_device": 0,  # 0053 sync
    "sync_file": 0,
    "sync_folder": 0,
    "sync_remote": 0,
    "scrape_job": 0,  # 0054 webscraper
    "scrape_run": 0,
    "scrape_item": 0,
    "opnsense_backup": 0,  # 0055 opnsense
    "book": 0,  # 0056 boeken
    "book_author": 0,
    "book_grab": 0,
    "find_device": 0,  # 0057 toestel zoeken
    "find_command": 0,
    "find_location": 0,
    "workout_exercise": 0,  # 0058 workouts
    "workout_routine": 0,
    "workout_routine_item": 0,
    "workout_session": 0,
    "workout_set": 0,
    "body_weight": 0,
    "melding_bericht": 0,  # 0059 meldingen
    "melding_gelezen": 0,
    "melding_lezer": 0,
    "melding_probleem": 0,
    "sport_gear": 0,  # 0061 sport-uitrusting
    "sport_activity_gear": 0,
    "dl_item": 0,  # 0062 downloader
    "dl_package": 0,
    "workout_measure_cat": 0,  # 0063 workouts: meer
    "workout_measure": 0,
    "workout_photo": 0,
    "food_item": 0,  # 0064 voeding
    "food_plan": 0,
    "food_meal": 0,
    "food_meal_item": 0,
    "food_log": 0,
    "book_read": 0,  # 0065 boeken: lezen (Mijn boeken)
    "transfer_link": 0,  # 0066 overdracht: publieke links
}

# De routes die fase 11 toevoegt (na 0.8.0)
FASE11 = (
    # Bug 1 van 6/12: klaar-controle voor de waakhond van het cluster (DB en datamap)
    "/health/ready",
    # Security 13/12: security.txt (RFC 9116)
    "/.well-known/security.txt",
    "/api/v1/admin/arr",
    "/api/v1/arr/",
    "/api/v1/apps",
    "/api/v1/media/profiles",
    "/api/v1/media/stats",
    "/api/v1/media/collections",
    "/api/v1/media/subtitles",
    "/api/v1/upscaler",
    "/api/v1/upscale",
    "/api/v1/admin/nas",
    # Whisper-ondertitels (0025): de ondertitelaar
    "/api/v1/whisper",
    # Het beveiligingslog (0027)
    "/api/v1/admin/security/events",
    "/api/v1/admin/media/stats",
    "/api/v1/admin/media/profiles",
    "/api/v1/media/sub-offset/",
    "/api/v1/media/items/{node_id}/collection",
    # Account resetten: de code van "Wachtwoord vergeten of kan niet inloggen?"
    "/api/v1/auth/reset-request",
    # Replicatie per bibliotheek (0019): de kopieën in het cluster vanaf /beheer (PATCH)
    "/api/v1/admin/media/libraries/{library_id}",
    # Txt-fix (0.8.3): "Opslaan als" uit de editor en omzetten bij hernoemen (POST)
    "/api/v1/office/files/{node_id}/save-as",
    "/api/v1/office/files/{node_id}/convert-to",
    # YouTube-module (fixlijst 26-11, punt 7)
    "/api/v1/youtube",
    # Live tv (IPTV, 0022)
    "/api/v1/iptv/",
    "/api/v1/admin/iptv",
    # Sport (vervangt Endurain): activiteiten uit GPX en TCX
    "/api/v1/sport/",
    # Agenda en contacten (0028): lezen in de web-app
    "/api/v1/agenda",
    # Meldingen (0029): het belletje
    "/api/v1/notifications",
    # Passkeys (0030): beheren en inloggen
    "/api/v1/auth/passkey",
    "/api/v1/recent",
    # Alle openbare links voor de beheerder (BACKLOG punt 22)
    "/api/v1/admin/links",
    # Agenda-abonnementen voor de beheerder (BACKLOG punt 40)
    "/api/v1/admin/agenda",
    "/api/v1/admin/background",
    # Favorieten (0031)
    "/api/v1/favorites",
    "/api/v1/activity",
    "/api/v1/comments",
    "/api/v1/files/{node_id}/comments",
    # QR-code bij een openbare link (punt 26)
    "/api/v1/qr",
    # Tools (/tools): snelkoppelingen, QR, PDF-tools, vertalen en omzetten
    "/api/v1/tools/",
    # Inloggen via Authentik (OIDC; BACKLOG.md punt 1)
    "/api/v1/auth/oidc",
    "/api/v1/admin/oidc",
    # Gezondheid met details en metrics voor ClusterForge/Zabbix (alleen met PLATFORM_HEALTH_TOKEN)
    "/health/details",
    "/metrics",
    # Afspelen: de speler meldt een mislukte start, terugval of het eerste beeld (play-report)
    "/api/v1/media/{node_id}/play-report",
    # /beheer → Media: het afspeellog (de laatste regels afspelen en afspeelmelding)
    "/api/v1/admin/media/afspeellog",
    # Plugins (docs/plugins.md): de lijst voor de web en /beheer → Plugins
    "/api/v1/plugins",
    "/api/v1/admin/plugins",
    # Inzichten (plugin inzichten, docs/inzichten.md): bronnen, vragen en dashboards
    "/api/v1/insights",
    # Het iCal-adres van een agenda, zonder inloggen (plugin agenda, docs/agenda-plugin.md)
    "/ics/",
    # Huisstijl (app/routers/branding.py): logo, achtergrond en accentkleur
    "/api/v1/branding",
    "/api/v1/admin/branding",
    # Testronde en bugfixronde van 8/12 (kern, geen plugin): de tabbladbalk met menu en launcher
    # (app/routers/menu.py), elke bibliotheek apart in Bestanden (admin.py), beschadigde bestanden
    # in media (admin_media.py) en de ondertitelvoorkeuren per profiel (media_profiles.py)
    "/api/v1/menu",
    "/api/v1/admin/storage/libraries",
    "/api/v1/admin/media/damaged",
    "/api/v1/media/prefs",
)


class Erbij(NamedTuple):
    """Een veld dat 0.8.2 bewust aan een goed antwoord van 0.8.0 toevoegt."""

    antwoord: str  # de sleutel in de wandeling: methode, pad en wie
    pad: tuple[str, ...]  # waar het veld in de JSON staat; het laatste deel is zijn naam
    vorm: Any  # zijn vorm zoals wandel.vorm hem geeft
    schema: str  # het schema in de OpenAPI dat hem als property heeft
    openapi: dict[str, Any]  # zijn property in dat schema, precies


# Wat 0.8.2 bewust aan de API van 0.8.0 toevoegt, met de analyse uit, precies. Niets hiervan hoort
# bij de analyse: een veld van de analyse blijft met de analyse uit onzichtbaar, ook in de OpenAPI
# (zoals faces.keys_missing, SkipJsonSchema in app/search/types.py).
ERBIJ_082 = (
    # index.capped van GET /api/v1/admin/search: hoeveel documenten de zoekindex op PostgreSQL
    # inkortte (1 MB per tsvector; wat erna komt, is niet vindbaar). 489ac57, golf 3: de review van
    # PR #6, F10 (plan 0.8.2, P5; vraag 8); /beheer toont het als het niet 0 is. Op SQLite altijd 0
    # (tests/search/test_admin_search.py). Niemand, Eva en Gijs krijgen 401 en 403 zoals in 0.8.0.
    Erbij(
        antwoord="GET /api/v1/admin/search jonas",
        pad=("index", "capped"),
        vorm="int",
        schema="AdminIndex",
        openapi={"default": 0, "title": "Capped", "type": "integer"},
    ),
)
OPENAPI = "GET /api/openapi.json"


# Velden die er na 0.8.0 bij kwamen in elk antwoord van hun soort, zonder dat iets van 0.8.0
# verandert: password_change_required (account resetten, 0018; hier altijd false) in elke
# gebruiker, comments (het aantal opmerkingen, BACKLOG punt 38; hier altijd 0) in elke node;
# app_one_node en https.proxy in /admin/status (testronde 13/12: API stand-by en HTTPS via NPM)
NIEUWE_VELDEN = (
    "password_change_required",
    "comments",
    "app_one_node",
    "proxy",
    "beeld_available",
    "setup_code_required",  # auth/status, setup-code van de eerste beheerder (14/12, #432)
    "explain",  # params van invalid_input: de Engelse uitleg (14/12, #432)
)
# invalid_input noemt sinds #432 het veld en de reden: "Ongeldige invoer bij 'x': ..."
ONGELDIG = "Ongeldige invoer"


def zonder_reset(waarde):
    """Zonder NIEUWE_VELDEN moet een antwoord gelijk zijn aan dat van 0.8.0."""
    if isinstance(waarde, dict):
        uit = {k: zonder_reset(v) for k, v in waarde.items() if k not in NIEUWE_VELDEN}
        bericht = uit.get("message")
        if uit.get("code") == "invalid_input" and str(bericht).startswith(f"{ONGELDIG} bij '"):
            uit["message"] = ONGELDIG
        return uit
    if isinstance(waarde, list):
        return [zonder_reset(v) for v in waarde]
    # Een lijst bewaart elke vorm als tekst (wandel.vorm, json.dumps met sort_keys)
    if (
        isinstance(waarde, str)
        and waarde.startswith("{")
        and any(f'"{k}"' in waarde for k in NIEUWE_VELDEN)
    ):
        return json.dumps(zonder_reset(json.loads(waarde)), sort_keys=True)
    return waarde


def _sha(uit: Any) -> str:
    """Een grote vorm als sha256, zoals wandel._vraag hem bewaart."""
    tekst = json.dumps(uit, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(tekst.encode()).hexdigest()


def met_082(oud: dict[str, Any], openapi: bool = True) -> dict[str, Any]:
    """De antwoorden van 0.8.0 met precies ERBIJ_082 erbij.

    Van de OpenAPI bewaart de wandeling alleen de sha256 van de vorm (wandel.GROOT). Die van 0.8.0
    moet die van de OpenAPI van nu zijn, min precies de properties van ERBIJ_082; dan verwacht de
    wandeling de sha256 van de OpenAPI van nu (die de vergelijking daarna aan het antwoord van de
    wandeling bindt)."""
    from app.main import app

    verwacht = copy.deepcopy(oud)
    doc = copy.deepcopy(app.openapi())
    sha_nu = _sha(wandel.vorm(doc))
    for e in ERBIJ_082:
        status, soort, plek = verwacht[e.antwoord]
        assert (status, soort) == (200, "application/json"), e.antwoord
        *pad, naam = e.pad
        for deel in pad:
            plek = plek[deel]
        assert naam not in plek, e
        plek[naam] = e.vorm
        schema = doc["components"]["schemas"][e.schema]
        assert schema["properties"].pop(naam) == e.openapi, e
        assert naam not in schema.get("required", []), e
    if not openapi:
        return verwacht
    zonder = [200, "application/json", _sha(wandel.vorm(doc))]
    for wie in wandel.WIE:
        sleutel = f"{OPENAPI} {wie}"
        assert verwacht[sleutel] == zonder, f"{sleutel}: zonder ERBIJ_082 niet die van 0.8.0"
        verwacht[sleutel] = [200, "application/json", sha_nu]
    return verwacht


def test_elke_route_en_de_stand_zoals_in_080(tmp_path):
    nu = wandel.in_een_nieuw_proces(tmp_path)
    # Elke route van 0.8.0 (292 met hun methoden, behalve de stroom /events) voor niemand, Eva,
    # de gast Gijs en de beheerder Jonas: geen route erbij of eraf, en elk antwoord gelijk, op
    # precies ERBIJ_082 na
    assert len(OUD["antwoorden"]) == 291 * len(wandel.WIE)
    # Fase 11 (mediabeheer, client-apps) voegt routes toe; die van 0.8.0 blijven er allemaal
    assert set(OUD["antwoorden"]) <= set(nu["antwoorden"])
    erbij = {k.split()[1] for k in set(nu["antwoorden"]) - set(OUD["antwoorden"])}
    assert {p for p in erbij if not p.startswith(FASE11)} == set()
    # De OpenAPI telt de routes van fase 11 mee: die vergelijkt de wandeling hier niet
    verwacht = met_082(OUD["antwoorden"], openapi=False)
    anders = {
        k: {"verwacht": v, "nu": nu["antwoorden"][k]}
        for k, v in verwacht.items()
        if zonder_reset(nu["antwoorden"][k]) != v and not k.startswith(OPENAPI)
    }
    assert anders == {}
    # De stand erna: dezelfde jobs (geen in de rij analyse), Setting en bestanden onder de
    # datamap; dezelfde rijen in de tabellen van 0.8.0, en in de nieuwe precies NIEUW
    oud, stand = OUD["stand"], nu["stand"]
    assert stand["jobs"] == oud["jobs"] == ["preview queued", "preview queued",
                                            "preview.recheck queued"]  # fmt: skip
    # arr_settings: de wandeling roept ook de routes van fase 11 aan (bv. als beheerder een
    # koppeling vergeten), en die schrijven de instellingen van mediabeheer; zo ook PUT
    # /admin/oidc (inloggen via Authentik) met een lege body: de rij auth_oidc; en PUT
    # /admin/branding (huisstijl, standaardkleur): de rij branding
    extra = ("arr_settings", "auth_oidc", "branding")
    assert [k for k in stand["setting"] if k not in extra] == oud["setting"]
    assert oud["setting"] == ["https", "security"]
    # apps/status.json: de wandeling roept POST /api/v1/apps/refresh aan (client-apps); die
    # bewaart de uitkomst van het ophalen bij GitHub (hier mislukt) voor /apps
    assert [b for b in stand["bestanden"] if b != "apps/status.json"] == oud["bestanden"]
    rijen = {t: n for t, n in stand["rijen"].items() if t in oud["rijen"]}
    rijen["setting"] -= "arr_settings" in stand["setting"]
    rijen["setting"] -= "auth_oidc" in stand["setting"]
    rijen["setting"] -= "branding" in stand["setting"]
    assert rijen == oud["rijen"]
    assert {t: n for t, n in stand["rijen"].items() if t not in oud["rijen"]} == NIEUW
