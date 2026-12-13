# Sport: de Strava-vervanger (vervangt Endurain)

Een eigen sporttracker binnen het platform: je activiteiten uit GPX-, TCX- en FIT-bestanden, of
zelf ingevoerd, met een hoogtefilter voor als de GPS wegvalt. Zelf gebouwd (geen code van Endurain of andere projecten),
zonder nieuwe afhankelijkheden: alleen de standaardbibliotheek van Python en de bestaande web-app.

## Wat het doet

- **Importeren** op `/sport` met de knop Importeren of door bestanden op de pagina te slepen:
  GPX, TCX, FIT, `.gpx.gz`/`.tcx.gz`/`.fit.gz` (zoals de bulk-export van Strava) en een **zip**
  met een hele export (Strava, Endurain, Garmin, FitTrackee: alle GPX/TCX/FIT erin). In
  **Bestanden** kun je eigen GPX/TCX/FIT/zip-bestanden selecteren en "Importeren in Sport" kiezen.
- **FIT** (13-12): eigen lezer in `api/app/sport/fit.py` (geen bibliotheek), naar de openbare
  beschrijving van het formaat: punten (plek, hoogte, hartslag, cadans, vermogen), de pauzeknop,
  sport en subsport, de totalen en de calorieën van het toestel. Een FIT of TCX **zonder plek**
  (rollers, loopband, zwembad) wordt een activiteit zonder kaart met de totalen van het toestel.
- **Zelf invoeren** (13-12): knop "Zelf invoeren" (`POST /api/v1/sport/activities`): sport, start,
  duur, afstand, hoogtemeters, hartslag, calorieën. Zonder kaart; de cijfers blijven te wijzigen
  ("Cijfers wijzigen"). Een activiteit met route rekent zijn cijfers uit de punten (422
  `sport_has_track` bij wijzigen).
- **35 sporten** in groepen (lopen, fietsen, wandelen en bergen, winter, water, overige), met de
  sporten van FitTrackee en Strava erin (trail, loopband, gravel, mountainbike, e-bike,
  binnenfietsen, langlauf, schaatsen, open water, kajak, sup, triatlon, padel, ...). De lijst staat
  in `api/app/sport/track.SPORT_INFO` (stilstand-snelheid, tempo of km/u, familie van de beste
  tijden) en `web/src/sport/api.ts` (`SPORT_GROUPS`). Beste tijden delen een familie: een trailrun
  en een loop op de loopband tellen mee bij lopen; een e-bike niet bij fietsen.
  Hetzelfde bestand twee keer importeren geeft geen tweede activiteit (sha256 van de inhoud).
- **Overzicht**: afstand van de laatste 12 weken en per maand, totalen per sport, je beste tijden
  (hardlopen: 400 m, 1 km, 1 mijl, 5 km, 10 km, halve en hele marathon; fietsen 5 tot 100 km;
  wandelen 1, 5 en 10 km), en de lijst van activiteiten met een kaartje van de route. Filteren op
  sport, jaar en naam.
- **Activiteit**: afstand, bewegingstijd en totale tijd, tempo of snelheid, topsnelheid, stijgen
  en dalen, hoogte, hartslag, cadans en vermogen (als het bestand ze heeft); de kaart, het
  hoogteprofiel (met de ruwe GPS-hoogte als stippellijn), splits per kilometer, beste tijden en
  notities. Naam en sport wijzigen, het origineel downloaden, verwijderen.
- De sport komt uit het bestand (`<type>` in GPX, ook de getallen van Strava; `Sport` in TCX),
  anders uit de snelheid. De naam uit het bestand, anders zoals Strava: "Ochtendloop", "Avondrit".

## Uitrusting (13-12)

`/sport/uitrusting` (knop "Uitrusting" op Sport; `app/sport/gear.py`, `app/routers/sport_gear.py`,
migratie `0061`): schoenen, fiets, fietstrainer, kajak, ski's, sneeuwschoenen, racket, board,
peddel, schaatsen of anders (de soorten van FitTrackee). Per stuk:

- een **kilometerteller**: wat er al op stond ("Al gedaan") plus de afstand van alle gekoppelde
  activiteiten, met de tijd, het aantal en de laatste keer;
- **standaard voor** sporten: een nieuwe activiteit (import of zelf ingevoerd) van die sport krijgt
  de actieve stukken vanzelf;
- een **grens** (bijvoorbeeld 700 km): één melding in het belletje (soort `gear`) als het totaal
  erover gaat, en "Vervangen?" op de kaart; een andere grens geeft opnieuw een melding;
- **uit dienst**: blijft bij oude activiteiten, niet meer standaard.

Bij een activiteit: "Uitrusting kiezen" (meerdere kan, zoals FitTrackee 1.2). Op Sport filter je
de lijst op een stuk (`?gear=<id>`). Een stuk verwijderen haalt het van de activiteiten; die
blijven.

## Het hoogtefilter

`api/app/sport/elevation.py` (uitleg bovenin het bestand). Kort:

1. Een hoogte die ontbreekt of onmogelijk is (onder -450 of boven 9000 m) is ongeldig.
2. Een **sprong** (meer dan 15 m én sneller dan 5 m/s verticaal tussen twee punten) knipt het spoor
   in stukken.
3. Vanaf het stuk waarvan de aansluitende keten het langst duurt, gaat het filter naar beide
   kanten: een stuk telt mee als het aansluit op het laatste goede stuk (verschil hooguit 20 m of
   een helling van 30 % over de afgelegde afstand). De val naar 0 en de sprong terug sluiten niet
   aan en vallen weg; een echte klim tijdens een uitval van een paar minuten blijft.
