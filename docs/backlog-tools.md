# Backlog: Tools-tab en losse containers vervangen

Het deel van de thread "Tools-tab in het platform bouwen" bij de hoofdbacklog in `BACKLOG.md`
(PR #41, thread "Backlog zelfstandig afwerken"). Punt 1 (Authentik) en de gezondheid/metrics voor
ClusterForge (punt 4 daar) liggen hier. Elk punt is een eigen PR met groene CI.

Gestapeld op #40 (en die op #39 … #20). Volgorde = volgorde van werken.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 1 | Inloggen via Authentik (OIDC, naast de eigen accounts; koppelen op e-mail, instellen in /beheer) | SSO | #46 | klaar, wacht op CI |
| 2 | Gezondheid met details voor ClusterForge/Zabbix: `/health/details` (JSON) en `/metrics` (Prometheus-tekst), met een token (= punt 4 van BACKLOG.md) | integratie | #50 | klaar, wacht op CI |
| 3 | Audio en video omzetten op /tools (via de mediaworker; mp3, m4a, opus, mp4) | feature | | later: vraagt een nieuwe opdracht in de mediaworker |
| 4 | PDF's vergelijken (tekst van twee PDF's naast elkaar, met de verschillen) | feature | #58 | klaar, wacht op CI |
| 5 | PDF-info: metadata, pagina's, maten, lettertypen, of er formulieren/handtekeningen zijn | feature | #54 | klaar, wacht op CI |
| 6 | Bestanden slepen en plakken op elke tool-pagina (nu alleen een knop) | UX | #60 | klaar, wacht op CI |
| 7 | Favoriete en recent gebruikte tools bovenaan /tools | UX | #66 | klaar, wacht op CI |
| 8 | Zware tools per gebruiker begrenzen (nu alleen 2 tegelijk voor de hele server) | security | #73 | klaar, wacht op CI: 1 per gebruiker, 2 op de server |
| 9 | Opruimen van achtergebleven tijdelijke mappen van de tools (bij het starten wiste elke node de gedeelde map helemaal; in het cluster nu alleen wat ouder is dan 6 uur, plus elk uur) | robuustheid | #70 | klaar, wacht op CI |
| 10 | e2e-rooktest: elke tool op /tools opent zonder fout (Playwright) | tests | #74 | klaar, wacht op CI |
| 11 | Handleiding voor gebruikers: "Tools" (docs/handleiding/tools.md) | docs | #75 | klaar, wacht op CI |
| 12 | Eigen vertaalmotor (OPUS-MT in analyse), zodat LibreTranslate weg kan | feature | | geblokkeerd (zie onder) |

