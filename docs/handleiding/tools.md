# Handleiding: Tools

Onder **Tools** in het hoofdmenu staan handige hulpmiddelen, gewoon in het platform. Je hebt er
geen andere website of app voor nodig.

## Een tool vinden

- **Zoeken:** druk op `/` of klik bovenaan en typ een paar letters, bijvoorbeeld `pdf`, `qr` of `sha`. Alleen de tools die
  passen, blijven staan. Een tikfout mag (`hiec` vindt HEIC), maar exacte treffers staan eerst.
- **Favorieten:** klik op de ster bij een tool (of naast de titel als hij open is). Je favorieten
  staan daarna bovenaan. Klik nog eens om hem weg te halen.
- **Recent gebruikt:** de laatste zes tools die je opende, staan onder je favorieten.

Favorieten en recente tools onthoudt je browser. Op een ander toestel of in een privévenster is
de lijst leeg.

## Wat blijft waar?

De meeste tools (tekst, data, beveiliging, getallen, netwerk) werken helemaal in je browser: wat
je invult, gaat niet naar de server. De server doet alleen het zware werk: PDF-tools, omzetten,
vertalen en de QR-code. Je bestand blijft dan op je eigen platform en gaat nergens anders heen.

## Bestanden kiezen

Bij een tool die een bestand nodig heeft, kan dat op drie manieren:

1. **Knop:** kies een bestand op je computer of telefoon.
2. **Slepen:** sleep een of meer bestanden op het vak.
3. **Plakken:** kopieer een afbeelding (bijvoorbeeld een schermafdruk) en druk op Ctrl+V.

Bij de PDF-tools kun je ook bestanden uit **Bestanden** kiezen. Het resultaat kun je downloaden of
meteen in Bestanden opslaan, naast het origineel.

## De groepen

| Groep | Voorbeelden |
|-------|-------------|
| Omzetten | afbeeldingen (HEIC naar JPG, kleiner maken, exact formaat of een doelgrootte in KB, bijsnijden, zwart-wit, sepia, kleuren omkeren, helderheid en contrast, tekst of logo erop, locatie eruit, opnamedatum verschuiven), foto-informatie (camera, datum, plek), favicon-pakket voor een website, collage, bewegende GIF van meerdere foto's, documenten (Word naar PDF en terug) |
| PDF | samenvoegen (ook om en om, voor dubbelzijdig scannen), pagina's invoegen, splitsen (ook per bladwijzer, met de titel in de bestandsnaam), pagina's kiezen of draaien (met kleine voorbeelden), kleiner maken, naar afbeeldingen, afbeeldingen eruit halen, logo of afbeelding erop, handtekening zetten (tekenen met muis of vinger), watermerk, paginanummers, tekstherkenning (OCR), bijsnijden, 2 tot 9 per vel of als boekje, lege pagina's weg of invoegen (ook aanvullen tot een viervoud), formulier vastzetten, weglakken (zoekwoorden, of vakken tekenen op de pagina), metadata wissen, PDF-info, twee PDF's vergelijken |
| Tekst | tekst uit een afbeelding (OCR), numeronym, tekst verbergen, tekens bekijken (Unicode), lijsten vergelijken, vertalen (ook ondertitels), tekstverschil, tekst tellen, regels sorteren, schrijfwijze, NATO-alfabet |
| Data en formaten | JSON, JSON vergelijken, SQL opmaken, Markdown naar HTML, CSV naar JSON, JSON naar YAML, TOML, XML, Base64, URL coderen, MIME-types |
| Beveiliging | wachtwoord maken, wachtwoordsterkte, hash, QR-code (ook voor wifi), streepjescode (Code 128, EAN-13), allebei ook als PNG, TOTP-codes, JWT lezen, UUID |
| Getallen, tijd en kleur | rekenmachine, percentage, IBAN controleren, eenheden, datums en weeknummers, cron, tijdstempel, kleur, kleurcontrast (WCAG), kleuren uit een afbeelding |
| Netwerk en systeem | IPv4-subnet, IPv6, MAC-adressen, user-agent lezen, toetscodes, chmod, HTTP-statuscodes, docker run naar compose |

