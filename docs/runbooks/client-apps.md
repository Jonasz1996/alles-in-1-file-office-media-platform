# Runbook: client-apps (Android, desktop, webOS)

Voor gebruikers (gezin, vrienden) is er een korte handleiding: `docs/handleiding-apps.md`.

Voor de beheerder. Hoe de apps op het platform komen, hoe updates werken en wat je doet als
iets niet lukt.

## Hoe een app op /apps komt

1. Een push naar `apps/android/**` of `apps/desktop/**` start de workflow **Android-app** of
   **Desktop-app** op GitHub. Elke branch en PR bouwt, maar alleen als **artifact** onder
   Actions (downloaden om te testen).
2. Alleen een build van `main`, de integratiebranch (`claude/stappenplan-uitwerken-lu4uv3`) of een
   tag `clients-v*` komt in de release `clients` van het repo (14/12; daarvoor won de nieuwste
   build van elke branch, en stond Android 0.7.2 van een werkbranch op /apps). Het label van de
   asset is de versie: `version` in `apps/desktop/src-tauri/tauri.conf.json`, voor Android
   `versionName+versionCode` uit `apps/android/app/build.gradle.kts` (bv. `0.8.1+70`).
   `tools/release/clients_publish.py` zet nooit een oudere versie over een nieuwere (Android:
   lagere versionCode); dan staat er een waarschuwing in de log van de run.
3. Het platform haalt de release bij de start en elke 6 uur op (`app/client_fetch.py`, alleen in
   productie) naar `<DATA_ROOT>/apps/`. De versies staan daar in `versions.json`. Ook hier: een
   oudere versie dan wat er al staat, wordt overgeslagen (waarschuwing in de log).
4. `/apps` toont ze met hun versie; `GET /api/v1/apps/versions` (zonder login) geeft
   `{"android": "0.8.1+70", "windows": "0.4.0", …}` voor de update-check. De Android-app ziet
   alleen een hogere versionCode als update, en gooit een gedownloade APK weg als die geen
   hogere code heeft dan de geïnstalleerde app.

## Handtekening van de desktop-updates (minisign, 14/12)

Eenmalig, op je eigen computer (niet in het repo):

1. `npx @tauri-apps/cli signer generate -w ~/.tauri/platform-updates.key` en kies een wachtwoord.
   Bewaar de sleutel en het wachtwoord in je wachtwoordbeheer: zonder kun je geen updates meer
   ondertekenen die de apps aannemen.
2. GitHub → repo → Settings → Secrets and variables → Actions:
   - **Secrets**: `TAURI_SIGNING_PRIVATE_KEY` = de inhoud van `platform-updates.key`,
     `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` = het wachtwoord.
   - **Variables**: `PLATFORM_UPDATE_PUBKEY` = de inhoud van `platform-updates.key.pub`.
3. Een nieuwe build (push of tag) bouwt de sleutel in de app en zet `<bestand>.sig` in de release.

Vanaf dan weigert een desktop-app met sleutel elke update zonder geldige handtekening (melding
"de update is niet geïnstalleerd", regel in het logboek). Apps zonder sleutel (van voor de eerste
build met sleutel) kijken alleen de sha256 na; ze krijgen de sleutel bij hun volgende update.
Sleutel kwijt: nieuwe sleutel maken, en iedereen installeert de app één keer met de hand van /apps.

## Kanalen: stabiel en test (14/12)

- **test** = de release `clients`: elke build van `main` en de integratiebranch. Op het platform in
  `<DATA_ROOT>/apps/`.
- **stabiel** = de release `clients-stabiel`: alleen tags `clients-v*` (die gaan ook naar test).
  Op het platform in `<DATA_ROOT>/apps/stabiel/`.
- Elk toestel kiest: Android op het tabblad Synchroniseren → *Updates* → *Testversies ontvangen*,
  desktop in Instellingen → Over deze app. Standaard: stabiel.
- `versions`, `sha256` en `file` op `/api/v1/apps` nemen `?kanaal=stabiel|test` (zonder: test, zoals
  apps van voor 14/12). Heeft stabiel een app niet, dan geeft het platform die van test.
- /apps toont *Stabiele versie downloaden* naast *Testversie downloaden* zodra er een stabiele is.

Een stabiele versie uitbrengen: `git tag clients-v0.8.2 <commit> && git push origin clients-v0.8.2`.
De tag bouwt altijd (ook zonder wijziging in apps/) en publiceert naar beide releases.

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

**Android TV: de app staat niet in de launcher.** Vanaf 0.2.10 heeft de app een banner en de
tv-categorie. Installeer de APK met een app als "Downloader" of `adb install platform-android.apk`
(Ontwikkelaarsopties → USB- of netwerkfoutopsporing aan). Staat ze er toch niet: Instellingen →
Apps → Platform openen. De pijltjes van de afstandsbediening kiezen een poster (rand eromheen); in
de speler tonen OK of de pijltjes de knoppen. Lang drukken op OK (offline downloaden) werkt niet op
elke afstandsbediening.

