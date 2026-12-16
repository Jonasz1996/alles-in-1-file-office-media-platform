# RustDesk-server (plugin `rustdesk`)

[English](README.md) · Nederlands

Eigen ID- en relayserver voor [RustDesk](https://rustdesk.com) (OSS, AGPL-3.0), zodat
verbindingen niet over de publieke servers van RustDesk gaan. Uitleg: [docs/rustdesk.md](../../docs/rustdesk.md).

1. Op een machine in het LAN met Docker: `docker compose up -d` in deze map.
2. `cat data/id_ed25519.pub`: dat is de sleutel.
3. Platform: **Beheer → Plugins → RustDesk** aan, *ID-server* = IP of naam van deze machine,
   *Sleutel* = de inhoud van `id_ed25519.pub`.
4. Op elk toestel: RustDesk installeren, Instellingen → Netwerk → ID/relayserver: de waarden van
   de tab **Op afstand** in het platform.

Buiten huis: TCP 21115-21117 en UDP 21116 doorsturen naar deze machine (of alleen in het LAN
gebruiken).
