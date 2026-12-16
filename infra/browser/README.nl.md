# Browser (infra/browser)

[English](README.md) · Nederlands

Eén Chromium die blijft draaien in een container, getoond in je eigen browser (Selkies). Hoort bij
de plugin **Browser (Chromium)**; zie `docs/browser.md`.

1. `cp .env.example .env` en invullen: `BROWSER_PASSWORD` (lang en willekeurig, je typt het nooit
   zelf: `openssl rand -base64 30`) en `BROWSER_ORIGIN` (het eigen adres, bv.
   `https://browser.example.com`).
2. `docker compose up -d`. De map `init/` gaat mee (een script dat bij elke start Thunar erbij zet,
   de mappen Downloads en Extensies maakt en je eigen extensies laadt); de eerste start van een
   nieuwe container heeft daarvoor internet nodig.
3. Nginx Proxy Manager: een nieuwe Proxy Host voor `browser.example.com` naar **het platform**
   (hetzelfde doel als `media.example.com`, niet naar deze container), **Websockets Support** aan,
   een certificaat op het tabblad SSL. Het platform moet NPM vertrouwen
   (`PLATFORM_TRUSTED_PROXIES`, zie `docs/runbooks/office.md`); voor office is dat al zo.
4. Beheer → Plugins → **Browser (Chromium)**: aanzetten, *Eigen adres* = `BROWSER_ORIGIN`,
   *Adres van de container* = `http://<deze machine>:3000`, gebruiker en wachtwoord = `BROWSER_USER`
   en `BROWSER_PASSWORD`.
5. Menu **Meer → Browser** → **Browser openen**.

## Voor ClusterForge

| | |
|---|---|
| Image | `lscr.io/linuxserver/chromium:227704bc-ls67` (Chromium 156, amd64 en arm64) |
| Poort | TCP 3000 (http), alleen in het LAN voor het platform; niet naar buiten doorsturen |
| Token | `PASSWORD` (basic auth) met `CUSTOM_USER=platform`; hetzelfde in de plugin-opties |
| Verplicht | `SELKIES_ALLOWED_ORIGINS` = het eigen adres (`https://browser.example.com`) |
| Verder | `shm_size: 1gb`, `HARDEN_DESKTOP=true`, `SELKIES_FILE_TRANSFERS=upload,download`, `SELKIES_UI_SIDEBAR_SHOW_FILES=true`, `SELKIES_PRINTING_ENABLED=true`, `TZ`, `LC_ALL=nl_BE.UTF-8`, `PUID`/`PGID` |
| Bestanden (8-12) | `SELKIES_FILE_MANAGER_PATH=/config/Downloads`, `SELKIES_DESKTOP=true`, `SELKIES_DESKTOP_TERMINALS=false`, `SELKIES_DESKTOP_RUN_COMMAND=false`, optioneel `BROWSER_NAS` (bv. `smb://192.168.1.5/media`, zonder wachtwoord) |
| Init-script | `init/50-bestanden.sh` uit deze map, alleen lezen gemount op `/custom-cont-init.d` (eigenaar root, uitvoerbaar: anders slaat het image het over) |
| Internet | uitgaand naar de Debian-pakketbronnen bij de eerste start van een nieuwe container (Thunar); zonder start de browser gewoon, zonder Thunar |
| Data | `/config` (het profiel: tabbladen, logins, extensies en hun instellingen, downloads, Thunar); één node, geen replica nodig |
| Middelen | 2 cores en 2 GB RAM is genoeg voor een paar tabbladen; geen GPU nodig |

Eén container, op één node: er is één sessie. Een tweede kopie zou een tweede, lege browser zijn.

## Veiligheid

- Chromium draait zonder zijn eigen sandbox (`--no-sandbox`, zoals elke linuxserver-desktop). Een
  lek in Chromium geeft dus code in deze container. Daarom staat de browser op een eigen adres en
  niet onder het platform: zo kan zo'n lek nooit bij je login van het platform.
- `HARDEN_DESKTOP` haalt de terminal, sudo en de opdrachten via de WebSocket weg; het init-script
  doet dat opnieuw voor wat het erbij zet (geen `exo-open` of `xdg-open`, geen terminal in het
  menu). Thunar kan wel een bestand uitvoeren als de gewone gebruiker van de container (geen root):
  alleen beheerders komen in de browser.
- Thunar praat SMB zelf (GVFS, in de container): geen FUSE, geen mount, geen extra rechten. Het
  wachtwoord van de NAS staat niet in `.env`: Thunar vraagt het (er is geen sleutelring om het te
  bewaren).
- Bewaarde wachtwoorden staan zonder sleutelring in `/config` (`--password-store=basic`): houd die
  map privé, en gebruik liever een wachtwoordbeheerder.
- Werk het image bij zoals de andere: een nieuwe tag in `.env` (`CHROMIUM_VERSION`), dan
  `docker compose up -d`. Een oude Chromium is het grootste risico.