### Ronde 2 (30-11, toen 1-11 klaar waren; 3 en 12 wachten op Jonas)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 13 | PDF naar afbeeldingen (elke pagina als PNG of JPG, in een zip) | feature | (#21) | bestond al: "PDF naar afbeeldingen" |
| 14 | Handtekening zetten: tekenen of een afbeelding, op een plek op de pagina | feature | #77 | klaar, wacht op CI |
| 15 | Tekst uit een afbeelding (OCR via de mediaworker, zoals bij PDF) | feature | #78 | klaar, wacht op CI |
| 16 | Pagina's van een andere PDF invoegen op een gekozen plek | feature | #79 | klaar, wacht op CI |
| 17 | Nog hulpjes uit IT-Tools: JSON vergelijken, SQL opmaken, user-agent lezen, toetscodes | feature | #80 | klaar, wacht op CI |
| 18 | Tellers in /metrics: tool-bewerkingen per soort, en hoe vaak "te druk" | integratie | #82 | klaar, wacht op CI |
| 19 | SSO-logins in het beveiligingslog (na #46 en #71 van de Backlog-thread) | security | -ronde15 | klaar: `sso_login` bij web en app, mislukte SSO als `login_failed` met de foutcode |
| 20 | De tools-API in de OpenAPI nalopen (tags, beschrijvingen) voor de eigen clientgenerator | docs | #83 | klaar, wacht op CI |
| 21 | e2e: PDF samenvoegen echt via de pagina, met opslaan in Bestanden | tests | #84 | klaar, wacht op CI |
| 22 | Documenten vertalen (.docx/.odt via office naar tekst en terug) | feature | | later |

### Ronde 3 (30-11 19:00, toen ronde 2 klaar was op 19 en 22 na)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 23 | QR-code lezen uit een afbeelding of met de camera | feature | | niet gebouwd: de browser kan het alleen op Android en macOS (BarcodeDetector), een eigen QR-lezer is te groot |
| 24 | Rekenhulpjes uit IT-Tools: wachtwoordsterkte, percentage, IBAN controleren, lijsten vergelijken | feature | #86 | klaar, wacht op CI |
| 25 | Markdown naar HTML, met voorbeeld (eigen kleine omzetter) | feature | #87 | klaar, wacht op CI |
| 26 | Afbeelding bijsnijden (bij Afbeeldingen omzetten): vrij vak of verhouding | feature | #93 | klaar, wacht op CI |
| 27 | Foto-informatie: EXIF en GPS bekijken (via de server, Pillow) | feature | #92 | klaar, wacht op CI |
| 28 | Kleuren uit een afbeelding (palet), in de browser | feature | #94 | klaar, wacht op CI |
| 29 | Tekstverschil ook per woord | UX | #90 | klaar, wacht op CI |
| 30 | In Bestanden: "Tekst herkennen" bij een afbeelding (opent /tools/ocr-image) | UX | #88 | klaar, wacht op CI |
| 31 | `docs/tools-containers.md` bijwerken met ronde 2 en 3 | docs | #91 | klaar, wacht op CI |
| 32 | Sneltoets `/` om op /tools te zoeken | UX | #89 | klaar, wacht op CI |

### Ronde 4 (30-11 21:00, toen ronde 3 klaar was op 19 en 23 na)

Wat Stirling PDF en IT-Tools nog hebben en hier ontbreekt, plus wat onderweg opviel.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 33 | Foto's bewerken bij Afbeeldingen omzetten: zwart-wit, helderheid, contrast, scherpte | feature | #95 | klaar, wacht op CI |
| 34 | Exact formaat (breedte x hoogte): passend bijsnijden of opvullen | feature | #96 | klaar, wacht op CI |
| 35 | Afbeeldingen naar één PDF (een pagina per foto, uit Bestanden of de computer) | feature | | bestond al: tool "Afbeeldingen naar PDF" (#21), ook via Bestanden → PDF-tools |
| 36 | Tekst-watermerk op foto's (zoals bij PDF), met de ingebouwde letter van Pillow | feature | #116 | klaar, wacht op CI |
| 37 | TOML naar JSON en terug (eigen kleine lezer en schrijver) | feature | #111 | klaar, wacht op CI (samen met 38 in één PR: dezelfde vertaalbestanden) |
| 38 | Tekst: numeronym, tekst verbergen (obfuscate) en Unicode-tekens bekijken | feature | #111 | klaar, wacht op CI (samen met 37) |
| 39 | In Bestanden: "Foto-informatie" bij een afbeelding (opent /tools/image-info) | UX | #97 | klaar, wacht op CI |
| 40 | Zoeken op /tools verdraagt een tikfout ("hiec" vindt HEIC) | UX | #98 | klaar, wacht op CI |
| 41 | Controle: elke tools-route heeft een groottegrens en een test die te groot weigert | security | #110 | klaar, wacht op CI: de grenzen in de routes kwamen pas ná het hele upload (multipart); nu een middleware vooraf |
| 42 | PDF weglakken: vakken zwart maken en de tekst eronder echt weghalen | feature | #118 | klaar, wacht op CI: zoekwoorden in het scherm; vakken (`boxes`) alleen via de API |

### Ronde 5 (30-11 avond, toen ronde 4 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 43 | PDF-metadata wissen (titel, auteur, programma), voor je een PDF deelt | feature/privacy | #119 | klaar, wacht op CI |
| 44 | Weglakken: vakken tekenen op een paginavoorbeeld (nu alleen zoekwoorden) | UX | #131 | klaar: voorbeeld via `to_images` (60 dpi), vakken per pagina, lijst om te verwijderen; met e2e |
| 45 | Favicon-pakket: één afbeelding naar alle maten (ico, 16 tot 512 px) als zip, met de HTML-regels | feature | #126 | klaar: `POST /api/v1/tools/convert/favicon`, in de omzetwerker (Pillow), met e2e |
| 46 | Afbeeldingen naast of onder elkaar plakken (eenvoudige collage) | feature | #128 | klaar: naast elkaar, onder elkaar of raster; `POST /api/v1/tools/convert/collage`, met e2e |
| 47 | Barcode maken (Code 128 en EAN-13) als SVG, eigen code | feature | #124 | klaar: `lib/barcode.ts`, vergeleken met python-barcode; alles in de browser |
| 48 | Bijsnijden ook met het toetsenbord (pijltjes verschuiven het vak) | toegankelijkheid | #120 | klaar, wacht op CI |
| 49 | Kleuren uit afbeelding: grote foto's verkleind inlezen (sneller, minder geheugen) | performance | #121 | klaar, wacht op CI |
| 50 | e2e: omzetten uit Bestanden en opslaan naast het origineel | tests | #129 | klaar: `test_omzetten_uit_bestanden` (kopie naast het origineel en vervangen als versie, GPS weg) |
| 51 | Snelkoppelingen: ook in de browser alleen http(s), links met noopener | security | #122 | klaar: de server controleerde al bij lezen en schrijven en de links hadden al noopener; nu ook een filter in de browser (samen met 52) |
| 52 | `docs/tools-api.md`: alle tools-routes op één plek (invoer, grenzen, foutcodes) | docs | #122 | klaar, wacht op CI |

### Ronde 6 (30-11 avond, toen ronde 5 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 53 | Robuustheid: opties van het verkeerde type (tekst waar een getal hoort, lijst waar een object hoort) geven 422, nooit 500, bij omzetten, favicon, collage en PDF | security/tests | #134 | klaar: `tests/tools/test_opts_types.py`; vond één fout (PDF `spec` als getal liet de werker vallen, gemeld als kapotte PDF); de werkers vangen nu ook AttributeError en OverflowError als invalid_input |
| 54 | `/metrics`: hoe lang tools duren (`platform_tools_seconds{kind}`), naast het aantal | performance | #136 | klaar: histogram per soort (0,5 s tot 600 s), in `ToolSlots.hold`; runbook gezondheid bijgewerkt |
| 55 | Bestanden: "Collage…" bij meerdere afbeeldingen en "Favicon-pakket…" bij één | UX | #137 | klaar: twee acties in de groep Omzetten |
| 56 | Collage en favicon: ook "Opslaan in Bestanden" naast het origineel | feature | #146 | klaar: `save` op beide routes (alleen met bestanden uit Bestanden), knop in beide tools |
| 57 | QR-code en streepjescode ook als PNG downloaden (voor Word of een etiketprinter) | feature | #147 | klaar: `lib/svgpng.ts` (canvas in de browser), met e2e |
| 58 | Collage: volgorde wijzigen en een afbeelding weghalen | UX | #148 | klaar: lijst met pijltjes en weghalen, ook gemengd (computer en Bestanden) via `opts.order`; e2e uitgebreid |
| 59 | Weglakvakken ook zonder muis (vak met getallen toevoegen) | toegankelijkheid | #149 | klaar: vier getallen en "Vak toevoegen", met e2e |
| 60 | PDF "Pagina's kiezen of herschikken": kleine voorbeelden per pagina | UX | #150 | klaar: nieuwe JSON-bewerking `thumbs` (tot 300 pagina's), klikken zet het nummer in het bereik; ook bij weghalen; met e2e |
| 61 | e2e: streepjescode (Code 128 in beeld, EAN-13 met fout controlecijfer) | tests | #151 | klaar: `test_streepjescode` |
| 62 | Docs: welke losse container (IT-Tools, Stirling PDF, LibreTranslate) is nu vervangen en wat nog niet | docs | (nog geen PR) | klaar: `docs/tools-containers.md` bijgewerkt (stand 30/11 laat, tabel per container) |

### Ronde 7 (30-11 laat, toen ronde 6 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 63 | PDF-pagina's tekenen met een pixelgrens: een extreem grote of smalle pagina wordt kleiner getekend in plaats van de werker te laten vallen | security/robuustheid | #153 | klaar: `_render` met 60 MP en 20.000 px als grens voor to_images, compress, blank, redact en thumbs; de paginamaat blijft gelijk |
| 64 | Omzetten: doelgrootte ("hooguit 500 KB"), de kwaliteit zoekt zichzelf | feature | #156 | klaar: `target_kb` (jpg, webp, avif): halveren tussen kwaliteit 20 en de gekozen, zo nodig het beeld kleiner |
| 65 | Hoeveel zware tools tegelijk: instelbaar in `.env` (`TOOLS_SLOTS_TOTAL`, `TOOLS_SLOTS_PER_USER`) | performance | #154 | klaar: `PLATFORM_TOOLS_SLOTS_*` in de app, doorgegeven in `infra/single/compose.yaml` (standaard 2 en 1) |
| 66 | `/metrics`: geweigerd (429) per soort | observability | #155 | klaar: `platform_tools_refused_by_kind_total{kind}`, naast het totaal |
| 67 | PDF draaien per pagina: op een voorbeeld klikken draait die pagina | UX | #159 | klaar: `rotate` kent `pages` ({nr: hoek}); klikken draait een kwartslag; met e2e |
| 68 | e2e: collage en favicon opslaan uit Bestanden | tests | #158 | klaar: `test_collage_en_favicon_opslaan_uit_bestanden` |
| 69 | Omzetten: kleine voorbeelden van de gekozen afbeeldingen in de lijst | UX | #160 | klaar: van je computer een object-URL, uit Bestanden de bestaande thumbnail (usePreviews) |
| 70 | Kleurcontrast: twee kleuren met het oordeel van WCAG (AA, AAA, grote tekst) | feature | #157 | klaar: tool Kleurcontrast; het oordeel op het niet-afgeronde getal (#777 op wit is 4,48: geen AA) |
| 71 | Handleiding: de tools van ronde 5 tot 7 erin, met waar je ze vindt | docs | #162 | klaar: groepen bijgewerkt en een stuk "Handig om te weten" |
| 72 | Collage en favicon: HEIC-foto's uit de iPhone (test met een echte HEIC als pillow-heif er is) | tests | #161 | klaar: `test_heic_in_favicon_en_collage` (werkte al; nu vastgelegd) |

### Ronde 8 (30-11 nacht, toen ronde 7 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 73 | Resultaten van de tools (PDF, SVG, zip, afbeelding) met `Content-Security-Policy: sandbox`, zoals downloads uit Bestanden | security | #163 | klaar: in `app/bodylimit.py` voor alles onder /api/v1/tools/ dat geen JSON is |
| 74 | Docs-test: elke route onder /api/v1/tools staat in `docs/tools-api.md` | tests/docs | #164 | klaar: `tests/test_docs_tools_api.py` (uit de OpenAPI van de app) |
| 75 | Foto's: rand of kader (kleur, dikte) | feature | #165 | klaar: `border {size %, color}` na de tekst erop, ook bij grijs en CMYK |
| 76 | Foto's: rond bijsnijden voor een profielfoto (doorzichtige PNG) | feature | #166 | klaar: `round: true` na bewerken; zachte rand (4x getekend); bij JPG witte hoeken |
| 77 | GIF-animatie van meerdere afbeeldingen (snelheid, herhalen) | feature | #167 | klaar: tool Animatie (GIF of WebP, 2 tot 100 beelden); `POST /api/v1/tools/convert/animate`, deelt met collage de lijst en `_combine()`; met e2e |
| 78 | Streepjescode: vaste lijst van 50 teksten vergeleken met python-barcode (vastgelegd in een fixture) | tests | #168 | klaar: `barcode.fixture.test.ts` leest beide codes terug met een eigen decoder; onze code is nooit langer. Vond: een tekst die met 5+ cijfers begint (12345A) kostte één teken te veel (nu meteen set C), en python-barcode 0.16 maakt zelf van een paar "99" een onleesbare code. Opnieuw maken: `web/scripts/barcode-fixture.py` |
| 79 | PDF: pagina's herschikken door de voorbeelden te slepen | UX | #169 | klaar: knop Herschikken door te slepen bij Pagina's kiezen; slepen, pijltjes (toetsenbord) en weglaten; het bereik volgt (`orderToSpec`); met e2e |
| 80 | Foto's: EXIF-datum verschuiven (camera stond op de verkeerde tijd) | feature | #170 | klaar: `shift_date` (minuten) in de omzetwerker; in de tool dagen, uren en minuten; met e2e. Ook de opties `target_kb`, `round`, `border` en `shift_date` zitten nu in de typetest |
| 81 | e2e: kleurcontrast en QR-code als PNG | tests | #171 | klaar: `test_kleurcontrast` (#777 op wit, omwisselen, ongeldige kleur) en `test_qr_als_png` (twee keer de SVG, stille zone, zoekvakjes) |
| 82 | Paginavoorbeelden onthouden per bestand zolang de pagina openstaat (niet opnieuw vragen na wisselen van tool) | performance | #172 | klaar: cache in `PageThumbs.tsx` (4 bestanden, sleutel bestand + grootte + wachtwoord); e2e telt één vraag over drie tools |

### Ronde 9 (30-11 nacht, toen ronde 8 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 83 | PDF: dubbelzijdig scannen samenvoegen (voorkanten en achterkanten om en om, achterkanten omgekeerd) | feature | #173 | klaar: `merge` met `interleave` en `reverse`; vinkje bij PDF samenvoegen met precies twee PDF's; met e2e |
| 84 | Animatie en collage: grens op het totaal aantal pixels van alle beelden samen (geheugen van de werker) | security/performance | #174 | klaar: animatie hooguit 40 megapixel samen (`ANIMATE_MAX_PIXELS`, anders `convert_too_big`), en elk RGBA-beeld valt weg zodra het op zijn vel staat; collage had al `COLLAGE_MAX_PIXELS` op het resultaat |
| 85 | Typetest ook voor de opties van collage, animatie en favicon | tests | #175 | klaar: ook animatie, `order`, PDF `merge` (om en om), `thumbs` en `password`. Vond: een wachtwoord dat geen tekst is liet de PDF-werker vallen (gemeld als kapotte PDF); `info`, `inspect` en `thumbs` vingen typefouten niet op. Nu `invalid_input` |
| 86 | Foto's: een logo (afbeelding) als watermerk, zoals de tekst erop (plaats, grootte, doorzichtig) | feature | #182 | klaar: veld `logo` bij convert/image met `opts.logo`; in de tool een knop Logo erop zetten met plaats, breedte en zichtbaarheid; met e2e (eerst stond hier slug, dat bestond al) |
| 87 | Tool URL coderen: het adres in stukken robuust maken, met gebruiker, wachtwoord en origin | bug/UX | #176 | klaar: de stukken bestonden al, maar een kapotte %-code in het pad (`/%E0`) liet de tool vallen (`decodeURIComponent` gooit); nu `safeDecode`. Gebruiker, wachtwoord (met waarschuwing) en origin erbij; met e2e |
| 88 | PDF-bereik: `even` en `oneven` (bijvoorbeeld alleen de oneven pagina's draaien) | feature | #177 | klaar: in `parse_spec` (ook `odd`), voor elke bewerking met een bereik; de uitleg van het bereik blijft nu staan als het aantal pagina's bekend is (dat stond er dubbel) |
| 89 | Metrics: mislukte zware tools per soort en foutcode (`platform_tools_errors_total`) voor Zabbix | feature/ClusterForge | #178 | klaar: geteld in `run_worker` (foutcode uit het antwoord, `crash`, `timeout`), de soort komt via een contextvar uit `hold()`; runbook gezondheid bijgewerkt |
| 90 | Tools zoeken vindt ook de naam in de andere taal (Engels of Nederlands) | UX | #179 | klaar: bij de eerste zoekopdracht laadt `loadAreaIn()` de namen en omschrijvingen in de andere taal (een eigen chunk, niet in de hoofdbundel); met e2e |
| 91 | docs/tools-api.md: voorbeelden met curl voor PDF samenvoegen, afbeelding omzetten en collage | docs | #180 | klaar: inloggen (token), samenvoegen, omzetten, collage, en ids uit Bestanden; `test_de_curl_voorbeelden_kloppen` controleert de routes en de JSON van de opts |
| 92 | PDF: lege pagina's invoegen (na pagina n, of na elke pagina, voor notities of dubbelzijdig printen) | feature | #181 | klaar: bewerking `add_blank` (spec, count), tool Lege pagina's invoegen; even groot als de pagina ervoor; met e2e (eerst stond hier ULID, dat bestond al) |

### Ronde 10 (30-11 nacht, toen ronde 9 klaar was)

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 93 | Collage en animatie: kleine voorbeelden in de lijst | UX | #186 | klaar: `ImageList` toont `LocalThumb` (nu in `tools/parts.tsx`) of de thumbnail uit Bestanden; e2e `test_collage` kijkt het na |
| 94 | PDF splitsen per bladwijzer | feature | #186 | klaar: `split` met `mode: "bookmarks"` en `level` (1 tot 3), `bookmark_groups()`; titels veilig in de naam (`_title`), pagina's vóór de eerste bladwijzer een eigen deel; fout `pdf_no_bookmarks` |
| 95 | Foto's: sepia en kleuren omkeren | feature | #186 | klaar: `sepia` en `invert` na zwart-wit in `_adjust()`, de doorzichtigheid blijft; twee vinkjes bij Afbeeldingen omzetten |
| 96 | Omzetten: eigen voorinstellingen bewaren | UX | #186 | klaar: `convert/presets.ts` (localStorage, hooguit 12, alleen bekende opties bij het lezen), knop met kruisje bij de snelkeuzes; vitest en e2e `test_eigen_voorinstelling` |
| 97 | PDF-voorbeelden in stukken laden (de eerste meteen) | performance | #186 | klaar: `thumbs` kent `start` en `count`; `PageThumbs` vraagt eerst 12 (`FIRST`), dan de rest in één tweede vraag (twee keer uploaden in plaats van vele); e2e `test_paginavoorbeelden_in_stukken` |
| 98 | docs/tools.md: inhoudsopgave, met test | docs | #186 | klaar: `## Inhoud` bovenaan, `tests/test_docs_tools_toc.py` vergelijkt met de koppen en maakt hem opnieuw (`python -m tests.test_docs_tools_toc`) |
| 99 | /metrics: de grenzen van de zware tools als gauge | ClusterForge | #186 | klaar: `platform_tools_slots_total` en `platform_tools_slots_per_user` naast `platform_tools_running`; runbook gezondheid |
| 100 | e2e: animatie en collage opslaan in Bestanden | tests | #186 | klaar: `test_collage_animatie_en_favicon_opslaan_uit_bestanden` (naam, mime en grootte van animatie.gif) |
| 101 | Downloadnamen op één plek veilig maken (aanhalingstekens, backslash, stuurtekens, lange namen) | security | #183 | klaar: `app/disposition.py` (`attachment()`), gebruikt door PDF, omzetten, favicon, collage, animatie, vertalen en archief; `tests/test_disposition.py` |
| 102 | Elke tool heeft een kop en alle invoer een label (e2e loopt alle tools af) | toegankelijkheid | #186 | klaar: `test_elke_tool_heeft_een_kop_en_labels` (één h1 per tool, elk invoerveld een naam); alle tools waren al in orde, de test bewaakt het |

## Wat Jonas zelf moet doen (gebundeld)

- **Mergen** in deze volgorde: #20 → #21 → #22 → #23 → #32 → #34 → #35 → #39 → #40 → de PR's
  van deze backlog.
- **Authentik (punt 1):** in Authentik een OAuth2/OpenID-provider en applicatie maken; de
  redirect-URI staat in /beheer → Inloggen via Authentik. Client-ID en -geheim daar invullen.
- **GitHub Actions:** de rij is lang (30-11 avond: 75 runs wachten, een run doet er uren over),
  omdat alle threads tegelijk pushen. Niets kapot; de PR's worden groen zodra hun beurt komt.
- **Audio en video omzetten (punt 3):** vraagt een nieuwe opdracht in de mediaworker (een
  nieuwe versie van de worker uitrollen). Wil je dat? Dan bouw ik het.
- **Vertaalmotor (punt 12):** huggingface.co toestaan in de cloudomgeving van deze threads (de
  modellen ophalen en de omzetting controleren), en kiezen of analyse in het cluster aan mag.
- **Containers weghalen:** IT-Tools en Stirling PDF, als `docs/tools-containers.md` voor jou
  klopt (na de merge van #39 en #40).

### Ronde 11 (30-11 nacht, toen ronde 10 klaar was)

Op branch `-ronde11`, één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 103 | Diep geneste `opts`-JSON gaf 500 (RecursionError in `json.loads`): netjes 422, op één plek | bug/security | #188 | klaar: `app/toolopts.py` (`parse_opts`, hooguit 20 diep), gebruikt door PDF, omzetten, favicon, collage en animatie; `tests/tools/test_toolopts.py` (ook per route) |
| 104 | Foto's: vervagen en pixeleren (privacy: gezichten, kentekens) | feature | #188 | klaar: `blur` en `pixelate` in % van de korte kant (`_blur()` na de kleuren), twee velden bij Afbeeldingen omzetten; `test_vervagen_en_pixeleren` |
| 105 | Foto's: tekst als herhaald watermerk over de hele foto | feature | #188 | klaar: `mark.position: "tile"`, één gedraaide stempel geplakt in een raster (`_tile`, hooguit 40 per richting, geen laag groter dan de foto); keuze bij Plaats; twee tests |
| 106 | Animatie: heen en terug (boomerang) en omgekeerd | feature | #188 | klaar: `direction` (forward, reverse, bounce: 1 2 3 2, zonder de eerste en laatste dubbel); keuze Volgorde afspelen; test |
| 107 | /metrics: duur per PDF-bewerking (label `op`) | ClusterForge | #188 | klaar: `platform_tools_pdf_op_seconds{op}` (summary: som en aantal), via `SLOTS.hold(..., op)`; runbook gezondheid |
| 108 | PDF-bereik: fuzztest van `parse_spec` (rare invoer geeft ValueError, nooit iets anders) | tests | #188 | klaar: `test_bereik_fuzz` (20.000 willekeurige bereiken). Vond: `r,r,r,...` of `1-2000,1-2000,...` vulde eerst het geheugen (honderden miljoenen getallen) voor de grens van MAX_PAGES; nu stopt `parse_spec` na elk stuk |
| 109 | docs/tools-api.md: elke PDF-bewerking met haar opties in een tabel, met test | docs | #188 | klaar: tabel in docs/tools-api.md (bewerking, wat, opties), `test_elke_pdf_bewerking_staat_in_de_tabel` volgt `OPS` |
| 110 | e2e: PDF splitsen per bladwijzer in de browser | tests | #188 | klaar: `test_splitsen_per_bladwijzer` (zip met "01 Inleiding" en "02 Slot"). Vond: de download gaf soms 429 omdat ons eigen voorwerk (aantal pagina's) de plek nog had; zie 113 |
| 111 | e2e: vervagen en herhaald watermerk | tests | #188 | klaar: `test_vervagen_en_herhaald_watermerk` (tekst in alle vier de kwarten) |
| 112 | Handleiding bijwerken voor ronde 11 | docs | #188 | klaar: vervagen, herhaald watermerk en animatie heen en terug in "Handig om te weten" |
| 113 | Opnieuw proberen bij 429 deed niets: `api.rawRequest` gooit bij 429 een fout, de lussen keken naar `res.status` | bug | #188 | klaar: `whenFree()` in `web/src/tools/busy.ts` (met test), gebruikt door downloaden, aantal pagina's, paginavoorbeelden en het weglakvoorbeeld. Vond de e2e-test van 110: de download gaf soms "Even te druk" |

### Ronde 12 (30-11 nacht, toen ronde 11 klaar was)

Op branch `-ronde12`, één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 114 | Ook omzetten, collage, animatie, favicon, foto-informatie en OCR wachten even bij 429 | UX | #190 | klaar: `whenFree()` ook rond omzetten, collage, animatie, favicon, foto-informatie en OCR |
| 115 | Foto's: één kleur doorzichtig maken (witte achtergrond weg), met marge | feature | #190 | klaar: `transparent {color, tolerance}` (`_transparent`, na de kleuren); keuze met kleur en marge bij Afbeeldingen omzetten, met een tip bij JPG; test |
| 116 | Foto's: automatisch verbeteren (contrast en kleurzweem) | feature | #190 | klaar: `auto` (Pillow autocontrast per kanaal, 1% eraf), vinkje Automatisch verbeteren; test |
| 117 | PDF kleiner maken: ook in grijstinten (nog kleiner, voor scans) | feature | #190 | klaar: `gray` bij `compress` (pagina's als grijs JPEG), vinkje bij PDF kleiner maken; test (kleiner dan in kleur) |
| 118 | /metrics: vertalen (verzoeken, tekens, fouten per code) | ClusterForge | #190 | klaar: `platform_tools_translate_total{kind}`, `..._chars_total{kind}`, `..._errors_total{kind,code}` (`engine.STATS`); runbook gezondheid; tests |
| 119 | docs/tools-api.md: elke optie van convert/image genoemd, met test | docs | #190 | klaar: `test_elke_optie_van_omzetten_staat_in_de_docs` (leest de opts uit `convert`, `_adjust` en `_blur`) |
| 120 | Foto-informatie: kleurdiepte en of er doorzichtigheid in zit | feature | #190 | klaar: `bits` en `alpha` in convert/info (zonder pixels te lezen), regel Kleurdiepte; test |
| 121 | e2e: twee zware tools tegelijk (de tweede wacht en lukt) | tests | #190 | klaar: `test_te_druk_wacht_en_probeert_opnieuw` (de eerste aanvraag krijgt 429 via `page.route`; bij PDF en omzetten komt de download zonder foutmelding) |
| 122 | e2e: doorzichtige kleur en automatisch verbeteren | tests | #190 | klaar: `test_doorzichtige_kleur_en_automatisch_verbeteren` |
| 123 | Handleiding bijwerken voor ronde 12 | docs | #190 | klaar: doorzichtige kleur, automatisch verbeteren, PDF in grijstinten, kleurdiepte en minder "Even te druk" in "Handig om te weten" |

### Ronde 13 (1-12 nacht, toen ronde 12 klaar was)

Op branch `-ronde13`, één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 124 | Collage: afgeronde hoeken per foto | feature | #191 | klaar: `radius` (0 tot 50 % van de korte kant, `_rounded`), veld Ronde hoeken; test |
| 125 | Favicon: ook een maskable icoon (veilige zone) in het manifest | feature | #191 | klaar: `maskable-512x512.png` (logo op 56 % in de veilige zone) met `purpose: maskable` in het manifest; test |
| 126 | Foto's: een scheve foto rechtzetten (-45 tot 45 graden, zonder lege hoeken) | feature | #191 | klaar: `straighten` (-45 tot 45 graden, `_straighten` snijdt het grootste rechte vak eruit), veld Rechtzetten; test (geen lege hoeken) |
| 127 | Collage: een onderschrift onderaan | feature | #191 | klaar: `caption` (hooguit 200 tekens, `_caption`: zwart of wit naar de achtergrond, kleiner tot het past), veld Onderschrift; test |
| 128 | Tests: willekeurige geldige combinaties van omzet-opties geven nooit een crash | tests | #191 | klaar: `tests/tools/test_convert_fuzz.py` (1000 willekeurige geldige combinaties op vier soorten beelden); vond niets |
| 129 | docs/tools.md: elke tool uit de lijst staat erin, met test | docs | #191 | klaar: sectie Alle tools in docs/tools.md (id, naam, groep) en `src/tools/docs.test.ts` die `TOOLS` volgt |
| 130 | e2e: collage met hoeken en onderschrift, favicon maskable | tests | #191 | klaar: `test_collage_hoeken_onderschrift_en_maskable` |
| 131 | Afbeeldingen omzetten: een klein voorbeeld van de instellingen vóór het omzetten | feature | #191 | klaar: knop Voorbeeld (`samplePayload`: hooguit 480 px, zonder doelgrootte, PNG als de browser het formaat niet toont), met test |
| 132 | e2e: rechtzetten en voorbeeld | tests | #191 | klaar: `test_rechtzetten_en_voorbeeld` |
| 133 | Handleiding bijwerken voor ronde 13 | docs | #191 | klaar: rechtzetten, voorbeeld, collage met hoeken en onderschrift en maskable favicon in "Handig om te weten" |

### Ronde 14 (1-12 nacht, toen ronde 13 klaar was)

Op branch `-ronde14`, één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 134 | Animatie: minder kleuren voor een kleiner GIF | feature | #192 | klaar: `colors` (2 tot 256, één palet voor alle beelden, alleen GIF), veld Aantal kleuren; test |
| 135 | Foto's: kleurtemperatuur (warmer of kouder) | feature | #192 | klaar: `warmth` (-100 tot 100, rood en blauw tot 20 % tegengesteld), veld Kleurtemperatuur; test |
| 136 | Collage: ook als WebP | feature | #192 | klaar: `format: webp` in `collage()` en de route; keuze WebP. Vond de e2e: de route liet alleen jpg en png toe |
| 137 | /metrics: omzetten per doelformaat | ClusterForge | #192 | klaar: `platform_tools_convert_total{format}` (`convert_tools.FORMATS_DONE`); runbook; test |
| 138 | Security: onderschrift en watermerktekst zonder onzichtbare stuurtekens (richting omkeren, nulbreedte) | security | #192 | klaar: `clean_text()` (stuurtekens, richting omkeren, nulbreedte, zachte afbreking, BOM) voor watermerk en onderschrift; test |
| 139 | Tests: fuzz van collage- en animatie-opties | tests | #192 | klaar: `test_collage_en_animatie_fuzz` (120 gevallen); vond niets |
| 140 | Tekstherkenning: het resultaat als .txt downloaden | feature | #192 | klaar: knop Als .txt downloaden (`ocrName()`, met test) |
| 141 | Foto-informatie: de resolutie (dpi) uit het bestand tonen | feature | #192 | klaar: `dpi` in convert/info, regel Resolutie met de afdrukmaat in cm; test |
| 142 | e2e: kleurtemperatuur, WebP-collage, minder kleuren | tests | #192 | klaar: `test_warmer_webp_collage_en_minder_kleuren` |
| 143 | Handleiding bijwerken voor ronde 14 | docs | #192 | klaar: kleurtemperatuur, minder kleuren, WebP-collage, OCR als .txt en afdrukmaat in "Handig om te weten" |

### Ronde 15 (1-12 nacht, na het samenvoegen van de stapel)

Op branch `-ronde15` (vanaf de basis), één bundel-PR. Punt 19 hierboven staat er ook in.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 144 | Foto's: vignet (hoeken donkerder) | feature | -ronde15 | klaar: `vignette` (0 tot 100, `_vignette`: alleen de buitenste helft, hoeken hooguit 85 % donkerder), veld Vignet; test |
| 145 | Foto's: verzadiging | feature | -ronde15 | klaar: `saturation` (0 grijs tot 300, 100 = gelijk, `ImageEnhance.Color`), veld Verzadiging; test |
| 146 | Foto's: ruis verminderen | feature | -ronde15 | klaar: `denoise` (0 tot 3, mediaanfilter 3, 5 of 7 px), veld Ruis verminderen; test |
| 147 | e2e: verzadiging, vignet, overvloeien en kleurprofiel | tests | -ronde15 | klaar: `test_verzadiging_overvloeien_en_kleurprofiel` |
| 148 | Handleiding bijwerken voor ronde 15 | docs | -ronde15 | klaar: verzadiging, ruis, vignet, overvloeien en kleurprofiel in "Handig om te weten" |
| 149 | Foto-informatie: de naam van het kleurprofiel | feature | -ronde15 | klaar: `icc_name` in convert/info (`_icc_name`, hooguit 100 tekens, zonder stuurtekens), regel Kleurprofiel; test |
| 150 | Animatie: overvloeien tussen de beelden | feature | -ronde15 | klaar: `fade` (0 tot 5 tussenbeelden, samen even lang als één beeld; bij herhalen ook terug naar het eerste), veld Overvloeien; test |
| 151 | Tests: fuzz met de nieuwe opties | tests | -ronde15 | klaar: verzadiging, ruis en vignet in de omzet-fuzz, `fade` in de animatie-fuzz; `test_opts_types` kent ze |
| 152 | docs/tools-api.md: nieuwe opties en `icc_name` | docs | -ronde15 | klaar (de docs-test controleert dat elke omzet-optie erin staat) |
| 153 | Security: geweigerde SSO-pogingen in het beveiligingslog | security | -ronde15 | klaar: `login_failed` met `sso: <code>` (niet bij SSO uit of zonder geldige state, zodat losse hits op de callback het log niet vullen), nooit token of code; test |

### Ronde 16 (1-12 ochtend, na ronde 15)

Op branch `-ronde16` (vanaf de basis), één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 154 | Foto's: posteriseren (vlakke kleuren) | feature | -ronde16 | klaar: `posterize` (1 tot 7 bits per kleur), veld Posteriseren; test |
| 155 | Foto's: gamma (schaduwen lichter of donkerder) | feature | -ronde16 | klaar: `gamma` (20 tot 500 %, `_gamma` met een tabel), veld Gamma; test |
| 156 | Foto's: effecten reliëf, contour, randen en potloodschets | feature | -ronde16 | klaar: `effect` (`_effect`), keuze Effect; test |
| 157 | Tests: fuzz en verkeerde types met de nieuwe opties | tests | -ronde16 | klaar: in `test_convert_fuzz` en `test_opts_types` |
| 158 | docs/tools-api.md: nieuwe opties | docs | -ronde16 | klaar (de docs-test bewaakt het) |
| 159 | e2e: één kleur behouden en potloodschets | tests | -ronde16 | klaar: `test_een_kleur_behouden_en_schets` |
| 160 | Handleiding bijwerken voor ronde 16 | docs | -ronde16 | klaar: één kleur behouden, effecten, posteriseren en gamma in "Handig om te weten" |
| 161 | Foto's: één kleur behouden, de rest zwart-wit | feature | -ronde16 | klaar: `keep_color {color, tolerance}` (tint op de kleurcirkel, 1 tot 90 graden, grijs telt nooit mee), vinkje met kleur en marge; test |

### Ronde 17 (1-12 ochtend, PDF)

Op branch `-ronde17` (vanaf de basis), één bundel-PR.

| # | Punt | Soort | PR | Stand |
|---|------|-------|----|-------|
| 162 | PDF: boekje (2 per vel in vouwvolgorde) | feature | -ronde17 | klaar: `nup` met `booklet` (`booklet_order`: aangevuld tot een viervoud), vinkje Als boekje met uitleg; test |
| 163 | PDF: 6 of 9 pagina's per vel | feature | -ronde17 | klaar: `NUP_GRID` (6 liggend 3x2, 9 staand 3x3); test |
| 164 | PDF: `{date}` in paginanummers en watermerk | feature | -ronde17 | klaar: datum van vandaag (dd-mm-jjjj); hint bijgewerkt; test |
| 165 | Web: test van het verzoek voor boekje en aanvullen | tests | -ronde17 | klaar: `src/tools/pdf/request.test.ts` |
| 166 | e2e: boekje en aanvullen tot viervoud | tests | -ronde17 | klaar: `test_boekje_en_aanvullen_tot_viervoud` |
| 167 | docs/tools-api.md: nup, add_blank en stamp bijgewerkt | docs | -ronde17 | klaar |
| 168 | Handleiding bijwerken voor ronde 17 | docs | -ronde17 | klaar: boekje, 6/9 per vel, aanvullen en `{date}` in "Handig om te weten" |
| 169 | PDF: lege pagina's achteraan tot een even aantal of een viervoud | feature | -ronde17 | klaar: `add_blank` met `to_multiple` 2/4, keuze Lege pagina's; test |
