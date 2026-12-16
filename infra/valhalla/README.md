# Route server (infra/valhalla)

English · [Nederlands](README.nl.md)

Valhalla calculates routes for the plugin **Navigation** (car, bike, on foot). See
`docs/navigatie.md`.

1. `cp .env.example .env` and fill in `PLATFORM_URL` (the platform in the LAN, the VIP in the
   cluster).
2. `docker compose up -d`. The first start waits until the platform has a region
   (Admin → Plugins → Navigation → Regions), then downloads the OSM extracts and builds the road
   network.
3. Admin → Plugins → Navigation: *Address of the route server* = `http://<this machine>:8002`.

Installing or removing another region in the platform: within `CHECK_MINUTES` (15) the route
server notices, stops, and rebuilds at the restart. While building there are no routes.

## For ClusterForge

| | |
|---|---|
| Image | `ghcr.io/valhalla/valhalla-scripted:3.9.3` (MIT, amd64 and arm64) |
| Port | TCP 8002 (http), only in the LAN for the platform; do not forward it outside |
| Required | `PLATFORM_URL` (e.g. `http://<VIP>`); the script `start.sh` from this folder read-only at `/platform/start.sh` |
| Further | `server_threads` (default 2; fewer = less RAM while building), `CHECK_MINUTES` |
| Data | `/custom_files` (road network, extracts, config). One node, no replica needed: everything can be rebuilt. Preferably a local disk, not SeaweedFS |
| Healthcheck | `curl -fsS http://127.0.0.1:8002/status` (start_period 3 h: the first build) |

## Resources per region (estimate)

| Region | OSM extract | Disk (extract + road network) | RAM building | RAM running | Build time (4 cores) |
|---|---|---|---|---|---|
| Belgium | 0.65 GB | ± 2 GB | 4 GB | ± 0.5 GB | ± 15 min |
| Benelux | 2.1 GB | ± 6 GB | 8 GB | ± 1 GB | ± 45 min |
| France / Germany | 4.5-5 GB | ± 12 GB | 16 GB | ± 2 GB | 2-3 h |
| World | 85 GB | ± 250 GB | 96 GB+ | ± 8 GB | 1-2 days |

The platform itself needs for the map: Belgium ± 1 GB, Benelux ± 2.5 GB, world ± 125 GB (in the
plugin's storage folder).

## Firewall (outgoing 443)

Route server:
- `download.geofabrik.de` (OSM extracts), `planet.openstreetmap.org` (only for World)
- `raw.githubusercontent.com` (default speeds of OpenStreetMapSpeeds) and `github.com` + `objects.githubusercontent.com` (time zone borders), only while building

Platform:
- `build.protomaps.com` (world map, only when installing a region)
- `protomaps.github.io` (fonts and icons, once)
- `www.verkeerscentrum.be` (traffic info, every 2 min while someone uses the map)
- `nominatim.openstreetmap.org` (address search)
