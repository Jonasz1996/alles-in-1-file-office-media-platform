# Agenda als plugin

Stand: 1-12-2026, thread "Agenda-app opnemen als plugin". Vraag van Jonas: de losse Agenda-app
(wger-cluster, `http://192.168.105.172:5269`, met een ICS-feed op `/ics`) opnemen in het platform
als plugin (docs/plugins.md). Daarna haalt Jonas/ClusterForge de losse app weg.

De losse app heeft geen gebruikers (één agenda), en de feed `/ics` is publiek zonder login. Jonas
gebruikt hem in de agenda-plugin van zijn homepagina.

## 1. De plugin `agenda`

Ingebouwd (`app/plugins/catalog.py`), standaard geïnstalleerd en aan: na het bijwerken verandert er
niets.

| Manifest | Wat |
|---|---|
| `routers` | `app.routers.agenda` (de web-app, `/api/v1/agenda`), `app.routers.admin_agenda` (/beheer → Beveiliging → abonnementen), `app.routers.caldav` (CalDAV/CardDAV op `/remote.php/dav/calendars`, `/addressbooks`, `/principals` en `/.well-known/caldav|carddav`) |
| `tasks` | `app.subscriptions:loop` (abonnementen elk uur), `app.reminders:loop` (herinneringen elke minuut) |

Uit:

- geen van die routes (404), geen taken, en `app.main` importeert de modules niet
  (`tests/test_plugins_kosten.py`);
- `PROPFIND /remote.php/dav/` (WebDAV-wortel, `app/routers/dav.py`) geeft dan geen
  `current-user-principal`: bestanden via WebDAV en de Nextcloud-apps blijven werken, agenda-apps
  vinden niets meer;
- web: /vandaag toont geen afspraken en taken, /beheer → Beveiliging geen abonnementen, /agenda
  zegt dat de agenda uit staat. Het menu-item blijft staan: het zit in de eerste lading, en die
  bleef zo binnen het budget (102,1 KB);
- de tabellen (`dav_collection`, `dav_object`, `dav_share`, …) blijven staan: weer aanzetten brengt
  alles terug.

Tests: `tests/test_agenda_plugin.py`. In de tests koppelt `conftest.py` de routes van ingebouwde
plugins (zoals de lifespan bij het starten), maar niet hun taken: tests roepen
`subscriptions.refresh_due` en `reminders.run_once` zelf aan.

## 2. Het iCal-adres (feed) van een agenda

Vervangt de feed `/ics` van de losse app. In /agenda → Verbinden → "iCal-adres (alleen lezen)"
maak je per eigen agenda een adres:

```
https://media.jbogaert.be/ics/<gebruikersnaam>/<agenda>.ics?key=<sleutel>
```

- De gebruikersnaam is het deel van het e-mailadres vóór de @ (het hele e-mailadres werkt ook).
  De sleutel is uniek en zoekt de agenda; naam en agenda moeten erbij passen.
- Zonder inloggen, alleen lezen: afspraken en taken, met hun herhalingen (`app/routers/agenda_feed.py`).
- De sleutel (`dav_collection.feed_key`, migratie 0042) is willekeurig (24 bytes). Een verkeerde
  of ontbrekende sleutel, een onbekende gebruiker of agenda en een geblokkeerde gebruiker geven
  allemaal dezelfde 404.
- "Nieuw adres" maakt een nieuwe sleutel (het oude adres werkt meteen niet meer); "Uitzetten" haalt
  hem weg. Niet voor abonnementen of adresboeken.
- `ETag` op de teller van de agenda: een homepagina die elke paar minuten kijkt, krijgt `304`
  zolang er niets veranderde.
- `?key=` staat al in de lijst die de toegangslog maskeert (`app.main.SECRET_PARAMS`).
- Hoort bij de plugin: uit = 404.

Tests: `tests/test_agenda_feed.py`.

## 3. Overnemen van de losse app (volgende PR)

/agenda → Importeren → "Overnemen van een iCal-adres", en `app.cli agenda-import`. Haalt de feed
één keer op en zet alles als gewone, bewerkbare afspraken in een agenda van de gekozen gebruiker
(zelfde UID = overschrijven, dus opnieuw doen dubbelt niets).
