# Inzichten

Stand: 1-12-2026, thread "Inzichten-dashboard bouwen als plugin". Vraag van Jonas: "inzichten
monitoring powerbi achtig". Plugin `inzichten` (ingebouwd, standaard aan), volgens
`docs/plugins.md`. Eigen code: geen Grafana, Metabase of grafiekbibliotheek.

## Onderdelen

| Deel | Waar | Wat |
|---|---|---|
| Bronnen | `api/app/insights/sources.py` | vaste lijst: Systeem, Bestanden, Kijken, Downloads, Torrents, Taken, Beveiliging, Activiteit, Sport. Per bron maten (aantal, grootte, uren, km, …) en indelingen (soort, gebruiker, node, …). Geen vrije SQL. |
| Vragen | `api/app/insights/query.py` | een tegel = één SELECT: periode (`hours`), indeling of tijd (minuut/uur/dag/week/maand, "auto" op de periode), tweede indeling als reeksen (max 6), filters, vergelijken met de periode ervoor. 60 s cache per gebruiker en vraag, 20 s tijdslimiet. |
| Dashboards | `api/app/insights/dashboards.py` | raster van 12 kolommen; tegels `kpi`, `line`, `area`, `bar`, `hbar`, `donut`, `table`. Standaard dashboards in code (`std-…`, alleen lezen, kopiëren kan); eigen in `insight_dashboard`. |
| Meter | `api/app/insights/meter.py` | taak van de plugin: elke minuut per node processor, belasting, geheugen, schijf, app-geheugen, streams; voor het platform (één node, `singleton.once`) database en wachtrij, elk uur ook accounts, bestanden en opslag. Per uur samengevat; minuten 49 u bewaard, uren 400 dagen. |
| API | `api/app/routers/insights.py` | `/api/v1/insights/…`: sources, query, queries (alle tegels in één verzoek), dashboards (CRUD). |

## Web-app

| Deel | Waar | Wat |
|---|---|---|
| Pagina | `web/src/insights/InsightsPage.tsx` | `/inzichten/:id?`, voor een beheerder `/beheer/inzichten/:id?` (tabblad Inzichten in Beheer, Jonas 8-12; `/inzichten` stuurt een beheerder daarheen, met de query; geen plek meer in het hoofdmenu): links de dashboards (standaard, eigen, gedeeld), rechts het raster. Bovenaan periode, gebruiker (beheerder) en het kruisfilter: klik op een staaf, rij of taartstuk en elke tegel met die indeling filtert erop. Vernieuwt elke minuut zolang de pagina zichtbaar is. Alle tegels in één verzoek (`/queries`). |
| Grafieken | `web/src/insights/charts.tsx` | eigen SVG/HTML: getal met verschil, lijn, vlak, staven (gestapeld per reeks), liggende staven, donut (max 7 + rest), tabel. Hover met waarden, legenda vanaf twee reeksen, een tabel voor schermlezers. Kleur volgt de naam van de reeks (8 vaste kleuren, licht en donker). |
| Bewerken | `web/src/insights/TileEditor.tsx` | tegel toevoegen of wijzigen (bron, maat, indeling of tijd met reeksen, grafiek, periode); verschuiven, breder/smaller, hoger/lager, weghalen. Standaard of gedeeld dashboard: "Kopie maken". |
| Menu | `web/src/App.tsx` | "Inzichten" in de balk, alleen als de plugin aan staat (`usePlugins`). De pagina is een eigen chunk (`budget.mjs`: `src/insights/` hoort bij de plugin-modules). |

## Monitoring (drempels)

`api/app/insights/alerts.py`: regels op de metingen van Systeem (meting, gemiddeld/hoogste/laagste,
over N minuten, boven of onder een drempel). De meter toetst ze elke minuut per node, in zijn
singleton-deel. Nieuw overschreden: een melding (`notify` kind `insight`) bij elke beheerder; weer
normaal: nog een. Niet elke minuut opnieuw. Regels in setting `inzichten:regels` (zonder rij de
standaardregels: geheugen > 95 %, processor > 95 % over 30 min, wachtrij > 500, mislukte taken
> 20; schijf > 90 % staat standaard uit, want daar is al `notify.disk`), wat overschreden is in
`inzichten:alarm`. Geen migratie. `GET/PUT /api/v1/insights/alerts` (beheerder); in de web-app de
knop **Drempels** en een balk "Overschreden" boven het dashboard.

