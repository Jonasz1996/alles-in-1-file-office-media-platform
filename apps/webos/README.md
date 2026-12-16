# apps/webos: the app for LG webOS TVs

English · [Nederlands](README.nl.md)

Phase 11, step 9. A small webOS web app that opens the **platform's TV mode**
(`<platform>/tv`). Everything you see on the TV comes from the platform itself: the media rows,
the player with in-player upscaling and subtitles, and control with the remote (arrows, OK,
Back). That way the TV gets every platform update right away, without reinstalling the app. It
is not a Jellyfin or Plex app; those do not work with the platform.

## Files

- `appinfo.json`: the app's details (id `org.platform.tv`).
- `index.html`: chooses and remembers the platform's address and then opens `/tv`.
- `config.js`: the address in advance. The platform's download page (`/apps`) builds the `.ipk`
  itself and fills in that platform's address here.
- `icon.png`, `largeIcon.png`: the icons.

## Installing on the TV

1. Create a (free) account at <https://webostv.developer.lge.com> and sign in with that account
   on the TV in the app **Developer Mode** (from the LG Content Store). Turn Dev Mode Status on;
   the TV restarts. Developer Mode stays on for 50 hours; you extend it in the app.
2. Download the `.ipk` on the platform: **Account → Apps** (or `/apps`), button *LG webOS TV*.
3. Install it on the TV with one of these two:
   - **webOS Dev Manager** (a windowed program for Windows, macOS and Linux): add the TV with the
     IP address and the Passphrase from the Developer Mode app, then *Install* and choose the
     `.ipk`.
   - **ares-cli** (`npm install -g @webos-tools/cli`):
     ```sh
     ares-setup-device            # add the TV: IP, port 9922, user prisoner
     ares-novacom --device tv --getkey   # the Passphrase from the Developer Mode app
     ares-install --device tv platform-webos.ipk
     ```
4. Start **Platform** on the TV. The first time: sign in as in the browser.

Choosing another address: hold the **red button** while the app starts.

## Building an .ipk yourself (without the platform)

```sh
ares-package apps/webos      # gives org.platform.tv_1.0.0_all.ipk
```

## Which TVs

TV mode is the platform's normal web app. It is built for recent browsers (Vite 8's default,
roughly Chromium 111 or newer). On LG TVs that is webOS 25 (2025 models) or newer. On an older TV
the screen may stay empty after connecting; that needs a separate build for an older Chromium
(Vite `build.target`, e.g. `chrome87` for webOS 22).

## TV mode in the platform

- `/tv?app=webos` turns TV mode on for that device (remembered), `/tv?uit=1` turns it off.
- Code: `web/src/tv/` (tv.ts: the keys; spatial.ts: arrows to the nearest element; tv.css:
  larger and a clear focus).
- Keys: arrows, OK, Back (close dialog, page back, close the app on the home screen),
  Play/Pause/Stop/Forward/Rewind in the player, green = subtitles, yellow = sharpen,
  blue = info.

## Licence

GNU AGPL-3.0, like the rest of the platform: see [LICENSE](../../LICENSE).
