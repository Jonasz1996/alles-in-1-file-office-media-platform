# RustDesk in the browser (infra/rustdesk-web)

English · [Nederlands](README.nl.md)

The free RustDesk desktop client in a container with a virtual screen, controlled from the
browser. Belongs to the plugin **RustDesk (remote)**; see `docs/rustdesk.md`.

1. `cp .env.example .env` and fill in: `WEB_PASSWORD`, `RUSTDESK_ID_SERVER`, `RUSTDESK_KEY`
   (the contents of `data/id_ed25519.pub` of `infra/rustdesk`).
2. The start script must be owned by root (linuxserver skips it otherwise):
   `sudo chown root:root init/50-rustdesk-server.sh`.
3. `docker compose up -d`.
4. Admin → Plugins → RustDesk → *Address of RustDesk in the browser*:
   `https://<this machine>:3001` (self-signed certificate) or `http://<this machine>:3000`.
5. Tab **Remote** → **RustDesk in the browser**: sign in with `WEB_USER`/`WEB_PASSWORD`, type the
   ID of the other computer and connect.

Ports: TCP 3000/3001, LAN only. Image: `lscr.io/linuxserver/rustdesk` (amd64 and arm64), fixed
tag in `.env` (`RUSTDESK_WEB_VERSION`). Data (ID, settings) in `./config`.
