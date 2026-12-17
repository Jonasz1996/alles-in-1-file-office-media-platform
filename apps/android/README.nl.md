# apps/android: de Android-app

[English](README.md) · Nederlands

Fase 11, stap 10 (gebouwd vanaf 23-11-2026). Kotlin, Jetpack Compose, Media3/ExoPlayer en
WorkManager. Eén app voor media (zoals Plex of Jellyfin) en je bestanden (zoals de Nextcloud-app).

## Wat ze kan (0.4.0)

Per onderwerp; tussen haakjes de versie waarin het kwam. Wat er per versie nieuw is, staat in
[`apps/CHANGELOG.nl.md`](../CHANGELOG.nl.md); hoe je het test in
[`docs/fase-11/testlijst-client-apps.md`](../../docs/fase-11/testlijst-client-apps.md).

### Inloggen en account

- Adres van het platform, e-mail, wachtwoord en de code van 2FA. De tokens staan versleuteld
  (Android Keystore); het refresh-token wordt bij elk gebruik vervangen.
- **Via Authentik** (0.2.26): een knop op het inlogscherm als het platform SSO aan heeft. Je logt
  in de browser in (2FA en passkeys van Authentik werken) en komt terug in de app.
- Waarschuwing bij een http-adres buiten je eigen netwerk (0.2.7).
- **Profielen:** "Wie kijkt er?" bij meer dan één profiel; profielen maken en aanpassen (naam,
  kijkwijzer, pincode) vanuit een profiel zonder kinderslot.
- De login gaat niet mee in de back-up van Android; een onleesbare login geeft geen crash maar
  het inlogscherm (0.2.12). Uitloggen stopt de muziek en wist de posters (0.2.19).

### Gesprekken (0.3.0)

- Tabblad *Gesprekken*: de pagina /gesprekken van het platform (plugin gesprekken) in een WebView,
  met het token van de app via een brug die alleen de eigen origin ziet (`ui/Chat.kt`). Chatten,
  bestanden delen (uit Bestanden of van de telefoon), bellen met en zonder video. Een oproep loopt
  door als je naar een ander tabblad gaat. Pushmeldingen: via de ntfy-app (plugin ntfy).

### Toestel zoeken (0.4.0)

- Op het tabblad *Synchroniseren*: *Toestel zoeken aan* (plugin toestel-zoeken van het platform).
  Het toestel meldt om de 15, 30 of 60 minuten zijn plek, batterij en netwerk (WorkManager, de
  LocationManager van Android zelf: geen Google-diensten nodig). Vraagt toegang tot de locatie,
  liefst *Altijd toestaan*.
- Op de pagina Toestel zoeken van het platform: *Laten rinkelen* (alarmgeluid op vol volume, ook op
  stil, met trillen en een melding met *Stoppen*; na 5 minuten vanzelf stil), *Nu zoeken* (meteen
  een nieuwe plek) en een bericht op het scherm.
- *Direct bereikbaar* (standaard aan): een stille melding houdt een verbinding open (SSE), zodat een
  opdracht binnen enkele seconden binnenkomt. Zonder: bij de volgende melding.
- Het toestel heeft een eigen sleutel (`tz_…`): het blijft te vinden als de login van de app
  verloopt. Uitloggen of *uit* in de app zet het uit op het platform; verwijderd op de pagina zet het
  in de app uit. Code: `find/`.

### Films en series

- De start met rijen (verder kijken, volgende aflevering, net toegevoegd, per bibliotheek),
  bibliotheken en series met seizoenen.
- Zoeken in een bibliotheek (0.2.6) en sorteren op titel, nieuw of jaar (0.2.29, per
  bibliotheek onthouden).
- Posters met een vaste cachesleutel en 250 MB schijfcache (0.2.11).
- TalkBack: posters zeggen of je ze zag of hoever je bent (0.2.24).

### De speler

- ExoPlayer, direct of HLS (remux/transcode) met het profiel `android-exo`. Voortgang elke 10 s
  en bij pauze, stop en einde.
- Audio en ondertitels kiezen (knop rechtsboven), met stijl (grootte, donker vlak, 0.2.9) en
  vertraging per 0,25 s die het platform per film onthoudt (0.2.27).
