# Backlog client-apps (Android, desktop, webOS)

Bijgehouden door de thread "Client-apps afwerken". Bovenaan staat wat eerst komt. Elk punt wordt
een eigen PR bovenop de stapel (#19 → #24 → #25 → #27 → #33 → #37 → …). Afgewerkte punten
gaan naar "Klaar" onderaan, met het PR-nummer of de branch.

## Open

1. **Android: zoeken in de mediabibliotheek** (ontbrekende feature t.o.v. Plex/Jellyfin). Een
   zoekveld boven de bibliotheken, via de bestaande zoek-API van het platform.
2. **Android: waarschuwing bij inloggen over http naar een publiek adres** (security). Over
   http mag in het LAN (192.168.x.x), maar een wachtwoord naar een publiek adres zonder https
   krijgt een duidelijke waarschuwing.
3. **Android: muziek, wachtrij en herhalen** (UX). Een wachtrijscherm vanuit de muziekbalk,
   volgende/vorige, herhalen en shuffle aan/uit.
4. **Android: ondertitelstijl** (UX). Grootte en achtergrond van ondertitels kiezen
   (`CaptionStyleCompat`), onthouden per toestel.
5. **Tests: logica van offline voortgang en update-check** (tests). De wachtrij van
   `Offline.queue/sync` pure maken en testen op de JVM; in de desktop-app tests voor de keuze van
   het installatiebestand per platform.
6. **Android TV** (ontbrekende feature). Leanback-launcher in het manifest, banner, en de
   media-schermen bedienbaar met de afstandsbediening (D-pad, focus).
7. **Prestaties: posters** (performance). Coil met een vaste schijfcache en posters in de maat
   van de tegel opvragen in plaats van het volle beeld.
8. **SSO via Authentik in de apps** (security/feature). Inloggen via de systeembrowser met
   OIDC + PKCE, terug naar de app via een eigen adres. Hangt af van SSO op de server (nog niet
   gebouwd); eerst een ontwerp in `docs/`.
9. **ClusterForge: apps tegen het cluster** (docs/integratie). Runbook-sectie: welk adres de
    apps gebruiken (VIP of media.jbogaert.be), dat `/apps` en `versions.json` op elke node
    hetzelfde zijn, en wat er gebeurt bij een failover tijdens het streamen.
10. **Docs: wijzigingslog per app** (docs). `apps/CHANGELOG.md` met per versie wat er nieuw is,
    zodat de update-melding ernaar kan verwijzen.

## Klaar

- Android 0.2: audio/ondertitels, muziek, profielen, offline, Chromecast; desktop update-check (#19)
- Android 0.2.1: offline voortgang naar het platform (#24)
- JVM-tests in de Android-workflow (#25)
- Runbook client-apps (#27)
- Android 0.2.2: ondertitels naar de Chromecast (#33)
- Android 0.2.3: offline alleen via wifi, vrije ruimte (#37)
- Android 0.2.4: beeld-in-beeld voor film, offline en live tv (branch `claude/project-thread-krh9f8-pip`)
- Updates: sha256-controle van de download, Android 0.2.5 en desktop 0.2.1 (branch `claude/project-thread-krh9f8-sha`)