Elke tegel heeft een knop **Als CSV downloaden** (in de browser gemaakt, puntkomma's, in het
Nederlands met decimale komma, zodat Excel hem meteen goed opent).

## Eigen bestanden (CSV en Excel)

`api/app/insights/datasets.py`: een CSV (ook `;` en decimale komma, utf-8 of Windows-1252), TSV of
xlsx (eerste werkblad) uit Bestanden is een bron `file:<node-id>`. De eerste rij zijn de
kolomnamen; per kolom bepalen we de soort: getallen geven de maten "Som van …" en "Gemiddelde van
…" (plus altijd "Aantal rijen"), de eerste datumkolom is de tijd (per dag, week, maand; periode
vanaf nu), tekstkolommen zijn indelingen en filters. Grenzen: 25 MB, 100.000 rijen, 50 kolommen.
Gerekend in Python, niet in de database; het gelezen bestand blijft in een kleine cache per inhoud
(16 bestanden), dus een gewijzigd bestand wordt vanzelf opnieuw gelezen.

- `GET /api/v1/insights/file-sources/{node_id}`: de bron (maten, indelingen, of er datums zijn).
- `POST /api/v1/insights/dashboards/from-file {"node_id"}`: een nieuw eigen dashboard met tegels
  (aantal, som, gemiddelde, per maand, per eerste tekstkolom, top-tabel).
- Bestanden: rechtsklik op een .csv, .tsv of .xlsx → **Analyseren in Inzichten** (alleen als de
  plugin aan staat).
- Wie het bestand niet mag zien (geen eigenaar, geen deling), krijgt 404, ook in een gedeeld
  dashboard.

## Uitbreiding 7-12 (Jonas: opslag, per gebruiker, shares)

- Bestanden: ook gemiddelde grootte, gebruikers met bestanden, en indeling per grootteklasse.
- Nieuwe bronnen: **Prullenbak** (aantal, grootte), **Oude versies** (aantal, grootte),
  **Delen** (gedeeld, openbare links, personen, gedeelde items; per soort, recht, gebruiker,
  wachtwoord, vervaldatum), **Gebruikers** (beheerder: accounts, opslag in gebruik, bestanden,
  quotum, gedeeld, mediabibliotheken per account; per rol, stand, quotum) en
  **Mediabibliotheken** (items per bibliotheek en soort).
- Dashboard Opslag: prullenbak, oude versies, gedeeld, openbare links, bestanden per grootte.
  Nieuw standaarddashboard **Gebruikers** (beheerder): opslag, bestanden, quotum, delen,
  prullenbak per gebruiker en media per bibliotheek.
- Alles zonder migratie: gewone tellingen op bestaande tabellen, alleen als een dashboard open is.

## Rechten

- Een gewone gebruiker ziet alleen zijn eigen rijen (bestanden, prullenbak, oude versies, delen,
  mediabibliotheken, kijken, torrents, activiteit, sport). Systeem, Taken, Downloads, Beveiliging
  en Gebruikers zijn alleen voor de beheerder.
- Een dashboard is van wie het maakt. Alleen de beheerder kan er een delen (dan ziet iedereen het,
  alleen lezen). Een tegel die een gebruiker niet mag zien, kan hij ook niet bewaren.

## Kosten (richtlijnen 1, 5, 7)

- Uit: geen import, geen routes, geen meter, geen JS (`tests/test_plugins_kosten.py`).
- Aan: één taak, een paar kleine query's per minuut (insert van ±10 punten, een telling van de
  wachtrij); de grote tellingen één keer per uur. Niets in het pad van een verzoek.
- Vragen alleen als iemand een dashboard open heeft, met cache.

## Later

- Meer werkbladen dan het eerste, en kolommen samenvoegen over twee bestanden (zoals een relatie in
  Power BI): nog niet gebouwd.
