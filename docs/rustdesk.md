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

## RustDesk in de browser (Jonas 7-12)

De officiële webclient van RustDesk met een eigen server zit in de betaalde Pro-versie, en een
WASM-build kan geen gewone TCP/UDP. Daarom: de gratis RustDesk-desktopclient in een container
met een virtueel scherm (`infra/rustdesk-web`, image `lscr.io/linuxserver/rustdesk`, vaste tag),
getoond in de browser. Bij elke start zet `init/50-rustdesk-server.sh` de client op je eigen
ID-server, relay en sleutel (RustDesk2.toml), dus niets instellen in de client zelf.

- Poorten: TCP 3000 (http) en 3001 (https, zelfondertekend), alleen LAN.
- Login op de pagina: `WEB_USER`/`WEB_PASSWORD` (basic auth van de container). Het platform
  geeft geen token door; de knop opent het adres in een eigen venster (vaste CSP, geen iframe).
- In Beheer → Plugins → RustDesk: *Adres van RustDesk in de browser* = `https://<machine>:3001`.
  De tab Op afstand toont dan de knop **RustDesk in de browser**.
- Iets trager dan de app (beeld gaat twee keer over het netwerk), wel volledig gratis.
- ClusterForge (rol in het pakket "Remote & Gaming"): image en tag uit `.env.example`, env
  `WEB_PASSWORD` (geheim), `RUSTDESK_ID_SERVER`, `RUSTDESK_RELAY`, `RUSTDESK_KEY`, volume
  `/config` bewaren, `shm_size` 1 GB, script `init/` als root-bestand op
  `/custom-cont-init.d`.

## Buiten huis

TCP 21115-21117 en UDP 21116 doorsturen naar de machine met de RustDesk-server, of alleen in het
LAN gebruiken. ClusterForge: niets nodig tenzij de containers via CF draaien.