**Ondertitels te klein of slecht leesbaar.** In de speler: knop rechtsboven (audio en
ondertitels) → Stijl van de ondertitels: grootte en "Op een donker vlak" (0.2.9). De keuze geldt
voor dit toestel, ook voor offline films. Ingebrande ondertitels (beeld-ondertitels zoals PGS)
volgen de stijl niet: die maakt de server in het beeld.

**Posters laden traag of verouderd.** Vanaf 0.2.11 bewaart de app posters tot 250 MB in haar
cache, los van het ondertekende adres. Een poster die op het platform veranderd is, heeft een
nieuw adres en komt vanzelf. Cache wissen: Instellingen → Apps → Platform → Opslag → Cache wissen
(de login blijft).

**Na een nieuwe telefoon (back-up teruggezet) moet je opnieuw inloggen.** Zo hoort het vanaf
0.2.12: de login gaat niet mee in de Google-back-up, want de sleutel ervan blijft op het oude
toestel. Oudere versies konden dan bij de start crashen; gegevens wissen of opnieuw installeren
loste dat op.

**De volgende aflevering start vanzelf.** Na een aflevering telt de app 10 s af (0.2.15);
"Annuleren" gaat terug naar de serie. Een aflevering zonder bestand wordt overgeslagen.

**Desktop start niet bij het aanmelden.** Vinkje "Starten bij aanmelden" in het systeemvak (0.2.2).
Windows: `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v Platform`; Linux:
`~/.config/autostart/platform.desktop` (sommige lichte bureaubladen lezen die map niet); macOS:
`~/Library/LaunchAgents/org.platform.desktop.plist`. Is de app verplaatst na het aanzetten, zet
het vinkje dan uit en weer aan (het pad naar de app staat erin).

## Bestanden in de apps (Android 0.2.44–0.2.53, desktop 0.2.9–0.2.13)

De apps gebruiken dezelfde API als de website; er is niets apart aan te zetten.

**Een upload op Android stopt of je ziet geen melding.** Vanaf 0.2.48 loopt een upload in een
eigen dienst (`UploadService`, foreground van het type dataSync) met een melding "Uploaden naar
het platform". Zonder toestemming voor meldingen (Android 13+, de app vraagt het één keer bij de
eerste upload) loopt hij gewoon, maar zonder melding: Instellingen → Apps → Platform → Meldingen.
Android 15 beperkt dataSync tot 6 uur per dag; heel grote uploads (tientallen GB) liever via de
website of de desktop-app. Een gestopte upload (kruisje) is geen fout en laat niets half achter.

**Een deellink uit de app.** *Link delen* kan alleen de eigenaar. De app maakt een link om te
bekijken met label "Android"; zonder einde geeft ze een bestaande link zonder einde en zonder
wachtwoord opnieuw (geen stapel links). Intrekken kan in de app (*Intrekken*) of op de website
onder Delen. Een link met wachtwoord of een uploadlink maak je op de website.

**Zoeken in Bestanden vindt de tekst in een pdf niet.** De app gebruikt `/api/v1/search`, net als
de website: op naam meteen, in de tekst pas als de index het bestand gelezen heeft (beheer →
Zoeken toont hoe ver de backfill is).

**Prullenbak in de app.** Alleen bekijken en terugzetten. Definitief verwijderen (of de
prullenbak legen) blijft op de website, omdat dat niet terug te draaien is.

**Desktop: logboek.** Vanaf 0.2.12 een bestand per dag, de laatste 7, in de map met de
instellingen: Windows `%APPDATA%\org.platform.desktop\logs`, Linux
`~/.config/org.platform.desktop/logs`, macOS `~/Library/Application Support/org.platform.desktop/logs`
(venster → *Logboek openen*). Er staan de start, rondes waarin iets veranderde, conflicten en fouten
in, zonder tokens of wachtwoorden. De lijst met conflicten in het venster verdwijnt bij een herstart
van de app; het logboek houdt ze bij.

**Verplaatsen, kopiëren en versies in de app (0.2.54, 0.2.57).** Verplaatsen kan alleen de
eigenaar en alleen binnen de eigen bestanden (zoals op de website); kopiëren mag ook naar een map
die met schrijfrecht gedeeld is en kost dan het quotum van de eigenaar van die map. Een versie
terugzetten bewaart de huidige inhoud zelf als versie.

**Openen met een andere app (0.2.55).** De app haalt het bestand naar haar cache (map `openen/`,
alleen het laatste bestand, tot 500 MB; groter gaat naar Downloads) en geeft het via een
FileProvider alleen-lezen door. Wat de andere app ermee doet (bv. bewaren) gaat niet terug naar het
platform: daarvoor *Bewerken in de browser* of opnieuw uploaden.

**Bewerken in de browser (0.2.58).** De knop staat er alleen als `GET /api/v1/office/status`
zegt dat office aanstaat en het formaat (docx, xlsx, pptx) bewerkt kan worden. De browser van de
telefoon opent `/bewerken/<id>`; is die browser nog niet ingelogd, dan eerst inloggen (de login van
de app gaat niet mee naar de browser).

