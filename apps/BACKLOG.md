# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

Vijfde ronde (30-11), op volgorde van prioriteit:

1. **Android: bestanden beheren** (feature). Nieuwe map, hernoemen, naar de prullenbak (lang
   drukken op een bestand); de API bestaat al voor de website.
2. **Android: foto's bekijken** (feature). Een afbeelding in Bestanden opent in de app (vegen
   naar de volgende, knijpen om te zoomen) in plaats van te downloaden.
3. **Android: een album offline** (feature). Muziek downloaden voor onderweg, zoals films.
4. **Android: zoeken over alles** (feature). Eén zoekveld op de start dat films, series en
   muziek samen doorzoekt.
5. **Android: release kleiner en sneller** (perf). R8 (minify, shrinkResources) voor de
   release-build, met de regels voor kotlinx.serialization en Media3.
6. **Security: SSO-code in het cluster** (security). De eenmalige app-code staat in het geheugen
   van één proces; bij een failover binnen 60 s faalt de login. In de database of ondertekend.
7. **Desktop: meldingen bij conflicten** (UX). Een melding als de synchronisatie een
   conflictkopie maakt, met de naam.
8. **Tests: contract profielen en ondertitel-vertraging** (tests). `Profile` en `SubOffset` in de
   contracttests.
9. **webOS: update-melding** (feature). De tv-app zegt het als er een nieuwere `.ipk` op `/apps`
   staat.
10. **ClusterForge: apps op elke node** (ClusterForge). Nakijken dat `/apps` na een failover de
    bestanden heeft (`client_fetch` per node of op SeaweedFS), en in het runbook zetten.
11. **Docs: testlijst per versie opschonen** (docs). De rijen groeperen per release, zodat Jonas
    na het mergen weet wat samen te testen.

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
- Android 0.2.28: muziek hierna of achteraan in de wachtrij (branch `claude/project-thread-krh9f8-wachtrij`)
- Android 0.2.29: sorteren in een bibliotheek (branch `claude/project-thread-krh9f8-sorteren`)
- Desktop 0.2.5: synchronisatie pauzeren (branch `claude/project-thread-krh9f8-pauze`)
- Android 0.2.30: fouten van de speler in gewone taal (branch `claude/project-thread-krh9f8-foutmeldingen`)
- Android 0.2.31: offline opslag en alles wissen (branch `claude/project-thread-krh9f8-opslag`)
- Android 0.2.32: delen naar het platform (branch `claude/project-thread-krh9f8-delen`)
- Tests: contract live tv en item, `item.json` en `live_channels.json` (branch `claude/project-thread-krh9f8-contract2`)
- Android 0.2.33: muziek zoeken, server `?q=` op de albums (branch `claude/project-thread-krh9f8-muziekzoeken`)
- README Android: overzicht van alle functies per onderwerp (branch `claude/project-thread-krh9f8-readme`)
- Runbook: inloggen via Authentik in de apps (branch `claude/project-thread-krh9f8-runbook-sso`)
