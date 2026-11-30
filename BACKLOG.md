# Backlog

Elke thread houdt hier zijn eigen blok bij; bovenaan wat nu loopt. Elk punt wordt één PR met
groene CI, gestapeld in de volgorde van de lijst. Wat Jonas zelf moet doen (mergen, credentials,
iets wat niet terug kan) staat apart onderaan het blok.

## Afspelen en speler (thread "Video afspelen op Android-Chrome fixen")

Stapel: #17 → #26 → #42 → #43 → #44 → #45 → #47 → #48 → #51 → #52, elk op de vorige.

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

### Ronde 2 (2026-11-30, na punt 1–12)

Gestapeld op #52, elk op de vorige.

| # | Punt | Soort | Stand |
|---|------|-------|-------|
| 13 | Eén tik op de gsm terwijl de knoppen weg zijn toont alleen de knoppen (pauzeert niet per ongeluk) | bug/UX | PR (tik) |
| 14 | Snelheid: sneltoetsen `>`/`<` en de keuze onthouden op dit toestel | UX | PR (snelkeys) |
| 15 | Lang drukken op de gsm = 2× zolang je drukt | UX (zoals YouTube) | PR (lang) |
| 16 | Slaaptimer: stop na deze aflevering of na 15/30/60 min | feature (zoals Plex) | PR (slaap) |
| 17 | Casten naar de tv via de Remote Playback API (bij direct afspelen) | feature (zoals Plex/Jellyfin) | PR (cast) |
| 18 | Beeld-in-beeld vanzelf als je de app verlaat tijdens het spelen (Android-Chrome) | UX | PR (pip) |
| 19 | Beheer → Media: de laatste afspeelmeldingen, zonder `docker logs` | diagnose | PR (beheer) |
| 20 | Ondertitels: grootte en achtergrond kiezen | feature (zoals Plex/Jellyfin) | PR (ondertitel) |
| 21 | Tijd tot het eerste beeld meten en in de logregel zetten | performance/diagnose | PR (ttff) |
| 22 | e2e: snelheid en dubbeltik in een Android-context | tests | PR (e2e) |
| 23 | Security: grenzen op het clientprofiel van play (aantal codecs, lengte van strings) nalopen en testen | security | PR (profiel) |

Buiten dit blok (andere threads): SSO via Authentik, integratie met ClusterForge.

### Voor Jonas (gebundeld)
- Mergen in volgorde: #17 → #26 → #42 → #43 → #44 → #45 → #47 → #48 → #51 → #52, daarna ronde 2.
- Testen op de gsm: zie de testlijst in elke PR.
