# Webscraper (plugin `webscraper`)

Stand: 7-12-2026. Vraag van Jonas: Harvester vervangen, "een webscraper". Welke Harvester precies
was niet eenduidig te vinden; dit is een algemene webscraper die doet wat zulke apps doen
(opdrachten met adressen, items en velden, volgende pagina's, detailpagina's, planning, export,
feed, webhook). Heeft Harvester een export van zijn opdrachten, dan kan er een overname bij komen.

Stand 8-12-2026: Jonas vroeg "een combinatie" van Instant Data Scraper / Web Data Harvester
(snel, zonder instellen, lijsten en tabellen) en WebScraper.io (eigen regels, sitemaps,
paginering). Deel 1 is **Snel scrapen**, deel 2 de **regels-modus** met sitemaps zoals
WebScraper.io (beide hieronder). Geen migratie: een sitemap is een opdracht met soort `sitemap`.

## Snel scrapen (zoals Instant Data Scraper)

- Knop **Snel scrapen** bovenaan de webscraper (`/webscraper/snel`). Een adres → **Herkennen**: de
  server zoekt de lijsten en tabellen op de pagina, de beste eerst, en toont de rijen van de
  beste. **Lijst of tabel** / **Andere tabel proberen** kiest een andere (hoogstens 10, met een
  voorbeeld van de eerste rij). **Eigen selector voor de rijen**: CSS of XPath, de kolommen
  worden erbij gezocht.
- **Kolommen**: teksten, links (`href`) en afbeeldingen (`src`) in de rijen, uitgelijnd op hun
  pad binnen de rij, met een naam uit de kopregel van een tabel of de klasse van het element.
  De naam aanpassen kan in de kop van de tabel; het kruisje haalt een kolom weg (terugzetten
  kan). Het scherm toont de eerste 200 rijen, de export bevat alles.
- **Volgende pagina's**: de server stelt de link naar de volgende pagina voor (`rel=next`,
  "Volgende", "›", een paginering met het volgende nummer, …), of je kiest geen of een eigen
  selector (**Testen**). **Volgende pagina's afgaan**: je browser vraagt pagina na pagina op met
  dezelfde kolommen, met een willekeurige wachttijd tussen min en max seconden, hoogstens
  zoveel pagina's (tot 1000) en 50 000 rijen; dubbele rijen overslaan (stopt als een pagina niets
  nieuws meer geeft), stoppen kan altijd, en een pagina die al gedaan was, stopt het ook.
- **Exporteren**: CSV (puntkomma en BOM, voor Excel; een cel die met `=`, `+`, `-` of `@` begint
  en geen getal is, krijgt een `'` ervoor zodat Excel er geen formule van maakt), **Excel**
  (`.xlsx`, gemaakt door de server, zonder formules), JSON, of **Kopiëren** (tab-gescheiden, om te
  plakken in een rekenblad). Er wordt niets bewaard.
- **Bewaren als opdracht**: een gewone opdracht met dezelfde items, velden (de eerste link is de
  sleutel) en volgende pagina (hoogstens 50), elke dag, met een melding bij nieuwe items; de
  eerste run start meteen.
- **Pagina met inloggen of JavaScript**: de **bladwijzer** (sleep de knop naar de
  bladwijzerbalk). Op de pagina die je wilt scrapen stuurt hij de HTML zoals je browser hem nu
  toont naar Snel scrapen (venster `webscraper-snel`): hij zegt "hallo" (`postMessage`, alleen
  naar het adres van dit platform) tot Snel scrapen geladen is en antwoordt, en stuurt dan de
  pagina. Met rijen op het scherm vraagt Snel scrapen of de nieuwe pagina **bij de rijen** moet
  (zelfde kolommen; zo ga je met de hand pagina na pagina af) of opnieuw herkend. Wat je aan het
  doen bent, blijft in dat tabblad bewaard (`sessionStorage`), ook als de bladwijzer het venster
  opnieuw laadt. Sommige sites laten geen venster naar een andere site toe
  (`Cross-Origin-Opener-Policy`); dan helpt een **bewaarde pagina**: Ctrl+S en het bestand
  openen (het adres voor de links komt uit het adresveld, de canonical-link of `og:url`).
- Kopteksten (een Cookie) kunnen mee met het ophalen, maar worden niet bewaard (bij Bewaren als
  opdracht wel, versleuteld, zoals bij elke opdracht).

