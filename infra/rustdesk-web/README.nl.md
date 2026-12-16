# RustDesk in de browser (infra/rustdesk-web)

[English](README.md) · Nederlands

De gratis RustDesk-desktopclient in een container met een virtueel scherm, te bedienen vanuit
de browser. Hoort bij de plugin **RustDesk (op afstand)**; zie `docs/rustdesk.md`.

1. `cp .env.example .env` en invullen: `WEB_PASSWORD`, `RUSTDESK_ID_SERVER`, `RUSTDESK_KEY`
   (de inhoud van `data/id_ed25519.pub` van `infra/rustdesk`).
2. Het startscript moet van root zijn (linuxserver slaat het anders over):
   `sudo chown root:root init/50-rustdesk-server.sh`.
3. `docker compose up -d`.
4. Beheer → Plugins → RustDesk → *Adres van RustDesk in de browser*:
   `https://<deze machine>:3001` (zelfondertekend certificaat) of `http://<deze machine>:3000`.
5. Tab **Op afstand** → **RustDesk in de browser**: log in met `WEB_USER`/`WEB_PASSWORD`, typ
   het ID van de andere computer en verbind.

Poorten: TCP 3000/3001, alleen in het LAN. Image: `lscr.io/linuxserver/rustdesk` (amd64 en
arm64), vaste tag in `.env` (`RUSTDESK_WEB_VERSION`). Data (ID, instellingen) in `./config`.
