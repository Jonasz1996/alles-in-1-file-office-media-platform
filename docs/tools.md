# Tools (/tools)

Een tab **Tools** in de balk bovenaan, voor iedereen die is ingelogd (ook een gast). Doel: de
functies van IT-Tools, Stirling PDF en LibreTranslate zelf in het platform, zodat die containers
weg kunnen. Alles is zelf gebouwd, zonder extra bibliotheken.

Voor gebruikers: [handleiding/tools.md](handleiding/tools.md).

**Tabbladen (7-12):** `/tools/converteren` (ConvertX-achtig), `/tools/it-tools` (IT-Tools-achtig) en
`/tools/pdf-tools` (Stirling-achtig); `/tools` opent het laatste tabblad. Welke tool waar staat:
`tabOf()` in `web/src/tools/registry.ts`. De editors (Studio) zijn tools van een eigen plugin
(`isEditor()`); de tools van plugin `tools` staan gewoon op `/tools`.

**Audio en video omzetten (7-12, ConvertX-achtig):** `/tools/media`, route
`app/routers/media_convert.py` (opdrachten op de achtergrond, in het geheugen; hooguit 2 tegelijk),
werk in de mediaworker als `Op.CONVERT` (`worker/ops/convert.py`, uitvoer = een bestand van de
app op fd 4, zoals synth). Doelen mp4/mov/mkv/webm/gif en mp3/m4a/aac/ogg/opus/flac/wav; resolutie,
kwaliteit (CRF), knippen, snelheid, mono, luidheid. Rechtsklik in Bestanden: "Audio of video
omzetten…" (resultaat naast het origineel).

**PDF met pikepdf (7-12, Stirling-achtig):** `app/pdftools/pike.py` (in het werkproces van
work.py): wachtwoord erop + rechten, metadata wijzigen, herstellen, opschonen (JavaScript,
bijlagen, links, XMP), opmerkingen weg, overlay/underlay, één lange pagina, splitsen op grootte
(split mode "size" in de web-app = op `split_size`).

## Inhoud

