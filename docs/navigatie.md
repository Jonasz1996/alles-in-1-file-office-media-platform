# Navigatie (plugin `navigatie`)

Een eigen gps in het platform, fase 1 van 3 (Jonas, 8/12/2026). Code: `api/app/navigatie/`,
`api/app/routers/navigatie.py`, `web/src/navigatie/`, routeserver `infra/valhalla/`. Tests:
`api/tests/test_navigatie.py`, `web/src/navigatie/navigatie.test.ts`.

## Regels

- **Plugin**, standaard uit: Beheer → Plugins → Navigatie. Uit = geen routes, geen menu-item, geen
  JavaScript. Aan = alleen de API; er is geen achtergrondtaak.
- **Offline eerst**: de kaart (tegels, lettertypes, iconen) staat op het platform. De browser
  praat alleen met het platform, nooit met Protomaps, Valhalla, Nominatim of een verkeersbron.
- **Online alleen voor**: verkeersinfo (elke 2 minuten, alleen als iemand de kaart of een route
  opvraagt), adressen zoeken (Nominatim, max. 1 per seconde, 24 u cache) en het installeren van een
  regio. Zoeken in de buurt stuurt een vak van ±1° rond je plek, afgerond op 0,1° (niet je precieze
  plek).
- **Je plek in de browser**: "Mijn locatie" en rijden vragen de plek aan de browser. Daarvoor staat
  in de kop `Permissions-Policy` `geolocation=(self)` zolang de plugin aan staat (alleen de eigen
  pagina's; `app/main.py`, `_permissions_policy`). Uit: `geolocation=()` zoals altijd. De losse
  web-image (`web/nginx.conf`) volgt de standaard (plugin uit), daar blijft de plek dicht.
- **Geen geheimen naar buiten**: `GET /gezondheid` (zonder login) geeft alleen of het werkt, geen
  foutteksten; foutmeldingen van verkeersbronnen gaan zonder querystring of `key=`/`token=` naar
  `/verkeer` en `/route` (klaar voor de sleutels van TomTom of HERE).
- **Performance**: MapLibre is één eigen chunk (± 308 kB gzip, grens `mapLib` in
  `web/scripts/budget.mjs`), alleen op `/navigatie`. De pagina zelf is ± 3 kB. Een tegel opzoeken
  = de wortelmap en hooguit één bladmap uit het geheugen, één `pread`.

## Regio's (installeerbare pakketten)

`api/app/navigatie/regios.py`: België, Nederland, Luxemburg, Benelux, Frankrijk, Duitsland en
Wereld. Per regio een of meer rechthoeken (kaart) en een of meer OSM-extracten van Geofabrik
(routedata). Uitbreiden = één regel erbij.

- **Kaart**: het platform leest met HTTP-range-verzoeken de mappen van de dagelijkse wereldkaart
  van Protomaps (`https://build.protomaps.com/YYYYMMDD.pmtiles`, ± 120 GB, zoom 0-15) en haalt
  alleen de tegels van de regio op. Eigen implementatie van PMTiles v3 (`pmtiles.py`), geen
  Go-tool. Resultaat: `<opslag>/kaart/<regio>.pmtiles`. Wereld = het hele bestand downloaden.
- **Grootte vooraf**: de tabel toont een schatting; "Grootte berekenen" leest de mappen en geeft
  de exacte grootte. Past het niet in de vrije ruimte, dan begint de installatie niet.
- **Opslagmap**: optie "Opslagmap voor kaarten" (leeg = `<datamap>/navigatie`). Zo kan een grote
  regio op een andere schijf dan de NAS.
- **Routedata**: de routeserver (`infra/valhalla`) vraagt de lijst OSM-extracten op bij
  `GET /api/v1/navigatie/routedata` (zonder login) en bouwt opnieuw als die verandert.
- Delen van een continent (heel Europa) komen later: het uitsnijden houdt alle vermeldingen in het
  geheugen; dat is goed tot een groot land (Duitsland, Frankrijk), niet voor Europa.

## Verkeer

`api/app/navigatie/verkeer.py`: een adapterlaag (`Bron` met `meldingen()`), nu één bron:
`vvc` = Vlaams Verkeerscentrum, `https://www.verkeerscentrum.be/uitwisseling/datex2v3full`
(DATEX II v3, elke minuut ververst). De parser kijkt alleen naar lokale namen, dus v2 werkt ook.
Ongevallen, files, werken, afsluitingen, hindernissen, evenementen; met de vertraging als de bron
die geeft. Langs een route: meldingen binnen 120 m, in volgorde. Afgesloten wegen gaan als
`exclude_locations` naar Valhalla (alleen auto, uit te zetten). Later: NDW (Nederland) en een
TomTom/HERE-sleutel voor wereldwijd (sleutelronde), elk een nieuwe klasse.

## API

Zie de docstring van `api/app/routers/navigatie.py`.

## Fase 2: offline in de Android-app (0.6.0)

- Knop *Navigatie* rechtsboven in Media (en de snelkoppeling `navigatie`). De kaart is MapLibre
  Native (`org.maplibre.gl:android-sdk` 12.3, Maven Central) in `apps/android/.../nav/`.
- **Kaarten** (scherm *Kaarten*): de regio's uit `GET /info` (`bytes`, `installed_at` = versie,
  `bbox`) naar het toestel halen. Een WorkManager-taak met melding haalt eerst de stijl
  (`GET /stijl/{light|dark}.json`), iconen en lettertypes (`offline` in `/info`: stapels x
  bereiken), dan `GET /regios/{id}/bestand` met Range: verder na een onderbreking, opnieuw als het
  platform intussen een nieuwere versie heeft. Standaard alleen via wifi. *Bijwerken* verschijnt
  als `installed_at` op het platform anders is.
  - Verder gaan alleen op dezelfde kaart (0.7.1): de taak vraagt eerst `/info` opnieuw, stuurt
    `If-Range` met de ETag, en het bestand zegt zijn versie in `X-Kaart-Versie`.
  - Ruimte: eerst nakijken of de kaart past met 100 MB marge (anders meteen een melding op de
    kaart). Een mislukte download zegt waarom (ruimte, niet meer op het platform, plugin uit,
    opnieuw inloggen) en ruimt zijn halve bestand op; ook *Stoppen* en halve downloads zonder taak
    worden opgeruimd.
