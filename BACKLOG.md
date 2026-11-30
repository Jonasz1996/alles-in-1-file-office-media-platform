# Backlog

Elke thread houdt hier zijn eigen blok bij; bovenaan wat nu loopt. Elk punt wordt één PR met
groene CI, gestapeld in de volgorde van de lijst. Wat Jonas zelf moet doen (mergen, credentials,
iets wat niet terug kan) staat apart onderaan het blok.

## Afspelen en speler (thread "Video afspelen op Android-Chrome fixen")

Stapel: #17 → #26 → de PR's hieronder, elk op de vorige.

| # | Punt | Soort | Stand |
|---|------|-------|-------|
| 1 | Afspeeldiagnose: i-knop, `source` in play, logregel `afspelen …` | bug/diagnose | PR #17 |
| 2 | Android-Chrome: native HLS alleen zonder MSE, terugval op MSE bij media_decode, e2e Android | bug | PR #17 |
| 3 | Stil of zonder beeld bij direct afspelen herkennen → terugval; runbook; e2e AC-3 in .mp4 | bug/tests/docs | PR #26 |
| 4 | Fouten van de speler naar de server melden (`POST …/play-report`), zodat ze in de log staan zonder screenshot | diagnose | PR (play-report) |
| 5 | Scherm blijft aan tijdens afspelen (Screen Wake Lock) | UX | PR (wake lock) |
| 6 | Volledig scherm op een gsm draait naar liggend (`screen.orientation.lock`) | UX | PR (liggend) |
| 7 | Media Session: titel, poster en knoppen op het vergrendelscherm en in de melding van Android | feature (zoals Plex/Jellyfin) | PR (stand + tijdbalk; titel en knoppen waren er al) |
| 8 | Afspeelsnelheid 0,5×–2× in het menu | feature | PR (snelheid) |
| 9 | Dubbeltik links/rechts = 10 s terug/vooruit op touch | UX (zoals YouTube) | PR (dubbeltik) |
| 10 | Docs: `docs/media/afspelen.md`: hoe de server direct/remux/transcode kiest, met de regel voor native HLS | docs | PR (docs) |
| 11 | Security: de play-report-route begrenzen (grootte, rate limit, geen vrije tekst in de log) | security | PR (play-report) |
| 12 | Tests: unit-tests voor de keuze van de engine (`engineKind`) per browserprofiel (Safari, Firefox, Android, webOS) | tests | PR (engine-tests) |

Buiten dit blok (andere threads): SSO via Authentik, integratie met ClusterForge.

### Voor Jonas (gebundeld)
- Mergen in volgorde: #17, dan #26, dan de rest van deze stapel.
- Testen op de gsm: zie de testlijst in elke PR.
