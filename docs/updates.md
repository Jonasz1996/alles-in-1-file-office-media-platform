# Over & updates (plugin `updates`)

Stand: 13-12-2026. Vraag van Jonas: onder Beheer een pagina met de versie, een check op nieuwe
releases (GitHub Releases, bron instelbaar voor de latere publieke organisatie) met hun notities,
bijwerken met één klik voor installaties **zonder** ClusterForge, een link naar de documentatie en
een bescheiden "Buy me a coffee". Sinds 14/12 twee knoppen: "💖 Sponsor on GitHub" en "☕ Buy me a coffee".

## Waar

**Beheer → Over & updates** (`/beheer/over-updates`), alleen voor beheerders en alleen als de plugin
aan staat (standaard aan). Instellingen: **Beheer → Plugins → Over & updates**.

| Optie | Standaard | Wat |
|---|---|---|
| Bron van de releases | `Jonasz1996/alles-in-1-file-office-media-platform` | `owner/repo` of het adres van de repo op GitHub |
| Adres van de GitHub-API | `https://api.github.com` | alleen anders voor GitHub Enterprise |
| Voorversies tonen | uit | releases met "pre-release" |
| Documentatie | leeg | leeg = de map `docs` van de bron op GitHub |
| Adres van ClusterForge | leeg | alleen in het cluster: link bij "Beheerd door ClusterForge" |
| Sponsor on GitHub | `https://github.com/sponsors/Jonasz1996` | knop onderaan (Jonas 14/12); leeg = geen knop, nooit een pop-up |
| Buy me a coffee | `https://buymeacoffee.com/jbogaertlabs` | knop onderaan, met de zin "Buy me a coffee if you want to keep receiving updates, new features and projects." (NL: "Koop me een koffie als je updates, nieuwe features en projecten wil blijven ontvangen."); leeg = geen knop |

Releases zonder versienummer (bv. `clients` met de apps) en drafts worden niet getoond. Een release
is "nieuwer" als zijn tag (`v1.2.3`, semver) hoger is dan de versie van de app.

## Versie, commit en builddatum

- Versie: `app.__version__`.
- Commit: `PLATFORM_COMMIT`. ClusterForge zet hem al (de Versie uit de Specificatie).
- Builddatum: `PLATFORM_BUILD_DATE`.
- Zonder die omgeving (de single) leest de app `<data>/updates/versie.json`, dat install.sh
  schrijft: de commit van `/opt/platform/src` en het moment van de eerste build van die commit
  (`/opt/platform/.versie`, één regel per commit). Niet via de omgeving van de app: dan zette een
  losse `docker compose up -d` de app opnieuw op.

## Met ClusterForge

`PLATFORM_MODE=cluster`: de pagina toont **"Niet via hier bijwerken: deze installatie wordt beheerd
door ClusterForge"**, geen knop (de API weigert ook: `409 updates_managed`), en de exacte stappen
in ClusterForge met de tag en de branch van de nieuwste release ingevuld. De menupaden komen uit
ClusterForge `main` (13-12): Databases → platform → Dumps → Dump nu; Clusters → cluster →
Specificatie → Wijzigen… → Versie → Toepassen; Commando's → Platform bijwerken / Platform terug
(scriptadres → Bewaren; Uitvoeren… op alle nodes). ClusterForge werkt zichzelf bij met zijn eigen
zelfupdate; daar verandert niets aan.

## Zonder ClusterForge: de zelfupdate

De app kan geen Docker aansturen (en hoort dat niet te kunnen). Daarom:

1. install.sh zet `/opt/platform/zelfupdate.sh` neer en twee systemd-eenheden:
   `platform-zelfupdate.path` (houdt `<data>/updates/aanvraag.json` in de gaten) en
   `platform-zelfupdate.service` (oneshot, root). Daarna schrijft het `<data>/updates/updater.json`
   (met de git-remote); zonder dat bestand toont de pagina geen knop. Uit: `ZELFUPDATE=uit`.
2. **Bijwerken** in de pagina schrijft alleen een aanvraag met een **tag**, en enkel een tag die bij
   de releases staat. De code komt altijd van de git-remote van de server, nooit van een adres uit
   de app. Een tag wordt nagekeken met `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` (geen opties of paden).
3. `zelfupdate.sh`:
   1. **voorbereiden**: `git fetch --tags`; de tag moet bestaan, anders *afgebroken* (niets veranderd);
   2. **backup**: `.env`, de commit van nu en een volledige kopie van `platform.db` (sqlite3 backup
      via de draaiende app) naar `<data>/backup/zelfupdate-<tijd>/`; de laatste 3 blijven;
   3. **bijwerken**: install.sh **van de nieuwe versie** met `PLATFORM_SRC_REF=<tag>` (install.sh
      maakt zelf ook nog zijn gewone reservekopie);
   4. **controle**: `/health` moet binnen 3 minuten antwoorden en de code moet op de tag staan;
   5. **terugrollen** bij een fout in 3 of 4: app stoppen, `.env` en `platform.db` terugzetten,
      install.sh van de vorige commit draaien. Lukt ook dat niet: *mislukt*, de back-up blijft staan.
4. De stand staat in `<data>/updates/status.json`, het logboek in `<data>/updates/laatste.log`; de
   pagina toont beide (elke 5 s tijdens een update).

Na een zelfupdate staat `/opt/platform/src` op een vaste tag (detached). Een gewone
`curl … install.sh | bash` zet hem weer op de branch.

Test: `infra/single/tests/test_zelfupdate.sh` (job infra): gelukt, terugrollen na een fout en na een
mislukte controle, terugrollen dat zelf faalt, een onbekende en een ongeldige tag, opruimen.
API: `api/tests/test_updates.py`.
