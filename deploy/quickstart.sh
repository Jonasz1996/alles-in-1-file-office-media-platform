#!/usr/bin/env bash
# One-line quick start (Debian/Ubuntu, as root):
#   curl -fsSL https://raw.githubusercontent.com/<owner>/<repo>/main/deploy/quickstart.sh | bash
# Installs Docker if needed, puts compose.yaml in /opt/platform-quick and starts the platform
# from the prebuilt image. Run it again to update (pulls the newest image). Data stays in the
# Docker volume platform-data. Override the source with PLATFORM_RAW (raw base URL).
set -euo pipefail
RAW=${PLATFORM_RAW:-https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main}
DIR=${PLATFORM_QUICK_DIR:-/opt/platform-quick}

[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 1; }
if ! command -v docker >/dev/null; then
  echo "== Installing Docker"
  curl -fsSL https://get.docker.com | sh
fi
mkdir -p "$DIR"
curl -fsSL "$RAW/deploy/compose.yaml" -o "$DIR/compose.yaml"
[ -f "$DIR/.env" ] || curl -fsSL "$RAW/deploy/.env.example" -o "$DIR/.env"
cd "$DIR"
docker compose pull
docker compose up -d
ip=$(hostname -I 2>/dev/null | awk '{print $1}')
port=$(sed -n 's/^PORT=//p' .env | tail -n 1)
# The one-time setup code for the first admin account (once the app answers; up to 2 minutes)
code=""
for _ in $(seq 1 60); do
  rc=0
  code=$(docker compose exec -T platform python -m app.cli setup-code 2>/dev/null </dev/null) || rc=$?
  { [ "$rc" = 0 ] || [ "$rc" = 3 ]; } && break  # 3: an admin already exists
  code=""
  sleep 2
done
echo
echo "Done. Open http://${ip:-<this machine>}${port:+:$port} and create the admin account."
if [ -n "$code" ]; then
  echo "Setup code (needed once, for the admin account): $code"
else
  echo "Setup code: see docker compose logs platform | grep -i setup (none if an admin exists)."
fi
