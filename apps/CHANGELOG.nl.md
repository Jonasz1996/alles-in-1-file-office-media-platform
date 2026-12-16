# Wijzigingslog client-apps

[English](CHANGELOG.md) · Nederlands

Per app wat er per versie nieuw is. De versie staat in de app (Android: Instellingen → Apps;
desktop: "Over deze app") en op `/apps`.

## Android

- **0.8.5** — *Android TV*: op een tv staat het menu (Media, Muziek, Bestanden, Gesprekken,
  Synchroniseren) links in plaats van onderaan, met de pijltjes te bereiken, en de app is altijd
  donker. In de speler opent het tandwiel in de balk, of de toets Menu of CC van de
  afstandsbediening, het menu Ondertitels en audio. De app stond al in de tv-launcher sinds 0.2.10.
- **0.8.4** — *Afspeeldiagnose*: in de speler een knop *Info* (i) rechtsboven, en op het
  foutscherm *Info (diagnose)*. Die toont wat het platform besliste (direct, remux of transcode,
  waarom, de container en codecs van de bron) en wat de telefoon ervan maakt (video- en
  audiodecoder, beeld en bitrate, verloren frames, tijd tot het eerste beeld, de fout), met
  *Kopiëren* om door te sturen. Hetzelfde als de i-knop van de website, desktop-app en tv.
- **0.8.3** — *Meldingscentrum*: onderaan het Meldingscentrum kies je per kanaal (media,
  clusterforge, ...) of deze telefoon het volgt. Prioriteit 5 (plat of dataverlies) heeft een nieuw
  Android-kanaal met het alarmgeluid, dat ook klinkt als de telefoon op stil staat. Met de knop
  *Instellingen voor prioriteit 5* zet je *Niet storen negeren* aan. Prioriteit 4 klinkt gewoon,
  3 en 2 zijn stil, en 1 geeft geen melding.
- **0.8.2** — *Updatekanaal per toestel*: op het tabblad Synchroniseren, onder Updates, kies je
  *Testversies ontvangen*. Uit (standaard): alleen stabiele versies (een tag `clients-v*`). Aan: elke
  nieuwe build van de hoofdlijn. Zolang er geen stabiele versie is, krijg je die van test.
- **0.8.1** — *Updates*: de app biedt alleen nog een update aan met een hogere build (versionCode)
  dan de geïnstalleerde, en gooit een gedownloade APK weg (met een melding) als die geen nieuwere is.
  Zo kan een oudere build op het platform je app niet terugzetten. Op /apps en in de release
  komen alleen nog builds van de hoofdlijn of een tag `clients-v*`.
- **0.8.0** — *Jarvis*: een nieuw tabblad voor de assistent met spraak (plugin Jarvis op het
  platform). Zeg "Jarvis" en stel je vraag, of tik op de bol; Jarvis leest zijn antwoord voor en
  vraagt een wijziging met "ja" of "nee" te bevestigen. De app vraagt alleen de microfoon, en alleen
  voor de pagina's van je eigen platform. Ook als snelkoppeling (lang drukken op het icoon), als tegel
  in *Media auto*, en via de assistent-knop of de spraakknop van een headset: kies de app daarvoor
  in de instellingen van Android (Standaard-apps → Digitale assistent), waar je toestel dat toelaat.
- **0.7.2** — *Speler*: de knoppen rechtsboven (ondertitels en audio, hoofdstukken, casten)
  verdwijnen nu samen met de rest van de bediening na enkele seconden, en komen terug bij een tik
  of een toets. Het menu Ondertitels en audio en het menu Hoofdstukken sluiten zichzelf na 8
  seconden zonder aanraken of toets, zodat ze niet over de ondertitels blijven staan.
