#!/bin/sh
# Start Moonlight Web met de aanvulling van het platform (platform.js, plugin gaming,
# docs/gaming.md). compose.yaml zet dit script als entrypoint en platform.js (alleen lezen) in de
# map static van Moonlight Web. Dit script zet <script src=platform.js> in index.html en
# stream.html, vlak voor </head> (dus vóór de app zelf), en start dan zoals het image dat zelf
# doet (/entrypoint.sh). Het image zelf verandert niet: bij een nieuwe versie (nieuwe container)
# gebeurt dit gewoon opnieuw. Vindt het de plek niet, dan start Moonlight Web zonder aanvulling en
# staat dat in de log.
set -e

static="${MOONLIGHT_WEB_PATH:-/moonlight-web}/static"
for page in index.html stream.html; do
  file="$static/$page"
  [ -f "$file" ] || continue
  if ! grep -q 'src=platform.js' "$file"; then
    sed -i 's#</head>#<script src=platform.js></script>&#' "$file"
  fi
  if grep -q 'src=platform.js' "$file"; then
    echo "platform: aanvulling staat in $page"
  else
    echo "platform: aanvulling NIET in $page gezet (andere opbouw van de pagina?)" >&2
  fi
done

exec /entrypoint.sh "$@"
