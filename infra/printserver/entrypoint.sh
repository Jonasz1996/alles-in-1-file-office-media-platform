#!/usr/bin/env bash
# Start van de printserver-container (infra/printserver/Dockerfile): cupsd en de mDNS-aankondiger.
# Valt er één weg, dan stopt de container en herstart Docker hem (restart: unless-stopped).
set -euo pipefail

uid="${PLATFORM_UID:-10001}"
share=/usr/local/share/printserver

# Config bij elke start uit het image (ook na een update van het image)
install -d -m 0755 /etc/cups /etc/cups/ppd /var/spool/cups /var/cache/cups /run/cups
for f in cupsd.conf cups-files.conf local.types local.convs; do
  install -m 0640 -o root -g lp "$share/$f" "/etc/cups/$f"
done
chmod 0644 /etc/cups/local.types /etc/cups/local.convs

# De map die het platform en deze container delen: cups.sock (van cupsd) en platform/ (van het
# platform: announce.json, browse.request, applied.json; van ons: discovered.json)
install -d -m 0755 -o "$uid" -g "$uid" "${PLATFORM_DIR:-/run/cups/platform}"
rm -f /run/cups/cups.sock

cupsd -f &
cups_pid=$!

setpriv --reuid="$uid" --regid="$uid" --clear-groups --no-new-privs \
  python3 -I -u /usr/local/lib/printserver/mdns.py &
mdns_pid=$!

# shellcheck disable=SC2329  # via trap
stop() {
  kill -TERM "$mdns_pid" "$cups_pid" 2>/dev/null || true
  wait "$mdns_pid" "$cups_pid" 2>/dev/null || true
  exit 0
}
trap stop TERM INT

# Wie het eerst stopt, stopt alles: Docker start de container opnieuw
set +e
wait -n "$cups_pid" "$mdns_pid"
code=$?
echo "printserver: een proces stopte (code $code); de container stopt" >&2
kill -TERM "$mdns_pid" "$cups_pid" 2>/dev/null
wait
exit "$code"