4. Wat wegvalt, wordt opgevuld op de rechte lijn (over de afstand) tussen de goede punten.
5. Gladstrijken over 25 m aan elke kant (twee keer), dan stijgen en dalen met een drempel van 3 m.

Per activiteit staat het filter aan; zet het uit (schakelaar onder het hoogteprofiel) als je
horloge een barometer heeft en de hoogtes al goed waren. Alles wordt dan opnieuw uitgerekend uit
de ruwe punten; het origineel blijft bewaard. Het filter gebruikt geen hoogtemodel van buiten
(Strava doet dat wel): daarvoor zou een externe bron nodig zijn.

Ook: losse GPS-sprongen van de plek (heen en terug sneller dan 180 km/u) gaan eruit, punten met een
tijd die terugloopt ook. Bewegingstijd telt alleen waar je sneller gaat dan een drempel per sport
(bijvoorbeeld 0,7 m/s bij hardlopen), gemeten over ±5 seconden.

## Kaartachtergrond

Standaard staat de route op een raster en gaat er **niets** naar een andere server (zoals de
fotokaart). Een beheerder kan op `/sport` met **Kaartinstellingen** een tegelbron instellen,
bijvoorbeeld `https://tile.openstreetmap.org/{z}/{x}/{y}.png` met als bronvermelding
"© OpenStreetMap-bijdragers". De browser vraagt de tegels dan aan de app
(`/api/v1/sport/tiles/z/x/y`); de server haalt elke tegel één keer op en bewaart hem 30 dagen in
`<data>/cache/sport-tegels/` (een cache, mag weg; niet in de reservekopie nodig). De tegelbron
ziet alleen de server, nooit wie er kijkt. In een cluster heeft elke node zijn eigen cache.

## Opslag

Eén tabel, `sport_activity` (migratie `0021`): de cijfers per activiteit, de ruwe punten compact
(zlib) en het originele bestand (zlib). Migratie `0060` (13-12) voegt `calories`, `meta` (wat een
import meebracht) en `ext_id` (de activiteit in een andere app, voor FitTrackee) toe; een
activiteit zonder bestand heeft `source_fmt` "manual" en 0 punten. Alleen de eigenaar ziet zijn activiteiten; een gast heeft
geen Sport. Een account verwijderen haalt zijn activiteiten mee weg. Een downgrade onder 0021 wist
alle activiteiten (`app.cli db-downgrade` waarschuwt).

Migratie: `0021` volgt op `0020` (de rangvector van zoeken); die moet eerst in de branch. `0022`
(IPTV) volgt op `0021`.

## API

Zie de docstring van `api/app/routers/sport.py`: import (ruwe body met `X-File-Name`),
import-files, activities (lijst met cursor, detail, PATCH, DELETE, file), stats, records, config
en tiles.

## Van Endurain naar Sport

Endurain (CT 133) is weg. Heb je nog een export of de GPX-bestanden: zet ze als zip in Bestanden of
sleep de zip op `/sport`. Een bulk-export van Strava (`activities/*.gpx.gz`, `*.fit.gz`) werkt ook
rechtstreeks, FIT-bestanden inbegrepen.

## Van FitTrackee naar Sport (13-12)

`/sport` → **Uit FitTrackee**: adres, e-mailadres en wachtwoord van je FitTrackee-account. Het
overnemen loopt op de server (`app/sport/fittrackee.py`, routes in
`app/routers/sport_fittrackee.py`: `POST`/`GET /api/v1/sport/fittrackee`); het venster toont de
stand en mag dicht. Het wachtwoord gaat alleen naar FitTrackee en wordt nergens bewaard.

- Workouts met een bestand: het originele GPX/TCX/FIT (KML/KMZ of kapot: de GPX van FitTrackee).
  Stond hetzelfde bestand er al (een eerdere zip-import), dan wordt die activiteit aangevuld.
- Workouts zonder bestand: een activiteit zonder kaart met de cijfers van FitTrackee.
- Titel, sport, beschrijving + privénotitie (in de notities), calorieën, het weer (meta) en de
  uitrusting (met standaard per sport). De km per uitrusting rekent Sport zelf.
- Foto's: in Bestanden, `Sport/FitTrackee/<datum> <titel>`, en zichtbaar op de activiteit.
- Nog eens overnemen maakt niets dubbel (ext_id `fittrackee:<id>`); wat je in Sport wijzigde blijft.
- Niet: volgers, reacties, likes en de zichtbaarheid (Sport is alleen voor jezelf).

Pas FitTrackee uitzetten als de aantallen in het venster kloppen met FitTrackee.

## Nog niet

- KML/KMZ (FitTrackee kan dat; de FitTrackee-import neemt daarvoor de GPX die FitTrackee maakt).
- Hoogtecorrectie met een hoogtemodel (DEM).
- Segmenten, heatmap van alle routes, koppeling met Garmin/Strava-accounts.

## Als plugin (6-12-2026)

Sport is de ingebouwde plugin `sport` (`api/app/plugins/catalog.py`, docs/plugins.md): standaard
geïnstalleerd en aan. In **Beheer → Plugins** uitzetten: geen routes meer (`/api/v1/sport/*`, ook
de kaarttegels), geen menu-item, geen rechtsklik → Importeren in Sport; `/sport` zegt dat Sport
uit staat. De activiteiten (migratie 0021) blijven en zijn er weer na aanzetten, zonder herstart.