- [Deel 1: hulpjes in de browser en snelkoppelingen](#deel-1-hulpjes-in-de-browser-en-snelkoppelingen)
- [Deel 2: PDF-tools (Stirling-achtig)](#deel-2-pdf-tools-stirling-achtig)
- [Deel 3: Vertalen (LibreTranslate-achtig)](#deel-3-vertalen-libretranslate-achtig)
- [Deel 4: Afbeeldingen omzetten (fase 10, eerste stuk)](#deel-4-afbeeldingen-omzetten-fase-10-eerste-stuk)
- [Deel 5: Archieven (fase 10)](#deel-5-archieven-fase-10)
- [Deel 6: Documenten omzetten (fase 10)](#deel-6-documenten-omzetten-fase-10)
- [Deel 7: meer uit IT-Tools](#deel-7-meer-uit-it-tools)
- [Deel 8: meer PDF-bewerkingen (wat Stirling PDF nog meer kon)](#deel-8-meer-pdf-bewerkingen-wat-stirling-pdf-nog-meer-kon)
- [Handtekening zetten (backlog-tools punt 14)](#handtekening-zetten-backlog-tools-punt-14)
- [Tekst uit een afbeelding (backlog-tools punt 15)](#tekst-uit-een-afbeelding-backlog-tools-punt-15)
- [Pagina's invoegen (backlog-tools punt 16)](#paginas-invoegen-backlog-tools-punt-16)
- [Nog vier hulpjes uit IT-Tools (backlog-tools punt 17)](#nog-vier-hulpjes-uit-it-tools-backlog-tools-punt-17)
- [Rekenhulpjes (backlog-tools punt 24)](#rekenhulpjes-backlog-tools-punt-24)
- [Markdown naar HTML (backlog-tools punt 25)](#markdown-naar-html-backlog-tools-punt-25)
- [Foto-informatie (backlog-tools punt 27)](#foto-informatie-backlog-tools-punt-27)
- [Afbeelding bijsnijden (backlog-tools punt 26)](#afbeelding-bijsnijden-backlog-tools-punt-26)
- [Kleuren uit een afbeelding (backlog-tools punt 28)](#kleuren-uit-een-afbeelding-backlog-tools-punt-28)
- [Foto's bewerken (backlog-tools punt 33)](#fotos-bewerken-backlog-tools-punt-33)
- [Exact formaat (backlog-tools punt 34)](#exact-formaat-backlog-tools-punt-34)
- [Zoeken met een tikfout (backlog-tools punt 40)](#zoeken-met-een-tikfout-backlog-tools-punt-40)
- [Groottegrens vóór het uploaden (backlog-tools punt 41)](#groottegrens-vóór-het-uploaden-backlog-tools-punt-41)
- [TOML en tekst-hulpjes (backlog-tools punten 37 en 38)](#toml-en-tekst-hulpjes-backlog-tools-punten-37-en-38)
- [Tekst op foto's (backlog-tools punt 36)](#tekst-op-fotos-backlog-tools-punt-36)
- [PDF weglakken (backlog-tools punt 42)](#pdf-weglakken-backlog-tools-punt-42)
- [PDF-metadata wissen (backlog-tools punt 43)](#pdf-metadata-wissen-backlog-tools-punt-43)
- [Bijsnijden met het toetsenbord (backlog-tools punt 48)](#bijsnijden-met-het-toetsenbord-backlog-tools-punt-48)
- [Kleuren uit afbeelding: verkleind inlezen (backlog-tools punt 49)](#kleuren-uit-afbeelding-verkleind-inlezen-backlog-tools-punt-49)
- [Streepjescode (backlog-tools punt 47)](#streepjescode-backlog-tools-punt-47)
- [Favicon-pakket (backlog-tools punt 45)](#favicon-pakket-backlog-tools-punt-45)
- [Collage (backlog-tools punt 46)](#collage-backlog-tools-punt-46)
- [Dubbelzijdig samenvoegen (backlog-tools punt 83)](#dubbelzijdig-samenvoegen-backlog-tools-punt-83)
- [Animatie (backlog-tools punt 77)](#animatie-backlog-tools-punt-77)
- [Weglakken met vakken (backlog-tools punt 44)](#weglakken-met-vakken-backlog-tools-punt-44)
- [Video monteren](#video-monteren)
- [Tekenen](#tekenen)
- [De andere editors (plugins)](#de-andere-editors-plugins)
- [Alle tools](#alle-tools)

## Deel 1: hulpjes in de browser en snelkoppelingen

Alles draait in de browser: wat je invult, gaat niet naar de server. Uitzondering: de QR-code
(de server maakt de SVG met `segno`, dat er al was voor 2FA).

| Groep | Tools |
|-------|-------|
| Tekst | regex, schrijfwijze (camelCase, slug, …), regels bewerken, tekst tellen, tekstverschil, lorem ipsum |
| Data en formaten | Base64 (ook bestanden), URL coderen en in stukken, HTML-entities, JSON, CSV ↔ JSON |
| Beveiliging | JWT lezen, hashes (MD5, SHA-1, SHA-256, SHA-512, HMAC), UUID v4/v7 en ULID, wachtwoord, QR-code (ook wifi), streepjescode (Code 128, EAN-13) |
| Getallen, tijd en kleur | tijdstempel, talstelsels, kleur (hex/rgb/hsl en contrast), rekenmachine, eenheden, datums (verschil, werkdagen, weeknummer), cron, Romeinse cijfers |
| Netwerk en systeem | IPv4-subnet, chmod, docker run → compose, IPv6 (kort/lang, soort, ULA-prefix), MAC-adressen, HTTP-statuscodes |

Met de ster op een kaart (of naast de titel van een tool) zet je een tool bij **Favorieten**,
bovenaan het overzicht; daaronder **Recent gebruikt** (de laatste zes). Dat bewaart de browser
(localStorage), niet de server: in een privévenster of op een ander toestel is de lijst leeg.

Daarbij (deel 7): TOTP-codes en Basic-auth (Beveiliging), tekst als bits, JSON → YAML, XML en
MIME-types (Data), NATO-alfabet (Tekst).

De hashes zijn eigen code (`web/src/tools/lib/hash.ts`), niet `crypto.subtle`: die bestaat alleen
op https, en het platform draait in het LAN ook op gewoon http. Kopiëren werkt om dezelfde reden
ook zonder `navigator.clipboard`.

**Snelkoppelingen**: bovenaan /tools, naar diensten die nog niet in het platform zitten (een
andere container). Een beheerder past ze aan met **Snelkoppelingen bewerken**; ze staan in de
tabel `setting`, rij `tools_shortcuts` (geen migratie).

API (`api/app/routers/tools.py`):

- `GET /api/v1/tools/shortcuts` → `{items, can_edit}`
- `PUT /api/v1/tools/shortcuts` `{items}` (beheerder; hooguit 50, alleen http(s))
- `POST /api/v1/tools/qr` `{text, ecc}` → `image/svg+xml`

Een nieuwe tool: een regel in `web/src/tools/registry.ts`, een component, en
`tools.items.<id>` in `web/src/i18n/areas/tools.{nl,en}.ts`.

## Deel 2: PDF-tools (Stirling-achtig)

Twaalf bewerkingen in de groep **PDF** op /tools (en nog acht in deel 8): samenvoegen (ook met
afbeeldingen ertussen), splitsen (per pagina, per aantal, per bereik, per bladwijzer met `level` 1 tot 3), pagina's kiezen of
herschikken, pagina's weghalen, draaien, kleiner maken, afbeeldingen naar PDF (A4, Letter of zo
groot als de foto), PDF naar afbeeldingen (PNG/JPG), paginanummers, watermerk, wachtwoord eraf en
de tekst eruit.

- Bronnen: van je computer (uploaden) of uit Bestanden: kies PDF's of foto's en dan
  **PDF-tools…** in het actiemenu (`/tools/pdf-…?ids=`).
- Resultaat: downloaden, of (met bestanden uit Bestanden) **Opslaan in Bestanden**: naast het
  eerste bestand, met de bewerking in de naam ("rapport (gedraaid).pdf"); het origineel blijft.
- Het werk doet `api/app/pdftools/work.py` in een eigen proces (geheugen hooguit 2 GB, 10 min),
  met alleen pypdfium2 en Pillow die er al waren. Hooguit 2 tegelijk, 1 per gebruiker (anders 429), samen 500 MB.
- Kleiner maken zet elke pagina opnieuw als JPEG (sterk bij scans en foto's; tekst wordt beeld).
  Wordt het niet kleiner, dan komt het origineel terug.

API: `POST /api/v1/tools/pdf/{op}` (multipart: `files`, `ids`, `opts` als JSON, `save`) en
`POST /api/v1/tools/pdf/info` (aantal pagina's).

## Deel 3: Vertalen (LibreTranslate-achtig)

Tool **Vertalen** (groep Tekst): tekst vertalen met taalherkenning en omwisselen, en bestanden
vertalen met behoud van de vorm: `.txt`, `.md` (codeblokken blijven), `.srt` en `.vtt` (nummers en
tijden blijven; alleen de ondertitels zelf). In Bestanden: een tekst of ondertitel kiezen →
**Vertalen…**; het resultaat kan naast het origineel ("film.en.srt").

Het platform doet de pagina en de bestanden zelf (`api/app/translate/`). Het vertalen zelf gaat
voorlopig via een server met de API van LibreTranslate (de container die er al is): een
beheerder zet het adres (en eventueel de API-sleutel, versleuteld bewaard) via **Instellingen**
op de pagina; setting `tools_translate`, geen migratie.

**Eigen motor (later):** OPUS-MT-modellen (Marian, ±300 MB per taalpaar, ONNX) in de container
analyse, met een eigen tokenizer zoals die van SigLIP. Dat vraagt nieuwe modellen in
`models.lock` en analyse aan in het cluster, dus eerst een akkoord van Jonas. `engine.py` heeft
er de plaats voor: een tweede klasse naast `Libre` met `languages()` en `translate()`.

API: `GET/PUT /api/v1/tools/translate/config`, `POST /api/v1/tools/translate`,
`POST /api/v1/tools/translate/file`.

## Deel 4: Afbeeldingen omzetten (fase 10, eerste stuk)

Tool **Afbeeldingen omzetten** (groep Omzetten): formaat (JPG, PNG, WebP, AVIF, GIF, BMP, TIFF,
ICO, PDF of hetzelfde), kwaliteit, langste zijde (alleen verkleinen), draaien, spiegelen, en
metadata laten staan, alleen de locatie weg of alles weg. HEIC wordt JPG. De richting uit EXIF
wordt altijd toegepast; het kleurprofiel blijft. Snelkeuzes: HEIC naar JPG, kleiner voor
WhatsApp, zonder locatie, zonder metadata, voor een website (WebP).

- Bronnen: van je computer (resultaat als download) of uit Bestanden: foto's kiezen →
  **Omzetten…** (`/tools/image?ids=`, hooguit 500). Per bestand, met voortgang.
- Met bestanden uit Bestanden: **naast het origineel** (nieuwe naam) of **als nieuwe versie**
  (alleen in hetzelfde formaat; het oude blijft in de versies).
- Het werk doet `api/app/convert/work.py` in een eigen proces, zoals de PDF-tools (zelfde
  plaatsen: hooguit 2 tegelijk).

API: `POST /api/v1/tools/convert/image` (multipart: `file` of `id`, `opts` als JSON, `mode`
download | copy | replace).

Audio en video omzetten (rest van fase 10) vraagt een nieuwe opdracht in de mediaworker; nog niet
gebouwd.

## Deel 5: Archieven (fase 10)

In Bestanden, in het actiemenu:

- **Uitpakken** (op één zip, 7z, rar, tar, tar.gz, tgz, tar.bz2, tar.xz of tar.zst): in een
  nieuwe map naast het archief, met de naam van het archief ("vakantie.zip" → map "vakantie";
  bestaat die al, dan "vakantie (1)"). Alleen gewone bestanden en mappen; links en paden met ".."
  vallen weg. Hooguit 10.000 items en 20 GB uitgepakt (en het quotum); een archief met een
  wachtwoord of een kapot archief geeft een melding.
- **Uitpakken naar…**: hetzelfde, in een map die je kiest (waar je mag schrijven). Staat er in het
  archief bovenaan maar één map of bestand, dan komt dat er rechtstreeks in; anders een map met
  de naam van het archief.
- **Inpakken als zip** (op een selectie, naast **Downloaden als zip**): een zip-bestand in
  Bestanden, naast het eerste gekozen item. Tekst en documenten worden gecomprimeerd; foto's,
  video en andere archieven gaan er zo in.
- **Inpakken als…**: met een eigen naam; de extensie kiest zip, 7z, tar of tar.gz. Een 7z met
  vooral foto's en video gaat zonder compressie (veel sneller), anders LZMA2 op een lage stand.

Zip en tar leest de app met zipfile en tarfile uit Python; 7z, rar (ook rar 5) en tar.zst met
libarchive, rechtstreeks via ctypes (`api/app/libarchive.py`, geen extra Python-pakket; in het
image via het Debian-pakket `libarchive-tools`). Alleen die formaten staan aan: nooit alle
formaten van libarchive, want sommige (mtree) lezen bestanden van de server zelf. Alles gaat naar
eigen tijdelijke namen: een naam uit het archief komt nooit op de schijf van de server.

API (`api/app/routers/archive_tools.py`): `POST /api/v1/tools/archive/extract {id, folder_id?}`,
`POST /api/v1/tools/archive/pack {ids, name, format: zip|7z|tar|tar.gz}`.

## Deel 6: Documenten omzetten (fase 10)

Tool **Documenten omzetten** (groep Omzetten) en **Documenten omzetten…** in het actiemenu van
Bestanden (documenten, werkbladen, presentaties; hooguit 200 tegelijk). Per bestand, met
voortgang; de kopie komt naast het origineel. Wat kan (de office-conversie van fase 4,
`POST /api/v1/office/files/{id}/convert-to`, geen nieuwe API):

| Bron | Naar |
|------|------|
| docx, doc, odt, rtf, docm, txt | pdf, docx, odt, rtf, txt |
| xlsx, xls, ods, xlsm, csv | pdf, xlsx, ods, csv |
| pptx, ppt, odp, pptm | pdf, pptx, odp |

Wat niet naar het gekozen formaat kan (of het al is), wordt overgeslagen. De office-server
moet aan staan; de grens van de conversie (10 per 10 minuten per gebruiker) geldt ook hier.
Markdown en HTML naar PDF kan de office-server niet: dat blijft open.

## Deel 7: meer uit IT-Tools

Zestien hulpjes erbij, zodat de container IT-Tools weg kan (welke tool waar zit:
[tools-containers.md](tools-containers.md)). Ook in de browser, zonder bibliotheken; het
rekenwerk staat in `web/src/tools/lib/more.ts` (getest in `more.test.ts`), de schermen in
`web/src/tools/dev/MoreTools.tsx`.

- **TOTP-codes**: een geheim maken, de code van nu, de vorige en de volgende (RFC 6238, SHA-1,
  6 cijfers, 30 s), en de `otpauth://`-link. Met de eigen HMAC (geen `crypto.subtle`, dus ook op
  http).
- **Basic-auth**: de kop `Authorization: Basic …`.
- **Cron**: de volgende acht keren dat een regel afgaat (ook `@daily` en namen als `mon-fri`).
- **Datums**: verschil in jaren/maanden/dagen en in totalen, werkdagen, ISO-weeknummer, dagen
  optellen.
- **Eenheden**: lengte, gewicht, temperatuur, data (kB en KiB), tijd, snelheid, oppervlakte,
  inhoud.
- **Rekenmachine**: `+ − × ÷ % ^`, haakjes, procenten (21%), functies en pi/e; zonder `eval`.
- **docker run → compose**: de bekende opties (poorten, volumes, omgeving, netwerk, herstart,
  GPU, …); wat niet lukt, staat als commentaar onderaan.
- **IPv6**, **MAC-adressen**, **tekst als bits**, **JSON → YAML**, **XML**, **Romeinse cijfers**,
  **NATO-alfabet**, **HTTP-statuscodes** en **MIME-types**.

## Deel 8: meer PDF-bewerkingen (wat Stirling PDF nog meer kon)

Acht bewerkingen erbij in de groep **PDF**, op dezelfde manier als deel 2 (uploaden of uit
Bestanden, downloaden of opslaan naast het origineel). Het werk staat in
`api/app/pdftools/work.py`, getest in `api/tests/tools/test_pdf_work.py`.

- **Tekstherkenning (OCR)**: de herkenning doet de **mediaworker** (Op.OCR, dezelfde als voor de
  zoekindex: 300 dpi, rechtzetten, Nederlands en Engels); alleen de worker start de OCR-machine
  (Keuze 22). De router vraagt hem per pagina en geeft de woorden met hun vakken aan het werk,
  dat over elk vak een onzichtbaar tekstobject legt. Het beeld blijft precies zoals het was (geen
  her-compressie), ook bij een gedraaide pagina. Hooguit 100 pagina's per keer; een PDF met
  wachtwoord eerst via "Wachtwoord eraf". Staat de mediaworker uit, dan pdf_ocr.
- **Bijsnijden**: marges in mm per kant, zoals je de pagina ziet (ook als hij gedraaid is).
- **Per vel of boekje**: 2, 4, 6 of 9 per vel op A4 of Letter (2 en 6 per vel = liggend vel), of bij 2 per vel als boekje (vouwvolgorde, aangevuld tot een viervoud).
- **Schalen naar A4/Letter**: elke pagina passend en gecentreerd, als vector (niets wordt beeld);
  zonder keuze houdt elk vel de stand van zijn pagina.
- **Lege pagina's weg**: klein renderen en het deel donkere pixels tellen (standaard ≤ 0,5 %).
- **Afbeeldingen eruit**: JPEG en JPEG 2000 zoals ze in de PDF staan, de rest als PNG; bij meer
  dan één een zip.
- **Logo of handtekening erop**: een afbeelding (ook PNG met transparantie) op een plaats, met
  breedte, marge en zichtbaarheid. De afbeelding komt van je computer, de PDF mag uit Bestanden.
- **Formulier vastzetten**: ingevulde velden en opmerkingen worden deel van de pagina.
- **PDF-info**: metadata (titel, auteur, programma, datums), PDF-versie, formaten, lettertypen
  (ingesloten of niet, van de eerste 50 pagina's), beveiliging en wat niet mag, formulier,
  handtekeningen, bijlagen, tags en de inhoudsopgave. Alleen lezen; geen bestand
  (`POST /api/v1/tools/pdf/inspect`).
- **PDF's vergelijken**: de tekst van twee PDF's (van `/api/v1/tools/pdf/text`) per pagina naast
  elkaar, in de browser vergeleken (`web/src/tools/lib/pdfdiff.ts`); je ziet alleen de stukken die
  anders zijn. Opmaak en afbeeldingen tellen niet mee.

Niet gebouwd: een wachtwoord **zetten**, digitaal **ondertekenen**, **metadata** schrijven en
**herstellen** (pypdfium2 kan dat niet; daarvoor zou een extra bibliotheek nodig zijn, zoals
pikepdf). Zie [tools-containers.md](tools-containers.md).

Overal waar je een bestand kiest, kun je het ook op de knop **slepen**; bij de PDF-tools en Afbeeldingen omzetten ook **plakken** (Ctrl+V, bijv. een schermafbeelding). Wat niet bij de tool past, valt weg.

Beheer en problemen: [runbooks/tools.md](runbooks/tools.md).

## Handtekening zetten (backlog-tools punt 14)

Tool **Handtekening zetten** (`/tools/pdf-sign`): teken je handtekening in het vak (muis, pen of
vinger) of kies een afbeelding. De web-app snijdt de tekening bij en stuurt hem als PNG met een
doorzichtige achtergrond naar dezelfde bewerking als "Logo of afbeelding erop" (`add_image`);
standaard rechtsonder op de laatste pagina, 50 mm breed. Geen nieuwe API. Dit is een getekende
handtekening (een afbeelding), geen digitale handtekening met een certificaat.

## Tekst uit een afbeelding (backlog-tools punt 15)

Tool **Tekst uit afbeelding** (`/tools/ocr-image`): kies, sleep of plak een foto, scan of
schermafdruk; de server laat de mediaworker de tekst herkennen (`POST /api/v1/tools/ocr`, Op.OCR
met kind image, zoals de OCR van foto's in de zoekindex) en geeft hem terug om te kopiëren. Ook
uit Bestanden met `?ids=<id>`. Hooguit 50 MB; telt mee bij de zware tools (1 per gebruiker, 2 op
de server). Niets wordt bewaard. Zonder mediaworker of zonder OCR: 422 pdf_ocr.

## Pagina's invoegen (backlog-tools punt 16)

Tool **Pagina's invoegen** (`/tools/pdf-insert`, bewerking `insert`): twee PDF's, in volgorde. De
pagina's van de tweede (`spec`, leeg = alle) komen in de eerste na pagina `after` (0 = vooraan,
groter dan het document = achteraan). Een wachtwoord geldt voor de eerste PDF. Resultaat:
"<naam> (aangevuld).pdf".

## Nog vier hulpjes uit IT-Tools (backlog-tools punt 17)

In de browser, zonder bibliotheken (`web/src/tools/lib/more2.ts`, `dev/MoreTools3.tsx`):
**JSON vergelijken** (paden als `$.a.b[2]`, erbij/weg/anders; volgorde van sleutels telt niet),
**SQL opmaken** (clausules op een eigen regel, sleutelwoorden in hoofdletters; strings en
commentaar blijven), **User-agent lezen** (browser, engine, systeem, toestel) en **Toetscodes**
(`key`, `code`, `keyCode`, `location`, modifiers).

## Rekenhulpjes (backlog-tools punt 24)

In de browser (`lib/more2.ts`, `dev/MoreTools3.tsx`): **Wachtwoordsterkte** (ruwe schatting in
bits uit de soorten tekens en de lengte, min herhaling, reeksen en bekende woorden; de tijd bij 10
miljard pogingen per seconde), **Percentage** (X% van Y, X als % van Y, verandering van X naar
Y), **IBAN controleren** (lengte per land, mod 97) en **Lijsten vergelijken** (alleen in A, alleen
in B, in beide, samen). QR-codes lezen (punt 23) is niet gebouwd: zie `backlog-tools.md`.

## Markdown naar HTML (backlog-tools punt 25)

Tool **Markdown naar HTML** (`/tools/markdown`): de HTML komt uit een eigen kleine omzetter
(`lib/markdown.ts`: koppen, nadruk, code, codeblokken, geneste lijsten, citaten, links,
afbeeldingen, lijnen en tabellen; alle tekst ge-escaped, links alleen http(s), mailto of
relatief), om te kopiëren of als .html te downloaden. Het voorbeeld tekent de viewer van
Bestanden (`viewer/markdown.ts`, React-elementen): nergens innerHTML.

## Foto-informatie (backlog-tools punt 27)

Tool **Foto-informatie** (`/tools/image-info`): `POST /api/v1/tools/convert/info` (upload of
`id` uit Bestanden) leest met Pillow in de werker het formaat, de afmetingen, de kleurmodus,
het aantal frames, of er een kleurprofiel is, de EXIF-velden (camera, lens, datum, belichting)
en de GPS-plek. De werker draait met 512 MB en telt als zware tool (`SLOTS`, soort `info`).
De browser kan HEIC niet lezen, daarom gebeurt het op de server. De plek staat als breedte en
lengte (te kopiëren); met **Locatie eruit** bij Afbeeldingen omzetten haal je ze
weg.

## Afbeelding bijsnijden (backlog-tools punt 26)

Bij **Afbeeldingen omzetten** kies je **Bijsnijden**: een verhouding in het midden (1:1, 4:3,
3:2, 16:9 en staand), voor één of veel beelden tegelijk, of **Vrij**: sleep een vak over het
voorbeeld of vul links, boven, breedte en hoogte in procenten in (alleen bij één beeld; HEIC
heeft geen voorbeeld, de percentages werken wel). De werker krijgt `aspect` of `crop`
(`{x, y, w, h}` in delen van 0 tot 1) en snijdt na het rechtzetten (EXIF), vóór draaien en
kleiner maken, zoals de browser het voorbeeld toont.

## Kleuren uit een afbeelding (backlog-tools punt 28)

Tool **Kleuren uit afbeelding** (`/tools/image-colors`): helemaal in de browser. Het beeld gaat
verkleind (hooguit 200 px) op een canvas; `lib/palette.ts` telt de pixels in emmers van 4 bits
per kanaal, neemt de grootste emmers die minstens 48 uit elkaar liggen (een tint telt mee bij
de kleur waar ze op lijkt) en laat tinten onder 1% weg. Uitvoer: hex, rgb, aandeel en een
blok CSS-variabelen. HEIC kan de browser niet lezen: eerst omzetten.

## Foto's bewerken (backlog-tools punt 33)

Bij **Afbeeldingen omzetten**: **Zwart-wit** en **Helderheid**, **Contrast** en **Scherpte** in
procenten (0 tot 300, 100 = zoals het is). De werker gebruikt `ImageEnhance` van Pillow na het
bijsnijden en kleiner maken; de doorzichtigheid (alfa) blijft zoals ze was. Opties `gray`,
`brightness`, `contrast`, `sharpness`; ook als snelkeuze "Zwart-wit".

## Exact formaat (backlog-tools punt 34)

Bij **Afbeeldingen omzetten** kies je bij **Formaat** naast "Langste zijde" ook een exacte
breedte en hoogte: passend bijsnijden (het midden blijft, `ImageOps.fit`), opvullen met wit of
doorzichtig (`ImageOps.pad`) of uitrekken. Optie `size: {w, h, fit}`; dan telt `max_side` niet.

## Zoeken met een tikfout (backlog-tools punt 40)

Het zoekveld op /tools gebruikt `lib/fuzzy.ts`: elk woord moet in de naam, beschrijving,
trefwoorden of id staan; een woord van 4 letters of meer mag één fout hebben (letter anders, te
veel, te weinig of twee omgewisseld), tegen een woord of het begin ervan. Exacte treffers eerst.
Ook Foto-informatie staat nu in het menu van een afbeelding in Bestanden (punt 39).

## Groottegrens vóór het uploaden (backlog-tools punt 41)

FastAPI (python-multipart) schrijft een upload eerst helemaal weg en roept pas daarna de route
aan, dus de grenzen in de routes (PDF 500 MB, omzetten 200 MB, OCR 50 MB, vertalen 50 MB) hielden
een upload van 50 GB niet tegen: de schijf liep eerst vol. `app/bodylimit.py` weigert nu meteen
met 413 `too_large` onder `/api/v1/tools/`: op Content-Length, en zonder die kop (chunked) door
mee te tellen. Grens per route = die van de route + 1 MB; de rest (QR, snelkoppelingen,
archieven) 1 MB.

## TOML en tekst-hulpjes (backlog-tools punten 37 en 38)

- **TOML** (`/tools/toml`): TOML naar JSON en terug met een eigen lezer en schrijver
  (`lib/toml.ts`, TOML 1.0: tabellen, `[[arrays van tabellen]]`, inline tabellen, alle soorten
  tekst en getallen). Datums blijven tekst; null kan niet in TOML. Fouten noemen de regel.
- **Numeronym** (`/tools/numeronym`), **Tekst verbergen** (`/tools/obfuscate`) en **Tekens
  bekijken** (`/tools/chars`: per teken de U+-code, UTF-8-bytes en soort, ook onzichtbare
  tekens zoals U+200B), uit `lib/text2.ts`.

## Tekst op foto's (backlog-tools punt 36)

Bij **Afbeeldingen omzetten**: **Tekst erop** zet een watermerk (bijv. "© 2026") op elke
gekozen foto: plaats, lettergrootte in % van de korte zijde en dekking. Wit met een donkere rand,
zodat het op elke achtergrond leesbaar is; de letter is de ingebouwde van Pillow
(`ImageFont.load_default(size)`), dus geen lettertypebestand nodig. Optie `mark`.

## PDF weglakken (backlog-tools punt 42)

Tool **Weglakken** (`/tools/pdf-redact`, Stirling: "Redact"): je typt woorden of zinnen (één per
regel, hooguit 20); de werker (`op_redact`) zoekt ze met pdfium, en elke pagina met een treffer
wordt opnieuw opgebouwd als beeld (150 dpi) met zwarte vakken. Zo is de tekst eronder echt weg,
niet alleen bedekt; de andere pagina's blijven ongewijzigd. Het nieuwe document neemt geen
metadata over. De API kent ook `boxes` ([{page, x, y, w, h}] in delen van de pagina zoals je
die ziet, ook bij gedraaide pagina's). Gescande PDF's zonder tekstlaag: eerst OCR.
Fouten: `pdf_redact_none` (niets gevonden), `pdf_redact_many` (meer dan 500 treffers).

## PDF-metadata wissen (backlog-tools punt 43)

Tool **Metadata wissen** (`/tools/pdf-strip_meta`): de werker (`op_strip_meta`) zet de pagina's in
een nieuw, leeg document. Titel, auteur, programma, datums en XMP staan in /Info en de catalogus,
niet op de pagina's, dus die gaan niet mee; inhoudsopgave en bijlagen ook niet. Controle met
**PDF-info** (`inspect`).

## Bijsnijden met het toetsenbord (backlog-tools punt 48)

Het voorbeeld bij **Vrij** bijsnijden is te focussen (Tab): de pijltjes verschuiven het vak 1%
(met Shift 10%), met Alt maken ze het groter of kleiner. `nudge()` in `convert/CropBox.tsx`.

## Kleuren uit afbeelding: verkleind inlezen (backlog-tools punt 49)

`createImageBitmap(file, { resizeWidth: 200 })` laat de browser de foto meteen klein decoderen,
in plaats van eerst alle pixels van bijv. 48 MP (bijna 200 MB RGBA) en dan te verkleinen. Kent
de browser die optie niet, dan valt hij terug op gewoon inlezen.

## Streepjescode (backlog-tools punt 47)

Tools → Beveiliging → **Streepjescode** maakt een Code 128 (letters, cijfers en leestekens,
ASCII) of een EAN-13 als SVG, helemaal in de browser (`web/src/tools/lib/barcode.ts`, geen
bibliotheek). Code 128 gebruikt set B en schakelt voor reeksen van minstens 4 cijfers naar set C
(twee cijfers per symbool). Bij EAN-13 geef je 12 cijfers en komt het controlecijfer erbij, of 13
en dan wordt het nagekeken. Hoogte, streepdikte en tekst eronder zijn in te stellen; de stille
zone (10 modules) zit er altijd bij. De uitvoer is vergeleken met python-barcode: 50 vaste
teksten en 10 EAN-13's in `barcode.fixture.json` (backlog-tools punt 78). De test leest beide codes
terug; onze code geeft de tekst en is nooit langer. Bij een paar "99" in set C is de code van
python-barcode 0.16 zelf onleesbaar, die teksten staan apart in de test.

## Favicon-pakket (backlog-tools punt 45)

Tools → Omzetten → **Favicon-pakket** maakt van één afbeelding een zip voor een website:
`favicon.ico` (16, 32 en 48 px in één bestand), PNG's van 16, 32, 48, 192 en 512 px,
`apple-touch-icon.png` (180 px, zonder doorzichtigheid, op de gekozen achtergrond),
`maskable-512x512.png` (voor Android: het logo klein in de veilige zone op de achtergrond, zodat een
ronde of druppelvormige uitsnede niets wegknipt),
`site.webmanifest` en `favicon.html` met de regels voor de `<head>` (die staan na het maken ook
in beeld). Een niet-vierkante afbeelding wordt aangevuld (doorzichtig) of in het midden
bijgesneden. Het werk doet de omzetwerker (`favicon()` in `app/convert/work.py`) in een eigen
proces, met dezelfde grenzen als omzetten; route `POST /api/v1/tools/convert/favicon`.

## Collage (backlog-tools punt 46)

Tools → Omzetten → **Collage** zet 2 tot 20 afbeeldingen naast elkaar (zelfde hoogte), onder
elkaar (zelfde breedte) of in een raster (elke afbeelding past in een vierkant vakje, het aantal
kolommen vanzelf of zelf gekozen), met tussenruimte en achtergrondkleur, als JPG of PNG. Van je
computer of uit Bestanden (`?ids=`). Het werk doet de omzetwerker (`collage()` in
`app/convert/work.py`); het geheel blijft onder 40 megapixel. Route
`POST /api/v1/tools/convert/collage`.

## Dubbelzijdig samenvoegen (backlog-tools punt 83)

Een scanner zonder dubbelzijdig scannen geeft twee PDF's: eerst alle voorkanten, dan (de stapel
omgedraaid) alle achterkanten, vaak van achter naar voor. Bij **PDF samenvoegen** met precies twee
PDF's staat **Om en om (dubbelzijdig gescand)**: het resultaat is voorkant 1, achterkant 1,
voorkant 2, ... Standaard worden de achterkanten omgekeerd; vink dat uit als de scanner ze al in
de goede volgorde gaf. Wat over is (meer voorkanten dan achterkanten) komt achteraan. In de werker:
`merge` met `interleave` (`_interleave()` in `app/pdftools/work.py`).

## Animatie (backlog-tools punt 77)

Tools → Omzetten → **Animatie (GIF)** maakt van 2 tot 100 afbeeldingen een bewegende GIF of
WebP, in de volgorde van de lijst (dezelfde lijst met pijltjes als bij Collage). Je kiest de tijd
per beeld (20 ms tot 10 s), de grootte van het vak (50 tot 1000 px; kleinere beelden komen in het
midden op de achtergrondkleur) en of hij blijft herhalen. Het werk doet de omzetwerker
(`animate()` in `app/convert/work.py`); collage en animatie delen in de router `_combine()`
(uploads en ids, volgorde, opslaan naast de eerste). Route `POST /api/v1/tools/convert/animate`.

## Weglakken met vakken (backlog-tools punt 44)

Bij **PDF weglakken** kun je naast zoekwoorden ook vakken tekenen: kies een pagina, sleep met de
muis een vak over het voorbeeld, en het vak komt in de lijst eronder (daar verwijder je het ook).
Het voorbeeld tekent de server met `to_images` (60 dpi, JPG); de vakken gaan als `boxes`
(`{page, x, y, w, h}`, delen van 0 tot 1 van de pagina zoals je ze ziet) naar `redact`. Zoekwoorden
en vakken mogen samen; één van beide is genoeg.

Uit Bestanden gekozen (`?ids=`) kunnen collage en favicon-pakket ook **Opslaan in Bestanden**:
het resultaat komt naast het (eerste) origineel, als `collage.jpg` of `<naam> favicon.zip`
(backlog-tools punt 56).

QR-code en streepjescode kun je ook als **PNG** downloaden (backlog-tools punt 57): de browser
tekent de SVG op een canvas, vier keer zo groot (QR twee keer), zonder vervaging.

Zonder muis: onder het voorbeeld vul je links, boven, breedte en hoogte in (procent van de pagina)
en klik je **Vak toevoegen** (backlog-tools punt 59).

Bij **Pagina's kiezen of herschikken** en **Pagina's weghalen** staan kleine voorbeelden van de pagina's
(bewerking `thumbs`, tot 300 pagina's); klik erop om het nummer achteraan in het bereik te zetten
(backlog-tools punt 60).

Met **Herschikken door te slepen** (bij Pagina's kiezen, PDF tot 300 pagina's) staan alle pagina's
in een genummerde lijst: sleep een pagina naar haar nieuwe plaats, of gebruik de pijltjes (zonder
muis), en het kruisje laat een pagina weg. Het bereik volgt vanzelf, opeenvolgende pagina's als
`a-b` (ook achteruit, `5-3`): `orderToSpec()` in `PageThumbs.tsx`. Zelf in het bereik typen zet
het slepen uit (backlog-tools punt 79).

De voorbeelden blijven in de browser bewaard zolang de pagina openstaat (de laatste 4 bestanden,
per bestand, grootte en wachtwoord): wie met een PDF uit Bestanden van Pagina's kiezen naar
weghalen of draaien gaat, krijgt ze meteen, zonder nieuwe vraag aan de server (backlog-tools
punt 82).

**Logo erop** bij Afbeeldingen omzetten (backlog-tools punt 86): kies een PNG, WebP of JPG
(hooguit 20 MB; een PNG met doorzichtige achtergrond werkt het best), de plaats zoals bij de tekst,
de breedte in procent van de foto en de zichtbaarheid. Voor een reeks foto's gaat hetzelfde logo
mee met elke foto. In de werker `_logo()`, na de tekst en vóór het kader; een logo dat niet te
lezen is geeft `convert_logo`.

**Opnamedatum verschuiven** bij Afbeeldingen omzetten (backlog-tools punt 80): dagen, uren en
minuten, ook negatief, voor een camera die op de verkeerde tijd stond. De werker verschuift
`DateTime`, `DateTimeOriginal` en `DateTimeDigitized` (`_shift_dates()` in
`app/convert/work.py`); een datum die niet te lezen is blijft staan. Met "Alles weg" bij metadata
valt de keuze weg, er is dan geen datum meer.

**Hooguit (KB)** bij Afbeeldingen omzetten (backlog-tools punt 64): voor JPG, WebP en AVIF zoekt de
server de hoogste kwaliteit (tot de gekozen) die onder de grens blijft; past het op kwaliteit 20
nog niet, dan wordt het beeld telkens 80% en opnieuw geprobeerd.

**Kleurcontrast** (Tools → Getallen, backlog-tools punt 70): tekstkleur op achtergrond, met de
verhouding en het oordeel van WCAG 2.2 (AA en AAA, gewone en grote tekst, knoppen en randen). Het
oordeel gebruikt het niet-afgeronde getal.

**Kader** bij Afbeeldingen omzetten (backlog-tools punt 75): een effen rand in procent van de korte
kant (zo oogt een reeks foto's van verschillende grootte gelijk), in een kleur naar keuze.

**Rond (profielfoto)** bij Afbeeldingen omzetten (backlog-tools punt 76): het midden als cirkel,
erbuiten doorzichtig bij PNG, WebP of AVIF (wit bij JPG), met een zachte rand.

## Video monteren

Tools → Omzetten → **Video monteren** (`/tools/video-edit`), of in Bestanden rechtsklik op een
video (mp4, m4v, mov, webm, mkv) of een project (`.fcproj`) → **Video monteren**. Een
video-editor met tijdlijn (knippen, sporen, titels, ondertitels, exporteren naar mp4 en meer)
die helemaal in de browser draait: de server en zijn videokaart doen niets.

- Een **plugin** (`video-edit`, docs/plugins.md): eerst installeren in Beheer → Plugins. De
  server haalt dan de web-build van FilmCraft (github.com/storytold/filmcraft, MIT of Apache-2.0)
  op, een vaste versie met haar sha256 (`api/app/plugins/catalog.py`), en serveert ze onder
  `/editors/video/` met een eigen CSP (`api/app/routers/editors.py`). Een nieuwe versie is een
  bewuste wijziging: versie en sha256 samen. Uit: geen kaart in Tools, geen rechtsklik, geen route.
- De pagina praat met de editor via `postMessage` (`web/src/tools/video/bridge.ts`): wat je
  opent, gaat uit Bestanden naar de editor: tot 512 MB als bericht, groter (tot 4 GB) als
  bestand zoals van je pc (`hostless.injectFile`; de browser houdt een grote Blob op schijf, de
  editor leest video met WebCodecs in stukken); opslaan en exporteren komt in
  Bestanden, naast wat je opende of in je hoofdmap. Het project zelf opslaan maakt een nieuwe
  versie van het `.fcproj`-bestand.
- Nodig: een recente browser op een computer met WebGPU of WebGL2. Op de tv of telefoon is het
  niet zinvol.

## Tekenen

Tools → Omzetten → **Tekenen** (`/tools/vector-edit`), of in Bestanden rechtsklik op een svg,
svgz, eps, ai of `.vectorcraft` → **Tekenen**. Een vector-editor (pen, vormen, tekst, lagen,
tekengebieden; exporteren naar svg, pdf, png en meer) die helemaal in de browser draait.

- Een **plugin** (`vector-edit`): de web-build van VectorCraft (github.com/storytold/vectorcraft,
  MIT of Apache-2.0), een vaste versie met haar sha256, die Beheer → Plugins ophaalt (±69 MB
  download, ±200 MB uitgepakt; niet meer in het image), onder `/editors/vector/`.
- Hij heeft geen berichten zoals de video-editor, maar `window.vectorcraft`: de pagina zet
  `captureDownloads(true)`, zodat opslaan en exporteren in de pagina blijft, en kijkt elke 2
  seconden wat er nieuw of veranderd is (`web/src/tools/vector/kept.ts`). Een naam die al bekend
  is (wat je opende of al eens opsloeg) wordt overschreven met een nieuwe versie; een nieuwe naam
  wordt een nieuw bestand naast wat je opende, of in je hoofdmap.
- De eerste keer laden is groot (±60 MB gecomprimeerd); daarna uit de cache van de browser.

## De andere editors (plugins)

Naast Video monteren en Tekenen zijn er dertien editors uit dezelfde familie (github.com/storytold,
MIT of Apache-2.0), elk een **plugin met download** (docs/plugins.md): eerst installeren in
Beheer → Plugins. Alles draait in de browser; de server serveert alleen de bestanden onder
`/editors/<soort>/` (`api/app/routers/editors.py`). De pagina is één component voor allemaal
(`web/src/tools/craft/`), de lijst staat in `web/src/tools/editors.ts`.

- **Met de bridge** (`?host=parent`, zelfde berichten als Video monteren, met hun eigen voorvoegsel):
  Tekstverwerker (WordCraft: docx, doc, odt, rtf), Rekenblad (GridCraft: xlsx, xls, ods, csv),
  Presentaties (DeckCraft: pptx, ppt) en PDF-editor (PdfCraft). In Bestanden rechtsklik → **Bewerken
  in …**; opslaan geeft een nieuwe versie van dat bestand, exports komen als nieuw bestand ernaast.
- **Los** (geen bridge upstream): Foto bewerken (PhotoCraft), Opmaak (DesignCraft), Effecten
  (EffectCraft), RAW ontwikkelen (LightCraft), Audio monteren (SoundCraft), CAD-tekenen (CADCraft),
  UI-ontwerp (FigCraft), Materialen (MaterialCraft) en Texturen schilderen (TextureCraft). De pagina kijkt mee in het venster van de editor
  (`web/src/tools/craft/hostless.ts`): opent de editor de bestandskiezer, dan kies je tussen je pc en
  Bestanden; biedt hij een download aan (opslaan, exporteren), dan kies je tussen Bestanden (een map naar
  keuze, onder dezelfde naam in dezelfde map een nieuwe versie) en downloaden naar je pc.
- Office (OnlyOffice) blijft de standaard voor docx, xlsx en pptx; de editors zijn een keuze ernaast.

## Alle tools

Elke tool met zijn adres (`/tools/<id>`) en naam, in de volgorde van de app. Een test in de web-app
(`src/tools/docs.test.ts`) controleert dat deze lijst `TOOLS` in `registry.ts` volgt.

| Id | Naam | Groep |
|----|------|-------|
| `image` | Afbeeldingen omzetten | Omzetten |
| `media` | Audio en video omzetten | Omzetten |
| `document` | Documenten omzetten | Omzetten |
| `image-info` | Foto-informatie | Omzetten |
| `favicon` | Favicon-pakket | Omzetten |
| `video-edit` | Video monteren | Omzetten |
| `vector-edit` | Tekenen | Omzetten |
| `doc-edit` | Tekstverwerker | Omzetten |
| `sheet-edit` | Rekenblad | Omzetten |
| `slides-edit` | Presentaties | Omzetten |
| `diagram-edit` | Diagrammen | Omzetten |
| `pdf-edit` | PDF-editor | PDF |
| `photo-edit` | Foto bewerken | Omzetten |
| `layout-edit` | Opmaak | Omzetten |
| `effects-edit` | Effecten | Omzetten |
| `raw-edit` | RAW ontwikkelen | Omzetten |
| `audio-edit` | Audio monteren | Omzetten |
| `cad-edit` | CAD-tekenen | Omzetten |
| `ui-design` | UI-ontwerp | Omzetten |
| `material-edit` | Materialen | Omzetten |
| `texture-paint` | Texturen schilderen | Omzetten |
| `animation` | Animatie (GIF) | Omzetten |
| `collage` | Collage | Omzetten |
| `pdf-merge` | PDF's samenvoegen | PDF |
| `pdf-insert` | Pagina’s invoegen | PDF |
| `pdf-split` | PDF splitsen | PDF |
| `pdf-pages` | Pagina's kiezen of herschikken | PDF |
| `pdf-remove` | Pagina's weghalen | PDF |
| `pdf-rotate` | PDF draaien | PDF |
| `pdf-compress` | PDF kleiner maken | PDF |
| `pdf-images` | Afbeeldingen naar PDF | PDF |
| `pdf-to_images` | PDF naar afbeeldingen | PDF |
| `pdf-numbers` | Paginanummers | PDF |
| `pdf-watermark` | Watermerk | PDF |
| `pdf-unlock` | Wachtwoord eraf | PDF |
| `pdf-text` | Tekst uit PDF | PDF |
| `pdf-ocr` | Tekstherkenning (OCR) | PDF |
| `pdf-crop` | Bijsnijden | PDF |
| `pdf-nup` | Per vel of boekje | PDF |
| `pdf-scale` | Schalen naar A4 | PDF |
| `pdf-blank` | Lege pagina’s weg | PDF |
| `pdf-add_blank` | Lege pagina’s invoegen | PDF |
| `pdf-extract_images` | Afbeeldingen eruit | PDF |
| `pdf-add_image` | Logo of afbeelding erop | PDF |
| `pdf-sign` | Handtekening zetten | PDF |
| `pdf-flatten` | Formulier vastzetten | PDF |
| `pdf-redact` | Weglakken | PDF |
| `pdf-strip_meta` | Metadata wissen | PDF |
| `pdf-protect` | Wachtwoord erop | PDF |
| `pdf-metadata` | Metadata wijzigen | PDF |
| `pdf-repair` | PDF herstellen | PDF |
| `pdf-sanitize` | PDF opschonen | PDF |
| `pdf-remove_annots` | Opmerkingen verwijderen | PDF |
| `pdf-overlay` | PDF's over elkaar | PDF |
| `pdf-single_page` | Eén lange pagina | PDF |
| `pdf-export` | PDF naar Word of Excel | PDF |
| `pdf-recolor` | Kleuren aanpassen | PDF |
| `pdf-scan` | Scan-effect | PDF |
| `pdf-remove_images` | Afbeeldingen verwijderen | PDF |
| `pdf-javascript` | JavaScript tonen | PDF |
| `pdf-bookmarks` | Bladwijzers bewerken | PDF |
| `pdf-attach` | Bijlagen toevoegen | PDF |
| `pdf-attachments` | Bijlagen eruit halen | PDF |
| `pdf-inspect` | PDF-info | PDF |
| `pdf-compare` | PDF’s vergelijken | PDF |
| `translate` | Vertalen | Tekst |
| `ocr-image` | Tekst uit afbeelding | Tekst |
| `base64` | Base64 | Data en formaten |
| `url` | URL coderen | Data en formaten |
| `entities` | HTML-entities | Data en formaten |
| `json` | JSON | Data en formaten |
| `csv` | CSV ↔ JSON | Data en formaten |
| `jwt` | JWT lezen | Beveiliging |
| `regex` | Reguliere expressie | Tekst |
| `case` | Hoofdletters en schrijfwijze | Tekst |
| `lines` | Regels bewerken | Tekst |
| `stats` | Tekst tellen | Tekst |
| `diff` | Tekstverschil | Tekst |
| `lorem` | Lorem ipsum | Tekst |
| `hash` | Hash | Beveiliging |
| `uuid` | UUID en ULID | Beveiliging |
| `password` | Wachtwoord | Beveiliging |
| `qr` | QR-code | Beveiliging |
| `barcode` | Streepjescode | Beveiliging |
| `time` | Tijdstempel | Getallen, tijd en kleur |
| `base` | Talstelsels | Getallen, tijd en kleur |
| `color` | Kleur | Getallen, tijd en kleur |
| `contrast` | Kleurcontrast | Getallen, tijd en kleur |
| `image-colors` | Kleuren uit afbeelding | Getallen, tijd en kleur |
| `subnet` | IPv4-subnet | Netwerk en systeem |
| `chmod` | chmod | Netwerk en systeem |
| `totp` | TOTP-codes | Beveiliging |
| `basicauth` | Basic-auth | Beveiliging |
| `bits` | Tekst als bits | Data en formaten |
| `yaml` | JSON naar YAML | Data en formaten |
| `toml` | TOML | Data en formaten |
| `markdown` | Markdown naar HTML | Data en formaten |
| `xml` | XML | Data en formaten |
| `mime` | MIME-types | Data en formaten |
| `nato` | NATO-alfabet | Tekst |
| `numeronym` | Numeronym | Tekst |
| `obfuscate` | Tekst verbergen | Tekst |
| `chars` | Tekens bekijken | Tekst |
| `calc` | Rekenmachine | Getallen, tijd en kleur |
| `units` | Eenheden omrekenen | Getallen, tijd en kleur |
| `dates` | Datums | Getallen, tijd en kleur |
| `cron` | Cron | Getallen, tijd en kleur |
| `roman` | Romeinse cijfers | Getallen, tijd en kleur |
| `docker` | docker run naar compose | Netwerk en systeem |
| `ipv6` | IPv6 | Netwerk en systeem |
| `mac` | MAC-adressen | Netwerk en systeem |
| `http` | HTTP-statuscodes | Netwerk en systeem |
| `jsondiff` | JSON vergelijken | Data en formaten |
| `sql` | SQL opmaken | Data en formaten |
| `useragent` | User-agent lezen | Netwerk en systeem |
| `keycode` | Toetscodes | Netwerk en systeem |
| `pwstrength` | Wachtwoordsterkte | Beveiliging |
| `percent` | Percentage | Getallen, tijd en kleur |
| `iban` | IBAN controleren | Getallen, tijd en kleur |
| `lists` | Lijsten vergelijken | Tekst |
| `bcrypt` | Bcrypt | Beveiliging |
| `encrypt` | Tekst versleutelen | Beveiliging |
| `rsa` | RSA-sleutelpaar | Beveiliging |
| `bip39` | BIP39-geheugenzin | Beveiliging |
| `data-convert` | Dataformaten omzetten | Data en formaten |
| `base64-file` | Base64 en bestanden | Data en formaten |
| `list-convert` | Lijst omzetten | Tekst |
| `url-parse` | URL ontleden | Netwerk en systeem |
| `device` | Apparaatinfo | Netwerk en systeem |
| `meta-tags` | Metatags maken | Netwerk en systeem |
| `svg-placeholder` | SVG-placeholder | Getallen, tijd en kleur |
| `camera` | Camera-opname | Omzetten |
| `git` | Git-spiekbrief | Netwerk en systeem |
| `regex-cheat` | Regex-spiekbrief | Tekst |
| `random-port` | Willekeurige poort | Netwerk en systeem |
| `email-normalize` | E-mail gelijkmaken | Tekst |
| `ipv4-convert` | IPv4 omzetten | Netwerk en systeem |
| `ipv4-range` | IPv4-bereik naar CIDR | Netwerk en systeem |
| `eta` | Resterende tijd (ETA) | Getallen, tijd en kleur |
| `stopwatch` | Stopwatch | Getallen, tijd en kleur |
| `emoji` | Emoji zoeken | Tekst |
| `ascii-art` | ASCII-art | Tekst |
| `phone` | Telefoonnummer | Getallen, tijd en kleur |
| `html-editor` | HTML-editor | Tekst |
| `benchmark` | Benchmark vergelijken | Getallen, tijd en kleur |
| `vcard-csv` | Contacten naar CSV | Omzetten |
| `raster-svg` | Foto naar SVG | Omzetten |
| `ebook` | E-books en documenten | Omzetten |
