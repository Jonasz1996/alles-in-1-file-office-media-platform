# Backlog

Werklijst van de thread "Backlog zelfstandig afwerken" (gestart 30-11-2026). Elk punt wordt een
eigen PR met groene CI en een testlijst van hoogstens 5 stappen. De PR's staan op elkaar, in de
volgorde van deze lijst. Werk dat al in een andere open PR zit (Tools-tab, Torrents, Android-
afspelen, client-apps, zoek-perf/belasting/OpenAPI, ClusterForge-template) staat hier niet. De
Tools-thread houdt een eigen lijst bij in `docs/backlog-tools.md` (op zijn stapel).

Status: `open`, `bezig`, `PR #n` (klaar, wacht op test/merge), `gemerged`.

## Ideeën van Jonas (30-11) — gaan voor

| # | Idee | Stand | Status |
|---|------|-------|--------|
| J1 | Verder kijken waar je gebleven was, over alle toestellen heen | **Al gebouwd** (fase 5 M7 + fase 11): de voortgang staat op de server per profiel (`/api/v1/media/progress`), rij "Verder kijken" op /media, en de Android-app stuurt ook offline voortgang door (PR #24). Geen nieuwe PR. | overgeslagen |
| J2 | Profielen per gebruiker met kindermodus | **Al gebouwd** (fase 11 stap 7): profielen met pincode en kinderslot (leeftijdsgrens), `/api/v1/media/profiles`, beheerder zet een grens per account. Geen nieuwe PR. | overgeslagen |
| J3 | Automatische ondertitels lokaal met Whisper, op de RTX 3060 Ti binnen het GPU-venster (:20-:35) | **Nieuw.** Zelfde opzet als de upscaler: een eigen worker op jbogaertmedia2 vraagt werk alleen binnen het venster, draait Whisper op de GPU en zet een `.srt` naast de video. Instellen op /beheer → Media; knop "Ondertitels maken" bij een film of aflevering. | PR #49 |
| J4 | Fotobibliotheek met gezichts- en objectherkenning (Immich vervangen) | **Grotendeels gebouwd** (fase 6): foto's, tijdlijn, kaart, albums, gezichten/personen en zoeken op beeld (SigLIP), plus automatisch uploaden van de camera in de Android-app. Staat in het cluster nog uit (container analyse). Wat nog ontbreekt t.o.v. Immich: automatische labels per foto (objecten zoals "hond", "strand") om op te bladeren. Gebouwd als pagina **Ontdekken** (personen, plaatsen, dingen) op wat er al is; echte labels per foto pas als de drempels van zoeken op beeld (BZ4) betrouwbaar zijn. | PR #53 |

## Werklijst

| # | Soort | Punt | Status |
|---|-------|------|--------|
| 1 | security, feature | **Inloggen via Authentik (OIDC/SSO).** Eigen OIDC-client (authorization code + PKCE, ID-token via JWKS met pyjwt, geen nieuwe bibliotheek). Knop op de inlogpagina, koppelen aan een bestaand account op e-mail, optioneel nieuwe accounts aanmaken, Authentik-groep → beheerder. Instellen op /beheer → Beveiliging. Werkt alleen als het aan staat; single-node zonder Authentik blijft gelijk. | PR #46 (Tools-thread) |
| 2 | security | **Beveiligingslog.** Aanmeldingen (wachtwoord, SSO), mislukte pogingen, 2FA en wachtwoord gewijzigd, beheeracties op accounts, gedeelde links; tonen op /beheer → Beveiliging met filter, bewaartermijn instelbaar. | PR #71 |
| 3 | security | **Wachtwoord raden over veel IP's afremmen.** Inloggen heeft nu alleen een limiet per IP; er komt een teller per account (zoals bij de 2FA-codes) met oplopende wachttijd, zonder te verraden of een account bestaat. | PR #62 |
| 4 | integratie | **ClusterForge-integratie: gezondheid met details.** `GET /health/details` (met een token uit de .env) met database, opslag (mount schrijfbaar), worker, schijfruimte, versie en migratiestand, zodat de ClusterForge-check en -UI de echte toestand van de app zien in plaats van alleen "poort open". | Tools-thread (met /metrics) |
| 5 | security | **Afhankelijkheden bijhouden.** Dependabot (GitHub zelf, geen extra tool) voor pip/uv, npm, Gradle en GitHub Actions, wekelijks en gegroepeerd, met de basisbranch als doel. | PR #56 |
| 6 | docs | **Documentatie-index.** `docs/README.md` met alle handleidingen en runbooks per onderwerp, en de README bovenaan bijwerken met wat het platform nu allemaal kan. | PR #57 |
| 7 | feature | **Meldingen in de app.** Een belletje: iets met je gedeeld, een taak klaar of mislukt, opslag bijna vol, nieuwe aanmelding vanaf een onbekend apparaat. Zoals Nextcloud-meldingen, zonder e-mail. | PR (belletje, migratie 0029) |
| 8 | feature | **Passkeys (WebAuthn).** Inloggen met een passkey als tweede factor of zonder wachtwoord; eigen verificatie (ES256/RS256, attestation "none") met `cryptography`, geen py_webauthn. Staat al in het stappenplan. | open |
| 9 | UX | **Opslaglimiet zichtbaar.** Account toonde de balk al; nu ook een waarschuwing bovenaan Bestanden vanaf 90 % van de limiet. | PR #64 |
| 10 | tests | **Tests voor beveiliging.** Tests voor het beveiligingslog en de accountteller, e2e voor de inlogpagina (de nep-IdP voor SSO zit al in PR #46). | in de PR's van 2 en 3 |
| 11 | feature | **Agenda en contacten (CalDAV/CardDAV).** Vervangt Nextcloud Agenda/Contacten: eigen DAV-server op de bestaande WebDAV-basis, werkt met DAVx⁵ en Thunderbird; eenvoudige weergave in de web-app. | PR #76 (server) + PR (web-app /agenda) |
| 12 | performance | **Statische bestanden voorgecomprimeerd.** De web-build levert `.br`/`.gz` naast de bestanden en de server geeft die rechtstreeks, met lange cache voor bestanden met een hash in de naam. | al gebouwd (fase 3: vite schrijft .br/.gz, app en nginx geven ze met immutable cache) |

## Klaar

(nog niets)
