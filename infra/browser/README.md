# Browser (infra/browser)

Eén Chromium die blijft draaien in een container, getoond in je eigen browser (Selkies). Hoort bij
de plugin **Browser (Chromium)**; zie `docs/browser.md`.

1. `cp .env.example .env` en invullen: `BROWSER_PASSWORD` (lang en willekeurig, je typt het nooit
   zelf: `openssl rand -base64 30`) en `BROWSER_ORIGIN` (het eigen adres, bv.
   `https://browser.jbogaert.be`).
2. `docker compose up -d`.
3. Nginx Proxy Manager: een nieuwe Proxy Host voor `browser.jbogaert.be` naar **het platform**
   (hetzelfde doel als `media.jbogaert.be`, niet naar deze container), **Websockets Support** aan,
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
| Verplicht | `SELKIES_ALLOWED_ORIGINS` = het eigen adres (`https://browser.jbogaert.be`) |
| Verder | `shm_size: 1gb`, `HARDEN_DESKTOP=true`, `SELKIES_FILE_TRANSFERS=upload,download`, `SELKIES_UI_SIDEBAR_SHOW_FILES=true`, `SELKIES_PRINTING_ENABLED=true`, `TZ`, `LC_ALL=nl_BE.UTF-8`, `PUID`/`PGID` |
| Data | `/config` (het profiel: tabbladen, logins, downloads); één node, geen replica nodig |
| Middelen | 2 cores en 2 GB RAM is genoeg voor een paar tabbladen; geen GPU nodig |

Eén container, op één node: er is één sessie. Een tweede kopie zou een tweede, lege browser zijn.

## Veiligheid

- Chromium draait zonder zijn eigen sandbox (`--no-sandbox`, zoals elke linuxserver-desktop). Een
  lek in Chromium geeft dus code in deze container. Daarom staat de browser op een eigen adres en
  niet onder het platform: zo kan zo'n lek nooit bij je login van het platform.
- `HARDEN_DESKTOP` haalt de terminal, sudo en de opdrachten via de WebSocket weg.
- Bewaarde wachtwoorden staan zonder sleutelring in `/config` (`--password-store=basic`): houd die
  map privé, en gebruik liever een wachtwoordbeheerder.
- Werk het image bij zoals de andere: een nieuwe tag in `.env` (`CHROMIUM_VERSION`), dan
  `docker compose up -d`. Een oude Chromium is het grootste risico.