- **0.7.1** — *Navigatie: foutjes uit de review van 0.6.0 en 0.7.0.* Navigeren zonder toestemming
  voor je plek laat de app niet meer crashen (eerst de vraag om toegang), en de plek komt ook als
  locatie pas later aangezet wordt. Koos je een bestemming voor er een plek was, dan komt de route
  nu vanzelf. Aangekomen: na 20 seconden stopt navigeren vanzelf (GPS, melding en scherm uit). Een
  route die nog gevraagd werd, overschrijft geen nieuwere meer. Kaarten: eerst nakijken of er
  genoeg ruimte is, een mislukte download zegt waarom, halve downloads (gestopt of mislukt) worden
  opgeruimd, en verder gaan na een onderbreking alleen als de kaart op het platform dezelfde is.
  Buiten je offline kaarten toont de app de kaart van het platform in plaats van een leeg vlak.
  Android Auto: geen crash meer op oudere versies door twee knoppen met tekst, *Opnieuw* als een
  route niet lukte, en een melding als er geen kaart is. De melding tijdens het navigeren toont
  geen straten op het vergrendelscherm, en bestemmingen en kaarten gaan niet meer in de Google-back-up.
  Media auto als startscherm: *Terug* sluit eerst de lijst met apps.
- **0.7.0** — *Navigatie in Android Auto*: de app is ook een navigatie-app in de auto. Ze toont
  de kaart (ook offline), de volgende stap met pijltje, de aankomsttijd, *Waar naartoe?* (recente
  bestemmingen, zoeken met toetsenbord of stem) en een routevoorbeeld met *Start*. "Navigeer naar"
  van de assistent werkt ook. Nieuw icoon *Media auto*: een startscherm voor in de wagen met klok,
  de volgende stap, grote tegels (Navigatie, Muziek, Gesprekken, Assistent, Live tv, Media) en
  alle apps. Het kan het standaard startscherm worden. Op de telefoon toont Navigatie nu ook het
  pijltje van de volgende stap.
- **0.6.0** — *Navigatie* (plugin navigatie van het platform), via de knop rechtsboven in Media:
  een kaart met je plek, adressen zoeken, een route plannen voor auto, fiets of te voet (met
  verkeer onderweg en een andere route om uit te kiezen) en navigeren met gesproken stappen.
  Onder *Kaarten* haal je een regio (België, Benelux, ...) naar de telefoon: dan werken de kaart,
  je plek en een route die je al plande ook zonder netwerk. Verder na een onderbreking, standaard
  alleen via wifi, en *Bijwerken* als het platform een nieuwere kaart heeft.
- **0.5.0** — *Meldingscentrum* (plugin meldingen van het platform, voor de beheerder): het
  belletje rechtsboven in Media opent het statusbord (per applicatie groen/geel/oranje/rood met de
  open problemen) en de lijst met problemen; tik = gelezen, *Alles gelezen*, filter op kanaal,
  open of ongelezen. Om de 15 minuten komen nieuwe problemen als melding op de telefoon: plat of
  dataverlies (5) en verstoord (4) met geluid, waarschuwing en info (3, 2) stil, gelukt (1) niet.
  Een opgelost probleem haalt zijn melding weg. Per niveau een eigen meldingskanaal in de
  instellingen van Android (geluid, trillen, niet storen naar keuze).
- **0.4.0** — *Toestel zoeken* (plugin toestel-zoeken van het platform), op het tabblad
  *Synchroniseren*: de telefoon meldt om de 15, 30 of 60 minuten haar plek, en op de pagina Toestel
  zoeken laat je ze rinkelen (ook op stil, tot je op *Stoppen* tikt of 5 minuten), vraag je meteen
  een nieuwe plek of toon je een bericht. Met *Direct bereikbaar* komt een opdracht binnen enkele
  seconden binnen. Werkt zonder Google-diensten. Ook: de unit-tests compileren weer; die fout hield
  de automatische build van een nieuwe APK tegen.
