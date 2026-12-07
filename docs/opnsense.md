# OPNsense (plugin `opnsense`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): "mogelijkheid om export te
nemen van config en te importeren opnsense systeem". Gebouwd als plugin: de config van de
OPNsense-firewall exporteren en bewaren met versies, vergelijken, inlezen en terugzetten.

## Wat het doet

Pagina **/opnsense** (menu **Netwerk → OPNsense**), alleen voor beheerders:

- **Verbinding**: adres, de naam van de firewall, de laatste en de volgende back-up, een fout van
  de laatste poging. Knoppen **Nu back-up nemen**, **Verbinding testen** en **Instellingen**.
  Nog niet ingesteld: de drie stappen om een API-sleutel te maken.
- **Versies** (nieuwste eerst): wanneer, hoe (Gepland, Met de hand, Ingelezen), de laatste
  wijziging in OPNsense (tijd, gebruiker, omschrijving uit `<revision>`), grootte, notitie.
  Per versie: **Downloaden**, en in het menu **Vergelijken met de vorige**, **Terugzetten…**,
  **Versleuteld downloaden…**, **Opslaan in Bestanden…** (map OPNsense, met of zonder
  wachtwoord), **Vastzetten**, **Notitie…** en **Verwijderen…**.
- **Export inlezen…**: een `config.xml` van je computer of uit Bestanden, ook een versleutelde
  export (met het wachtwoord). Dezelfde config twee keer = één versie.

Een ongewijzigde config geeft geen nieuwe versie: OPNsense zet bij elke wijziging een nieuwe
`<revision><time>`, dus dezelfde sha256 is echt dezelfde config.

## Instellen (Beheer → Plugins → OPNsense)

| Optie | Standaard | Wat |
|---|---|---|
| `url` | | het adres zoals je de webinterface opent, bv. `https://192.168.1.1` |
| `api_key`, `api_secret` | | de API-sleutel van een gebruiker in OPNsense |
| `verify_tls` | uit | het certificaat controleren (uit: ook met het zelfondertekende van OPNsense) |
| `interval_hours` | 24 | om de zoveel uur een back-up; 0 = alleen met de hand |
| `keep` | 60 | zoveel versies bewaren; vastgezette tellen niet mee en blijven altijd |

De API-sleutel in OPNsense: **System → Access → Users → (gebruiker) → API keys → +**. OPNsense
geeft een bestand met `key` en `secret`. De gebruiker heeft het recht **Diagnostics:
Configuration History** nodig (`api/core/backup/*`), en **Diagnostics: Reboot System** om na het
terugzetten via de API te herstarten. Wie de gebruiker het recht "System: Deny config write"
geeft, kan wel back-ups nemen maar niet terugzetten.

## Hoe

De API van OPNsense (Basic auth met key en secret):

| Wat | Verzoek |
|---|---|
| verbinding testen | `GET /api/core/backup/providers` |
| de config nu | `GET /api/core/backup/download/this` (oudere OPNsense: `GET /api/backup/backup/download` van de plugin os-api-backup) |
| de eigen geschiedenis van OPNsense | `GET /api/core/backup/backups/this` |
| terug naar een versie uit die geschiedenis | `POST /api/core/backup/revert_backup/<config-…xml>` |
| herstarten | `POST /api/core/system/reboot` |

**Terugzetten** kan op twee manieren:

1. **Via de API**: als OPNsense de versie nog in zijn eigen geschiedenis (`/conf/backup`) heeft.
   Het platform zoekt ze op de tijd uit `<revision><time>` (OPNsense noemt het bestand
   `config-<tijd>.xml`). Daarna herstart OPNsense (vinkje, standaard aan), zodat alles de
   teruggezette instellingen gebruikt.
2. **Volledig, met gebruikersnaam en wachtwoord**: OPNsense heeft geen API om een hele config te
   uploaden. Dit doet wat **System → Configuration → Backups → Restore configuration** in de
   webinterface doet: inloggen (met het CSRF-token uit de pagina), dan het formulier van
   `diag_backup.php` met het bestand. Werkt voor elke versie, ook op een nieuw geïnstalleerde
   OPNsense (adres en login vul je bij het terugzetten in, bv. `https://192.168.1.1`, `root`).
   Het wachtwoord wordt niet bewaard. De eigen geschiedenis van OPNsense blijft staan (het
   vinkje "Flush local configuration history" gaat niet mee); "Console-instellingen behouden" en
   "herstarten" zoals in OPNsense zelf. Met TOTP voor die gebruiker: code en wachtwoord zoals je
   ze in OPNsense typt.

**Versleuteling.** In de database (`opnsense_backup.content`, migratie 0055) staat de XML
gecomprimeerd en versleuteld (AES-GCM, sleutel uit het app-geheim via HKDF): in de config staan
wachtwoord-hashes, VPN-sleutels en certificaten. Een versleutelde export (download of in
Bestanden) heeft het formaat van OPNsense zelf (`---- BEGIN config.xml ----`, AES-256-CBC,
PBKDF2-SHA512 100000): OPNsense zet die terug met het vinkje **Decrypt** en het wachtwoord.
Inlezen kent ook het oudere formaat van vóór 21.7 (md5, zonder PBKDF2).

**Gepland.** De taak kijkt elke 5 minuten of het tijd is (één node tegelijk in het cluster). Na
een fout opnieuw na een uur; bij de eerste fout van een reeks krijgen de beheerders een melding
"Reservekopie mislukt (OPNsense: …)" met een link naar /opnsense.

## Code

- `api/app/opnsense/config.py`: nakijken (`<opnsense>`, DOCTYPE en entiteiten geweigerd),
  versleutelen zoals OPNsense, versleuteld bewaren, vergelijken (unified diff).
- `api/app/opnsense/client.py`: de API van OPNsense en het terugzetten via de webinterface.
- `api/app/opnsense/backup.py`: bewaren, opruimen, de stand (setting `opnsense_state`), de taak.
- `api/app/routers/opnsense.py`: `/api/v1/opnsense/*` (alleen beheerders).
- `web/src/opnsense/`: de pagina.
- Tests: `api/tests/test_opnsense.py` (tegen een nagemaakte OPNsense, ook de webinterface, en
  hetzelfde formaat als `openssl enc`), `e2e/test_opnsense.py`.

Niet getest tegen een echte OPNsense (de sandbox heeft er geen): Jonas test.
