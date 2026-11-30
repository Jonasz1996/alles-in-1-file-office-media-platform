# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

Vierde ronde (30-11), op volgorde van prioriteit:

1. **Android: muziek achteraan of hierna in de wachtrij** (feature). Bij een album "Hierna
   afspelen" en "Achteraan toevoegen".
2. **Android: sorteren in een bibliotheek** (UX). Titel, jaar, laatst toegevoegd (de server kent
   `sort` al).
3. **Desktop: synchroniseren pauzeren** (UX). In het systeemvak, tot je het weer aanzet.
4. **Android: foutmeldingen van de speler in gewone taal** (UX). Netwerk weg, formaat niet
   ondersteund, sessie verlopen, in plaats van een technische code.
5. **Android: offline opslag** (UX). Grootte per film en "Alles wissen" op de offline-pagina.
6. **Android: delen naar het platform** (feature). "Delen" vanuit een andere app (foto, pdf)
   uploadt naar een map op het platform.
7. **Tests: contract live tv en item** (tests). `LiveChannels` en `Item` in de contracttests.
8. **Android: muziek zoeken** (feature). Zoekveld bij de albums (server `?q=` zoals bij media).
9. **README Android bijwerken** (docs). Een overzicht van alle functies tot nu.
10. **Runbook: SSO in de apps** (docs). Wat te doen als de terugkeer naar de app niet lukt.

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
- Testlijst per branch: `docs/fase-11/testlijst-client-apps.md` (branch `claude/project-thread-krh9f8-testlijst`)
- Android 0.2.20: kwaliteit kiezen, 720p op mobiele data (branch `claude/project-thread-krh9f8-kwaliteit`)
- Android 0.2.21: aftellen vanaf de aftiteling (branch `claude/project-thread-krh9f8-aftiteling`)
- Android 0.2.22: hoofdstukken in de speler (branch `claude/project-thread-krh9f8-hoofdstukken`)
- Android 0.2.23: seizoen offline (branch `claude/project-thread-krh9f8-seizoen`)
- Android 0.2.24: TalkBack voor posters en muziekbalk (branch `claude/project-thread-krh9f8-toegankelijk`)
- Desktop 0.2.3: tooltip met de laatste synchronisatie (branch `claude/project-thread-krh9f8-tooltip`)
- Tests: contract desktop ↔ server (inloggen, map), `cargo test` en pytest (branch `claude/project-thread-krh9f8-desktoptests`)
- Android 0.2.25: live tv nu en straks (branch `claude/project-thread-krh9f8-tvgids`)
- SSO via Authentik: server `…-sso-server` (op PR #46: app-code + `/api/v1/auth/oidc/app-token`), Android 0.2.26 en desktop 0.2.4 (branch `claude/project-thread-krh9f8-sso-app`)
- Android 0.2.27: vertraging van ondertitels (branch `claude/project-thread-krh9f8-ondertitelsync`)
