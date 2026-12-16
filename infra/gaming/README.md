# Gaming: Moonlight Web (plugin `gaming`)

English · [Nederlands](README.nl.md)

Streaming from a Sunshine PC to the browser. The platform has the **Gaming** tab with Moonlight
Web embedded; the streaming itself is done by **Moonlight Web**
([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream), GPL-3.0) in this
separate container. Explanation and choices: [docs/gaming.md](../../docs/gaming.md).

`platform/` is the platform's addition: `start.sh` (entrypoint) puts `platform.js` in Moonlight
Web's pages. That gives relative mouse by default, full screen on the first click (the mouse is
then captured), H.265 when the browser supports it, and when embedded in media a game opens in
the same frame. The image itself does not change.

## Installing

1. On a machine in the LAN with Docker, in this folder (with `platform/` included):
   ```bash
   cp .env.example .env    # LAN_ADDRESS = IP of this machine
   docker compose up -d
   docker compose logs | grep platform   # the addition is in index.html and stream.html
   ```
2. Put Moonlight Web with https behind your proxy, on **the same domain as media**, e.g.
   `https://moonlight.<your domain>` next to `https://media.<your domain>`:
   - Nginx Proxy Manager: new Proxy Host, target `http://<LAN_ADDRESS>:8080`,
     **Websockets Support on**, SSL certificate (Let's Encrypt) and Force SSL.
   - Do not let the proxy set `X-Frame-Options` or `frame-ancestors` (then media cannot embed
     it).
   - Moonlight Web does not need to be reachable from outside: an access list that only allows
     the LAN is fine.
   Why: media runs over https (the browser blocks an http frame), and Moonlight Web keeps its
   login as a cookie with `SameSite=Strict`, which the browser only uses in a frame on the same
   site. Controllers also only work over https.
3. Open `https://moonlight.<your domain>`, create a user (the first login becomes admin).
4. Add your Sunshine PC (address of the PC, port empty = default), click the PC icon and enter the
   code in Sunshine (PIN page).
5. In the platform: turn on **Admin → Plugins → Gaming (Moonlight)**, address
   `https://moonlight.<your domain>`.

Without a proxy (only `http://<LAN_ADDRESS>:8080`) Gaming still works in a window of its own, not
embedded.

## Updating

`docker compose pull && docker compose up -d`. A new version of Moonlight Web
(`MOONLIGHT_WEB_VERSION`) gets the addition by itself; if the log says the addition was NOT put
in a page, the structure of the pages changed and a game opens in a new tab again.

## Ports

- TCP 8080: the web page and the signalling (WebSocket), via the proxy.
- UDP 40000-40100: WebRTC (picture, sound, input), directly to this machine.

Outside the LAN WebRTC only works with a TURN server or with those UDP ports open to the outside;
see the project's `docker-compose.with-turn.yaml`. Default: LAN only.
