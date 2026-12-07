# Op afstand: RustDesk (plugin `rustdesk`)

Vraag van Jonas (6-12): een RustDesk-tab voor remote control via de webclient. Zelfde aanpak als
Gaming (keuze Jonas 7-12): het zware werk in losse containers, het platform toont de tab.

## Opbouw

- **RustDesk-server** (`infra/rustdesk/compose.yaml`): `hbbs` (ID, TCP/UDP 21116, NAT-test 21115)
  en `hbbr` (relay, TCP 21117) van [rustdesk-server](https://github.com/rustdesk/rustdesk-server)
  (OSS, AGPL-3.0), vaste versie 1.1.16, host-netwerk. De sleutel staat in `data/id_ed25519.pub`.
- **Platform**: plugin `rustdesk` (standaard uit, categorie integratie) met de opties ID-server,
  sleutel en (optioneel) het adres van een webclient. `GET /api/v1/rustdesk` geeft de
  instellingen voor toestellen en of hbbs een TCP-verbinding op 21116 aanneemt (30 s onthouden).
  Tab **Op afstand** (`/op-afstand`, niet voor gasten): status, ID-server/relay/sleutel met
  kopieerknoppen, knop **Webclient openen** (eigen venster) en een link naar de downloads.

## Webclient

De officiële webclient van RustDesk met een eigen server zit in de betaalde Pro-versie; de OSS-server
heeft er geen. Daarom is het adres een optie: vul een webclient in die je zelf draait (via een
reverse proxy die `X-Real-IP` zet, poorten 21118/21119), of laat het leeg en gebruik de RustDesk-app.
Zonder webclient blijven 21118/21119 dicht (advies van RustDesk).

## Buiten huis

TCP 21115-21117 en UDP 21116 doorsturen naar de machine met de RustDesk-server, of alleen in het
LAN gebruiken. ClusterForge: niets nodig tenzij de containers via CF draaien.
