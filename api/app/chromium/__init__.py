"""Browser (plugin chromium, docs/browser.md, Jonas 7-12): één Chromium in een container
(infra/browser: linuxserver/chromium, gestreamd met Selkies), van overal te gebruiken in dezelfde
sessie, volledig scherm zoals een console.

Waarom een eigen hostnaam (optie address, bv. https://browser.jbogaert.be) en geen pad onder het
platform: de container draait Chromium zonder zijn sandbox (--no-sandbox, zoals elke
linuxserver-desktop) en surft naar willekeurige sites. Een lek in Chromium geeft dan code in de
container, en die container levert ook de pagina's (HTML en JavaScript) van de browser. Op het
adres van het platform zou die code bij de login van het platform kunnen: zelfde origin. Op een
eigen hostnaam is het een andere origin; wat de container ook stuurt, het blijft daar.

- host.py: alles op die hostnaam (haakpunt own_host, main.OwnHosts): het ticket inwisselen voor
  het cookie, daarna elk verzoek doorgeven aan de container, ook de WebSockets (via de tunnel van
  app/office/tunnel.py).
- gate.py: het ticket (60 s, één keer) en het cookie (12 uur), en wie erin mag: een beheerder die
  niet uitgelogd of geblokkeerd is, met 2FA als het beleid dat eist.
- app/routers/chromium.py: GET /api/v1/chromium (de stand) en POST /api/v1/chromium/ticket.
"""

PLUGIN = "chromium"