- **Offline**: de stijl wordt `pmtiles://file://<kaart>` + `file://` voor lettertypes en iconen
  (`NavLogic.offlineStyle`). De app kiest de kleinste kaart op het toestel die je plek bevat;
  zonder kaart de tegels van het platform (`NavLogic.onlineStyle`, met het token via de OkHttp
  van MapLibre). Buiten al je kaarten ook die van het platform; pas zonder netwerk de grootste
  kaart van het toestel.
- **Back-up**: bestemmingen, de laatste route en de kaarten gaan niet mee in de Google-back-up
  (privacy, en de 25 MB-grens).
- **Navigeren**: zoeken en routes gaan via het platform (`/zoek`, `/route`); de laatste route
  wordt bewaard, zodat je zonder netwerk verder rijdt (afwijken rekent dan niet opnieuw). Je
  plek met de LocationManager (geen Google-diensten), stappen uitgesproken (nl-BE), tijdens het
  navigeren een dienst op de voorgrond (type location) met de volgende stap in de melding (op het
  vergrendelscherm alleen "Navigatie loopt"). Zonder toestemming voor de plek start navigeren
  niet (eerst de vraag). Aangekomen: na 20 seconden stopt navigeren vanzelf.
- **Stijl**: dezelfde lagen als de web-app. `web/scripts/navigatie-stijl.mjs` schrijft ze naar
  `api/app/navigatie/stijl/`; na een update van `@protomaps/basemaps`: `npm run navigatie:stijl`
  (een test faalt anders).
- Niet offline: zoeken en een nieuwe route (Valhalla op het toestel is te zwaar voor nu).

## Fase 3: in de auto (0.7.0)

- **Android Auto** (`apps/android/.../auto/`): een navigatie-app via de Car App Library
  (`androidx.car.app:app` 1.4, categorie NAVIGATION). Ze tekent dezelfde `NavMap` op het scherm
  van de auto (een virtueel scherm met een Presentation op de Surface van Android Auto) en volgt
  dezelfde `NavEngine` als de telefoon. Een route die je op de telefoon start, staat dus ook in de
  auto, en omgekeerd.
  - Schermen: de kaart met de volgende stap (pijltje uit `Turn`, het manoeuvretype van Valhalla)
    en de aankomsttijd; *Waar naartoe?* met de recente bestemmingen en *Zoeken* (toetsenbord of
    stem van de auto); een routevoorbeeld met alternatief en *Start*.
  - Sjabloonregels: hooguit één knop met tekst in de knoppenbalk (met een route: *Start* + zoeken
    als icoon), minCarApiLevel 2 (knoppen op de kaart, vegen en knijpen).
  - "Navigeer naar ..." van de Google-assistent of een andere app komt binnen als `geo:` en opent
    het routevoorbeeld.
  - Muziek blijft de bestaande media-app in Android Auto (MusicService).
  - **Bijladen (sideload)**: Android Auto toont apps van buiten de Play Store pas na *Instellingen
    → Android Auto → Versie* tien keer tikken (ontwikkelaar), dan in het menu met de drie puntjes
    *Ontwikkelaarsinstellingen → Onbekende bronnen*. Een debug-APK aanvaardt elke host (ook de
    Desktop Head Unit); een release-APK alleen de hosts van Google.
- **Media auto** (`launcher/AutoHome.kt`): een eigen startscherm voor een tablet of een
  Android-scherm in de wagen. Het heeft een klok, de volgende stap als je navigeert, en grote tegels
  voor Navigatie, Muziek, Gesprekken, Assistent, Live tv en Media, plus *Alle apps*. Met de
  schakelaar onderaan wordt het het standaard startscherm (een activity-alias met HOME, standaard
  uit). De tegel *Assistent* opent de web-app met het paneel meteen open (`/?assistent=1`) via
  dezelfde token-brug als Gesprekken.
- Niet gebouwd: een eigen auto-besturingssysteem; Android Auto laat geen eigen launcher toe, dus
  "media auto" is de launcher op het scherm zelf, en Android Auto krijgt de navigatie-app.

## ClusterForge

- **Platform**: geen nieuwe container, geen migratie. Map `<DATA>/navigatie` (eigenaar 10001,
  `platform-bijwerken.sh` zet hem klaar). Opslag: België ± 1 GB, Benelux ± 2,5 GB, wereld ± 125 GB.
- **Routeserver**: stack `infra/valhalla` (zie de README daar): poort 8002 in het LAN, RAM en
  schijf per regio in de tabel van de README.
- **Firewall** (uitgaand 443): zie `infra/valhalla/README.md`.
