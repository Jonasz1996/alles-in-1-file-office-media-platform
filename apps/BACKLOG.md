# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

Zevende ronde (30-11), op volgorde van prioriteit:

1. **Handleiding bijwerken** (docs). App-slot, widget "Verder kijken", foto's en pdf bekijken,
    meer dan één map en bandbreedte op de computer staan nog niet in `docs/handleiding-apps.md`.
2. **Android: deellink maken** (ontbrekende functie). Lang drukken op een bestand → *Link delen*:
    de app maakt een link via `/api/v1/shares` en opent het deelvenster van Android.
3. **Android: bestand bewaren op de telefoon** (ontbrekende functie). *Opslaan op telefoon* zet een
    bestand in Downloads via DownloadManager, met melding als het klaar is.
4. **Desktop: map openen vanuit het systeemvak** (UX). *Map openen* opent de gesynchroniseerde map
    in Verkenner, Bestanden of Finder.
5. **Desktop: bestanden overslaan** (ontbrekende functie). Een `.platformignore` met patronen
    (`*.tmp`, `node_modules/`) bovenaan de map; tijdelijke Office-bestanden (`~$…`) altijd.
6. **Desktop: conflicten in het venster** (UX). De lijst met conflictkopieën van de laatste ronde,
    met een knop om de map te openen.
7. **Android: sorteren in Bestanden** (UX). Naam, datum of grootte; de keuze blijft bewaard.
8. **Android: recente zoekopdrachten** (UX). De laatste vijf zoekopdrachten onder het zoekveld,
    alleen op het toestel.
9. **Server: app-code beperken per adres** (security). `/api/v1/auth/oidc/app-token` telt mislukte
    pogingen per IP en geeft 429, zoals bij inloggen (op `…-sso-cluster`).
10. **Android: uploads lopen door als de app dicht is** (robuustheid). Een upload in een
    foreground service met melding en voortgang, niet meer in het scherm.
11. **Android: release kleiner en sneller** (perf, uitgesteld). R8 voor de release-build. Alleen
    zinvol met een release-sleutel in de geheimen; zonder build en toestel niet na te kijken.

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
- Android 0.2.34: bestanden beheren, nieuwe map, hernoemen, prullenbak (branch `claude/project-thread-krh9f8-bestanden`)
- Android 0.2.35: foto's bekijken met vegen en zoomen (branch `claude/project-thread-krh9f8-fotos`)
- Android 0.2.36: muziek offline per album (branch `claude/project-thread-krh9f8-muziekoffline`)
- Android 0.2.37: zoeken over alle bibliotheken (branch `claude/project-thread-krh9f8-zoekalles`)
- SSO: app-code ondertekend, werkt op elke node van het cluster (branch `claude/project-thread-krh9f8-sso-cluster`, op `…-sso-server`)
- Desktop 0.2.6: melding bij een conflict (branch `claude/project-thread-krh9f8-meldingen`)
- Tests: contract profielen en ondertitel-vertraging (branch `claude/project-thread-krh9f8-contract3`)
- webOS 1.0.1: melding bij een nieuwere tv-app, `/apps/versions` geeft ook webos (branch `claude/project-thread-krh9f8-webosupdate`)
- ClusterForge: `/apps` na een failover, manifest per bestand en atomair (branch `claude/project-thread-krh9f8-appscluster`)
- Testlijst: tabel volledig en testrondes A–I (branch `claude/project-thread-krh9f8-testlijst2`)
- Android 0.2.38: grote mappen in pagina's van 200 (branch `claude/project-thread-krh9f8-paginas`)
- Android 0.2.39: pdf en tekst bekijken in de app (branch `claude/project-thread-krh9f8-bekijken`)
- Android 0.2.40: uploads met voortgang en stoppen (branch `claude/project-thread-krh9f8-uploads`)
- Android 0.2.41: muziek in Android Auto (branch `claude/project-thread-krh9f8-auto`)
- Tests: desktop (overslaan, conflictnaam, zelfde bestand, tooltip), clippy zonder waarschuwing (branch `claude/project-thread-krh9f8-rusttests`)
- Handleiding voor gebruikers: `docs/handleiding-apps.md` (branch `claude/project-thread-krh9f8-handleiding`)
- Desktop 0.2.7: bandbreedte beperken (branch `claude/project-thread-krh9f8-bandbreedte`)
- Android 0.2.42: widget "Verder kijken" (branch `claude/project-thread-krh9f8-widget`)
- Android 0.2.43: app-vergrendeling met BiometricPrompt en FLAG_SECURE (branch `claude/project-thread-krh9f8-vergrendeling`)
- /apps voor de beheerder: laatste ronde van het ophalen (ook de fout) en per app sinds wanneer, `GET /api/v1/apps/status` (branch `claude/project-thread-krh9f8-beheerapps`). Per node hoeft niet: de map is gedeeld.
- Desktop 0.2.8: meer dan één map synchroniseren (branch `claude/project-thread-krh9f8-mappen`)
