#!/usr/bin/env bash
# One-line install (Linux, amd64 or arm64), also the update command:
#   curl -fsSL https://docs.jbogaert.be/media/install.sh | bash
#
# Checks the machine against the minimum requirements, installs Docker if you agree (or with
# NONINTERACTIVE=1), puts compose.yaml in /opt/media, creates .env
# with random secrets once (an existing .env is never overwritten), then pulls and starts the
# platform from the prebuilt image. Running it again updates the platform; data stays in the
# Docker volume.
#
# Options (put them before bash, e.g. `curl … | PORT=8080 bash`):
#   PORT=80  HTTPS_PORT=443          ports on this machine (only used when .env is created)
#   PLATFORM_DIR=/opt/<repo>         where compose.yaml and .env live
#   NONINTERACTIVE=1                 install Docker without asking
#   VIRUSSCAN=aan                    also run ClamAV for the plugin Virus scan (±1 GB RAM extra);
#                                    kept in .env, VIRUSSCAN=uit turns it off again
#   PLATFORM_RAW=<raw base URL>      another source for compose.yaml (testing)
#   INSTALL_LANG=nl                  Dutch output (default: Dutch when the system language is
#                                    Dutch, else English); also INSTALL_LANG=en
set -euo pipefail

REPO=media
ORG=jbogaert-labs
DOCS="https://docs.jbogaert.be/media/"
RAW=${PLATFORM_RAW:-https://raw.githubusercontent.com/$ORG/$REPO/main}
DIR=${PLATFORM_DIR:-/opt/$REPO}

# Minimum and recommended for this install (prebuilt image, without optional parts), the same
# values as in the README and docs/install.md. Measured at rest: ±400 MB RAM, 2.5 GB disk.
# RAM in MB: a "1 GB" machine shows a bit less in MemTotal (the kernel keeps some).
MIN_CPU=2 REC_CPU=4
MIN_RAM_MB=900 REC_RAM_MB=3600
MIN_RAM_GB=1 REC_RAM_GB=4
MIN_DISK_GB=10 REC_DISK_GB=20

# Language of the messages: INSTALL_LANG, else the system language (nl_BE, nl_NL: Dutch)
case "${INSTALL_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}" in
  nl | nl[_-]* | NL) TAAL='nl' ;;
  *) TAAL=en ;;
esac
# en_nl "English" "Nederlands": the text in the chosen language
en_nl() { if [ "$TAAL" = nl ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }
say() { printf '%s\n' "$*"; }
# zeg "English" "Nederlands": one line in the chosen language
zeg() { say "$(en_nl "$1" "$2")"; }
fail() {
  printf '%s %s\n' "$(en_nl Error: Fout:)" "$*" >&2
  exit 1
}

SUDO=""
if [ "$(id -u)" != 0 ]; then
  command -v sudo >/dev/null 2>&1 || fail "$(en_nl "run this as root (or install sudo)." "start dit als root (of installeer sudo).")"
  SUDO=sudo
fi

# Answer yes/no on the terminal, also when the script comes from curl | bash
ask() {
  local answer=""
  if [ "${NONINTERACTIVE:-0}" = 1 ]; then return 0; fi
  if ! { : </dev/tty; } 2>/dev/null; then
    fail "$1 $(en_nl "No terminal to ask on: run again with NONINTERACTIVE=1 to agree." "Geen terminal om het te vragen: start opnieuw met NONINTERACTIVE=1 om akkoord te gaan.")"
  fi
  printf '%s %s ' "$1" "$(en_nl '[y/N]' '[j/N]')" >/dev/tty
  read -r answer </dev/tty || true
  case $answer in y | Y | yes | Yes | j | J | ja | Ja) return 0 ;; *) return 1 ;; esac
}