- **0.3.0** — Nieuw tabblad *Gesprekken* (plugin gesprekken van het platform): chatten en bellen
  met de andere gebruikers, 1-op-1 en in groepen, met video, bestanden delen en gelezen-vinkjes.
  Het is de pagina van de website in de app (zelfde bellen met WebRTC), zonder opnieuw in te
  loggen. Vraagt bij het eerste gesprek toegang tot microfoon en camera. Komt er een oproep binnen
  terwijl je elders in de app bent, dan springt de app naar Gesprekken; met de app dicht komt de
  melding via ntfy.
- **0.2.58** — Bestanden: voor een Word-, Excel- of PowerPoint-bestand *Bewerken in de browser*
  (de editor van het platform), als office aanstaat.
- **0.2.57** — Bestanden: lang drukken → *Versies*: eerdere inhoud van een bestand, met wanneer en door
  wie; *Terugzetten* zet een oude versie terug (de huidige blijft als versie bewaard).
- **0.2.56** — Bestanden: foto's tonen een miniatuur in de lijst in plaats van een icoon.
- **0.2.55** — Een bestand dat de app zelf niet toont (docx, xlsx, zip, …) opent met een andere app
  op de telefoon (*Openen met*) in plaats van alleen naar Downloads te gaan.
- **0.2.54** — Bestanden: lang drukken → *Verplaatsen* of *Kopiëren naar* een andere map (bladeren
  vanaf de hoofdmap, *Hierheen*).
- **0.2.53** — Bestanden zoeken: het vergrootglas in Bestanden zoekt op naam en in de tekst (zoals
  de website); vanuit een map alleen in die map.
- **0.2.52** — *Link delen* toont de links die er al zijn (opnieuw delen of intrekken) en maakt een
  nieuwe link zonder einde, voor 1 dag of voor 7 dagen.
- **0.2.51** — Bestanden: *Prullenbak* bovenaan de hoofdmap; wat je weggooide zet je er terug.
  Definitief verwijderen blijft op de website.
- **0.2.50** — Bestanden: *Gedeeld met mij* bovenaan de hoofdmap, met wat anderen met je delen
  (van wie, en of je mag schrijven).
- **0.2.49** — De eerste upload vraagt (Android 13+) één keer of de app meldingen mag tonen: zo
  zie je de voortgang en het resultaat ook buiten de app.
- **0.2.48** — Uploads lopen door buiten het scherm: naar een andere tab, de app wegvegen of het
  delen-venster sluiten breekt een upload niet meer af. Een melding toont de voortgang en het
  resultaat.
- **0.2.47** — Zoeken: de laatste vijf zoekopdrachten onder het zoekveld (alleen op dit toestel,
  weg bij uitloggen of met *Wissen*).
- **0.2.46** — Bestanden sorteren op naam, datum (nieuwste eerst) of grootte (grootste eerst);
  de keuze blijft bewaard.
- **0.2.45** — Bestanden: lang drukken → *Opslaan op telefoon* zet het bestand in Downloads, ook
  een pdf, tekst of foto (die openen anders in de app).
- **0.2.44** — Bestanden: lang drukken → *Link delen* maakt een publieke link om te bekijken
  (of geeft de link die er al is) en opent het deelvenster van Android.
- **0.2.43** — App vergrendelen (Synchroniseren → Beveiliging): ontgrendelen met vingerafdruk,
  gezicht of de pincode van het toestel; "Recente apps" toont dan geen inhoud.
- **0.2.42** — Widget "Verder kijken" op het beginscherm: de eerste drie films of afleveringen;
  tik om verder te kijken.
- **0.2.41** — Muziek in de auto: Android Auto toont de muziekbibliotheken, albums en nummers
  (en wat offline staat).
- **0.2.40** — Uploads met voortgang: bovenaan Bestanden staat wat nog naar het platform gaat
  (uploaden, delen, synchroniseren), met procent en een knop om te stoppen.
- **0.2.39** — Bestanden: een pdf of tekstbestand (txt, md, csv, json, …) opent in de app in
  plaats van te downloaden.