- Kwaliteit kiezen; op mobiele data standaard 720p (0.2.20).
- Intro overslaan; volgende aflevering met aftellen (0.2.15), vanaf de aftiteling (0.2.21).
- Hoofdstukken in een lijst (0.2.22). Dubbeltik links of rechts spoelt 10 s (0.2.14);
  afspeelsnelheid onder het tandwiel.
- Beeld-in-beeld voor film, offline en live tv (0.2.4).
- Herstelt zelf na een failover van het cluster, met een knop Opnieuw (0.2.13). Fouten in gewone
  taal, met wat je kunt doen (0.2.30).
- **Chromecast:** de cast-knop (Default Media Receiver). De Chromecast haalt de stroom zelf bij
  het platform, dus moet hij het adres kunnen bereiken. Altijd HLS met H.264 en AAC stereo;
  tekstondertitels gaan mee (0.2.2), beeldondertitels brandt de server in. Zonder Google
  Play-services is er geen cast-knop.

### Offline

- Een downloadknop per film en aflevering, of een heel seizoen in één keer (0.2.23). De
  ondertitels gaan mee (.vtt); de lijst toont wat nog binnenkomt.
- De voortgang gaat naar het platform zodra er weer verbinding is (0.2.1).
- Alleen via wifi (standaard aan) en de vrije ruimte (0.2.3); hoeveel de films innemen en
  "Alles wissen" (0.2.31).

### Muziek

- Een eigen tab met bibliotheken, albums en nummers; zoeken op album of artiest (0.2.33).
- Speelt op de achtergrond door (melding, vergrendelscherm, koptelefoon), met een balk onderaan.
- Wachtrij met herhalen en willekeurig (0.2.8); een album "Hierna afspelen" of "Achteraan
  toevoegen" (0.2.28); slaaptimer (0.2.16).

### Live tv

- De zenders van het platform (IPTV) met favorieten, groepen en wat nu en straks komt (0.2.25).

### Bestanden

- Mappen openen, downloaden (naar Downloads) en uploaden.
- **Delen naar het platform** (0.2.32): in een andere app Delen → "Naar het platform"; het
  bestand komt in de map "Gedeeld vanaf Android" (op een Engelstalige telefoon: "Shared from Android").
- **Synchroniseren** op de achtergrond (elk uur, standaard alleen via wifi): camera-upload naar
  "Camera-uploads", en één map van het toestel in twee richtingen gelijk met een map op het
  platform, met conflictkopieën en de prullenbak (`sync/FolderSync.kt`).

### Toestel

- **Android TV** (0.2.10): dezelfde APK, in de tv-launcher; bedienen met de afstandsbediening.
- Snelkoppelingen op het icoon: muziek, offline, live tv (0.2.17).
- **Updates:** bij de start vraagt de app het platform naar de nieuwste versie; na de download
  kijkt ze de sha256 na (0.2.5).
- **Vaste debug-sleutel** (`debug.keystore`): vanaf 0.2 installeert elke nieuwe APK over de
  vorige. Van 0.1 naar 0.2 moet je de oude app één keer verwijderen.

## Bouwen

Er is geen Android Studio nodig: GitHub bouwt de APK bij elke push naar `apps/android`
(workflow **Android-app**). Download hem onder Actions → de laatste run → Artifacts →
`platform-android`.

- `platform-android-debug.apk`: altijd; installeerbaar (sta "onbekende bronnen" toe).
- `platform-android.apk`: alleen als de sleutel als geheim in het repo staat
  (`ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`).
  Een vaste sleutel is nodig om later updates over de oude app heen te installeren.

Zelf bouwen kan ook: `./gradlew assembleDebug` (JDK 17 en de Android SDK nodig).

## Op de downloadpagina

Vanzelf: de workflow zet elke build van `main`, de integratiebranch of een tag `clients-v*` in de
release `clients` van het repo (andere branches: alleen als artifact; zie `docs/runbooks/client-apps.md`), en het platform haalt
de nieuwste daar zelf op (bij de start en elke 6 uur; `app/client_fetch.py`) naar de map `apps`
van zijn data. De pagina `/apps` geeft ze dan van de eigen server. Meteen ophalen: een beheerder
doet `POST /api/v1/apps/refresh`.

## Licentie

GNU AGPL-3.0, net als de rest van het platform: zie [LICENSE](../../LICENSE).
