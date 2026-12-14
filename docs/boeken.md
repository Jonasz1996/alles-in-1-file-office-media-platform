# Boeken (plugin `boeken`, vervangt Readarr)

Stand: 7-12-2026, vraag van Jonas: "readarr + mogelijkheid te downloaden en hoeveelheid kopieën in
te stellen". Ingebouwd en standaard aan, vereist niets (zonder qBittorrent en Prowlarr werkt alles
behalve vanzelf downloaden). Migratie 0056 (`book_author`, `book`, `book_grab`), achtergrondtaak
`app.boeken.engine:loop` (elke minuut, in het cluster op één node).

13-12-2026, Jonas: "top volgende om te decommen is readarr kan je checken wat ontbreekt + extras
toevoegen?" Alles wat Readarr nog had en Boeken niet, staat hieronder bij **Alles van Readarr**
(geen migratie: alles in `setting`-rijen en in `ids` van schrijvers en boeken). De vergelijking:
`/mnt/project-files/boeken/vergelijking-readarr.md`.

## Gebruik

1. **Bibliotheek maken.** Media → Nieuwe bibliotheek (of rechtsklik op een map) → soort **Boeken**.
   De map heeft dezelfde vorm als bij Readarr: `Schrijver/Titel (Jaar)/bestanden`; ook
   `Schrijver/Reeks/01 - Titel`, losse bestanden (`Schrijver - Titel.epub`) en luisterboeken met
   CD-mappen worden herkend. Elke 10 minuten (of met **Scannen**) wordt de map gelezen: nieuwe
   bestanden worden schrijvers en boeken (bron "op schijf", niet gevolgd), bekende boeken krijgen
   hun bestanden. `Titel.epub` en `Titel.mobi` zijn één boek.
2. **Kopieën in het cluster.** Boeken → Instellingen → Bibliotheken (of
   /beheer → Media → Bibliotheken): 1, 2 of 3 per bibliotheek, dezelfde replicatie per bibliotheek
   als films en Games (`app/blobsplit.py`, alleen met `PLATFORM_BLOB_SPLIT=true`). Bij het maken
   via de API kan `copies` meteen mee.
3. **Toevoegen.** Boeken → Toevoegen → een schrijver of een boek zoeken bij Open Library (naam,
   titel of ISBN). Een schrijver: volgen (alle boeken, alleen nieuwe, niets), formaat (e-book,
   luisterboek of allebei) en meteen zoeken. Welke boeken van een schrijver erbij komen, regelt het
   profiel (Instellingen → Welke boeken).
4. **Vanzelf downloaden.** Een gevolgd boek van een gevolgde schrijver dat een formaat mist en al
   verschenen is, wordt eens per 12 uur gezocht (Nu zoeken zet het vooraan): bij Prowlarr in
   Torznab 7000 (boeken) of 3030 (luisterboeken) en bij de zoekbronnen van plugins (The Pirate Bay
   601/602 en 102). De keuze volgt de instellingen: talen (de eerste gaat voor), formaten (in
   volgorde), minimum seeders, grootte, titel en geen verzamelingen. De beste gaat naar
   qBittorrent; na het downloaden staan de bestanden in `Schrijver/Titel (Jaar)/` in de bibliotheek
   (e-books eventueel hernoemd naar "Titel - Schrijver"), de torrent gaat weg (niet seeden).
   Mislukt of 6 uur vast: weg, op de zwarte lijst van het boek, en meteen een andere.
5. **Zelf kiezen.** Op de pagina van een boek: *Zelf een release kiezen* toont alle releases met
   waarom ze (niet) passen; *Toch downloaden* kan ook. Activiteit toont wat loopt (voortgang,
   snelheid, seeders, Stoppen) en de geschiedenis (Vergeten).
6. **Downloaden naar je apparaat.** Op de pagina van een boek elk bestand apart of alles als zip;
   *Map openen* gaat naar Bestanden. Ook voor iemand met wie de bibliotheek gedeeld is (alleen
   lezen; toevoegen, zoeken en instellingen zijn voor een beheerder).
