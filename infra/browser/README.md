# Browser (infra/browser)

English · [Nederlands](README.nl.md)

One Chromium that keeps running in a container, shown in your own browser (Selkies). Belongs to
the plugin **Browser (Chromium)**; see `docs/browser.md`.

1. `cp .env.example .env` and fill in: `BROWSER_PASSWORD` (long and random, you never type it
   yourself: `openssl rand -base64 30`) and `BROWSER_ORIGIN` (its own address, e.g.
   `https://browser.example.com`).
2. `docker compose up -d`. The folder `init/` comes along (a script that on every start adds
   Thunar, creates the Downloads and Extensions folders and loads your own extensions); the first
   start of a new container needs internet for that.
3. Nginx Proxy Manager: a new Proxy Host for `browser.example.com` to **the platform** (the same
   target as `media.example.com`, not to this container), **Websockets Support** on, a
   certificate on the SSL tab. The platform must trust NPM (`PLATFORM_TRUSTED_PROXIES`, see
   `docs/runbooks/office.md`); for office that is already the case.
4. Admin → Plugins → **Browser (Chromium)**: turn it on, *Own address* = `BROWSER_ORIGIN`,
   *Address of the container* = `http://<this machine>:3000`, user and password = `BROWSER_USER`
   and `BROWSER_PASSWORD`.
5. Menu **More → Browser** → **Open browser**.

## For ClusterForge

| | |
|---|---|
| Image | `lscr.io/linuxserver/chromium:227704bc-ls67` (Chromium 156, amd64 and arm64) |
| Port | TCP 3000 (http), only in the LAN for the platform; do not forward it outside |
| Token | `PASSWORD` (basic auth) with `CUSTOM_USER=platform`; the same in the plugin options |
| Required | `SELKIES_ALLOWED_ORIGINS` = its own address (`https://browser.example.com`) |
| Further | `shm_size: 1gb`, `HARDEN_DESKTOP=true`, `SELKIES_FILE_TRANSFERS=upload,download`, `SELKIES_UI_SIDEBAR_SHOW_FILES=true`, `SELKIES_PRINTING_ENABLED=true`, `TZ`, `LC_ALL=nl_BE.UTF-8`, `PUID`/`PGID` |
| Files (8-12) | `SELKIES_FILE_MANAGER_PATH=/config/Downloads`, `SELKIES_DESKTOP=true`, `SELKIES_DESKTOP_TERMINALS=false`, `SELKIES_DESKTOP_RUN_COMMAND=false`, optional `BROWSER_NAS` (e.g. `smb://192.168.1.5/media`, without password) |
| Init script | `init/50-bestanden.sh` from this folder, mounted read-only on `/custom-cont-init.d` (owner root, executable: otherwise the image skips it) |
| Internet | outgoing to the Debian package sources at the first start of a new container (Thunar); without it the browser starts as usual, without Thunar |
| Data | `/config` (the profile: tabs, logins, extensions and their settings, downloads, Thunar); one node, no replica needed |
| Resources | 2 cores and 2 GB RAM is enough for a few tabs; no GPU needed |

One container, on one node: there is one session. A second copy would be a second, empty browser.

## Security

- Chromium runs without its own sandbox (`--no-sandbox`, like every linuxserver desktop). A flaw
  in Chromium therefore gives code in this container. That is why the browser has an address of
  its own and is not under the platform: that way such a flaw can never reach your platform
  login.
- `HARDEN_DESKTOP` removes the terminal, sudo and the commands via the WebSocket; the init script
  does that again for what it adds (no `exo-open` or `xdg-open`, no terminal in the menu). Thunar
  can run a file as the container's ordinary user (not root): only admins get into the browser.
- Thunar speaks SMB itself (GVFS, in the container): no FUSE, no mount, no extra privileges. The
  NAS password is not in `.env`: Thunar asks for it (there is no keyring to keep it).
- Saved passwords are stored without a keyring in `/config` (`--password-store=basic`): keep that
  folder private, and preferably use a password manager.
- Update the image like the others: a new tag in `.env` (`CHROMIUM_VERSION`), then
  `docker compose up -d`. An old Chromium is the biggest risk.