check_machine() {
  local arch cpus ram_kb ram_mb ram_gb disk_dir disk_gb
  arch=$(uname -m)
  # The prebuilt image exists for amd64 and arm64 (since 0.9.3); docker pull takes the right one
  case $arch in
    x86_64 | amd64 | aarch64 | arm64) ;;
    *) fail "$(en_nl "unsupported CPU architecture $arch (amd64 or arm64 needed)." "processorarchitectuur $arch wordt niet ondersteund (amd64 of arm64 nodig).")" ;;
  esac
  cpus=$(nproc 2>/dev/null || echo 1)
  ram_kb=$(awk '/^MemTotal:/ { print $2 }' /proc/meminfo 2>/dev/null || echo 0)
  ram_mb=$((ram_kb / 1024))
  ram_gb=$(((ram_kb + 524288) / 1048576))
  disk_dir=$DIR
  while [ ! -d "$disk_dir" ]; do disk_dir=$(dirname "$disk_dir"); done
  # Docker keeps images and the data volume under /var/lib/docker
  [ -d /var/lib/docker ] && disk_dir=/var/lib/docker
  disk_gb=$(df -Pk "$disk_dir" | awk 'NR == 2 { print int($4 / 1048576) }')

  zeg "== Machine: $arch, $cpus CPU cores, ${ram_gb} GB RAM, ${disk_gb} GB free on $disk_dir" \
    "== Machine: $arch, $cpus processorkernen, ${ram_gb} GB RAM, ${disk_gb} GB vrij op $disk_dir"
  [ "$cpus" -ge "$MIN_CPU" ] || fail "$(en_nl "at least $MIN_CPU CPU cores needed (found $cpus)." "minstens $MIN_CPU processorkernen nodig (gevonden: $cpus).")"
  [ "$ram_mb" -ge "$MIN_RAM_MB" ] || fail "$(en_nl "at least $MIN_RAM_GB GB RAM needed (found $ram_mb MB)." "minstens $MIN_RAM_GB GB RAM nodig (gevonden: $ram_mb MB).")"
  [ "$disk_gb" -ge "$MIN_DISK_GB" ] || fail "$(en_nl "at least $MIN_DISK_GB GB free disk space needed (found $disk_gb GB)." "minstens $MIN_DISK_GB GB vrije schijfruimte nodig (gevonden: $disk_gb GB).")"
  [ "$cpus" -ge "$REC_CPU" ] || zeg "   Note: $REC_CPU CPU cores are recommended." "   Let op: $REC_CPU processorkernen aangeraden."
  [ "$ram_mb" -ge "$REC_RAM_MB" ] || zeg "   Note: $REC_RAM_GB GB RAM is recommended (8 GB with office, media worker and faces: full install)." \
    "   Let op: $REC_RAM_GB GB RAM aangeraden (8 GB met office, mediaworker en gezichten: volledige installatie)."
  [ "$disk_gb" -ge "$REC_DISK_GB" ] || zeg "   Note: $REC_DISK_GB GB free disk space plus room for your files is recommended." \
    "   Let op: $REC_DISK_GB GB vrije schijfruimte plus plaats voor je bestanden aangeraden."
  case $arch in
    aarch64 | arm64)
      zeg "   Note: arm64 (Raspberry Pi and others). Office and faces want a strong machine; the" \
        "   Let op: arm64 (Raspberry Pi en andere). Office en gezichten vragen een sterke machine;"
      zeg "   plugin Translate (own engine) needs amd64 for now." \
        "   de plugin Vertalen (eigen motor) vraagt voorlopig amd64."
      ;;
  esac
}

check_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    zeg "== Docker is not installed." "== Docker is niet geïnstalleerd."
    ask "$(en_nl "Install Docker now with the official script from get.docker.com?" "Docker nu installeren met het officiële script van get.docker.com?")" ||
      fail "$(en_nl "Docker is needed. Install it (https://docs.docker.com/engine/install/) and run this again." "Docker is nodig. Installeer het (https://docs.docker.com/engine/install/) en start dit opnieuw.")"
    command -v curl >/dev/null 2>&1 || fail "$(en_nl "curl is needed." "curl is nodig.")"
    curl -fsSL https://get.docker.com | $SUDO sh
  fi
  $SUDO docker info >/dev/null 2>&1 || fail "$(en_nl "Docker is installed but not running" "Docker is geïnstalleerd maar draait niet") ($(en_nl try probeer): ${SUDO:+sudo }systemctl start docker)."
  $SUDO docker compose version >/dev/null 2>&1 ||
    fail "$(en_nl "Docker Compose v2 is missing (the docker-compose-plugin package; 'docker compose version' must work)." "Docker Compose v2 ontbreekt (het pakket docker-compose-plugin; 'docker compose version' moet werken).")"
}

