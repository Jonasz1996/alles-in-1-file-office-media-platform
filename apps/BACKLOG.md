# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

Derde ronde (30-11), op volgorde van prioriteit:

1. **Testlijst per branch** (docs). Eén bestand met per branch van de stapel wat er veranderde en
   hoe je het test (hooguit 5 stappen), voor de lijst van dinsdag.
2. **Android: kwaliteit kiezen** (perf/feature). Auto, 1080, 720, 480 in de speler; op mobiele
   data standaard 720 (instelbaar).
3. **Android: aftiteling** (UX). Het aftellen voor de volgende aflevering begint bij de aftiteling
   (credits_ms van de server), niet pas aan het einde.
4. **Android: hoofdstukken** (feature). De hoofdstukken van een film in een lijst, tik om te
   springen.
5. **Android: seizoen offline** (feature). Een heel seizoen in één keer downloaden.
6. **Android: toegankelijkheid** (UX). TalkBack-labels voor posters, albums en knoppen zonder
   tekst.
7. **Desktop: laatste synchronisatie in het systeemvak** (UX). De tooltip zegt wanneer en hoe het
   ging.
8. **Tests: desktop-API** (tests). Rust-tests voor het lezen van de antwoorden van de server.
9. **Android: tv-gids per zender** (feature). Wat er straks komt, onder de zender.
10. **SSO via Authentik in de apps** (security/feature). Inloggen via de systeembrowser met
    OIDC + PKCE, terug naar de app via een eigen adres. Hangt af van SSO op de server (nog niet
    gebouwd). Ontwerp staat in `docs/fase-11/sso-apps.md`; bouwen zodra de server OIDC heeft.

## Klaar

- Android 0.2: audio/ondertitels, muziek, profielen, offline, Chromecast; desktop update-check (#19)
- Android 0.2.1: offline voortgang naar het platform (#24)
- JVM-tests in de Android-workflow (#25)
- Runbook client-apps (#27)
- Android 0.2.2: ondertitels naar de Chromecast (#33)
- Android 0.2.3: offline alleen via wifi, vrije ruimte (#37)
- Android 0.2.4: beeld-in-beeld voor film, offline en live tv (branch `claude/project-thread-krh9f8-pip`)
- Updates: sha256-controle van de download, Android 0.2.5 en desktop 0.2.1 (branch `claude/project-thread-krh9f8-sha`)
- Android 0.2.6: zoeken in een mediabibliotheek, server `?q=` op de lijst (branch `claude/project-thread-krh9f8-zoeken`)
- Android 0.2.7: waarschuwing bij inloggen over http naar een publiek adres (branch `claude/project-thread-krh9f8-http`)
- Runbook: apps in het cluster (ClusterForge) en `apps/CHANGELOG.md` (branch `claude/project-thread-krh9f8-docs`)
- Ontwerp SSO via Authentik voor de apps: `docs/fase-11/sso-apps.md` (branch `claude/project-thread-krh9f8-sso-ontwerp`)
- Tests: offline-wachtrij puur gemaakt en getest op de JVM (branch `claude/project-thread-krh9f8-tests2`)
- Android 0.2.8: muziekwachtrij, herhalen, willekeurig (branch `claude/project-thread-krh9f8-muziek`)
- Android 0.2.9: stijl van de ondertitels, grootte en donker vlak (branch `claude/project-thread-krh9f8-ondertitelstijl`)
- Android 0.2.10: Android TV, tv-launcher, banner, focus met de afstandsbediening (branch `claude/project-thread-krh9f8-tv`)
- Android 0.2.11: posters met vaste cachesleutel en schijfcache (branch `claude/project-thread-krh9f8-posters`). De maat van de tegel kiezen kan niet: de maat zit in de handtekening en de server geeft al w512 voor lijsten.
- Android 0.2.12: login niet in de back-up, geen crash bij een onleesbare login (branch `claude/project-thread-krh9f8-backup`)
- Android 0.2.13: speler herstelt zelf na een failover, knop Opnieuw (branch `claude/project-thread-krh9f8-herstel`)
- Afspeelsnelheid: zat al in de speler (tandwiel van Media3), nu in de README
- Android 0.2.14: dubbeltik om te spoelen (branch `claude/project-thread-krh9f8-spoelen`)
- Android 0.2.15: volgende aflevering met aftellen (branch `claude/project-thread-krh9f8-volgende`)
- Android 0.2.16: slaaptimer voor muziek (branch `claude/project-thread-krh9f8-slaaptimer`)
- Android 0.2.17: snelkoppelingen op het icoon (branch `claude/project-thread-krh9f8-snelkoppelingen`)
- Desktop 0.2.2: starten bij aanmelden (branch `claude/project-thread-krh9f8-autostart`)
- Tests: contract app ↔ server, `api/tests/test_app_contract.py` en `ContractTest.kt` (branch `claude/project-thread-krh9f8-contract`)
- Runbook: Android TV, ondertitelstijl, posters, back-up, volgende aflevering, desktop autostart (branch `claude/project-thread-krh9f8-runbook2`)
- Android 0.2.19: uitloggen stopt de muziek en wist de posters (branch `claude/project-thread-krh9f8-uitloggen`)
