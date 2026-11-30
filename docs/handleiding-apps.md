# De apps van het platform: handleiding

Voor wie het platform gebruikt (gezin, vrienden). Voor de beheerder staat de technische uitleg in
`docs/runbooks/client-apps.md`. Het adres van het platform krijg je van de beheerder (thuis en
onderweg hetzelfde, bijvoorbeeld `https://media.voorbeeld.be`).

## Android (telefoon en tablet)

**Installeren.** Open het platform in de browser van je telefoon, log in en ga naar **Account →
Apps** (of `/apps`). Tik op *Android*. Android vraagt één keer of de browser apps mag installeren:
zeg ja. Updates meldt de app zelf bij het opstarten.

**Inloggen.** Vul het adres van het platform in, dan je e-mail en wachtwoord (en de code van 2FA
als je die hebt). Heeft het platform "Inloggen met Authentik", tik dan op die knop: je logt in in
de browser en komt vanzelf terug in de app.

**Films en series.** Op de start: verder kijken, volgende aflevering, net toegevoegd. Het
vergrootglas zoekt in alles; in een bibliotheek zoek en sorteer je bovenaan. In de speler:
- de knop rechtsboven kiest taal, ondertitels (grootte, achtergrond, te vroeg of te laat) en
  kwaliteit;
- dubbeltik links of rechts spoelt 10 seconden;
- aan het einde van een aflevering begint de volgende na 10 seconden (tik om te annuleren);
- druk op "home" en de film speelt door in een klein venster.

**Offline kijken en luisteren.** Lang drukken op een poster → *Downloaden voor offline*; bij een
serie kan een heel seizoen. Op een album: *Offline*. Alles staat op de pagina **Offline**, ook
zonder verbinding. Standaard downloadt de app alleen via wifi (schakelaar bovenaan die pagina).

**Muziek.** Tab *Muziek*: albums, zoeken op album of artiest, afspelen, of *Hierna afspelen* /
*Achteraan toevoegen*. Tik op de balk onderaan voor de wachtrij, herhalen, willekeurig en de
slaaptimer. In de auto werkt het met Android Auto.

**Bestanden.** Tab *Bestanden*: mappen openen, zoeken (vergrootglas; in een map alleen daarin),
sorteren op naam, datum of grootte, foto's bekijken (vegen, knijpen om te zoomen), pdf en tekst
lezen, andere bestanden openen met een app op je telefoon (bv. Word), een nieuwe map maken, uploaden
(knop onderaan). Bovenaan zie je hoe ver een upload is; met het kruisje stop je hem. Lang drukken op
een bestand: *Link delen* (een link om te bekijken, voor wie geen account heeft; zonder einde of
voor 1 of 7 dagen, en daar trek je een link ook weer in), *Opslaan op telefoon*, verplaatsen,
kopiëren naar een andere map, *Versies* (een oudere inhoud terugzetten), *Bewerken in de browser*
(Word, Excel, PowerPoint), hernoemen of naar de prullenbak (terugzetten via *Prullenbak* bovenaan
Bestanden). Iets delen vanuit een andere app → *Naar het platform*: het komt in de map "Gedeeld
vanaf Android".

**Gedeeld met mij.** Bovenaan *Bestanden* staat *Gedeeld met mij*: de mappen en bestanden die
iemand met je deelde. Je ziet van wie, en of je er ook iets in mag zetten.

**Synchroniseren.** In *Synchroniseren* zet je camera-upload aan (nieuwe foto's gaan vanzelf naar
"Camera-uploads") of houd je een map van je telefoon gelijk met een map op het platform.

**Snel openen.** Lang drukken op het icoon van de app: meteen naar muziek, offline of live tv. Op
het beginscherm kun je de widget *Verder kijken* zetten (lang drukken op een lege plek → Widgets →
Platform): tik op een film en hij speelt verder.

**Vergrendelen.** In *Synchroniseren* → *Beveiliging* → *App vergrendelen*. Bij het openen, en als
de app langer dan een minuut weg was, vraagt ze je vingerafdruk, gezicht of de pincode van je
telefoon. Bij "recente apps" zie je dan geen inhoud. Dat kan alleen als je telefoon zelf een
schermvergrendeling heeft.

## Android TV en Google TV

Dezelfde app. Installeren met de app *Downloader* op de tv (adres van de APK uit `/apps`). Kies met
de pijltjes, OK opent; in de speler toont OK de knoppen.

## LG-tv (webOS)

De beheerder installeert de tv-app (dat vraagt een ontwikkelaarsaccount van LG). Daarna: app
*Platform* openen; de eerste keer het adres invullen. Zegt de app dat er een nieuwe versie is, vraag
de beheerder om ze te installeren; je kunt gewoon verder kijken.

## Computer (Windows, Linux, macOS)

**Installeren.** Op `/apps` het bestand voor je computer downloaden en openen. Het icoon staat
daarna in het systeemvak (rechtsonder bij Windows).

**Een map synchroniseren.** Venster openen (klik op het icoon) → inloggen → map kiezen. Wat je in
die map zet, staat ook op het platform, en omgekeerd. Was een bestand aan beide kanten veranderd,
dan blijven beide versies: je krijgt een melding, en die van je computer staat op het platform als
kopie met "conflict" in de naam. In het venster staat de lijst met conflicten, met een knop om de
map te openen.

**Systeemvak.** *Nu synchroniseren*, *Synchronisatie pauzeren* (bijvoorbeeld op een trage
verbinding) en *Starten bij aanmelden*. Met de muis op het icoon zie je wanneer het laatst
gesynchroniseerd werd.

**Meer mappen.** Met *Nog een map* synchroniseer je een tweede (of derde) map, elk met een eigen
map op het platform. *Niet meer* stopt alleen het synchroniseren: de bestanden blijven staan, op je
computer en op het platform.

**Iets overslaan.** Zet in de map een tekstbestand `.platformignore` met één patroon per regel,
bijvoorbeeld `*.tmp`, `node_modules/` (een map) of `Werk/oud/*`. Wat erop past, blijft staan waar
het staat en gaat niet mee. Tijdelijke bestanden van Office (`~$…`) slaat de app altijd over.

**Hoe ver is het?** Tijdens een ronde zie je in het venster welk bestand bezig is en hoeveel procent.
Lukt synchroniseren niet (bv. geen internet), dan krijg je één melding; de app probeert het bij de
volgende ronde zelf opnieuw.

**Trage verbinding.** Vul bij *Hooguit zoveel KB/s* een grens in (bijvoorbeeld 500), dan houdt de
synchronisatie de rest van je verbinding vrij. 0 is geen grens.

## iPhone en iPad

Geen aparte app: open het platform in Safari, tik op *Delen* → *Zet op beginscherm*. Het werkt dan
als een app.

## Hulp

- **Inloggen lukt niet:** klopt het adres (met `https://`)? Werkt het in de browser?
- **Een film speelt niet:** kies in de speler een lagere kwaliteit; de foutmelding zegt wat er mis
  is en wat je kunt doen.
- **Iets anders:** stuur de beheerder wat je deed en wat de app zei. Op de computer: venster →
  *Logboek openen* en het bestand van vandaag meesturen.
