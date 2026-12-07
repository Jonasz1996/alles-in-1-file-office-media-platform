# Boeken (plugin `boeken`, vervangt Readarr)

Stand: 7-12-2026, vraag van Jonas: "readarr + mogelijkheid te downloaden en hoeveelheid kopieën in
te stellen". Ingebouwd en standaard aan, vereist niets (zonder qBittorrent en Prowlarr werkt alles
behalve vanzelf downloaden). Migratie 0055 (`book_author`, `book`, `book_grab`), achtergrondtaak
`app.boeken.engine:loop` (elke minuut, in het cluster op één node).

## Gebruik

1. **Bibliotheek maken.** Media → Nieuwe bibliotheek (of rechtsklik op een map) → soort **Boeken**.
   De map heeft dezelfde vorm als bij Readarr: `Schrijver/Titel (Jaar)/bestanden`; ook
   `Schrijver/Reeks/01 - Titel`, losse bestanden (`Schrijver - Titel.epub`) en luisterboeken met
   CD-mappen worden herkend. Elke 10 minuten (of met **Scannen**) wordt de map gelezen: nieuwe
   bestanden worden schrijvers en boeken (bron "op schijf", niet gevolgd), bekende boeken krijgen
   hun bestanden. `Titel.epub` en `Titel.mobi` zijn één boek.
2. **Kopieën in het cluster.** Boeken → Meer → Instellingen → *Kopieën in het cluster* (of
   /beheer → Media → Bibliotheken): 1, 2 of 3 per bibliotheek, dezelfde replicatie per bibliotheek
   als films en Games (`app/blobsplit.py`, alleen met `PLATFORM_BLOB_SPLIT=true`). Bij het maken
   via de API kan `copies` meteen mee.
3. **Toevoegen.** Boeken → Toevoegen → een schrijver of een boek zoeken bij Open Library (naam,
   titel of ISBN). Een schrijver: volgen (alle boeken, alleen nieuwe, niets), formaat (e-book,
   luisterboek of allebei) en meteen zoeken. Welke boeken van een schrijver erbij komen, regelt het
   profiel (minimum aantal edities, zonder jaar, verzamelingen) in Instellingen.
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

## Hoe

- Een bibliotheek Boeken is een `MediaLibrary` met `kind = "books"` (`NO_SCAN`: de mediascanner
  doet er niets mee). Delen, rechten, kopieën en Torrents werken zoals bij media; Media →
  Torrents kent de soorten Boek en Luisterboek.
- `app/boeken/library.py` leest de map (één recursieve query) en koppelt mappen en bestanden aan
  boeken; `openlibrary.py` (zoeken, werken, edities, schrijvers; eigen User-Agent zonder
  persoonsgegevens), `covers.py` (hoezen als webp in de data-map, ondertekende adressen),
  `formats.py` (releases beoordelen), `engine.py` (de ronde), `readarr.py` (overnemen),
  `settings.py` (setting `boeken`). API: `app/routers/boeken.py` onder `/api/v1/boeken`.
- Web: `web/src/boeken/` (BoekenPage, Lists, Detail, Activity, Dialogs), woordenboek
  `boeken.nl/en.ts`, foutcodes `i18n/errors/boeken.ts`.
- Tests: `api/tests/test_boeken.py` en `test_boeken_bibliotheek.py` (met nep-Open Library,
  -Prowlarr, -qBittorrent en -Readarr), `web/src/boeken/model.test.ts`,
  `e2e/test_boeken_web.py`.

## Niet getest tegen het echte

Open Library, Prowlarr, qBittorrent en Readarr waren vanuit de bouwomgeving niet bereikbaar; de
tests gebruiken nepdiensten die hun API nadoen. Eerste keer echt gebruiken: kijk bij Activiteit
of een download klaargezet wordt, en vergelijk na het overnemen het aantal schrijvers en boeken
met Readarr.

## Uit

Geen route, geen menu-item, geen soort Boeken bij Nieuwe bibliotheek (409 `media_books_off`) of
Torrents, geen ronde. Bestaande bibliotheken, hun bestanden en de lijsten blijven; weer aan en
alles is terug.