7. **Overnemen uit Readarr.** Boeken → Meer → Overnemen uit Readarr: adres en API-sleutel (wordt
   niet bewaard). Neemt schrijvers en boeken over (gevolgd, reeks, taal, ISBN, hoes, beschrijving,
   formaat uit het kwaliteitsprofiel) en waar de bestanden stonden. Kopieer daarna de map van
   Readarr naar de map van de bibliotheek; de scan koppelt de bestanden. Opnieuw overnemen maakt
   niets dubbel; een tweede Readarr (luisterboeken) maakt van dezelfde boeken "E-book en
   luisterboek". Daarna kan Readarr uit.

Verder zoals Readarr: Gewenst (wat ontbreekt), Kalender (wat de laatste maand verscheen en wat
komt), per schrijver Vernieuwen (nieuwe boeken van Open Library), Ontbrekende zoeken, alle
boeken (niet) volgen, naam wijzigen; per boek bewerken (titel, andere titels, reeks, jaar, datum,
taal, ISBN) en een editie van Open Library kiezen (hoes, ISBN, taal, de titel als andere titel:
zo vindt het zoeken ook de Nederlandse uitgave).

## Alles van Readarr (13-12)

- **Instellingen** zijn een eigen pagina (Boeken → Instellingen, `/boeken/instellingen/<onderdeel>`):
  - *Kwaliteit*: talen, formaten in volgorde, **verbeteren tot** per soort (cutoff) met
    "een beter formaat zoeken" (upgrades: het slechtere bestand gaat na het importeren naar de
    prullenbak), grootste e-book en luisterboek (MB), minimum seeders.
  - *Welke boeken* (metadataprofiel): minimum edities en pagina's, zonder jaar of ISBN
    overslaan, verzamelingen en tussendelen (1.5) overslaan, onbekende taal ja/nee, titels met
    bepaalde woorden overslaan.
  - *Releases* (releaseprofiel): moet bevatten, mag niet bevatten, voorkeur (één per regel,
    `/regex/` mag); **RSS** (elk kwartier de nieuwste boeken en luisterboeken bij Prowlarr,
    vergeleken met alles wat ontbreekt of beter kan); usenet voorrang geven.
  - *Naamgeving*: sjablonen voor de map van een schrijver, van een boek en de bestandsnaam
    (`{Schrijver}`, `{Titel}`, `{Jaar}`, `{Reeks}`, `{Deel}`, `{Taal}`, `{ISBN}`, ook in het
    Engels) met voorbeeld, en **Hele bibliotheek ordenen** (eerst een voorbeeld, dan verplaatsen
    en hernoemen; lege mappen gaan naar de prullenbak).
  - *Usenet*: SABnzbd (API-sleutel) of NZBGet (gebruiker en wachtwoord), categorie en de map bij
    de downloader; de sleutel en het wachtwoord worden versleuteld bewaard en nooit teruggegeven.
    Prowlarr zoekt dan ook bij de Newznab-indexers; klare downloads leest het platform uit
    `<data>/import/usenet` (deel die map met de downloader).
  - *Lijsten* (Import lists): een Goodreads-plank (RSS-adres), een Open Library-leeslijst
    (`gebruiker/want-to-read`) of -lijst, of een CSV-export van Goodreads of The StoryGraph.
    Elke 12 uur bijgewerkt; nieuwe boeken komen erbij (volgen, formaat en meteen zoeken per
    lijst).
  - *Uitsluitingen*: schrijvers en boeken die niet terugkomen; Terugzetten kan hier.
  - *Status* (Health): qBittorrent, usenet, Prowlarr, RSS, Open Library, lijsten en de mappen,
    met het laatste resultaat; **RSS nu**.
  - *Bibliotheken*: kopieën in het cluster.
- **Weghalen** (schrijver of boek, ook een selectie): *ook de bestanden* (naar de prullenbak) en
  *uitsluiten* (komt niet terug bij vernieuwen of door een lijst; zelf toevoegen haalt de
  uitsluiting weg).
- **Toevoegen** volgt zoals Readarr: alle, alleen nieuwe, wat ontbreekt, wat binnen is, het
  eerste, het nieuwste of niets; en apart "nieuwe boeken volgen".
