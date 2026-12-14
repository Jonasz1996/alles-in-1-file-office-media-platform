# Browser (plugin `chromium`)

Vraag van Jonas (7-12): een ingebouwde Chromium-browser, zodat hij van overal verder kan in
dezelfde browsersessie, met de mogelijkheid om volledig scherm te gaan zoals de Proxmox-console.

## Opbouw

- **Container** (`infra/browser`): één Chromium die blijft draaien, met beeld, geluid, muis en
  toetsenbord over een WebSocket naar je eigen browser (Selkies, in het image
  `lscr.io/linuxserver/chromium`, vaste tag). Tabbladen, logins, cookies en downloads staan in
  `/config` en blijven bewaard. Poort TCP 3000, alleen in het LAN, met basic auth. Rond Chromium
  staat een bureaublad met een taakbalk en Thunar als bestandsbeheer, en Chromium laadt je eigen
  extensies uit de map Extensies (Jonas 8-12, zie *Bestanden en NAS* en *Eigen extensies*).
- **Platform**: plugin `chromium` (categorie integratie, standaard **uit**, alleen beheerders).
  Opties: *Eigen adres* (`address`, bv. `https://browser.jbogaert.be`), *Adres van de container*
  (`url`, bv. `http://192.168.10.150:3000`), *Gebruiker* en *Wachtwoord* (de basic auth van de
  container).
- **Pagina** **Meer → Browser** (`/browser`): de stand van de container (werkt, wachtwoord
  klopt niet, antwoordt niet, niet ingesteld) en de knop **Browser openen**, die de browser opent
  op het eigen adres, in een eigen venster over het hele scherm (zie Gebruik).

## Waarom een eigen adres

Chromium draait in de container zonder zijn eigen sandbox (zoals elke linuxserver-desktop), en
de pagina die je ziet (de Selkies-client) komt uit de container. Zat die onder het adres van het
platform, dan kon een lek in Chromium, of een gekaapte container, via jouw ingelogde venster de
API van het platform gebruiken als jij. Op een eigen adres (een andere origin) kan dat niet: de
login, de cookies en de opslag van het platform zijn daar niet te lezen.

- Op het eigen adres antwoordt het platform alleen voor de browser. Geen API, geen pagina's van
  het platform: de middleware `OwnHosts` stuurt elk verzoek voor die hostnaam naar de haak
  `own_host` van de plugin, en de tunnel (`app/office/tunnel.py`) doet hetzelfde voor de
  WebSocket.
- Inloggen gaat met een ticket: **Browser openen** vraagt het platform om een ticket (1 minuut
  geldig, één keer te gebruiken), het eigen adres ruilt dat in voor een cookie
  `platform_browser` (HttpOnly, SameSite=Strict, Secure, 12 uur, alleen voor dat adres).
- Elke 15 seconden kijkt het platform opnieuw: afgemeld, sessie ingetrokken, geen beheerder meer
  of uitgeschakeld, dan gaat de browser dicht, ook een open WebSocket. Na 15 minuten zonder
  verkeer sluit de WebSocket vanzelf; de browser blijft draaien.
- Het platform stuurt alles door met de basic auth van de container (die zie je zelf nooit). Het
  laat geen cookies voor andere adressen door, en downloads gaan altijd als bestand (nooit als
  pagina op het eigen adres).
- Het eigen adres mag nooit het adres van het platform zijn: Beheer → Plugins weigert dat, anders
  sluit je jezelf buiten.

## Instellen

1. De container: zie `infra/browser/README.md` (wachtwoord, eigen adres, `docker compose up -d`),
   of in ClusterForge met de tabel daar.
2. Nginx Proxy Manager: een nieuwe Proxy Host voor het eigen adres naar **het platform** (hetzelfde
   doel als `media.jbogaert.be`, niet naar de container), **Websockets Support** aan, een
   certificaat. Het platform moet NPM vertrouwen (`PLATFORM_TRUSTED_PROXIES`, zie
   `docs/runbooks/office.md`); voor office is dat al zo.
3. Beheer → Plugins → **Browser (Chromium)**: aanzetten en de vier opties invullen.
4. Menu **Meer → Browser** → **Browser openen**.

## Gebruik

- **Een eigen venster over het hele scherm**, zoals de Proxmox-console (Jonas 8-12): een
  pop-upvenster zonder tabbladen of werkbalk, zo groot als het scherm zonder taakbalk, op het
  scherm waar het platform open staat. Het beeld van Chromium past zich aan dat venster aan.
- **Echt volledig scherm**, ook zonder titelbalk: de knop in het zijpaneel van de browser
  (Selkies, links), of F11. Een ander venster mag dat niet voor je aanzetten; daarom deze stap.
  Het zijpaneel heeft ook het klembord, de bestanden (downloads van Chromium ophalen, bestanden
  uploaden), een toetsenbord op het scherm en de instellingen van beeld en geluid.
- **Dezelfde sessie overal**: opnieuw openen, ook op een ander toestel, toont dezelfde Chromium met
  dezelfde tabbladen. Twee vensters tegelijk zien hetzelfde scherm, zoals de Proxmox-console.
- **Afdrukken** in Chromium gaat via je eigen browser naar je eigen printer (de afdrukwachtrij
  van Selkies).
- Geen GPU: video kijken in deze browser kost processortijd van de machine met de container.

## Bestanden en NAS

Vraag van Jonas (8-12): een bestandsbeheer in de browser, om de NAS te koppelen (SMB) en daar op te
slaan, en zijn eigen extensie (VaultX Invuller) kunnen installeren.

