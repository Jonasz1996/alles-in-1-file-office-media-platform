# Webscraper (plugin `webscraper`)

Stand: 7-12-2026. Vraag van Jonas: Harvester vervangen, "een webscraper". Welke Harvester precies
was niet eenduidig te vinden; dit is een algemene webscraper die doet wat zulke apps doen
(opdrachten met adressen, items en velden, volgende pagina's, detailpagina's, planning, export,
feed, webhook). Heeft Harvester een export van zijn opdrachten, dan kan er een overname bij komen.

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
  CSV (puntkomma, voor Excel) of JSON; resultaten wissen.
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
  cluster of met de knop. Een slot ouder dan 30 minuten is van een node die stopte.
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
`?wait=true` om te wachten), items met filters, runs, export, feed (zonder inloggen, met
`?key=`), voorbeeld en opzet exporteren of overnemen.

## Wat bewust niet

- Geen browser: pagina's die hun inhoud pas met JavaScript tonen, blijven leeg. Veel van die
  sites hebben een JSON-API (zie de netwerk-tab van de browser): gebruik dan soort JSON.
- Geen inloggen met een formulier; wel kopteksten (een Cookie uit je browser, of een token).
- Geen robots.txt en geen proxy's: het platform haalt op met een gewone browser-User-Agent en de
  wachttijd die je instelt.