- **Selecteren** (Mass Editor) bij Schrijvers en Boeken: volgen, niet volgen, formaat, zoeken,
  vernieuwen, nieuwe boeken (niet) volgen, ordenen en weghalen in één keer.
- **Samenvoegen** (op de pagina van een boek of schrijver): een ander boek of een andere
  schrijver gaat erin op (titels, bestanden, downloads, de map; bv. "op schijf" + Open Library).
- **Bestanden ordenen** per boek, schrijver, selectie of bibliotheek.
- **Reeksen** (Bibliotheek → Reeksen) met volledig/onvolledig, boeken als **kaften**, extra
  filters (niet gevolgd, kan beter, met e-book, met luisterboek, in een reeks, taal).
- **Gewenst → Beter formaat** (cutoff unmet) met *Alles verbeteren*.
- **Kalender → In je eigen agenda**: een iCal-link met geheime sleutel per gebruiker (nieuwe
  link maakt de oude ongeldig; `&ongevolgd=1` voor ook niet-gevolgde boeken).
- **Overnemen uit Readarr** neemt ook de instellingen over (metadata-, kwaliteits- en
  releaseprofiel, naamgeving) en de titels van de edities als andere titels; **Vergelijken**
  telt schrijvers, boeken, gevolgde boeken, boeken met bestanden en bestanden in Readarr en hier,
  met de eerste 50 die ontbreken. Verandert niets: de stap vóór Readarr uitzetten.

## Lezen, luisteren en Mijn boeken (13-12, deel 2)

- **Lezen** (pagina van een boek → *Lezen* of *Verder lezen*, `/boeken/lezen/<boek>?bestand=<id>`):
  een EPUB in de browser, met de inhoudsopgave, vorige/volgende hoofdstuk (ook met de pijltjes),
  lettergrootte, licht/sepia/donker, met of zonder schreef en volledig scherm. Waar je bent gaat
  naar de server, dus je leest op een ander apparaat verder. Aan het eind: *Gelezen*. Een PDF
  opent in de viewer van Bestanden (*Openen*); andere formaten (MOBI, AZW3) download je of stuur
  je naar je e-reader.
- **Luisteren**: een luisterboek speelt in de muziekspeler, alle delen op volgorde (natuurlijk
  gesorteerd: deel 2 vóór deel 10), verder waar je was (de voortgang van Media per bestand) en op
  je eigen snelheid (0,75× tot 2×, alleen voor gesproken woord).