Hoe het herkennen werkt (`app/scraper_instant.py`, alleen de standaardbibliotheek):

- Kandidaten: kinderen van één ouder met dezelfde tag en (bijna) dezelfde klassen, tabelrijen met
  cellen, en herhalende groepen dieper in de boom; menu's, kop- en voetteksten en dergelijke tellen
  niet. Een score uit het aantal rijen, hoeveel tekst, links en afbeeldingen erin staan en hoe
  gelijk de rijen zijn.
- Per tabel een selector die (zo goed als) precies die rijen kiest, liefst met klassen zodat hij op
  de volgende pagina's ook werkt; klassen die per rij verschillen (`card-1`, hashes van
  CSS-in-JS, `active`) tellen niet. Tabelrijen krijgen `:has(> td)` (de kopregel valt weg).
- De selectors (`app/scraper_css.py`) werken zoals jQuery: alle CSS-combinators en
  attribuutvergelijkingen, `:not()`, `:is()`, `:has()`, `:nth-child()` en dergelijke, plus
  jQuery's `:contains()`, `:eq()`, `:first`, `:last`, `:gt()`, `:lt()`, `:even`, `:odd`, `:header`
  en `_parent_` (het element zelf), en XPath. Dezelfde motor doet nu ook de opdrachten.
- Een pagina van 2000 kaarten (0,7 MB) is in ongeveer een halve seconde herkend.
- JSON: de lijsten met objecten (`data.results`, …), de velden van het eerste object en het
  adres van de volgende pagina (`next`, `links.next`, `paging.next`, …).

## Regels-modus: sitemaps zoals WebScraper.io

Bij een opdracht kies je als soort **Sitemap (eigen regels, zoals WebScraper.io)**. Een sitemap
is een boom van selectors, met dezelfde soorten en hetzelfde JSON-formaat als de extensie
WebScraper.io (`_id`, `startUrl`, `selectors` met `id`, `type`, `parentSelectors`, `selector`,
`multiple`, ...). Een export uit WebScraper.io (Sitemap → Export Sitemap) plak je in de opzet of
neem je over met **Opzet overnemen**; elke opdracht (ook een gewone, omgezet) download je weer
als sitemap bij **Delen** (`GET /jobs/{id}/sitemap.json`) voor Import Sitemap in de extensie.

- **Start-adressen**: tot 500, met reeksen zoals WebScraper.io: `[1-10]`, `[001-100]` (nullen
  vooraan als begin en einde even lang zijn), `[0-100:10]` (stappen). Hoogstens 5000 na het
  uitvouwen.
- **Selectors**: element (een blok; de selectors eronder zoeken daarbinnen), tekst (met regex:
  wat overeenkomt), link (`id` en `id-href`), afbeelding (`id-src`), attribuut, HTML, groep
  (alles samen als JSON), tabel (kolommen kop → naam; het voorbeeld stelt ze voor uit de
  kopregel), paginering, links uit sitemap.xml (ook een index, of via robots.txt; filter op regex
  en prioriteit). Klikken, scrollen en popup-links kunnen niet zonder browser: die werken als een
  gewoon element op wat er al staat (een popup volgt het adres in href, data-href of onclick).
- **Records zoals WebScraper.io**: wat niet "meerdere" is, komt bij elk record; elke selector met
  "meerdere" maakt eigen records (twee lijsten naast elkaar worden niet per rij gekoppeld). Een
  link met selectors eronder opent de pagina erachter: de records komen van daar, aangevuld met
  wat de link en de selectors erboven al hadden. Een link naar een bestand (pdf, zip, ...) is
  geen pagina: dan is de link zelf het record.
- **Paginering**: een paginering vindt de andere pagina's (en ook zichzelf: zijn kinderen werken
  meteen op de eerste pagina, met wat erboven stond) en zoekt op elke pagina verder, met of
  zonder zichzelf als ouder. Het oude recept (een link met zichzelf als ouder) werkt ook.
