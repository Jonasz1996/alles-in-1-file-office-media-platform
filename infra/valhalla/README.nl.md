# Routeserver (infra/valhalla)

[English](README.md) · Nederlands

Valhalla rekent routes voor de plugin **Navigatie** (auto, fiets, te voet). Zie `docs/navigatie.md`.

1. `cp .env.example .env` en `PLATFORM_URL` invullen (het platform in het LAN, de VIP in het
   cluster).
2. `docker compose up -d`. De eerste start wacht tot er in het platform een regio is
   (Beheer → Plugins → Navigatie → Regio's), downloadt dan de OSM-extracten en bouwt het wegennet.
3. Beheer → Plugins → Navigatie: *Adres van de routeserver* = `http://<deze machine>:8002`.

Een andere regio in het platform installeren of verwijderen: binnen `CHECK_MINUTES` (15) ziet de
routeserver het, stopt, en bouwt bij de herstart opnieuw. Tijdens het bouwen zijn er geen routes.

## Voor ClusterForge

| | |
|---|---|
| Image | `ghcr.io/valhalla/valhalla-scripted:3.9.3` (MIT, amd64 en arm64) |
| Poort | TCP 8002 (http), alleen in het LAN voor het platform; niet naar buiten doorsturen |
| Verplicht | `PLATFORM_URL` (bv. `http://<VIP>`); het script `start.sh` uit deze map alleen-lezen op `/platform/start.sh` |
| Verder | `server_threads` (standaard 2; minder = minder RAM bij het bouwen), `CHECK_MINUTES` |
| Data | `/custom_files` (wegennet, extracten, config). Eén node, geen replica nodig: alles is opnieuw te bouwen. Liefst lokale schijf, niet SeaweedFS |
| Healthcheck | `curl -fsS http://127.0.0.1:8002/status` (start_period 3 u: het eerste bouwen) |

## Middelen per regio (schatting)

| Regio | OSM-extract | Schijf (extract + wegennet) | RAM bouwen | RAM draaien | Bouwtijd (4 cores) |
|---|---|---|---|---|---|
| België | 0,65 GB | ± 2 GB | 4 GB | ± 0,5 GB | ± 15 min |
| Benelux | 2,1 GB | ± 6 GB | 8 GB | ± 1 GB | ± 45 min |
| Frankrijk / Duitsland | 4,5-5 GB | ± 12 GB | 16 GB | ± 2 GB | 2-3 u |
| Wereld | 85 GB | ± 250 GB | 96 GB+ | ± 8 GB | 1-2 dagen |

Het platform zelf heeft voor de kaart: België ± 1 GB, Benelux ± 2,5 GB, wereld ± 125 GB (in de
opslagmap van de plugin).

## Firewall (uitgaand 443)

Routeserver:
- `download.geofabrik.de` (OSM-extracten), `planet.openstreetmap.org` (alleen voor Wereld)
- `raw.githubusercontent.com` (standaardsnelheden van OpenStreetMapSpeeds) en `github.com` + `objects.githubusercontent.com` (tijdzonegrenzen), alleen bij het bouwen

Platform:
- `build.protomaps.com` (wereldkaart, alleen bij het installeren van een regio)
- `protomaps.github.io` (lettertypes en iconen, één keer)
- `www.verkeerscentrum.be` (verkeersinfo, elke 2 min als iemand de kaart gebruikt)
- `nominatim.openstreetmap.org` (adressen zoeken)