**Snelkoppelingen** zijn links naar andere diensten die je beheerder heeft toegevoegd.

## Handig om te weten

- **Pagina's kiezen, weghalen of draaien:** onder de opties staan kleine voorbeelden van de
  pagina's. In het bereik kan ook **even** of **oneven** (bijvoorbeeld alleen de oneven pagina's
  draaien). Klik op een voorbeeld om het nummer in het bereik te zetten, of (bij draaien) om die ene pagina een
  kwartslag te draaien.
- **Pagina's herschikken:** klik bij Pagina's kiezen op **Herschikken door te slepen** en sleep de
  pagina's in de goede volgorde (of gebruik de pijltjes). Met het kruisje valt een pagina weg.
- **Weglakken:** typ woorden die weg moeten, of sleep een vak over het voorbeeld van de pagina.
  Zonder muis vul je links, boven, breedte en hoogte in en klik je **Vak toevoegen**.
- **Collage:** in de lijst zet je de afbeeldingen met de pijltjes in de goede volgorde.
- **Eigen voorinstelling:** bij Afbeeldingen omzetten klik je **Huidige instellingen bewaren als
  voorinstelling**, geef je een naam en klik je **Bewaren**. De naam staat dan bij de snelkeuzes
  bovenaan (in deze browser; met het kruisje haal je hem weg).
- **Gezichten of een kenteken onherkenbaar:** bij Afbeeldingen omzetten **Vervagen** of
  **Pixeleren** (in procent van de korte kant; 3 tot 5 is meestal genoeg). Het geldt voor de
  hele foto: snijd eerst bij als alleen een stuk weg moet.
- **Watermerk over de hele foto:** typ de tekst bij **Tekst erop** en kies bij **Plaats**
  **Herhaald over de hele foto**: de tekst staat dan schuin en herhaald, moeilijk weg te knippen.
- **Animatie heen en terug:** kies bij **Volgorde afspelen** **Heen en terug** (zoals een
  boomerang) of **Achteruit**.
- **PDF splitsen per bladwijzer:** kies bij Splitsen **Per bladwijzer**; elk deel krijgt de titel
  van zijn bladwijzer in de naam.
- **Witte achtergrond weg (logo):** vink bij Afbeeldingen omzetten **Een kleur doorzichtig maken**
  aan, kies de kleur en een kleine marge (5 tot 15 %), en kies PNG of WebP als formaat.
- **Flets of met een kleurzweem?** Vink **Automatisch verbeteren** aan: het contrast en de kleuren
  worden per foto rechtgezet.
- **Een scan nog kleiner:** vink bij PDF kleiner maken **In grijstinten** aan.
- **Kleurdiepte:** Foto-informatie toont nu ook de bits per kanaal en of er doorzichtigheid in zit.
- **"Even te druk"** zie je zelden nog: een tool die op een andere van jou moet wachten, probeert
  het na een tel zelf opnieuw.
- **Scheve foto:** bij Afbeeldingen omzetten **Rechtzetten** in graden (plus is met de klok mee).
  De randen worden bijgesneden, zodat er geen lege hoeken komen.
- **Eerst kijken:** de knop **Voorbeeld** naast Omzetten toont de eerste afbeelding klein, met alle
  instellingen, zonder iets op te slaan.
- **Collage met ronde hoeken of een onderschrift:** vul **Ronde hoeken** in (in procent) en typ
  een **Onderschrift**; dat komt onderaan in een strook.
- **Favicon voor Android:** het pakket heeft nu ook een maskable icoon; Android knipt dat rond of
  als druppel zonder iets van je logo weg te snijden.
- **Warmer of kouder:** bij Afbeeldingen omzetten **Kleurtemperatuur** (plus is warmer en geler,
  min is kouder en blauwer).
- **Kleinere GIF:** bij Animatie **Aantal kleuren** lager zetten (bijv. 32); WebP is meestal nog
  kleiner. Een collage kan nu ook als **WebP**.
