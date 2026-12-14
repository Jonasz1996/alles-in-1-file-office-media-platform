#!/usr/bin/env bash
# Demo-server met verzonnen gegevens, dan de screenshots en de demo-GIF voor README en docs.
# Nooit echte data: een lege datamap in /tmp, een verzonnen beheerder en verzonnen bestanden.
#
#   tools/demo/demo.sh            # screenshots + GIF in docs/assets/
#   DEMO_GIF=uit tools/demo/demo.sh
#
# Nodig: uv (api), python3, node met Playwright, ffmpeg (voor de GIF). web/dist moet gebouwd zijn
# (cd web && npm ci && npm run build).
set -euo pipefail

top=$(cd "$(dirname "$0")/../.." && pwd)
port=${DEMO_PORT:-18080}
data=$(mktemp -d /tmp/platform-demo.XXXXXX)
out=$top/docs/assets
log=$data/server.log

[ -f "$top/web/dist/index.html" ] || { echo "Bouw eerst de web-app: cd web && npm ci && npm run build" >&2; exit 1; }

cd "$top/api"
PLATFORM_MODE=standalone PLATFORM_DATABASE_URL='' PLATFORM_JWT_SECRET='' \
  PLATFORM_DATA_DIR=$data PLATFORM_WEB_DIST=$top/web/dist PLATFORM_HOST=127.0.0.1 \
  PLATFORM_HTTP_PORT=$port PLATFORM_HTTPS_PORT=$((port + 363)) PLATFORM_RATE_LIMITS=false \
  PLATFORM_ENVIRONMENT=e2e PLATFORM_DEFAULT_LOCALE=en PLATFORM_SETUP_CODE=uit \
  PLATFORM_COMMIT=$(git -C "$top" rev-parse HEAD) PLATFORM_BUILD_DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  uv run python -m app.serve >"$log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true; rm -rf "$data"' EXIT

for _ in $(seq 120); do
  curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break
  kill -0 "$server" 2>/dev/null || { cat "$log" >&2; exit 1; }
  sleep 1
done

# Een demo zonder verplichte 2FA (voor de eerste vraag, want het beleid staat daarna in het geheugen)
db=$(find "$data" -maxdepth 2 -name 'platform.db' | head -n 1)
[ -n "$db" ] || { echo "Geen platform.db in $data" >&2; exit 1; }
python3 - "$db" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    db.execute(
        "INSERT OR REPLACE INTO setting (key, value, updated_at) VALUES"
        " ('security', '{\"require_2fa\": false}', CURRENT_TIMESTAMP)"
    )
PY

cd "$top"
node tools/demo/maak.mjs "http://127.0.0.1:$port" "$out/screenshots"
if [ "${DEMO_GIF:-aan}" != uit ]; then
  node tools/demo/maak.mjs "http://127.0.0.1:$port" "$data/video" --video
  video=$(find "$data/video" -name '*.webm' | head -n 1)
  ffmpeg -loglevel error -y -ss 1.5 -i "$video" \
    -vf "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer:bayer_scale=4" \
    "$out/demo.gif"
  echo "GIF: $out/demo.gif ($(du -h "$out/demo.gif" | cut -f1))"
fi
