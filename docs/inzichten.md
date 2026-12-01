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

## Rechten

- Een gewone gebruiker ziet alleen zijn eigen rijen (bestanden, kijken, torrents, activiteit,
  sport). Systeem, Taken, Downloads en Beveiliging zijn alleen voor de beheerder.
- Een dashboard is van wie het maakt. Alleen de beheerder kan er een delen (dan ziet iedereen het,
  alleen lezen). Een tegel die een gebruiker niet mag zien, kan hij ook niet bewaren.

## Kosten (richtlijnen 1, 5, 7)

- Uit: geen import, geen routes, geen meter, geen JS (`tests/test_plugins_kosten.py`).
- Aan: één taak, een paar kleine query's per minuut (insert van ±10 punten, een telling van de
  wachtrij); de grote tellingen één keer per uur. Niets in het pad van een verzoek.
- Vragen alleen als iemand een dashboard open heeft, met cache.

## Volgende PR's

2. Web: pagina /inzichten, eigen SVG-grafieken, tegel-editor, filters, klikken = filteren.
3. Monitoring: drempels per maat met meldingen; export naar CSV.
4. Eigen CSV/Excel uit Bestanden als bron (Jonas 1-12: ja, na de rest).
