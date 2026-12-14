# Plugins van Nextcloud: onderzoek en advies

Stand: 1-12-2026, thread "Pluginsysteem bouwen". Vraag van Jonas: kan het platform plugins (apps)
van bekende software zoals Nextcloud gebruiken, als dat niet te veel werk is? Richtlijn 9: alleen
via een adapterlaag, nooit in de kern. Snelheid blijft prioriteit 1 (Nextcloud werd nooit echt snel).

Alleen onderzoek: hier is niets voor gebouwd.

## Kort antwoord

**Nextcloud-apps zelf laten draaien: nee.** Dat is geen adapter maar een tweede Nextcloud. **Wel
haalbaar en klein: per populaire app het protocol nabouwen dat de telefoon- en desktop-apps
gebruiken**, als eigen plugin. Zo werken de bekende clients (Notes, Bookmarks/floccus, …) met het
platform, zonder PHP en zonder dat de kern trager wordt. Voor bestanden, agenda en contacten is dat
al gebeurd (WebDAV, login flow v2, CalDAV, CardDAV).

## De drie manieren, met het werk

| Manier | Wat het is | Werk | Advies |
|---|---|---|---|
| **A. Nextcloud-apps (PHP) uitvoeren** | De app-map van Nextcloud laden: PHP-runtime, de hele OCP-API (honderden interfaces: database, bestanden, gebruikers, events, …), hun Vue-frontend in onze web-app | maanden, en daarna elke Nextcloud-versie bijhouden | **nee**: dat is Nextcloud zelf nabouwen, met zijn traagheid |
| **B. "ExApps" via AppAPI** | Nextcloud's nieuwere externe apps (Docker-containers die via HTTP met Nextcloud praten) | weken: de AppAPI plus de OCS-routes die ze terugroepen; er zijn er weinig, vooral AI-apps | **nee**: veel werk voor weinig apps die Jonas nodig heeft |
| **C. Protocol-adapters per app** | De REST-API van één app nabouwen, zodat de bestaande clients ermee praten; de gegevens staan in ons eigen model of gewoon in Bestanden | per app 1 tot 5 dagen | **ja, per app**, als plugin |

## Kandidaten voor manier C

| App | Wat de clients gebruiken | Waar de gegevens zouden staan | Werk | Opmerking |
|---|---|---|---|---|
| **Notes** | REST `/index.php/apps/notes/api/v1/notes` (Android-app "Nextcloud Notes", iOS, desktop QOwnNotes) | gewoon als `.md`-bestanden in de map **Notes** in Bestanden, zoals Nextcloud het zelf doet | ±1 dag | het kleinste en meest nuttige; zoeken, versies en delen werken dan vanzelf |
| **Bookmarks** | REST `/apps/bookmarks/public/rest/v2` (browserextensie floccus, Android-app) | eigen tabel | ±2 dagen | floccus kan ook gewoon via WebDAV een bestand syncen: dat werkt nu al |
| **Deck** (kanban) | REST `/apps/deck/api/v1.0` | eigen tabellen | ±4-5 dagen | groter: borden, kaarten, labels, toewijzen |
| **News** (RSS) | REST `/apps/news/api/v1-3` | eigen tabellen + ophalen op de achtergrond | ±1 week | heeft een achtergrondtaak nodig (taakwachtrij) |
| **Tasks** | CalDAV VTODO | bestaat al | 0 | de agenda kan taken al |
| **Contacten / Agenda** | CardDAV / CalDAV | bestaat al | 0 | |
| **Talk, Mail, Photos, Memories** | eigen API's | n.v.t. | n.v.t. | het platform heeft eigen media en foto's; niet nabouwen |

Elke adapter is een plugin in de catalogus (`docs/plugins.md`) met `category="integratie"`. Zijn
routes staan onder `/index.php/apps/<app>/…` en `/apps/<app>/…`, met dezelfde login als de
Nextcloud-clients al gebruiken (app-wachtwoorden, `app/nc/`). Uit = die routes bestaan niet. De kern
weet er niets van.

## Advies

1. Geen algemene "Nextcloud-apps installeren": te veel werk en het maakt het platform trager.
2. Wel **Notes** als eerste adapter-plugin (±1 dag). De notities zijn gewone bestanden in de map
   Notes, dus er kan niets verloren gaan en de app van Nextcloud Notes werkt meteen.
3. Daarna alleen een adapter als Jonas een client echt gebruikt (Bookmarks, Deck of News). Dat beslist
   Jonas per app.

Plugins van andere bekende software zijn nog minder geschikt. Jellyfin- en Plex-plugins zijn .NET- of
Python-code voor hun eigen server, en Home Assistant-integraties horen bij Home Assistant. Ook daar
geldt: hoogstens het protocol van een client nabouwen, nooit hun code draaien.
