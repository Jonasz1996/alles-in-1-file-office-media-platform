#!/usr/bin/with-contenv bash
# Zet de RustDesk-client in deze container op je eigen server (bij elke start, uit de
# omgeving): ID-server, relay en sleutel in RustDesk2.toml. Zonder RUSTDESK_ID_SERVER: niets.
set -eu
server="${RUSTDESK_ID_SERVER:-}"
[ -n "$server" ] || exit 0
relay="${RUSTDESK_RELAY:-$server}"
key="${RUSTDESK_KEY:-}"
# Alleen veilige tekens (geen aanhalingstekens of nieuwe regels in het TOML-bestand)
for v in "$server" "$relay" "$key"; do
  case "$v" in
    *[!A-Za-z0-9.:_+/=-]*) echo "rustdesk-web: ongeldige waarde in RUSTDESK_*" >&2; exit 1 ;;
  esac
done
dir=/config/.config/rustdesk
mkdir -p "$dir"
cat > "$dir/RustDesk2.toml" <<TOML
rendezvous_server = '${server}:21116'
nat_type = 1
serial = 0

[options]
custom-rendezvous-server = '${server}'
relay-server = '${relay}'
key = '${key}'
TOML
chown -R "${PUID:-1000}:${PGID:-1000}" /config/.config
echo "rustdesk-web: client staat op ${server} (relay ${relay})"
