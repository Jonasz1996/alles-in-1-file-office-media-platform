# Demo data, screenshots and the demo GIF

English · [Nederlands](README.nl.md)

The screenshots and the GIF in the README and on the documentation site come from an empty demo
server with made-up data, never from a real installation: no real names, addresses, IPs or
hostnames.

```bash
cd web && npm ci && npm run build && cd ..
tools/demo/demo.sh                 # screenshots + docs/assets/demo.gif
DEMO_GIF=uit tools/demo/demo.sh    # screenshots only
```

`demo.sh` starts the API on `127.0.0.1:18080` with a fresh data folder in `/tmp`, turns off the
2FA requirement for the demo admin, and runs `maak.mjs`, which:

- creates the admin `admin@example.com` (password `demo-wachtwoord-123`, demo only);
- adds made-up folders and files (*Documents*, *Photos/Holiday 2026* with generated pictures,
  *Projects*, …);
- takes screenshots in English and Dutch (1440×900 at 2× scale) into
  `docs/assets/screenshots/`;
- with `--video`, records a short tour that `demo.sh` turns into `docs/assets/demo.gif`
  with ffmpeg (8 fps, 960 px wide).

Needs: `uv`, `python3`, Node with Playwright, and `ffmpeg` for the GIF. The data folder is removed
afterwards.