- **Tekst uit een foto bewaren:** na Tekstherkenning staat er een knop **Als .txt downloaden**.
- **Afdrukmaat:** Foto-informatie toont de resolutie (dpi) en hoe groot de foto daarmee afgedrukt
  wordt, als die in het bestand staat.
- **Fletse of te felle kleuren:** bij Afbeeldingen omzetten **Verzadiging** (0 is zwart-wit, 100
  blijft gelijk, hoger is feller). **Ruis verminderen** (1 tot 3) haalt korrel uit een donkere foto,
  en **Vignet** maakt de hoeken donkerder zodat het oog naar het midden gaat.
- **Zachte overgangen:** bij Animatie **Overvloeien** (1 tot 5 tussenbeelden) laat elk beeld in het
  volgende overlopen in plaats van te springen.
- **Eén kleur laten opvallen:** bij Afbeeldingen omzetten **Eén kleur behouden**: kies de kleur
  (bijv. het rood van een jas) en de rest van de foto wordt zwart-wit.
- **Effecten:** **Effect** geeft reliëf, contour, randen of een potloodschets. **Posteriseren**
  maakt vlakke kleuren zoals een affiche, en **Gamma** boven 100 maakt donkere schaduwen lichter
  zonder dat de lucht uitbijt.
- **Een boekje drukken:** bij **Per vel of boekje** kies je 2 per vel en vink je **Als
  boekje** aan. Druk dubbelzijdig af (omslaan langs de korte kant), vouw de stapel dubbel en niet hem.
  Er kan nu ook 6 of 9 per vel.
- **Even aantal pagina's:** bij **Lege pagina's invoegen** kun je achteraan aanvullen tot een even
  aantal of een viervoud.
- **Datum in een stempel:** bij paginanummers of een watermerk wordt `{date}` de datum van vandaag.
- **Kleurprofiel:** Foto-informatie toont het kleurprofiel (bijv. sRGB of Display P3).
- **Uit Bestanden gekozen?** Dan kun je collage, animatie en favicon-pakket ook meteen **Opslaan in
  Bestanden**, naast het origineel.

## Vanuit Bestanden

Bij een afbeelding in **Bestanden** kies je **Tekst herkennen…** (rechtermuisknop of de drie puntjes) om de tekst eruit te halen, of **Foto-informatie…** voor camera, datum en plek. Met één afbeelding staat er ook **Favicon-pakket…**, met 2 tot 20 afbeeldingen **Collage…**. Bij PDF's, afbeeldingen en documenten staan ook **PDF-tools…**, **Omzetten…** en **Documenten omzetten…**.

## Archieven

Zip, 7z, rar en tar pak je uit in **Bestanden**: klik met de rechtermuisknop (of de drie puntjes)
op het archief en kies **Uitpakken** (in een nieuwe map ernaast) of **Uitpakken naar…** (je kiest
zelf de map). Staat er in het archief bovenaan maar één map, dan komt die map rechtstreeks in de
gekozen map, zonder extra map eromheen.

Om in te pakken: kies bestanden of mappen en dan **Inpakken als zip**, of **Inpakken als…** voor
een eigen naam. De extensie van die naam kiest het formaat: `.zip`, `.7z`, `.tar` of `.tar.gz`.
Een rar maken kan niet (dat formaat is niet vrij).

## Als iets niet lukt

- **"Even te druk; probeer het zo opnieuw":** je hebt al een zware bewerking lopen (PDF, omzetten
  of archief), of de server is met twee andere bezig. Wacht tot die klaar is.
- **Tekstherkenning (PDF of afbeelding) werkt niet:** daarvoor moet de mediaworker aan staan, met OCR. Vraag het aan
  je beheerder.
- **Vertalen werkt niet:** de beheerder stelt de vertaaldienst in onder Tools → Vertalen →
  Instellingen.
- **Documenten omzetten werkt niet:** daarvoor moet office aan staan.