random_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

setup_files() {
  local tmp
  zeg "== Files in $DIR" "== Bestanden in $DIR"
  $SUDO mkdir -p "$DIR"
  tmp=$(mktemp)
  curl -fsSL "$RAW/deploy/compose.yaml" -o "$tmp" || {
    rm -f "$tmp"
    fail "$(en_nl "could not download compose.yaml from $RAW." "kon compose.yaml niet downloaden van $RAW.")"
  }
  $SUDO install -m 644 "$tmp" "$DIR/compose.yaml"
  rm -f "$tmp"
  if $SUDO test -e "$DIR/.env"; then
    zeg "   .env exists: kept as it is (update)." "   .env bestaat al: blijft zoals hij is (bijwerken)."
  else
    tmp=$(mktemp)
    chmod 600 "$tmp"
    {
      echo "# Created by install.sh on $(date -u +%Y-%m-%d). Keep this file private; it is never overwritten."
      echo "PORT=${PORT:-80}"
      echo "HTTPS_PORT=${HTTPS_PORT:-443}"
      echo "JWT_SECRET=$(random_secret)"
      echo "# Behind a reverse proxy: its address(es), comma separated"
      echo "# TRUSTED_PROXIES="
      echo "# SECURE_COOKIES=true"
      # The language of the installer becomes the default of the app (users can still choose)
      if [ "$TAAL" = nl ]; then echo "DEFAULT_LOCALE=nl"; else echo "# DEFAULT_LOCALE=en"; fi
    } >"$tmp"
    $SUDO install -m 600 "$tmp" "$DIR/.env"
    rm -f "$tmp"
    zeg "   .env created with a random secret (chmod 600)." "   .env gemaakt met een willekeurig geheim (chmod 600)."
  fi
  setup_virusscan
}

# Virus scan: ClamAV is the compose profile virusscan (deploy/compose.yaml). VIRUSSCAN from the
# environment wins and is kept in .env; VIRUSSCAN=aan in .env (the text of the plugin says so)
# then becomes COMPOSE_PROFILES=virusscan, so a plain `docker compose up -d` starts it as well.
VIRUSSCAN_ON=0
env_get() { $SUDO sed -n "s/^$1=//p" "$DIR/.env" | tail -n 1; }
env_put() {
  # Replace the key, or add it at the end
  if $SUDO grep -q "^$1=" "$DIR/.env"; then
    $SUDO sed -i "s|^$1=.*|$1=$2|" "$DIR/.env"
  else
    # A last line without newline (edited by hand) stays a line of its own
    [ -z "$($SUDO tail -c 1 "$DIR/.env")" ] || printf '\n' | $SUDO tee -a "$DIR/.env" >/dev/null
    printf '%s=%s\n' "$1" "$2" | $SUDO tee -a "$DIR/.env" >/dev/null
  fi
}
setup_virusscan() {
  local want profiles
  case "${VIRUSSCAN-}" in
    "") ;;
    aan | on | 1 | yes | ja | true) env_put VIRUSSCAN aan ;;
    uit | off | 0 | no | nee | false) env_put VIRUSSCAN uit ;;
    *) fail "$(en_nl "VIRUSSCAN must be aan or uit (now: $VIRUSSCAN)." "VIRUSSCAN moet aan of uit zijn (nu: $VIRUSSCAN).")" ;;
  esac
  want=$(env_get VIRUSSCAN)
  profiles=$(env_get COMPOSE_PROFILES)
  # The other profiles stay as they are
  profiles=$(printf '%s' "$profiles" | tr ',' '\n' | grep -v -x -e virusscan -e '' | paste -sd, - || true)
  case "$want" in
    aan | on | 1 | yes | ja | true)
      VIRUSSCAN_ON=1
      profiles=${profiles:+$profiles,}virusscan
      ;;
  esac
  if [ -n "$profiles" ] || $SUDO grep -q '^COMPOSE_PROFILES=' "$DIR/.env"; then
    env_put COMPOSE_PROFILES "$profiles"
  fi
  if [ "$VIRUSSCAN_ON" = 1 ]; then
    zeg "   Virus scan: ClamAV is started as well (COMPOSE_PROFILES=virusscan in .env)." \
      "   Virusscan: ClamAV start ook (COMPOSE_PROFILES=virusscan in .env)."
    [ "$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo 2>/dev/null || echo 0)" -ge 2500 ] ||
      zeg "   Note: ClamAV needs about 1 GB RAM on top of the platform; 3 GB or more is advised." \
        "   Let op: ClamAV vraagt ongeveer 1 GB RAM bovenop het platform; 3 GB of meer aangeraden."
  fi
}

