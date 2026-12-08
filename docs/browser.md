# Browser (plugin `chromium`)

Vraag van Jonas (7-12): een ingebouwde Chromium-browser, zodat hij van overal verder kan in
dezelfde browsersessie, met de mogelijkheid om volledig scherm te gaan zoals de Proxmox-console.

## Opbouw

- **Container** (`infra/browser`): één Chromium die blijft draaien, met beeld, geluid, muis en
  toetsenbord over een WebSocket naar je eigen browser (Selkies, in het image
  `lscr.io/linuxserver/chromium`, vaste tag). Tabbladen, logins, cookies en downloads staan in
  `/config` en blijven bewaard. Poort TCP 3000, alleen in het LAN, met basic auth.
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

## Wat bewust niet

- Geen browser per gebruiker: er is één sessie, alleen voor beheerders.
- Geen iframe in het platform: de CSP van het platform blijft vast, en het eigen adres is net de
  scheiding.
- Chromium zelf bijwerken gaat met een nieuwe tag van het image (`CHROMIUM_VERSION`), zoals de
  andere containers; het platform doet dat niet.
