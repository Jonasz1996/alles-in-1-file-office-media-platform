# Gaming: Moonlight Web (plugin `gaming`)

Streamen van een Sunshine-pc naar de browser. Het platform heeft de tab **Gaming**; het streamen
zelf doet **Moonlight Web** ([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream),
GPL-3.0) in deze losse container. Uitleg en keuzes: [docs/gaming.md](../../docs/gaming.md).

## Installeren

1. Op een machine in het LAN met Docker (bv. jbogaertmedia2):
   ```bash
   cp .env.example .env    # LAN_ADDRESS = IP van deze machine
   docker compose up -d
   ```
2. Open `http://<LAN_ADDRESS>:8080`, maak een gebruiker (de eerste is beheerder).
3. Voeg je Sunshine-pc toe (adres van de pc, poort leeg = standaard), klik op het pc-icoon en vul
   de code in bij Sunshine (PIN-pagina).
4. In het platform: **Beheer → Plugins → Gaming (Moonlight)** aanzetten, adres
   `http://<LAN_ADDRESS>:8080`.

## Poorten

- TCP 8080: de webpagina en de signalering (WebSocket).
- UDP 40000-40100: WebRTC (beeld, geluid, invoer).

Buiten het LAN (via media.jbogaert.be) werkt WebRTC alleen met een TURN-server of met die
UDP-poorten open naar buiten; zie `docker-compose.with-turn.yaml` van het project. Standaard: alleen LAN.