- Elke pagina één keer per run (op adres, zonder #), in de volgorde waarin ze gevonden worden;
  hoogstens 1000 pagina's per run (instelbaar, standaard 100) en 5000 records. De sleutel: de
  selectors met "sleutel", anders de href van de eerste link (niet de paginering).
- **Editor** (`web/src/scraper/Sitemap.tsx`): de boom (elke selector onder zijn eerste ouder,
  met "ook onder"), een formulier per soort, plakken en exporteren, en het **voorbeeld**: wat de
  sitemap op één pagina vindt (records, aantal per selector, de pagina's die daarna komen). Bij een
  gevonden pagina toont Bekijken die pagina met de selector die haar opende, zoals bladeren in
  WebScraper.io. Een gewone opdracht omzetten (items → element, velden, volgende pagina →
  paginering, detailpagina → link met kinderen) gebeurt bij het kiezen van de soort.
- Code: `app/scraper_sitemap.py` (nakijken, de DataExtractor van WebScraper.io nagebouwd, de
  crawler, sitemap.xml, omzetten), `app/scraper.py` (`crawl_sitemap`), API
  `POST /sitemap/preview`, `POST /sitemap/convert`, `GET /jobs/{id}/sitemap.json`;
  tests `api/tests/test_webscraper_sitemap.py`, `e2e/test_webscraper_sitemap_web.py`.

## Wat het doet

- **Webscraper** in het hoofdmenu (groep Meer): links de opdrachten (een blauw bolletje = nieuwe
  items die je nog niet zag), rechts de gekozen opdracht met de tabbladen Resultaten, Opzet,
  Geschiedenis en Delen. Knoppen: Nu ophalen, Pauzeren, Kopiëren, Verwijderen.
- **Opzet** van een opdracht:
  - Adressen (hoogstens 20). `{page}` in een adres gaat pagina 1, 2, 3, … af tot er niets nieuws
    meer bijkomt (of het maximum aantal pagina's).
  - Soort: een webpagina (HTML) of JSON (een API).
  - **Items**: waar elk item staat. HTML: een CSS-selector (`li.product`, `table tr`) of XPath
    (`//div[@class='kaart']`), dezelfde selectors als Websites volgen. JSON: een pad met punten
    (`data.results`, `*` = elk element). Leeg: de hele pagina is één item.
  - **Velden** per item: een naam, een selector binnen het item (leeg = het item zelf) of een
    JSON-pad, en wat eruit moet: de tekst, de HTML, een link (`href`, als volledig adres), een
    afbeelding (`src`, ook `data-src` en `srcset` van lazy laden) of een ander attribuut. Een
    **regex** haalt er een stuk uit (de eerste groep, of wat overeenkomt). **Sleutel**: welke
    velden zeggen dat het hetzelfde item is (bv. de link); zonder sleutel alle velden samen.
    **Alle**: elke gevonden waarde (een lijst) in plaats van de eerste.
  - **Volgende pagina**: een selector naar de link (of een JSON-pad naar het adres), hoogstens
    50 pagina's per adres.
  - **Detailpagina's**: volg de link in een veld en haal daar nog velden uit, voor nieuwe en
    gewijzigde items (hoogstens 50 per run; de rest de volgende run).
  - Planning (alleen met de hand, of elk kwartier tot elke week), melding (geen, bij nieuwe, bij
    nieuwe en gewijzigde items), hoeveel items bewaren (100 tot 20 000).
  - Meer instellingen: GET of POST met een inhoud (`{page}` wordt het paginanummer), kopteksten
    (Cookie, Authorization; versleuteld bewaard), wachttijd tussen pagina's, webhook.
  - **Voorbeeld** haalt de eerste pagina op en toont de eerste 20 items. Wie geen CSS kent, krijgt
    **voorstellen**: de elementen die zich op de pagina herhalen (met hun aantal) en voor het
    eerste item een titel, link, afbeelding en prijs (bij een tabelrij de kolommen, met de namen
    uit de kopregel). "Snel beginnen": alle links, of tabelrijen.
- **Resultaten**: een tabel met de velden; filter op alles, nu op de pagina, nieuw sinds je vorige
  bezoek, gewijzigd (de vorige waarde als tooltip) of verdwenen; zoeken; meer laden. Export naar
  CSV (puntkomma, voor Excel), Excel (`.xlsx`) of JSON; resultaten wissen.
- **Geschiedenis**: de laatste 50 runs met duur, status (gelukt, deels gelukt, mislukt, niets
  gevonden), pagina's, gevonden, nieuw, gewijzigd, verdwenen en de fout.
- **Delen**: een feed (RSS 2.0 en JSON Feed 1.1) met een geheime sleutel in het adres, voor een
  RSS-lezer of Home Assistant; nieuwe sleutel of uitzetten. Opzet exporteren en overnemen (een
  JSON-bestand met alle opdrachten, zonder kopteksten) staat bovenaan de pagina.
- Na een run: een melding (soort `scrape`, link naar de resultaten; ook via ntfy en mail als die
  plugins aan staan), maar niet bij de eerste run (dan is alles nieuw). De webhook krijgt een POST
  met `{job, new, changed}` (ook de eerste keer: een ander systeem wil alles).

## Hoe

- `app/scraper_extract.py`: alleen de standaardbibliotheek, bovenop `app/websites_text.py`
  (HTML-boom, CSS- en XPath-selectors). Velden, regex (met een controle op herhaling binnen een
  herhaling zoals `(a+)+`, die eindeloos kan zoeken), JSON-paden, de sleutel (sha256) en de
  voorstellen.
- `app/scraper.py`: een run haalt eerst alle pagina's op (zonder open databank-transactie),
  bewaart dan in één keer (nieuw, gewijzigd met de vorige data in `prev`, nog daar), haalt de
  detailpagina's en stuurt melding en webhook. Een slot (`running_at`, een UPDATE met de oude
  waarde in de WHERE) zorgt dat een opdracht nooit twee keer tegelijk loopt, ook niet in het
  cluster of met de knop. Een slot ouder dan 30 minuten is van een node die stopte; zolang een run
  loopt, ververst hij zijn slot elke 5 minuten (een sitemap van 1000 pagina's duurt langer).
- De taak `app.scraper:loop` kijkt elke 30 s welke opdrachten aan de beurt zijn (hoogstens 10 per
  ronde, 2 tegelijk). Ophalen gaat via `app.websites.fetch_page` (5 MB per pagina, alleen tekst,
  HTML, JSON en XML, doorverwijzingen gevolgd).
- Verdwenen = niet gezien in de laatste run die helemaal lukte. Een run die niets vindt
  (status "niets gevonden") of maar deels lukt, maakt niets verdwenen.
- Tabellen `scrape_job`, `scrape_item`, `scrape_run` (**migratie 0054**). Weg met de gebruiker of
  de opdracht (CASCADE). Uit of verwijderd: de tabellen en gegevens blijven.
- Plugin-optie `alleen_internet`: geen adressen in het eigen netwerk (ook niet na een
  doorverwijzing, en ook niet voor de webhook).

## API

Zie de docstring van `app/routers/webscraper.py`: opdrachten (CRUD, kopiëren, nu ophalen met
`?wait=true` om te wachten), items met filters, runs, export (CSV, Excel, JSON), feed (zonder
inloggen, met `?key=`), voorbeeld, opzet exporteren of overnemen, en voor Snel scrapen
`POST /instant` (herkennen, of met `columns` een volgende pagina met dezelfde kolommen; met
`html` haalt de server niets op) en `POST /xlsx` (rijen uit de browser als Excel-bestand). Voor
de regels-modus `POST /sitemap/preview` (één pagina met een sitemap, onder een ouder),
`POST /sitemap/convert` (een gewone opdracht als sitemap) en `GET /jobs/{id}/sitemap.json`; een
sitemap van WebScraper.io mag ook in `POST /definitions`.

## Wat bewust niet

- Geen browser op de server: pagina's die hun inhoud pas met JavaScript tonen, blijven leeg voor
  een opdracht. Snel scrapen kan ze wel aan via de bladwijzer (je eigen browser). Veel van die
  sites hebben ook een JSON-API (zie de netwerk-tab van de browser): gebruik dan soort JSON. De
  plugin Browser (Chromium) is een interactieve browser zonder koppeling om te scrapen.
- Geen eigen browserextensie (zou ontwikkelaarsmodus of een eigen Web Store-account vragen); de
  bladwijzer werkt in elke browser. "Oneindig scrollen" van Instant Data Scraper kan daardoor
  niet: scroll zelf en klik dan op de bladwijzer.
- Geen inloggen met een formulier; wel kopteksten (een Cookie uit je browser, of een token).
- Sitemaps: geen klikken, scrollen of wachten op JavaScript (`delay` en `clickType` worden
  bewaard voor de export, maar niet gebruikt); de tabel-selector neemt de kolommen niet vanzelf
  over (het voorbeeld stelt ze voor).
- Geen robots.txt en geen proxy's: het platform haalt op met een gewone browser-User-Agent en de
  wachttijd die je instelt.
