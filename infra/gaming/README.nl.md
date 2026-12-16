# Gaming: Moonlight Web (plugin `gaming`)

[English](README.md) · Nederlands

Streamen van een Sunshine-pc naar de browser. Het platform heeft de tab **Gaming** met Moonlight
Web ingebed; het streamen zelf doet **Moonlight Web**
([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream), GPL-3.0) in deze
losse container. Uitleg en keuzes: [docs/gaming.md](../../docs/gaming.md).

`platform/` is de aanvulling van het platform: `start.sh` (entrypoint) zet `platform.js` in de
pagina's van Moonlight Web. Dat geeft standaard muis Relative, volledig scherm bij de eerste klik
(de muis zit dan vast), H.265 als de browser het kan, en ingebed in media opent een spel in
hetzelfde kader. Het image zelf verandert niet.

## Installeren

1. Op een machine in het LAN met Docker, in deze map (met `platform/` erbij):
   ```bash
   cp .env.example .env    # LAN_ADDRESS = IP van deze machine
   docker compose up -d
   docker compose logs | grep platform   # "aanvulling staat in index.html" en "... stream.html"
   ```
2. Zet Moonlight Web met https achter je proxy, op **hetzelfde domein als media**, bv.
   `https://moonlight.<jouw domein>` naast `https://media.<jouw domein>`:
   - Nginx Proxy Manager: nieuwe Proxy Host, doel `http://<LAN_ADDRESS>:8080`,
     **Websockets Support aan**, SSL-certificaat (Let's Encrypt) en Force SSL.
   - Zet de proxy zelf geen `X-Frame-Options` of `frame-ancestors` (dan kan media het niet
     inbedden).
   - Moonlight Web hoeft niet van buitenaf bereikbaar te zijn: een toegangslijst die alleen het
     LAN toelaat mag.
   Waarom: media draait via https (een http-kader blokkeert de browser), en Moonlight Web bewaart
   zijn login als cookie met `SameSite=Strict`, die de browser in een kader alleen op dezelfde
   site gebruikt. Controllers werken ook alleen via https.
3. Open `https://moonlight.<jouw domein>`, maak een gebruiker (de eerste login wordt beheerder).
4. Voeg je Sunshine-pc toe (adres van de pc, poort leeg = standaard), klik op het pc-icoon en vul
   de code in bij Sunshine (PIN-pagina).
5. In het platform: **Beheer → Plugins → Gaming (Moonlight)** aanzetten, adres
   `https://moonlight.<jouw domein>`.

Zonder proxy (alleen `http://<LAN_ADDRESS>:8080`) werkt Gaming nog in een eigen venster, niet
ingebed.

## Bijwerken

`docker compose pull && docker compose up -d`. Een nieuwe versie van Moonlight Web
(`MOONLIGHT_WEB_VERSION`) krijgt de aanvulling vanzelf; zegt de log "aanvulling NIET in ... gezet",
dan veranderde de opbouw van de pagina's en opent een spel weer in een nieuw tabblad.

## Poorten

- TCP 8080: de webpagina en de signalering (WebSocket), via de proxy.
- UDP 40000-40100: WebRTC (beeld, geluid, invoer), rechtstreeks naar deze machine.

Buiten het LAN werkt WebRTC alleen met een TURN-server of met die UDP-poorten open naar buiten;
zie `docker-compose.with-turn.yaml` van het project. Standaard: alleen LAN.
