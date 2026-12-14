# Home Assistant en Eigen homepage (plugins `home-assistant` en `homepage`)

Vraag van Jonas (bugfixronde 8/12, punt 18): Home Assistant (homeassistant.jbogaert.be) in media
tonen. Besluit (6-12, herhaald 8-12): **HA-SSO blijft volledig apart**. Niets van SSO voor andere
apps in deze repo; media bedt Home Assistant alleen in of linkt ernaar, en inloggen gebeurt aan de
kant van Home Assistant (ook met de SSO-knop daar, `/mnt/project-files/home-assistant-sso/`).

Dezelfde bouwsteen toont ook een **eigen homepage** (een eigen startpagina, bv. een
Homepage-dashboard of een andere website).

## Wat de plugins doen

| Plugin | Menu | Pagina | Optie |
|---|---|---|---|
| `home-assistant` (Home Assistant) | Thuis, bovenaan | `/home-assistant` | *Adres van Home Assistant* |
| `homepage` (Eigen homepage) | Start | `/homepage` | *Adres van de homepage* |

- Beide **standaard uit** (Beheer → Plugins), categorie integratie, niet voor gasten.
- De pagina toont de site over de hele breedte in een iframe, met **Herladen** en **In eigen
  venster openen** (altijd beschikbaar, ook als inbedden niet lukt).
- `GET /api/v1/home-assistant` en `GET /api/v1/homepage` geven `{url}` (leeg als de beheerder
  nog niets invulde; de pagina wijst dan naar Beheer → Plugins). Gasten: 403 `guest`.
- Het platform maakt **geen verbinding** met de site en logt nergens in: de browser van de
  gebruiker laadt de site rechtstreeks.

## De CSP

De web-app laat alleen ingebedde pagina's toe die in `frame-src` staan. Zolang een van deze
plugins aan staat en een geldig http(s)-adres heeft, voegt de server **alleen de origin** van dat
adres toe (`plugins.frame_sources`, `main.web_csp`; `Plugin.frame_option` in de catalogus). Een
adres met een login erin, een ongeldige poort of tekens die niet in een hostnaam horen, telt niet.
Zonder zo'n plugin is de CSP precies die van `web/nginx.conf` (test `test_csp_nginx.py`).

De CSP hoort bij het geladen document. Wie de plugin net aanzette of het adres wijzigde, heeft
in een open tabblad nog de oude; blokkeert de browser het frame daarom, dan herlaadt de pagina
één keer vanzelf (hooguit één keer per 30 s, daarna een melding).

Het iframe heeft een `sandbox`: de site draait in haar eigen origin (scripts, inloggen,
formulieren, pop-ups, downloads), maar mag het tabblad van het platform alleen na een klik van de
gebruiker wegnavigeren.

## Home Assistant instellen

1. **Inbedden toestaan.** Home Assistant stuurt standaard `X-Frame-Options`, dan blijft het frame
   leeg ("weigert verbinding"). Vanaf Home Assistant 2026.8: **Instellingen → Systeem → Netwerk**,
   bij *HTTP server* **Send X-Frame-Options** uitzetten. Daarvoor: in `configuration.yaml`

   ```yaml
   http:
     use_x_frame_options: false
   ```

   en Home Assistant herstarten. Zet de proxy (Nginx Proxy Manager) zelf geen `X-Frame-Options`
   of `frame-ancestors`, dan is dat genoeg.
2. **https-adres gebruiken.** Media draait via https: een `http://`-adres toont de browser niet
   ingebed (gemengde inhoud); de pagina zegt dat. In eigen venster openen werkt wel.
3. Plugin **Home Assistant** aanzetten bij Beheer → Plugins en het adres invullen, bv.
   `https://homeassistant.jbogaert.be` (een pad mag: `/lovelace/thuis`).

Stuurt de proxy van Home Assistant zelf `frame-ancestors`, zet het adres van media erin.

## Inloggen (knop Inloggen)

Authentik weigert bewust ingebed te worden (`X-Frame-Options: DENY`, tegen clickjacking) en dat
blijft zo. Daardoor werkt de SSO-knop van Home Assistant niet binnen het kader (Jonas 8-12). Media
en Home Assistant onder hetzelfde domein (jbogaert.be) zijn voor de browser wel dezelfde site, dus
venster en kader delen de login van Home Assistant. Daarom:

1. Zie je in het kader het inlogscherm, klik dan op **Inloggen** (bovenaan, naast Herladen). De
   login van Home Assistant opent in een apart venster (`window.open`, naam `platform-ha-login`),
   in het midden van media. Media toont "Log in in het venster dat net openging...".
2. Log daar in zoals altijd (ook met SSO). Laat Home Assistant je login onthouden: alleen dan
   bewaart de frontend ze in de browser (`hassTokens`) en ziet het kader ze.
3. Het venster sluit vanzelf als de helper van Home Assistant geïnstalleerd is
   (`infra/home-assistant/`), anders sluit je het zelf. Media herlaadt dan het kader en Home
   Assistant staat er, ingelogd.

Media kijkt alleen of het venster nog open is (`window.closed`), luistert naar het bericht van de
helper (`postMessage` met alleen `{type: "platform-ha-ingelogd"}`, enkel van de origin van Home
Assistant) en herlaadt het kader ook als je terugkomt naar media terwijl het venster open staat.
Gaat de login langs een site met `Cross-Origin-Opener-Policy`, dan ziet media het venster
onderweg "dicht" gaan; het kader herlaadt dan ook de eerstvolgende keer dat je terugkomt naar
media (binnen 10 minuten). Media leest niets van Home Assistant en kent geen tokens: er zit geen
SSO-code in media. Houdt de browser het venster tegen, dan zegt media dat (pop-ups toestaan, of
In eigen venster openen).

Niet ingebed: de microfoon (Assist met spraak) en andere toestemmingen van de browser; daarvoor
In eigen venster openen.

## Eigen homepage

Plugin **Eigen homepage** aanzetten en het https-adres invullen. De site moet inbedden toestaan
(geen `X-Frame-Options: DENY/SAMEORIGIN` en geen `frame-ancestors` die media uitsluit). Links op
de homepage met `target="_blank"` openen een nieuw tabblad; `target="_top"` vervangt na een klik
het tabblad van media.

## Testen

- `api/tests/test_inbedden.py`: manifest, `origin_of` (ook pogingen om de CSP-header open te
  breken), de CSP en ETag met de plugin aan en uit, de API (uit = 404, gast = 403).
- `web/src/inbedden/embed.test.ts`: gemengde inhoud en origins, plaats van het inlogvenster,
  welk bericht "login klaar" betekent.
- `e2e/test_inbedden.py`: twee nagebootste sites; Thuis → Home Assistant toont de eerste in het
  frame; een ander adres terwijl de app open staat: één keer herladen, dan de tweede. Een
  nagebootste Home Assistant voor Inloggen: met de helper (venster sluit vanzelf), zonder (zelf
  sluiten) en een SSO-stap met `Cross-Origin-Opener-Policy` (herladen bij terugkomen).
