# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

Tweede ronde (30-11), op volgorde van prioriteit:

1. **Android: speler herstelt na een failover** (ClusterForge). Bij 410 of een verbroken stroom
   zelf een nieuwe sessie op dezelfde plek starten (een paar keer), en anders een knop
   "Opnieuw" in plaats van alleen een foutmelding.
2. **Android: afspeelsnelheid** (feature). 0,5× tot 2× in de speler, ook voor offline.
3. **Android: dubbeltik om te spoelen** (UX). Links 10 s terug, rechts 10 s vooruit.
4. **Android: volgende aflevering** (feature). Aan het einde van een aflevering aftellen en de
   volgende starten, met "Annuleren".
5. **Android: slaaptimer voor muziek** (feature). 15, 30, 60 min of einde van het nummer.
6. **Android: snelkoppelingen** (UX). Lang drukken op het icoon: Muziek, Offline, Live tv.
7. **Desktop: starten bij aanmelden** (feature). Een vinkje in het systeemvak; zelf gebouwd
   (Windows Run-sleutel, Linux autostart-.desktop, macOS LaunchAgent).
8. **Tests: API-modellen** (tests). JSON zoals de server die geeft decoderen in JVM-tests, zodat
   een wijziging aan de server die de app breekt opvalt.
9. **Runbook: Android TV, ondertitelstijl en posters** (docs). Installeren op de tv en wat te
    doen als iets niet werkt.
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
