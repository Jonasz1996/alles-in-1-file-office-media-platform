# Tools (/tools)

Een tab **Tools** in de balk bovenaan, voor iedereen die is ingelogd (ook een gast). Doel: de
functies van IT-Tools, Stirling PDF en LibreTranslate zelf in het platform, zodat die containers
weg kunnen. Alles is zelf gebouwd, zonder extra bibliotheken.

## Deel 1: hulpjes in de browser en snelkoppelingen

Alles draait in de browser: wat je invult, gaat niet naar de server. Uitzondering: de QR-code
(de server maakt de SVG met `segno`, dat er al was voor 2FA).

| Groep | Tools |
|-------|-------|
| Tekst | regex, schrijfwijze (camelCase, slug, …), regels bewerken, tekst tellen, tekstverschil, lorem ipsum |
| Data en formaten | Base64 (ook bestanden), URL coderen en in stukken, HTML-entities, JSON, CSV ↔ JSON |
| Beveiliging | JWT lezen, hashes (MD5, SHA-1, SHA-256, SHA-512, HMAC), UUID v4/v7 en ULID, wachtwoord, QR-code (ook wifi) |
| Getallen, tijd en kleur | tijdstempel, talstelsels, kleur (hex/rgb/hsl en contrast), rekenmachine, eenheden, datums (verschil, werkdagen, weeknummer), cron, Romeinse cijfers |
| Netwerk en systeem | IPv4-subnet, chmod, docker run → compose, IPv6 (kort/lang, soort, ULA-prefix), MAC-adressen, HTTP-statuscodes |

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

Twaalf bewerkingen in de groep **PDF** op /tools: samenvoegen (ook met afbeeldingen ertussen),
splitsen (per pagina, per aantal, per bereik), pagina's kiezen of herschikken, pagina's weghalen,
draaien, kleiner maken, afbeeldingen naar PDF (A4, Letter of zo groot als de foto), PDF naar
afbeeldingen (PNG/JPG), paginanummers, watermerk, wachtwoord eraf en de tekst eruit.

- Bronnen: van je computer (uploaden) of uit Bestanden: kies PDF's of foto's en dan
  **PDF-tools…** in het actiemenu (`/tools/pdf-…?ids=`).
- Resultaat: downloaden, of (met bestanden uit Bestanden) **Opslaan in Bestanden**: naast het
  eerste bestand, met de bewerking in de naam ("rapport (gedraaid).pdf"); het origineel blijft.
- Het werk doet `api/app/pdftools/work.py` in een eigen proces (geheugen hooguit 2 GB, 10 min),
  met alleen pypdfium2 en Pillow die er al waren. Hooguit 2 tegelijk (anders 429), samen 500 MB.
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

- **Uitpakken** (op één zip, tar, tar.gz, tgz, tar.bz2 of tar.xz): in een nieuwe map naast het
  archief, met de naam van het archief ("vakantie.zip" → map "vakantie"; bestaat die al, dan
  "vakantie (1)"). Alleen gewone bestanden en mappen; links en paden met ".." vallen weg.
  Hooguit 10.000 items en 20 GB uitgepakt (en het quotum); een zip met een wachtwoord of een
  kapot archief geeft een melding.
- **Inpakken als zip** (op een selectie, naast **Downloaden als zip**): een zip-bestand in
  Bestanden, naast het eerste gekozen item. Tekst en documenten worden gecomprimeerd; foto's,
  video en andere archieven gaan er zo in. De API kan ook tar.gz.

Het lezen gebeurt met zipfile en tarfile uit Python (geen extra bibliotheek), naar eigen
tijdelijke namen: een naam uit het archief komt nooit op de schijf van de server. 7z is (nog)
niet mogelijk zonder extra bibliotheek.

API (`api/app/routers/archive_tools.py`): `POST /api/v1/tools/archive/extract {id}`,
`POST /api/v1/tools/archive/pack {ids, name, format: zip|tar.gz}`.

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

Beheer en problemen: [runbooks/tools.md](runbooks/tools.md).