- **Bureaublad**: rond Chromium staat het bureaublad van Selkies (`BROWSER_DESKTOP=true` in
  `.env`, standaard aan): een taakbalk, een menu linksonder en gewone vensters, zonder terminal en
  zonder opdrachtregel. Chromium opent er altijd gemaximaliseerd. `BROWSER_DESKTOP=false` geeft
  Chromium alleen, zoals eerst (dan zonder Thunar).
- **Thunar** (menu linksonder) is het bestandsbeheer. Het image heeft het niet: het script
  `infra/browser/init/50-bestanden.sh` zet het er bij elke start bij als het ontbreekt (`thunar`,
  `thunar-archive-plugin`, `xarchiver`, `7zip`, `gvfs-backends`). De eerste start van een nieuwe
  container duurt daardoor ±1 minuut langer en heeft internet nodig; zonder internet start de
  browser gewoon, zonder Thunar.
- **De NAS**: in Thunar Ctrl+L en bv. `smb://192.168.10.203/media` (ook `sftp://` en `davs://`).
  GVFS praat zelf SMB: geen mount en geen extra rechten voor de container. Thunar vraagt gebruiker
  en wachtwoord, en na een herstart van de container opnieuw (er is geen sleutelring). Adressen in
  `BROWSER_NAS` (gescheiden door spaties, zonder wachtwoord) staan als bladwijzer in de zijbalk van
  Thunar.
- **Opslaan op de NAS**: Chromium slaat op in Downloads; sleep of kopieer het daarna in Thunar naar
  de NAS. Rechtstreeks vanuit het opslaan-venster van Chromium naar de NAS gaat niet: dat vraagt
  een FUSE-mount in de container (`/dev/fuse` en `SYS_ADMIN`), en die rechten krijgt een Chromium
  zonder sandbox bewust niet. Wil je het toch (niet getest): koppel de share op de machine zelf
  (bv. op de Proxmox-host, als bind mount in de LXC, schrijfbaar voor `PUID`) en voeg in
  `compose.yaml` een volume toe, bv. `- /mnt/nas:/config/NAS`.
- **Downloads** (`/config/Downloads`) is de gedeelde map: de uploads uit het zijpaneel komen erin,
  de downloads van Chromium ook, en het zijpaneel (Bestanden) toont ze
  (`SELKIES_FILE_MANAGER_PATH`).
- **Zip's** uitpakken: rechtsklik op de zip in Thunar (xarchiver; ook 7z en tar).

## Eigen extensies

- Zet elke uitgepakte extensie in de map **Extensies** (`/config/Extensies/<naam>/manifest.json`,
  of één map dieper, zoals een zip soms uitpakt). Chromium laadt ze bij elke start, zonder
  ontwikkelaarsmodus (`/etc/chromium.d/platform-extensies`, uit het init-script). Een naam met
  spaties mag.
- Een nieuwe extensie: sluit Chromium en open hem opnieuw via het menu linksonder (of herstart de
  container).
- Bv. VaultX Invuller: de zip downloaden in de browser (of uploaden via het zijpaneel), in Thunar
  uitpakken naar Extensies, Chromium opnieuw openen, de extensie vastmaken in de werkbalk
  (puzzelstukje, punaise) en aanmelden met je kluis.
- Dezelfde map geeft altijd dezelfde extensie-ID. De instellingen en de opslag van een extensie
  staan in het profiel in `/config` en blijven bewaard, ook in een nieuwe container (getest: een
  teller in `chrome.storage.local` liep door over een herstart en over een nieuwe container).
- Laden via `chrome://extensions` (ontwikkelaarsmodus, Uitgepakte extensie laden) werkt ook en
  blijft ook bewaard, zolang de map in `/config` staat.
- Een extensie weg: haar map uit Extensies verwijderen en Chromium opnieuw openen.

## Problemen

- *Het venster werd geblokkeerd*: sta pop-ups toe voor het platform, of kies **In dit tabblad
  openen**.
- *Log eerst in via het platform* op het eigen adres: open de browser via **Meer → Browser**; een
  link van eerder is na 1 minuut verlopen.
- Het venster blijft verbinden of valt meteen weg: in NPM staat Websockets Support niet aan, of
  `PLATFORM_TRUSTED_PROXIES` mist NPM (dan ziet het platform http waar de browser https stuurt,
  en weigert het de WebSocket).
- Stand *wachtwoord klopt niet*: gebruiker en wachtwoord in de opties zijn niet die van de
  container (`BROWSER_USER`, `BROWSER_PASSWORD`).
- Stand *antwoordt niet*: de container draait niet of het adres klopt niet (`http://`, poort
  3000; https met het zelfondertekende certificaat van poort 3001 werkt niet).
- *Geen Thunar in het menu*: de container had bij de start geen internet (Debian-pakketbronnen);
  `docker compose logs browser` toont `browser: ... installeren lukte niet`. Herstart de container.
- *Extensie laadt niet*: `manifest.json` staat niet in `Extensies/<map>` (of één map dieper), of
  Chromium draaide al; sluit hem en open hem opnieuw via het menu.

## Wat bewust niet

- Geen browser per gebruiker: er is één sessie, alleen voor beheerders.
- Geen iframe in het platform: de CSP van het platform blijft vast, en het eigen adres is net de
  scheiding.
- Geen FUSE of mounts in de container (zie *Opslaan op de NAS*): de NAS gaat via Thunar.
- Chromium zelf bijwerken gaat met een nieuwe tag van het image (`CHROMIUM_VERSION`), zoals de
  andere containers; het platform doet dat niet.
