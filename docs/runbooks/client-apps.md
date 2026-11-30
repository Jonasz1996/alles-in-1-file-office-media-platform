# Runbook: client-apps (Android, desktop, webOS)

Voor de beheerder. Hoe de apps op het platform komen, hoe updates werken en wat je doet als
iets niet lukt.

## Hoe een app op /apps komt

1. Een push naar `apps/android/**` of `apps/desktop/**` start de workflow **Android-app** of
   **Desktop-app** op GitHub.
2. De workflow bouwt de app en zet ze in de release `clients` van het repo
   (`gh release upload … --clobber`). Het label van de asset is de versie (`versionName` in
   `apps/android/app/build.gradle.kts`, `version` in `apps/desktop/src-tauri/tauri.conf.json`).
3. Het platform haalt de release bij de start en elke 6 uur op (`app/client_fetch.py`, alleen in
   productie) naar `<DATA_ROOT>/apps/`. De versies staan daar in `versions.json`.
4. `/apps` toont ze met hun versie; `GET /api/v1/apps/versions` (zonder login) geeft
   `{"android": "0.2.1", "windows": "0.2.0", …}` voor de update-check.

Let op: elke push op **elke** branch zet de build in de release, ook als de PR nog niet
gemerged is. De nieuwste gelukte build wint.

Meteen ophalen in plaats van wachten op de ronde van 6 uur: **/apps → Nieuwste apps ophalen** (beheerder),
of `POST /api/v1/apps/refresh`.

## Updates in de apps

| App | Wanneer | Wat er gebeurt |
|---|---|---|
| Android | bij de start | één keer per versie de vraag; downloaden met DownloadManager naar Downloads, de melding opent het installeren |
| Windows | 1 min na de start, elke 6 u, systeemvak "Op updates controleren" | installatieprogramma downloaden en starten; de app sluit en komt bijgewerkt terug |
| Linux, macOS | idem | het .deb of .dmg downloaden en openen met het systeem |
| webOS | geen | het .ipk opnieuw installeren met `ares-install` (de tv-app opent alleen de tv-stand van het platform; de web-app zelf is altijd de nieuwste) |

Is de desktop-app niet ingelogd voor het synchroniseren, dan opent ze `/apps` in haar venster.

Controle van de download (Android 0.2.5, desktop 0.2.1): de apps vragen eerst
`GET /api/v1/apps/sha256` (zonder login) en vergelijken de sha256 van de download daarmee. Klopt
ze niet, dan gooien ze de download weg en melden ze dat; opnieuw proberen helpt meestal (halve
download). Blijft het mislukken: kijk of het bestand in `<DATA_ROOT>/apps` niet half is (een
nieuwe ophaalronde met **Nu ophalen** op `/apps` vervangt het). De controle beschermt tegen een
beschadigde download, niet tegen een vals platform: daarvoor zorgt https.

## Problemen

**De Android-app installeert niet over de vorige ("App niet geïnstalleerd").** De APK is met een
andere sleutel ondertekend. Vanaf 0.2 gebruikt de debug-APK de vaste `apps/android/debug.keystore`;
de overstap van 0.1 naar 0.2 vraagt één keer de oude app te verwijderen (login en
synchronisatie-instellingen opnieuw invullen). Voor een echte release-sleutel: zet
`ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` en `ANDROID_KEY_PASSWORD`
als geheimen in het repo; let op dat ook dat weer een andere sleutel is dan de debug-sleutel.

**Er staat geen versie bij een app op /apps.** De asset in de release heeft geen label (gebouwd
voor 0.2). Na de volgende build van die app komt de versie vanzelf.

**De update-check zegt niets.** Kijk of `GET /api/v1/apps/versions` de app noemt. Leeg: het
platform heeft het bestand niet (zie hierboven, ophalen) of haalt in een test-/dev-omgeving
niets op (`environment` is niet `production`).

**Chromecast vindt het toestel niet of speelt niet.** De telefoon en de Chromecast moeten in
hetzelfde netwerk zitten. De Chromecast haalt de stroom zelf bij het platform: het adres dat de
app gebruikt (bv. `http://192.168.10.146` of `https://media.jbogaert.be`) moet voor de Chromecast
bereikbaar zijn. Achter Nginx Proxy Manager: de koppen `Access-Control-Allow-Origin` van
`/api/v1/stream/` niet weghalen, en OPTIONS-verzoeken doorlaten. Toestellen zonder Google
Play-services hebben geen cast-knop.

**Geen ondertitel op de Chromecast.** De Chromecast haalt de `.vtt` zelf op
(`/api/v1/stream/<sid>/subs/<id>.vtt`), dus ook daar is CORS nodig. Een ondertitel die de server
nog maakt (bezig) gaat niet mee; kies hem opnieuw als hij klaar is (de app start dan een nieuwe
sessie op de cast).

**Muziek stopt na een tijd pauze.** Een stream-sessie verloopt; de app probeert één keer met een
nieuwe sessie. Lukt dat niet, druk dan opnieuw op afspelen in het album.

**Offline voortgang komt niet op het platform.** Alleen voor films die met 0.2.1 of later gedownload
zijn (een `.json` naast de film). Oudere downloads één keer opnieuw downloaden.

## In het cluster (ClusterForge)

- **Welk adres in de apps.** Thuis het VIP van het platform-cluster of de naam die daarnaar wijst;
  onderweg `https://media.jbogaert.be` (Nginx Proxy Manager). Nooit het adres van één node: na
  een failover antwoordt die node niet meer. De apps onthouden één adres; wie thuis en onderweg
  kijkt, gebruikt het best overal het https-adres (de Chromecast moet het ook kunnen bereiken).
- **`/apps` en `versions.json`.** De apps staan in `<DATA>/apps` (in het cluster
  `/srv/platform-data/apps`, op de gedeelde mount). Alleen de node die het platform draait haalt
  ze op (elke 6 uur, of **Nu ophalen** op `/apps`), dus na een failover ziet de andere node
  dezelfde bestanden, versies en sha256. Ziet een node na een failover geen apps: kijk of de
  gedeelde mount op die node hangt (`ls /srv/platform-data/apps`).
- **Failover tijdens het kijken of luisteren.** De stream-sessies leven in het geheugen van de
  app. Na een failover geeft een oude sessie 410 (of de verbinding valt even weg):
  - muziek (Android) probeert één keer met een nieuwe sessie en speelt verder;
  - een film (Android 0.2.13 en later) start zelf een nieuwe sessie op dezelfde plek, tot 3 keer
    ("Opnieuw verbinden…"); lukt het niet, dan een foutmelding met de knop **Opnieuw**. Oudere
    versies stoppen met een foutmelding; opnieuw openen gaat verder op de bewaarde plek (de
    voortgang staat in de database, tot op ~10 s);
  - de Chromecast stopt; opnieuw casten vanuit de app.
- **Bijwerken.** De apps zelf horen niet bij de uitrol van het cluster: ze komen uit de release
  `clients` op GitHub. Een nieuwe versie van het platform vraagt geen nieuwe app, behalve als de
  PR het zegt (bv. een nieuwe route zoals `/api/v1/apps/sha256`; oudere apps werken dan gewoon
  verder zonder die functie).