- **Mijn boeken** (tabblad, per gebruiker): wil lezen, aan het lezen, gelezen, gestopt; sterren,
  begonnen/gelezen op, hoe ver, een notitie; *Gelezen per jaar* (boeken en pagina's). *Overnemen
  uit Goodreads of StoryGraph*: de CSV-export; status, sterren, data en recensies komen over voor
  boeken die al in een bibliotheek staan (op ISBN, anders titel en schrijver).
- **Naar e-reader**: mailt het e-book (EPUB, anders PDF, hooguit 50 MB) via je eigen account van
  de plugin Mail naar het adres van je e-reader (Mijn boeken → *Op je e-reader*; bij Kindle je
  eigen adres eerst als goedgekeurde afzender zetten).
- **OPDS-catalogus** (`/api/v1/boeken/opds`) voor KOReader, Moon+ Reader, Thorium, …: inloggen
  met je e-mailadres en een **app-wachtwoord** (Account → Apps en synchronisatie), nooit je
  gewone wachtwoord.
  Bibliotheken, Nieuw, Alles, Schrijvers, Mijn boeken per status en zoeken (OpenSearch); alleen
  boeken met een e-book, alleen wat je mag zien.
- **Melding** (meldingscentrum) als een gevolgde schrijver bij het vernieuwen een nieuw boek
  krijgt (van dit of vorig jaar, of zonder jaar), voor de eigenaar van de bibliotheek, wie de
  schrijver toevoegde en wie een boek van die schrijver in Mijn boeken heeft.

## Hoe

- Een bibliotheek Boeken is een `MediaLibrary` met `kind = "books"` (`NO_SCAN`: de mediascanner
  doet er niets mee). Delen, rechten, kopieën en Torrents werken zoals bij media; Media →
  Torrents kent de soorten Boek en Luisterboek.
- `app/boeken/library.py` leest de map (één recursieve query) en koppelt mappen en bestanden aan
  boeken; `openlibrary.py` (zoeken, werken, edities, schrijvers; eigen User-Agent zonder
  persoonsgegevens), `covers.py` (hoezen als webp in de data-map, ondertekende adressen),
  `formats.py` (releases beoordelen), `engine.py` (de ronde), `readarr.py` (overnemen),
  `settings.py` (setting `boeken`). API: `app/routers/boeken.py` onder `/api/v1/boeken`.
- 13-12: `manage.py` (weghalen, uitsluiten, samenvoegen, selecteren, ordenen), `lists.py`
  (setting `boeken_lijsten`), `usenet.py` (setting `boeken_usenet`), `naming.py` (sjablonen);
  de status van de ronde staat in setting `boeken_status` (zo ziet elke node hetzelfde), de
  iCal-sleutels in `boeken_kalender` (sha256 + versleuteld). Uitsluitingen: `ids["skip"]` van
  een schrijver en `skip_authors` in de lijsten; samengevoegde mappen: `ids["paths"]`. API erbij:
  `app/routers/boeken_meer.py`. Een usenet-download heeft een guid die met `nzb:` begint.
- Deel 2: tabel `book_read` (migratie 0065; status, sterren, data, hoe ver, notitie en de plek
  in een EPUB per gebruiker en boek; samenvoegen neemt de rijen mee), `reading.py` (regels,
  per jaar, CSV van Goodreads/StoryGraph), API `app/routers/boeken_lezen.py` (Mijn boeken,
  plek, overnemen, luisteren, e-reader) en `app/routers/boeken_opds.py` (OPDS 1.2, eigen XML;
  Basic met een app-wachtwoord). De melding: soort `book` in `notify.py`, gemaakt in
  `engine.announce`. Luisteren gebruikt de voortgang van Media (`PUT /api/v1/media/progress`)
  met het mediaprofiel; de muziekspeler meldt alleen voor gesproken woord (`spoken` in de rij).
- De lezer: `web/src/boeken/epub.ts` (zip, pakket, inhoudsopgave, CSS herschrijven, percentage)
  en `epubDom.ts` (elk hoofdstuk opnieuw opgebouwd zonder scripts, formulieren, frames of
  adressen van buiten; links via de lezer). Het boek staat in een iframe met
  `sandbox="allow-same-origin"` (geen scripts); de CSP van de app blijft gelden, daarom komt de
  CSS als opgebouwd stylesheet (adoptedStyleSheets) en een style-attribuut via element.style.
  Lettertypen uit het boek (@font-face) laadt de CSP niet: het boek krijgt de gekozen letter.
- Web: `web/src/boeken/` (BoekenPage, Lists, Detail, Activity, Dialogs, Settings, Manage, Mine,
  Reader), woordenboek `boeken.nl/en.ts`, foutcodes `i18n/errors/boeken.ts`.
- Tests: `api/tests/test_boeken.py`, `test_boeken_bibliotheek.py`, `test_boeken_meer.py` (met
  nep-Open Library, -Prowlarr, -qBittorrent, -SABnzbd, -Goodreads en -Readarr) en
  `test_boeken_lezen.py`, `web/src/boeken/model.test.ts`, `epub.test.ts`, `reader.test.ts`,
  `e2e/test_boeken_web.py`.

## Niet getest tegen het echte

Open Library, Prowlarr, qBittorrent, Readarr, SABnzbd, NZBGet en Goodreads waren vanuit de
bouwomgeving niet bereikbaar; de tests gebruiken nepdiensten die hun API nadoen. Eerste keer echt
gebruiken: kijk bij Activiteit of een download klaargezet wordt, bij Instellingen → Status of RSS
werkt (Prowlarr geeft met een lege zoekvraag de nieuwste releases), en gebruik na het overnemen
**Vergelijken**.

## Uit

Geen route, geen menu-item, geen soort Boeken bij Nieuwe bibliotheek (409 `media_books_off`) of
Torrents, geen ronde. Bestaande bibliotheken, hun bestanden en de lijsten blijven; weer aan en
alles is terug.
