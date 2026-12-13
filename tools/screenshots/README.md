# Screenshots with demo data

The screenshots in the README and the documentation site come from an empty demo server, never
from a real installation.

```bash
cd web && npm ci && npm run build && cd ..
mkdir -p /tmp/demo
cd api && PLATFORM_MODE=standalone PLATFORM_DATABASE_URL= PLATFORM_JWT_SECRET= \
  PLATFORM_DATA_DIR=/tmp/demo PLATFORM_WEB_DIST=$PWD/../web/dist PLATFORM_HOST=127.0.0.1 \
  PLATFORM_HTTP_PORT=18080 PLATFORM_HTTPS_PORT=18443 PLATFORM_RATE_LIMITS=false \
  PLATFORM_ENVIRONMENT=e2e uv run python -m app.serve &
cd .. && node tools/screenshots/maak.mjs http://127.0.0.1:18080 docs-site/docs/assets/screenshots
```

The demo admin needs no two-factor authentication: turn off *Admin → Security → Require 2FA for everyone* on
the demo server first (or the script stops at the first API call). Screenshots are taken in
English and Dutch, 1440×900 at 2× scale.
