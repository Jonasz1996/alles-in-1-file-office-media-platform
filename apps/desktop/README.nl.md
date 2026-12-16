# apps/desktop: de app voor Windows, Linux, Linux-telefoons en macOS

[English](README.md) · Nederlands

Fase 11, stap 11 (gebouwd vanaf 23-11-2026). Tauri 2: een klein Rust-programma met het venster
van het systeem (WebView2 op Windows, WebKitGTK op Linux). Dezelfde functies als de Android-app:

- **Het platform in een eigen venster:** bestanden, foto's, media met de speler (upscaling in de
  speler, ondertitels). Het venster toont de web-app van het platform zelf, dus elke update van
  het platform is er meteen.
- **Synchroniseren op de achtergrond** (`src-tauri/src/sync.rs`): één map van deze computer in
  twee richtingen gelijk met een map op het platform (zelfde naam), zoals de Nextcloud-client.
  Elke 15 minuten (instelbaar) en een paar seconden na een wijziging in de map. Conflicten
  worden een kopie ("naam (conflict …)"), weggooien gaat naar de prullenbak van het platform.
- **Updates** (0.2, `src-tauri/src/update.rs`): een minuut na de start en elke 6 uur vraagt de
  app aan het platform welke versie het heeft (`GET /api/v1/apps/versions`). Is die nieuwer,
  dan vraagt ze "Nu bijwerken?". Windows: het installatieprogramma downloaden en starten (de app
  sluit en komt bijgewerkt terug). Linux en macOS: het pakket (.deb, .dmg) downloaden en openen.
  Niet ingelogd voor het synchroniseren: het venster opent `/apps`. Met de hand: "Op updates
  controleren" in het systeemvak of op de pagina Instellingen.
- **Starten bij aanmelden (0.2.2):** vinkje in het menu van het systeemvak. De app start dan
  zonder venster (`--verborgen`) en synchroniseert. Windows: register (Run), Linux:
  `~/.config/autostart/platform.desktop`, macOS: `~/Library/LaunchAgents/org.platform.desktop.plist`.
- **Systeemvak:** het venster sluiten laat de app doorlopen; het menu daar heeft Platform openen,
  Instellingen, Nu synchroniseren en Afsluiten.

De instellingen (adres, het refresh-token, de map) staan in `%APPDATA%\org.platform.desktop`
(Windows) of `~/.config/org.platform.desktop` (Linux), alleen leesbaar voor de gebruiker.

## Virtuele bestanden (Windows, 0.4.0)

Een aparte keuze naast de gewone sync (Instellingen → *Virtuele bestanden*): de map
`%USERPROFILE%\Platform` is een sync root van de Cloud Files API (`src-tauri/src/virtueel.rs`,
crate `cloud-filter`). Windows vraagt de inhoud van een map (`fetch_placeholders`) en van een
bestand (`fetch_data`) pas als iemand ze opent; de app haalt ze van het platform. Alleen lezen:
de filter keurt verwijderen en hernoemen niet goed. Uitzetten haalt de registratie bij Windows
weg; de map zelf blijft (daarna mag je hem weggooien).

## Updates ondertekend (0.4.2)

Elke update is ondertekend met **minisign** (hetzelfde als de updater van Tauri). De workflow
ondertekent de bestanden met de geheime sleutel uit de geheimen van het repo en zet `<bestand>.sig`
in de release. De app heeft de publieke sleutel ingebouwd (`src-tauri/src/signature.rs`) en
installeert een update alleen als de sha256 én de handtekening kloppen. Een build zonder sleutel
kijkt alleen de sha256 na. De sleutel instellen: `docs/runbooks/client-apps.md`.

## De waarschuwing van SmartScreen herkennen (Windows)

Het installatieprogramma heeft geen code-signing-certificaat (dat kost elk jaar geld). Windows toont
daarom de eerste keer een blauw venster **"Windows heeft uw pc beschermd"**. Zo herken je dat het
de echte app is:

1. Je hebt het bestand zelf gedownload van **/apps op je eigen platform** (of de app vroeg zelf om
   bij te werken). Een bestand uit een mail, chat of andere site: niet openen.
2. Klik op **Meer informatie**. De app heet `platform-windows.exe` en de uitgever is
   **Onbekende uitgever**. Een andere naam of een andere uitgever: niet uitvoeren.
3. Wie zeker wil zijn: vergelijk de sha256 (PowerShell: `Get-FileHash .\platform-windows.exe`)
   met `windows` op `<platform>/api/v1/apps/sha256`.
4. Dan **Toch uitvoeren**. Bijwerken vanuit de app zelf vraagt dit niet meer telkens: de app
   controleert de handtekening zelf voor ze installeert.

## Bouwen

GitHub bouwt bij elke push naar `apps/desktop` (workflow **Desktop-app**):

- `platform-windows.exe`: installatieprogramma voor Windows 10 en 11 (per gebruiker, zonder
  beheerdersrechten). Niet ondertekend met een code-signing-certificaat: Windows SmartScreen
  vraagt de eerste keer "Toch uitvoeren" (zie hieronder hoe je herkent dat het de echte is).
- `platform-linux.deb`: voor Debian 12+, Ubuntu 22.04+ (`sudo apt install ./platform-linux.deb`).
- `platform-linux-arm64.deb` (stap 12): dezelfde app voor arm64, gebouwd op een arm-runner van
  GitHub. Voor telefoons met Droidian of postmarketOS (Phosh, Plasma Mobile) en bv. een
  Raspberry Pi. Op een telefoon (herkend aan `XDG_CURRENT_DESKTOP`, of met `PLATFORM_MOBIEL=1`)
  is er geen systeemvak: sluiten stopt de app, en de snelkoppeling **Platform-instellingen**
  (`platform-desktop --instellingen`) opent de instellingen. Het venster past vanaf 320 px
  breed; de web-app van het platform is zelf al geschikt voor een telefoon.
- `platform-macos.dmg` (stap 12): voor macOS 11+, Intel en Apple-chip in één app. Alleen
  ad-hoc ondertekend: Apple-registratie (Developer Program) kost geld. De eerste keer opent
  macOS hem pas na Systeeminstellingen → Privacy en beveiliging → Open toch; zegt macOS dat de
  app beschadigd is, dan `xattr -cr /Applications/Platform.app`.

iPhone en iPad krijgen geen eigen app: een app in de App Store vraagt een betaald account
(Apple Developer Program, 99 dollar per jaar), en met een gratis Apple ID werkt een eigen app
maar 7 dagen en moet je hem met een Mac en Xcode opnieuw installeren. In de plaats: het platform
zelf is een web-app; in Safari → Deel → Zet op beginscherm staat het als app op het beginscherm.

Zelf bouwen: Rust, Node 22 en op Linux `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev
librsvg2-dev`, dan `npx @tauri-apps/cli@2 build` in deze map.

## Op de downloadpagina

Vanzelf: de workflow zet elke build in de release `clients` van het repo, en het platform haalt
de nieuwste daar zelf op (bij de start en elke 6 uur; `app/client_fetch.py`) naar de map `apps`
van zijn data. De pagina `/apps` geeft ze dan van de eigen server. Meteen ophalen: een beheerder
doet `POST /api/v1/apps/refresh`.

## Licentie

GNU AGPL-3.0, net als de rest van het platform: zie [LICENSE](../../LICENSE).
