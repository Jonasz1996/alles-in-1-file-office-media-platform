# apps/android: de Android-app

Fase 11, stap 10 (gebouwd vanaf 23-11-2026). Kotlin, Jetpack Compose, Media3/ExoPlayer en
WorkManager. Eén app voor media (zoals Plex of Jellyfin) en je bestanden (zoals de Nextcloud-app).

## Wat ze kan (versie 0.1)

- **Inloggen:** adres van het platform, e-mail, wachtwoord en de code van 2FA. De tokens staan
  versleuteld (Android Keystore); het refresh-token wordt bij elk gebruik vervangen.
- **Media:** de start met rijen (verder kijken, volgende aflevering, net toegevoegd, per
  bibliotheek), bibliotheken, series met seizoenen. Afspelen met ExoPlayer: direct of HLS
  (remux/transcode) van het platform, met het profiel `android-exo`. Voortgang elke 10 s en bij
  pauze/stop/einde (verder kijken op een ander toestel). Knop "Intro overslaan".
- **Bestanden:** mappen openen, een bestand downloaden (naar Downloads), bestanden uploaden.
- **Synchroniseren** (op de achtergrond, elk uur, standaard alleen via wifi):
  - camera-upload: nieuwe foto's en video's naar "Camera-uploads" op het platform;
  - één map van het toestel in twee richtingen gelijk met een map op het platform (zelfde naam),
    met conflictkopieën en weggooien naar de prullenbak (zie `sync/FolderSync.kt`).

## Nieuw in 0.2 (29-11-2026)

- **Audio en ondertitels kiezen:** de knop rechtsboven in de speler. Bij direct afspelen kiest
  ExoPlayer in het bestand; bij HLS vraagt de app een nieuwe sessie met dat audiospoor op dezelfde
  plek. Ondertitels als beeld (PGS, VobSub) brandt de server in. De gekozen taal geldt ook voor
  de volgende film (ook offline).
- **Muziek:** een eigen tab met de muziekbibliotheken, albums en nummers. Speelt op de
  achtergrond door (melding, vergrendelscherm, koptelefoon), met een balk onderaan
  (`music/MusicService.kt`, `music/MusicScreens.kt`).
- **Profielen:** met meer dan één profiel vraagt de app "Wie kijkt er?" bij elke start. Vanuit
  een profiel zonder kinderslot: profielen maken, aanpassen (naam, kijkwijzer, pincode) en
  verwijderen.
- **Offline films:** ook een downloadknop per aflevering; de ondertitels gaan mee (als .vtt
  naast de film); de lijst toont wat nog binnenkomt (procent, stoppen); de speler onthoudt per
  film waar je was.
- **Chromecast:** de cast-knop in de speler (Default Media Receiver van Google, geen eigen
  ontvanger). De Chromecast haalt de stroom zelf bij het platform, dus moet hij het adres van
  het platform kunnen bereiken. Hij krijgt altijd HLS met H.264 en AAC stereo. Losse ondertitels
  (tekst) gaan als tekstsporen mee en wisselen zonder nieuwe sessie; beeld-ondertitels brandt de
  server in. Op een toestel zonder Google Play-services is
  er geen cast-knop.
- **Update-check:** bij de start vraagt de app het platform welke versie het heeft; is die
  nieuwer, dan één keer per versie de vraag om ze te downloaden (melding → installeren).
- **Offline voortgang (0.2.1):** wat je offline kijkt, gaat naar het platform zodra er weer
  verbinding is (bij het sluiten van de speler, de start van de app of de offline-pagina). Alleen
  voor films die met 0.2.1 of later gedownload zijn (die hebben een `.json` met de node-id).
- **Alleen via wifi (0.2.3):** bovenaan de offline-pagina; standaard aan. Een download die
  begint op mobiele data wacht dan tot er wifi is. De pagina toont ook de vrije ruimte.
- **Beeld-in-beeld (0.2.4):** druk tijdens een film, offline film of live tv op "home" en de
  video speelt door in een klein venster (zonder knoppen). Veeg het venster weg en de video
  pauzeert. Niet tijdens het casten.
- **Controle van updates (0.2.5):** na de download van een nieuwe APK kijkt de app de sha256
  na tegen die van het platform (`GET /api/v1/apps/sha256`). Klopt ze niet, dan gaat de
  download weg met een melding. De desktop-app (0.2.1) doet hetzelfde voor ze installeert.
- **Zoeken in een bibliotheek (0.2.6):** een zoekveld boven de posters; de server filtert op
  een stuk van de titel (`GET /api/v1/media/libraries/{id}/items?q=…`), met het kinderslot van
  het profiel.
- **Waarschuwing bij http (0.2.7):** is het platform-adres http (geen https) en geen adres in
  je eigen netwerk (192.168.x.x, 10.x, localhost, .lan, …), dan zegt het inlogscherm dat je
  wachtwoord leesbaar over het internet gaat.
- **Spoelen en snelheid (0.2.14):** dubbeltik links of rechts in het beeld spoelt 10 s terug of
  vooruit. De afspeelsnelheid (0,25× tot 2×) zit onder het tandwiel van de speler.
- **Android TV (0.2.10):** installeer dezelfde APK op een Android TV of Google TV (bv. met
  "Downloader" of `adb install`). De app staat in de tv-launcher; met de pijltjes kies je een
  poster (rand eromheen), OK opent, en in de speler tonen de pijltjes of OK de knoppen.
- **Stijl van de ondertitels (0.2.9):** in de keuze van audio en ondertitels (knop rechtsboven)
  kies je de grootte en of de tekst op een donker vlak staat. Geldt ook voor offline films.
- **Wachtrij van de muziek (0.2.8):** tik op de muziekbalk voor de wachtrij: vorige/volgende,
  herhalen (uit, alles, dit nummer), willekeurig, en een nummer kiezen.
- **Vaste debug-sleutel** (`debug.keystore`): vanaf 0.2 installeert elke nieuwe APK over de
  vorige. Van 0.1 naar 0.2 moet je de oude app één keer verwijderen (die had een andere sleutel).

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

Vanzelf: de workflow zet elke build in de release `clients` van het repo, en het platform haalt
de nieuwste daar zelf op (bij de start en elke 6 uur; `app/client_fetch.py`) naar de map `apps`
van zijn data. De pagina `/apps` geeft ze dan van de eigen server. Meteen ophalen: een beheerder
doet `POST /api/v1/apps/refresh`.
