# Gaming (plugin `gaming`)

Vraag van Jonas (6-12): een Gaming-tab die via de browser streamt naar Sunshine-servers
(Moonlight). Keuze van Jonas (7-12): **Moonlight Web als losse container**, niet zelf het
Moonlight-protocol bouwen.

## Opbouw

```
browser ──https── platform (tab Gaming: adres + status)
   │
   └──http :8080 + WebRTC UDP 40000-40100── Moonlight Web (infra/gaming) ──Moonlight── Sunshine-pc
```

- **Moonlight Web** ([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream),
  GPL-3.0, Rust): een losse container met een vaste versie (`infra/gaming/compose.yaml`), niet in
  het basisimage. Gebruikers, pc's en koppelingen staan in zijn eigen `data.json` (volume).
- **Platform**: plugin `gaming` (standaard uit; categorie integratie). Optie *Adres van Moonlight
  Web*. `GET /api/v1/gaming` geeft het adres en of het antwoordt (één GET, 3 s timeout, 30 s
  onthouden). Tab **Gaming** (`/gaming`, niet voor gasten) met de status en de knop **Spelen**,
  die Moonlight Web in een eigen venster opent.

## Waarom een eigen venster en geen iframe

- De CSP van de web-app was vast (`frame-src 'self' https://www.youtube-nocookie.com`, ook in
  `web/nginx.conf`). Sinds bugfixronde 8/12 kan een plugin een eigen adres laten inbedden
  (`frame_option`, `docs/inbedden.md`), maar de twee punten hieronder blijven gelden.
- Het platform draait via https (media.jbogaert.be), Moonlight Web op http in het LAN: een
  http-iframe in een https-pagina blokkeert de browser (gemengde inhoud).
- De eigen server (`serve.py`) laat alleen de office-tunnel een WebSocket openen; doorgeven via
  het platform zou de kern raken.

Login: Moonlight Web heeft eigen gebruikers. Een enkele login via het platform (header
`X-Forwarded-User`) kan pas met een vertrouwde proxy ervoor; niet in deze stap.

## Installeren

Zie `infra/gaming/README.md`. ClusterForge: de container hoort op een node in het LAN (bv.
jbogaertmedia2) met TCP 8080 en UDP 40000-40100 open in het LAN. Buiten huis: TURN-server of
UDP naar buiten (niet standaard).