- **0.2.38** — Bestanden: een grote map opent meteen; de bestanden komen per 200 bij het
  scrollen.
- **0.2.37** — Zoeken over alles: het vergrootglas op de start zoekt in alle bibliotheken
  tegelijk (films, series, video's en muziek), met een rij per bibliotheek.
- **0.2.36** — Muziek offline: knop "Offline" op een album; de nummers spelen daarna van het
  toestel, ook zonder verbinding. De albums staan op de offline-pagina (spelen, verwijderen).
- **0.2.35** — Foto's bekijken: een afbeelding in Bestanden opent in de app; vegen naar de
  volgende foto van de map, knijpen of dubbeltikken om te zoomen, knop om te downloaden.
- **0.2.34** — Bestanden beheren: een nieuwe map (knop naast het pad), en lang drukken op een
  bestand of map om te hernoemen of naar de prullenbak te zetten.
- **0.2.33** — Muziek: zoekveld boven de albums, zoekt in de titel en de artiest (vraagt de
  server van deze branch: `?q=` op de albums).
- **0.2.32** — Delen naar het platform: kies "Naar het platform" bij Delen in een andere app
  (foto, pdf, …); het bestand komt in de map "Gedeeld vanaf Android".
- **0.2.31** — Offline: hoeveel ruimte de films samen innemen, en "Alles wissen" (met een
  vraag vooraf).
- **0.2.30** — Fouten van de speler in gewone taal (sessie verlopen, geen toegang, formaat niet
  ondersteund, …) met wat je kunt doen; de technische code staat erachter.
- **0.2.29** — Bibliotheek sorteren op titel, nieuw (laatst toegevoegd) of jaar; de app onthoudt
  de keuze per bibliotheek.
- **0.2.28** — Muziek: een album "Hierna afspelen" of "Achteraan toevoegen" aan de wachtrij.
- **0.2.27** — Ondertitels te vroeg of te laat: per 0,25 s verschuiven in de keuze van
  ondertitels; het platform onthoudt het per film (zoals op de website).
- **0.2.26** — Inloggen via Authentik: knop op het inlogscherm als het platform het aan heeft;
  inloggen gebeurt in de browser (2FA en passkeys van Authentik werken), de app krijgt daarna
  haar eigen tokens. Vraagt de serverkant (branch `…-sso-server`, op PR #46).
- **0.2.25** — Live tv: onder elke zender ook wat straks komt, met het uur.
- **0.2.24** — Toegankelijkheid: TalkBack leest bij een poster of je hem zag of hoever je
  bent, en biedt "Downloaden voor offline" als actie; de afspeelknop van de muziekbalk heeft een naam.
- **0.2.23** — Offline: een heel seizoen in één keer downloaden (wat je nog niet zag).
- **0.2.22** — Speler: hoofdstukken van een film in een lijst (knop rechtsboven), tik om te
  springen.
- **0.2.21** — Series: het aftellen naar de volgende aflevering begint al bij de aftiteling;
  Annuleren laat je de aftiteling verder kijken.
- **0.2.20** — Kwaliteit kiezen in de speler (automatisch, origineel, 1080p, 720p, 480p, wat
  de server voor die film toestaat). Op mobiele data standaard hooguit 720p (uit te zetten).
- **0.2.19** — Uitloggen ruimt op: de muziek stopt, de slaaptimer gaat uit en de posters gaan
  uit de cache.
- **0.2.18** — Geen zichtbare wijziging: contracttests met de server (dezelfde JSON getest in
  de app en op de server), zodat een wijziging aan de API die de app breekt meteen opvalt.
- **0.2.17** — Snelkoppelingen: lang drukken op het icoon geeft Muziek, Offline en Live tv.
- **0.2.16** — Muziek: slaaptimer in de wachtrij (15, 30, 60 min of einde van het nummer).
- **0.2.15** — Series: aan het einde van een aflevering telt de speler 10 s af en start de
  volgende (Nu afspelen of Annuleren).
- **0.2.14** — Speler: dubbeltik links spoelt 10 s terug, rechts 10 s vooruit (ook offline).
- **0.2.13** — Speler: valt de stroom weg (bv. een failover in het cluster), dan start de app
  zelf een nieuwe sessie op dezelfde plek (tot 3 keer). Lukt dat niet, dan is er een knop
  Opnieuw.
- **0.2.12** — Beveiliging: de login gaat niet meer mee in de Google-back-up. Kan de app haar
  login niet lezen (bv. na het herstellen op een nieuw toestel), dan vraagt ze opnieuw in te
  loggen in plaats van te crashen.
- **0.2.11** — Posters laden sneller: ze blijven in een vaste cache (250 MB) en worden niet
  opnieuw gehaald als het platform een nieuw ondertekend adres geeft.
- **0.2.10** — Android TV: de app staat in de tv-launcher (met banner) en is met de
  afstandsbediening te gebruiken; wat de focus heeft, krijgt een rand.
- **0.2.9** — Ondertitels: grootte (klein tot heel groot) en een donker vlak kiezen in de
  keuze van audio en ondertitels; de app onthoudt het, ook voor offline films.
- **0.2.8** — Muziek: wachtrij met vorige/volgende, herhalen en willekeurig (tik op de
  muziekbalk).
- **0.2.7** — Waarschuwing op het inlogscherm als het platform http gebruikt naar een publiek
  adres (je wachtwoord gaat dan leesbaar over het internet).
- **0.2.6** — Zoeken in een mediabibliotheek (zoekveld boven de posters).
- **0.2.5** — Updates: de sha256 van de gedownloade APK wordt nagekeken; een beschadigde download
  gaat weg met een melding.
- **0.2.4** — Beeld-in-beeld: druk tijdens een film, offline film of live tv op "home" en de
  video speelt door in een klein venster.
- **0.2.3** — Offline: alleen via wifi downloaden (standaard aan) en de vrije ruimte op de
  offline-pagina.
- **0.2.2** — Chromecast: losse ondertitels gaan mee en wisselen zonder dat de film opnieuw
  begint.
- **0.2.1** — Offline kijken telt mee op het platform zodra er weer verbinding is.
- **0.2.0** — Audiospoor en ondertitels kiezen, muziek op de achtergrond, profielen ("Wie kijkt
  er?") beheren, films en afleveringen offline met ondertitels, Chromecast, update-check, vaste
  sleutel (vanaf nu installeert elke APK over de vorige; van 0.1 één keer de oude verwijderen).
- **0.1.x** — Eerste versie: bestanden, media, live tv, foto's en mappen synchroniseren.

## Desktop (Windows, Linux, macOS)

- **0.4.3** — *Engels*: staat je computer in het Engels, dan zijn het venster, het systeemvak, de
  meldingen en de updatevragen in het Engels; anders in het Nederlands.
- **0.4.2** — *Ondertekende updates*: de app installeert een update alleen nog als de
  minisign-handtekening klopt met de sleutel in de app (en de sha256). In de README staat hoe je de
  waarschuwing van Windows SmartScreen herkent.
- **0.4.1** — *Updatekanaal*: in Instellingen → Over deze app het vinkje *Testversies ontvangen*. Uit
  (standaard): alleen stabiele versies (een tag `clients-v*`). Aan: elke nieuwe build van de hoofdlijn.
  Zolang er geen stabiele versie is, krijg je die van test.
- **0.4.0** — Sync-client, deel 2 (Jonas 6-12/7-12): **virtuele bestanden op Windows**, een aparte
  keuze in Instellingen. De map `%USERPROFILE%\Platform` toont alles van het platform met een
  wolkje in Verkenner; openen downloadt het bestand (vinkje), *Altijd op dit apparaat houden* en
  *Ruimte vrijmaken* werken zoals bij OneDrive (Cloud Files API, crate `cloud-filter`). Een map
  vraagt zijn inhoud pas op als je hem opent; na elke sync-ronde komen nieuwe bestanden erbij.
  Alleen lezen in deze versie: verwijderen en hernoemen weigert Windows, en wat je er zelf in
  zet, gaat niet naar het platform (daarvoor blijft de gewone sync). Linux en macOS: niet.
- **0.3.0** — Sync-client, deel 1 (Jonas 6-12): een **lokale index** (SQLite, `index.sqlite` in de
  map van de instellingen) in plaats van een JSON-bestand per map (een oude stand wordt één keer
  ingelezen); een **venster rechtsonder** tijdens het uploaden en downloaden (bestand, aantal, en
  kort de uitkomst; uit te zetten met *Voortgang tonen* in het systeemvak); op Linux een
  **vinkje in de verkenner** (embleem via GIO, uitroepteken bij een conflict); het venster
  Instellingen toont hoeveel bestanden gesynchroniseerd zijn. Volgt: bestanden op aanvraag
  (virtueel) met wolk en vinkje in Verkenner op Windows.
- **0.2.14** — Een melding als synchroniseren mislukt, alleen de eerste keer na een goede ronde.
- **0.2.13** — Voortgang per bestand in het venster: "Bezig: video.mp4 (45% van 1.2 GB)".
- **0.2.12** — Logboek: een bestand per dag (de laatste 7) met de start, rondes waarin iets
  veranderde, conflicten en fouten. *Logboek openen* in het venster.
- **0.2.11** — Conflicten in het venster: welk bestand, wanneer, en een knop om de map te openen
  (de kopie met "conflict" in de naam staat ernaast). *Lijst wissen* maakt ze leeg.
- **0.2.10** — Bestanden overslaan: een `.platformignore` in de map met patronen (`*.tmp`,
  `node_modules/`, `Werk/oud/*`). Wat overgeslagen wordt, blijft aan beide kanten staan.
- **0.2.9** — *Map openen* in het systeemvak en in het venster: de gesynchroniseerde map in
  Verkenner, Bestanden of Finder.
- **0.2.8** — Meer dan één map: "Nog een map" in het venster; elke map krijgt een eigen map op
  het platform en een eigen stand.
- **0.2.7** — Bandbreedte beperken: in het venster een grens in KB/s voor uploaden en
  downloaden (0 = geen grens), voor een trage verbinding.
- **0.2.6** — Een melding van het systeem als de synchronisatie een conflict vindt, met de
  naam van het bestand (beide versies blijven bewaard).
- **0.2.5** — Synchronisatie pauzeren met een vinkje in het systeemvak (bv. op een trage
  verbinding); weer aan zetten start meteen een ronde.
- **0.2.4** — Inloggen via Authentik in de standaardbrowser (knop bij het inloggen, als het
  platform het aan heeft). Vraagt de serverkant (branch `…-sso-server`).
- **0.2.3** — De tooltip van het systeemvak zegt hoe de laatste synchronisatie ging (wat er
  veranderde, of de fout).
- **0.2.2** — Starten bij aanmelden: een vinkje in het systeemvak; de app start dan alleen in
  het systeemvak.
- **0.2.1** — Updates: de sha256 van het installatiebestand wordt nagekeken voor het installeren.
- **0.2.0** — Update-check (een minuut na de start, elke 6 uur, en met de hand in het systeemvak),
  "Over deze app" met de versie.
- **0.1.x** — Eerste versie: mappen synchroniseren met het platform, systeemvak.

## webOS (LG-tv)

- **1.0.2** — Het instelscherm en de updatemelding ook in het Engels, als de tv in het Engels
  staat.
- **1.0.1** — Zegt het één keer als er op het platform een nieuwere tv-app (.ipk) staat. Het
  instelscherm flitst niet meer even op bij het opstarten.
- 1.0.0: de tv-app opent de tv-stand van het platform; die is altijd de nieuwste, dus de app zelf
  hoeft zelden bij.
