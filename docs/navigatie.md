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
  regio.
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

## Fase 2 en 3 (ontwerp)

- **Fase 2, offline in de Android-app**: `GET /api/v1/navigatie/regios/{id}/bestand` geeft het
  `.pmtiles`-bestand met Range (hervatbaar downloaden); de app serveert het lokaal aan MapLibre
  Native (dezelfde stijl: `web/src/navigatie/style.ts`, lettertypes en iconen via
  `/fonts` en `/sprites`). Routes offline: Valhalla heeft een mobiele build; anders online via
  `/route` (hetzelfde antwoord).
- **Fase 3, in de auto**: Android Auto via de Car App Library (NavigationTemplate) gebruikt
  dezelfde `/route` (stappen met `tekst`, `spraak`, `type` = Valhalla-manoeuvre, index in de
  lijn) en `/verkeer`. Eigen launcher: een aparte app die onze apps en de assistent opent.

## ClusterForge

- **Platform**: geen nieuwe container, geen migratie. Map `<DATA>/navigatie` (eigenaar 10001,
  `platform-bijwerken.sh` zet hem klaar). Opslag: België ± 1 GB, Benelux ± 2,5 GB, wereld ± 125 GB.
- **Routeserver**: stack `infra/valhalla` (zie de README daar): poort 8002 in het LAN, RAM en
  schijf per regio in de tabel van de README.
- **Firewall** (uitgaand 443): zie `infra/valhalla/README.md`.
