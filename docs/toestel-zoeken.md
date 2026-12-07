# Toestel zoeken (plugin `toestel-zoeken`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): "find my device + integratie
android app". Gebouwd als plugin: de Android-app meldt de plek van de telefoon, het platform toont
ze op een kaart en laat de telefoon rinkelen. Geen Google-diensten nodig.

## Wat het doet

Pagina **/toestel-zoeken** (menu **Meer → Toestel zoeken**), voor elke gebruiker behalve gasten,
alleen de eigen toestellen:

- **Lijst** van je toestellen met de stand: *Direct bereikbaar* (de app heeft een open
  verbinding), *Bereikbaar bij de volgende ronde*, *Meldt zich niet meer* of *Uitgezet op het
  toestel*; batterij en de laatste plek (plaatsnaam offline, uit de eigen plaatsenlijst).
- **Kaart** met de laatste plek, de nauwkeurigheid als cirkel en de route van de laatste 24 uur
  of 7 dagen. De tegels komen via de server (cache 30 dagen), de browser praat niet met de
  tegelserver. Zonder kaart (optie `tiles_url` leeg): coördinaten en een link naar OpenStreetMap.
- **Laten rinkelen**: het alarmgeluid op vol volume, ook als de telefoon op stil staat, met
  trillen en een melding met **Stoppen** (ook op het vergrendelscherm). Stopt met *Stoppen* op de
  telefoon, met **Stoppen met rinkelen** op de pagina of na 5 minuten.
- **Bericht tonen…**: hetzelfde, met je tekst in de melding (bv. "Gevonden? Bel 0470 …").
- **Nu zoeken**: de telefoon zoekt meteen een nieuwe plek.
- De stand van elke opdracht (verstuurd, ontvangen, rinkelt, klaar, mislukt) komt live binnen.
- Menu per toestel: **Naam wijzigen…** en **Verwijderen…** (met alle plekken; de app gaat uit).

## De Android-app (0.4.0)

Tabblad **Synchroniseren → Toestel zoeken**:

- **Toestel zoeken aan**: vraagt toegang tot de locatie (en op Android 13+ meldingen), daarna
  *Altijd toestaan* (anders alleen als de app open is). Meldt het toestel aan met de login van de
  app; het toestel krijgt een eigen sleutel (`tz_…`) en blijft zo te vinden als de login verloopt.
- **Plek melden om de** 15, 30 of 60 minuten (WorkManager; Android kan niet vaker en schuift
  meldingen wat op om batterij te sparen). **Nu melden** meldt meteen.
- **Direct bereikbaar** (standaard aan): een dienst met een stille melding houdt een verbinding
  open (SSE, ping om de 25 s), zodat een opdracht binnen enkele seconden binnenkomt. Zonder komt
  ze bij de volgende melding binnen. Kost wat meer batterij. Zet de batterijbeperking voor de app
  uit (knop in het scherm), anders kan Android de verbinding stoppen.
- De plek komt van de LocationManager van Android (fused vanaf Android 12, gps, netwerk): de
  nauwkeurigste verse plek binnen 30 s, anders de laatst bekende (hooguit een week oud).
- Wat misliep (geen toegang, locatie uit, geen plek) staat in de app en op de pagina.
- Uitloggen of **uit** zetten in de app: het platform vergeet de sleutel (de plekken blijven tot je
  het toestel verwijdert). Na een herstart of update van de telefoon gaat alles vanzelf weer aan.

Niet voor iPhone (een PWA kan niet op de achtergrond melden) en niet voor de desktop-app.

## Instellen (Beheer → Plugins → Toestel zoeken)

| Optie | Standaard | Wat |
|---|---|---|
| `tiles_url` | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | de tegelserver; leeg = geen kaart |
| `tiles_attribution` | © OpenStreetMap-bijdragers | de vermelding onder de kaart |
| `keep_days` | 30 | zoveel dagen plekken bewaren (0 = alleen de laatste); de laatste blijft altijd |

De plugin staat standaard aan. Migratie 0057: `find_device`, `find_location`, `find_command`.
Achtergrondtaak `app.toestel.service:loop` (elk uur): oude plekken weg en opdrachten laten
verlopen (rinkelen en stoppen na 1 uur, nu zoeken na 24 uur).

## API

Voor de web-app (login van de gebruiker):

| Wat | Verzoek |
|---|---|
| toestellen met hun laatste plek | `GET /api/v1/toestel-zoeken/overview` |
| toestel aanmelden (de app) | `POST /api/v1/toestel-zoeken/devices` → `{device, token, created}` |
| naam wijzigen | `PATCH /api/v1/toestel-zoeken/devices/{id}` |
| verwijderen | `DELETE /api/v1/toestel-zoeken/devices/{id}` |
| route | `GET /api/v1/toestel-zoeken/devices/{id}/locations?hours=24` |
| opdracht | `POST /api/v1/toestel-zoeken/devices/{id}/commands` `{kind: ring\|stop\|locate, message?}` |
| kaarttegel | `GET /api/v1/toestel-zoeken/tiles/{z}/{x}/{y}` |

Voor het toestel (`Authorization: Bearer tz_…`):

| Wat | Verzoek |
|---|---|
| plek en stand melden, opdrachten terug | `POST /api/v1/toestel-zoeken/device/report` |
| opdrachten ophalen | `GET /api/v1/toestel-zoeken/device/commands` |
| hoe het ging | `POST /api/v1/toestel-zoeken/device/commands/{id}` `{status: busy\|done\|failed, detail?}` |
| open verbinding | `GET /api/v1/toestel-zoeken/device/stream` (`event: opdracht`, `event: uit`) |
| uitgezet op het toestel | `DELETE /api/v1/toestel-zoeken/device` |

Alleen de sha256 van de sleutel staat in de database. Een opdracht wekt de open verbinding in
hetzelfde proces meteen; draait de API met meer processen, dan kijkt de verbinding ook zelf om
de 25 s in de database.

## Testen

- API: `api/tests/test_toestel_zoeken.py` (SQLite en PostgreSQL).
- Web: `web/src/toestel/toestel.test.ts`; e2e `e2e/test_toestel_zoeken.py` (een nep-telefoon
  meldt zich aan, de pagina laat rinkelen, stopt, zoekt, wijzigt de naam en verwijdert).
- App: `PureTest` (SSE lezen, opdrachten, interval, beste plek, modelnaam). Met een echte
  telefoon testen: zie de testlijst in de PR.