start_platform() {
  zeg "== Starting" "== Starten"
  (cd "$DIR" && $SUDO docker compose pull && $SUDO docker compose up -d)
  # VIRUSSCAN=uit: a ClamAV container from before keeps running otherwise (naming the service
  # enables its profile for this one command)
  if [ "$VIRUSSCAN_ON" = 0 ]; then
    (cd "$DIR" && $SUDO docker compose rm -s -f clamav >/dev/null 2>&1) || true
  fi
}

show_result() {
  local ip port url
  ip=$(hostname -I 2>/dev/null | awk '{ print $1 }')
  port=$($SUDO sed -n 's/^PORT=//p' "$DIR/.env" | tail -n 1)
  url="http://${ip:-localhost}"
  [ -z "$port" ] || [ "$port" = 80 ] || url="$url:$port"
  # The one-time setup code for the first admin account, once the app answers (up to 2
  # minutes). Exit code 3: no code needed, an admin already exists.
  local code="" rc i
  for i in $(seq 1 60); do
    rc=0
    code=$(cd "$DIR" && $SUDO docker compose exec -T platform python -m app.cli setup-code 2>/dev/null </dev/null) || rc=$?
    { [ "$rc" = 0 ] || [ "$rc" = 3 ]; } && break
    code=""
    [ "$i" = 60 ] || sleep 2
  done
  say
  zeg "Done. Open $url and create the admin account (keep an authenticator app at hand)." \
    "Klaar. Open $url en maak het beheerdersaccount (houd een authenticator-app bij de hand)."
  [ -z "$code" ] || zeg "Setup code (needed once, for the admin account): $code" \
    "Setupcode (één keer nodig, voor het beheerdersaccount): $code"
  [ -n "$code" ] || [ "$rc" = 3 ] || zeg "No setup code shown? It is in the log: cd $DIR && docker compose logs platform | grep -i setup" \
    "Geen setupcode te zien? Hij staat in het log: cd $DIR && docker compose logs platform | grep -i setup"
  if [ "$VIRUSSCAN_ON" = 1 ]; then
    zeg "Virus scan: ClamAV first downloads its virus definitions (a few minutes); then turn on" \
      "Virusscan: ClamAV haalt eerst zijn virusdefinities op (enkele minuten); zet daarna"
    zeg "the plugin in Admin → Plugins → Virus scan." \
      "de plugin aan in Beheer → Plugins → Virusscan."
  fi
  zeg "Documentation: $DOCS" "Documentatie: $DOCS"
  zeg "Update later with the same command." "Later bijwerken doe je met hetzelfde commando."
}

main() {
  command -v curl >/dev/null 2>&1 || fail "$(en_nl "curl is needed (apt install -y curl)." "curl is nodig (apt install -y curl).")"
  check_machine
  check_docker
  setup_files
  start_platform
  show_result
}

main "$@"
