#!/usr/bin/env bash
# Start van de routeserver (infra/valhalla, plugin navigatie). Haalt de lijst OSM-extracten uit
# het platform, zet het image (valhalla-scripted) aan het bouwen als die lijst veranderde, en start
# daarna Valhalla. Een wachter op de achtergrond stopt de container als de lijst later verandert
# (Docker herstart hem en dan wordt er opnieuw gebouwd).
set -o pipefail -o nounset

DATA=/custom_files
LIST="$DATA/platform-regios.txt"
CHECK_MINUTES="${CHECK_MINUTES:-15}"

wanted() {
  if [ -n "${VALHALLA_PBF:-}" ]; then
    tr ' ' '\n' <<<"$VALHALLA_PBF"
    return 0
  fi
  curl -fsS --max-time 20 "${PLATFORM_URL%/}/api/v1/navigatie/routedata"
}

urls=""
for attempt in 1 2 3 4 5 6; do
  if urls="$(wanted)"; then break; fi
  echo "platform: routedata niet bereikbaar (poging $attempt), later opnieuw" >&2
  sleep 20
  urls=""
done
urls="$(printf '%s\n' "$urls" | grep -E '^https://' | sort -u || true)"

if [ -z "$urls" ]; then
  if [ -f "$LIST" ]; then
    echo "geen lijst van het platform: verder met wat er al gebouwd is" >&2
    urls="$(cat "$LIST")"
  else
    echo "nog geen regio gekozen (Beheer → Plugins → Navigatie → Regio's); opnieuw over 5 min" >&2
    sleep 300
    exit 1
  fi
fi

if [ ! -f "$LIST" ] || [ "$(cat "$LIST")" != "$urls" ]; then
  echo "nieuwe regio's: wegennet opnieuw bouwen"
  while read -r u; do echo "  $u"; done <<<"$urls"
  # Oude extracten weg (ze nemen veel plaats in) en alles opnieuw bouwen
  find "$DATA" -maxdepth 1 -name '*.osm.pbf' -delete
  export force_rebuild=True
else
  export force_rebuild=False
fi
tile_urls="$(echo "$urls" | tr '\n' ' ')"
export tile_urls

# 1. Bouwen (alleen als nodig; het image slaat het over als het wegennet er al is)
serve_tiles=False /valhalla/scripts/docker-entrypoint.sh build_tiles || { echo "bouwen mislukt" >&2; sleep 60; exit 1; }
echo "$urls" > "$LIST"

# 2. Valhalla starten als kind (niet als PID 1: zo kan de wachter hem stoppen en geeft
#    docker stop het signaal door)
export serve_tiles=True force_rebuild=False
/valhalla/scripts/docker-entrypoint.sh build_tiles &
child=$!
trap 'kill -TERM "$child" 2>/dev/null' TERM INT

# 3. De wachter: verandert de lijst in het platform, dan stopt Valhalla en daarmee de container;
#    Docker herstart hem (restart: unless-stopped) en dan wordt er opnieuw gebouwd
(
  while sleep $((CHECK_MINUTES * 60)); do
    now="$(wanted 2>/dev/null | grep -E '^https://' | sort -u || true)"
    if [ -n "$now" ] && [ "$now" != "$urls" ]; then
      echo "de regio's in het platform veranderden: herstarten om opnieuw te bouwen"
      kill -TERM "$child" 2>/dev/null
      exit 0
    fi
  done
) &

status=0
while kill -0 "$child" 2>/dev/null; do
  wait "$child" || status=$?
done
exit "$status"