**Miniaturen in Bestanden (0.2.56).** Uit `/api/v1/previews`, zoals de website. Een foto zonder
preview (nog bezig, of het formaat kan niet) toont een icoon; de previews maakt de server op de
achtergrond (beheer → Achtergrondtaken).

**Desktop: iets synchroniseert niet.** Kijk of het past op een regel in `.platformignore` bovenaan
de map (0.2.10) of op de vaste lijst (bestanden die met een punt of `~$` beginnen, `desktop.ini`,
`Thumbs.db`). Wat overgeslagen wordt, blijft aan beide kanten staan. Haal je een regel weg, dan gaat
alles wat erop paste bij de volgende ronde mee (let op bij bv. `node_modules/`).

## Inloggen via Authentik in de apps

Android 0.2.26 en desktop 0.2.4 (ontwerp: `docs/fase-11/sso-apps.md`). De knop "Inloggen met …"
verschijnt alleen als `GET /api/v1/auth/oidc` `enabled: true` geeft (instellen in `/beheer`, zelfde
instellingen als voor de website). De app opent de browser, je logt in bij Authentik, het platform
stuurt de browser terug naar de app met een eenmalige code (60 s), en de app wisselt die in voor
haar eigen tokens. Alles daarna (verversen, uitloggen, toestellen) is zoals bij een gewone login.

**Er is geen knop.** SSO staat uit, of de app praat met een platform zonder de serverkant (branch
`…-sso-server`). Kijk `GET /api/v1/auth/oidc` na in de browser van het toestel.

**Na het inloggen blijft de browser hangen of zegt "kan pagina niet openen" (Android).** De
terugkeer is `platform://auth?…`. Oorzaken:
- De app is ouder dan 0.2.26 (geen intent-filter): update de app.
- Een andere app claimt `platform://` ook: Android vraagt dan welke app; kies Platform.
- Sommige browsers (bv. in een werkprofiel) openen geen eigen schema's: zet Chrome of Firefox als
  standaardbrowser en probeer opnieuw.

**Na het inloggen zegt de browser "kan geen verbinding maken met 127.0.0.1" (desktop).** De app
wacht maximaal 5 minuten op de terugkeer; daarna is de poort dicht. Klik opnieuw op de knop. Een
firewall of een proxy in de browser die ook `127.0.0.1` via de proxy stuurt, blokkeert de
terugkeer: zet `127.0.0.1` in de uitzonderingen van de proxy.

**De app zegt "Inloggen via de browser lukte niet".** De app kreeg een `error=` terug, of de code
werkte niet. De reden staat in de terugkeer-URL (`error=sso_…`) en in het log van het platform:
- `sso_expired`: de login duurde langer dan 10 minuten, of de cookie van de start ging verloren
  (een andere browser dan die van de start, of een privévenster). Opnieuw proberen.
- `sso_app`: de app-code is ouder dan 60 s, al gebruikt, of de verifier klopt niet. Opnieuw
  proberen. De code is ondertekend met het geheim van het platform, dus elke node van het cluster
  neemt hem aan (branch `…-sso-cluster`); faalt het alleen in het cluster, kijk dan of alle nodes
  hetzelfde `jwt.secret` hebben.
- `sso_unknown`, `sso_email`, `sso_group`, `sso_disabled`: zoals bij de website (geen account bij
  dit e-mailadres, geen geverifieerd e-mailadres, niet in de groep, geblokkeerd).
- `sso_failed`: Authentik of het token klopt niet. Kijk in `/beheer` of de discovery lukt en of de
  redirect-URI in Authentik gelijk is aan die in `/beheer` (`…/api/v1/auth/oidc/callback`).

**Authentik gaat terug naar het verkeerde adres.** Het platform bouwt de redirect-URI uit het
adres van het verzoek, of uit `redirect_base` in de instellingen. Achter Nginx Proxy Manager:
zet `redirect_base` op `https://media.jbogaert.be`, zodat Authentik niet naar een intern adres
stuurt. Het terugkeer-adres naar de app hoeft niet in Authentik: dat doet het platform zelf.

**Inloggen met wachtwoord blijft werken.** Ligt Authentik plat, gebruik dan e-mail en wachtwoord
van het platform (tenzij de beheerder "alleen SSO" aanzet; dat bestaat nog niet).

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
  Een download gaat eerst naar `.<naam>.part` en vervangt dan het bestand; `manifest.json` en
  `versions.json` worden na elk bestand (atomair) bewaard. Valt de node weg midden in een ronde,
  dan haalt de volgende ronde (op de nieuwe node) alleen wat nog ontbrak. Een achtergebleven
  `.*.part` mag weg; de volgende ronde overschrijft het toch.
- **De tv-app (webOS).** Het `.ipk` maakt elke node zelf uit `apps/webos` in het image (geen
  gedeelde map nodig); `/api/v1/apps/versions` geeft de versie, zodat de tv-app het zegt als er
  een nieuwere is.
- **Laatste ronde.** Als beheerder toont `/apps` wanneer het platform de apps laatst ophaalde en of
  dat mislukte (`GET /api/v1/apps/status`, uit `status.json` in de gedeelde map).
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
