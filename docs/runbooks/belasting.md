# Runbook: belastingstest (uploads en lijsten)

Open punt van fase 2 in `docs/stappenplan.md`: "Load-test: 50 parallelle uploads, 200 req/s op
listing". Eigen script, geen k6: `e2e/perf/belasting.py` (alleen de standaardbibliotheek van
Python, draait vanaf elke pc met python3).

## Wat het doet

1. Maakt een map `belasting-<datum>-<tijd>` in je hoofdmap.
2. **Uploads**: 50 verbindingen tegelijk, elk één bestand van 5 MiB met eigen willekeurige
   inhoud (de server kan niet dedupliceren). Meet p50, p95, max en MiB/s.
3. **Lijsten**: 200 verzoeken per seconde op de inhoud van die map (`/files/{map}/children`),
   verdeeld over 20 verbindingen, 30 seconden lang. Meet p50, p95, p99, max en hoe vaak het
   ritme niet gehaald werd ("keer achter").
4. Zet de map in de prullenbak en wist hem definitief (`--niet-opruimen` laat hem staan).

Uitvoer: een blok `=== kort ===`. Met `--json uit.json` alles als JSON.

## Draaien tegen de test-LXC

Gebruik de test-LXC (192.168.10.113), niet het cluster: de test schrijft 250 MiB en vraagt
6.000 lijsten.

```sh
python3 e2e/perf/belasting.py --url http://192.168.10.113 \
  --email jij@voorbeeld.be --wachtwoord '…'
```

Staat 2FA aan voor je account (standaard verplicht), dan geeft inloggen met alleen een
wachtwoord geen token. Neem dan het token uit de browser: open DevTools (F12), tab Netwerk,
klik een verzoek naar `/api/v1/…`, kopieer de kop `Authorization` zonder `Bearer ` en geef
`--token '<token>'`. Het token is 15 minuten geldig, een run duurt ongeveer een minuut.

Via HTTPS met een zelfgemaakt certificaat: voeg `--onveilig` toe.

## Snelheidsgrenzen

De server heeft snelheidsgrenzen per gebruiker. Die blijven aan op een echte installatie; zie je
in de uitvoer `fouten {'429': …}`, dan meet je de grens en niet de server. Verlaag dan
`--lijst-rps`, of draai op een testinstallatie met `PLATFORM_RATE_LIMITS=false`.

## Poorten

Zonder opties is het alleen een rapport. Met `--poort-upload-p95 <ms>`, `--poort-lijst-p95 <ms>`
en `--min-rps <n>` stopt het script met exit 1 als een poort niet gehaald wordt, en ook bij elke
fout (5xx, 429, verbinding weg).

## In de tests

`api/tests/test_belasting.py` (marker `belasting`, niet in de gewone run) start een lege server
en draait het script klein (10 × 1 MiB, 50 per seconde, 5 s):

```sh
cd api && uv run pytest -m belasting tests/test_belasting.py -s
BELASTING_ARGS="--uploads 50 --lijst-rps 200 --duur 30" uv run pytest -m belasting tests/test_belasting.py -s
```

Met `BELASTING_DATABASE_URL=postgresql+asyncpg://…` draait de server op die lege
PostgreSQL-database in plaats van SQLite (zoals het cluster).

## Eerste meting en wat ze laat zien (sandbox, 30-11-2026)

4 cores, SQLite, één app-proces, map van 50 bestanden:

| | resultaat |
|---|---|
| 50 uploads van 5 MiB tegelijk | 50/50 in 2,7 s (93 MiB/s), p95 2,6 s |
| lijsten, 1 client na elkaar | ±115 per seconde, p50 8 ms |
| lijsten, 4 clients | ±80 per seconde, p50 49 ms |
| lijsten, 20 clients (doel 200/s) | ±35 per seconde, p50 566 ms |

De poort van 200 per seconde haalt één proces op SQLite niet. Een profiel (cProfile op
`python -m app.serve`) laat zien waar de tijd zit: niet in de Python-code van de route, maar in
het heen en weer naar de thread van aiosqlite. Een lijst doet 8 SQL-vragen (gebruiker, login,
map, kinderen, telling, tags, twee keer delingen), en elke vraag gaat 4 à 5 keer naar die thread
en terug (execute, fetch, sluiten): ±40 keer per verzoek. Met meer clients tegelijk vechten de
threads van de pool en de event loop om de GIL, en daalt de doorvoer in plaats van te stijgen.

Mogelijke verbeteringen, nog niet gebouwd: minder vragen per lijst (de twee vragen naar
delingen en de telling samen), en een tweede app-proces (uvicorn `--workers`; vraagt dat de
achtergrondtaken maar in één proces draaien). Op PostgreSQL (asyncpg, geen thread) speelt dit
minder.

## Tweede meting: SQLite tegenover PostgreSQL (sandbox, 30-11-2026)

Zelfde machine, map van 5 bestanden, 20 clients, doel 200 per seconde, 10 s:

| | lijsten per seconde | p50 | p95 |
|---|---|---|---|
| SQLite (aiosqlite) | 72 | 276 ms | 378 ms |
| PostgreSQL 16 (asyncpg) | 133 | 139 ms | 233 ms |

Op PostgreSQL staat het app-proces tijdens de test op ±90 % van één core: het rekent, het wacht
niet. Dat is ±7 ms Python per lijst, verdeeld over HTTP, de vier middlewares, het token, de
SQL-opbouw van SQLAlchemy en het antwoord; er is geen ene plek die het grootste deel kost.
httptools en uvloop staan al aan. Een kleinere pool voor SQLite (1 of 2 verbindingen in plaats
van 15) gaf ±100 per seconde, maar dan wacht alles (ook een zoekvraag van 120 ms of een taak)
op die ene verbinding; dat is niet gebouwd.

Conclusie: 200 per seconde vraagt een tweede app-proces (of een tweede node achter de VIP), niet
een snellere route. Dat is een ontwerpkeuze: de achtergrondtaken, de live updates (SSE, nu in
het geheugen van het proces) en de limieten moeten dan over processen heen werken. Voor een
installatie met een handvol gebruikers is 130 lijsten per seconde op PostgreSQL ruim; de poort
van 200 blijft een doel en geen eis tot Jonas anders beslist.
