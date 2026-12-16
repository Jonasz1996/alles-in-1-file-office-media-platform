# RustDesk server (plugin `rustdesk`)

English · [Nederlands](README.nl.md)

Your own ID and relay server for [RustDesk](https://rustdesk.com) (OSS, AGPL-3.0), so
connections do not go through RustDesk's public servers. Explanation: [docs/rustdesk.md](../../docs/rustdesk.md).

1. On a machine in the LAN with Docker: `docker compose up -d` in this folder.
2. `cat data/id_ed25519.pub`: that is the key.
3. Platform: turn on **Admin → Plugins → RustDesk**, *ID server* = IP or name of this machine,
   *Key* = the contents of `id_ed25519.pub`.
4. On every device: install RustDesk, Settings → Network → ID/relay server: the values from the
   **Remote** tab in the platform.

Away from home: forward TCP 21115-21117 and UDP 21116 to this machine (or use it in the LAN only).
