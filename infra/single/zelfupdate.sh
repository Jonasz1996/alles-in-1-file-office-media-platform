#!/usr/bin/env bash
# Zelfupdate van een installatie ZONDER ClusterForge (plugin updates, docs/updates.md).
#
# install.sh zet dit script neer als $PLATFORM_ROOT/zelfupdate.sh, met een systemd-pad-eenheid
# (platform-zelfupdate.path) die <data>/updates/aanvraag.json in de gaten houdt. Die aanvraag
# schrijft de app (Beheer → Over & updates → Bijwerken); ze bevat alleen een tag. De code komt
# altijd van de git-remote van deze server, nooit van een adres uit de aanvraag.
#
# Stappen, met de stand in <data>/updates/status.json en de uitvoer in <data>/updates/laatste.log:
#   1. voorbereiden: de tag ophalen en nakijken (een tag die er niet is: afgebroken, niets veranderd)
#   2. backup:       .env, de commit van nu en een volledige kopie van platform.db naar
#                    <data>/backup/zelfupdate-<tijd>/ (de laatste 3 blijven bewaard)
#   3. bijwerken:    install.sh van de NIEUWE versie met PLATFORM_SRC_REF=<tag>
#   4. controle:     /health moet binnen de tijd antwoorden en de code moet op de tag staan
#   5. terugrollen:  bij een fout in 3 of 4: app stoppen, .env en platform.db terugzetten en
#                    install.sh van de VORIGE commit draaien. Lukt ook dat niet: "mislukt".
#
# Voor tests: PLATFORM_ROOT, ZELFUPDATE_HEALTH_TRIES en ZELFUPDATE_HEALTH_SLEEP.
set -euo pipefail

PLATFORM_ROOT=${PLATFORM_ROOT:-/opt/platform}
SRC=$PLATFORM_ROOT/src
ENV_FILE=$PLATFORM_ROOT/.env
HEALTH_TRIES=${ZELFUPDATE_HEALTH_TRIES:-90}
HEALTH_SLEEP=${ZELFUPDATE_HEALTH_SLEEP:-2}
TAG_RE='^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
KEEP=3

# Een waarde uit .env, zonder het bestand te sourcen
env_value() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1; }

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# status <state> <stap>: alles wat erin komt is nagekeken (tag met TAG_RE, commits hex)
status() {
  local einde=""
  case "$1" in bezig) ;; *) einde=$(now) ;; esac
  printf '{"state":"%s","stap":"%s","van":"%s","naar":"%s","begin":"%s","einde":"%s"}\n' \
    "$1" "$2" "${OLD:-}" "${TAG:-}" "$BEGIN" "$einde" >"$U/.status.json.part"
  chmod 644 "$U/.status.json.part"
  mv -f "$U/.status.json.part" "$U/status.json"
}

stap() { printf '\n== %s (%s)\n' "$1" "$(now)"; }

health() {
  local port i
  port=$(env_value PORT)
  for ((i = 0; i < HEALTH_TRIES; i++)); do
    if curl -fs -o /dev/null "http://127.0.0.1:${port:-80}/health"; then return 0; fi
    sleep "$HEALTH_SLEEP"
  done
  return 1
}

compose() {
  docker compose --project-directory "$SRC/infra/single" --env-file "$ENV_FILE" \
    -f "$SRC/infra/single/compose.yaml" "$@"
}

app_container() {
  docker ps -q --filter label=com.docker.compose.project=platform \
    --filter label=com.docker.compose.service=platform | head -n 1
}

# Een volledige kopie van platform.db (ook de gezichten): via de draaiende app met
# sqlite3.backup (klopt ook terwijl er geschreven wordt), anders een gewone kopie.
backup_db() {
  local dest=$1 cid
  [ -f "$DATA_ROOT/platform.db" ] || { echo "Geen platform.db in $DATA_ROOT"; return 1; }
  cid=$(app_container)
  if [ -n "$cid" ]; then
    docker exec -i "$cid" python -I -c '
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
ok = dst.execute("PRAGMA quick_check").fetchone()[0]
dst.close()
sys.exit(0 if ok == "ok" else 1)
' /data/platform.db "/data/backup/$(basename "$dest")/platform.db" </dev/null
  else
    cp -p "$DATA_ROOT/platform.db" "$dest/platform.db"
  fi
  [ -s "$dest/platform.db" ]
}

restore() {
  local b=$1
  compose stop -t 60 platform </dev/null || true
  cp -p "$b/env" "$ENV_FILE"
  if [ -f "$b/platform.db" ]; then
    cp "$b/platform.db" "$DATA_ROOT/.platform.db.terug"
    chown 10001:10001 "$DATA_ROOT/.platform.db.terug" 2>/dev/null || true
    chmod 600 "$DATA_ROOT/.platform.db.terug"
    rm -f "$DATA_ROOT/platform.db-wal" "$DATA_ROOT/platform.db-shm" "$DATA_ROOT/platform.db-journal"
    mv -f "$DATA_ROOT/.platform.db.terug" "$DATA_ROOT/platform.db"
  fi
}

opruimen() {
  # De nieuwste $KEEP back-ups van de zelfupdate blijven
  find "$DATA_ROOT/backup" -mindepth 1 -maxdepth 1 -type d -name 'zelfupdate-*' -printf '%f\n' 2>/dev/null |
    sort -r | tail -n +$((KEEP + 1)) | while read -r oud; do rm -rf -- "${DATA_ROOT:?}/backup/$oud"; done
}

main() {
  local req origin new tmp_new tmp_old b rc=0
  DATA_ROOT=$(env_value DATA_ROOT)
  [ -n "$DATA_ROOT" ] || { echo "Geen DATA_ROOT in $ENV_FILE"; exit 1; }
  U=$DATA_ROOT/updates
  req=$U/aanvraag.json
  exec 9>"$PLATFORM_ROOT/.zelfupdate.lock"
  flock -n 9 || exit 0
  [ -f "$req" ] || exit 0
  TAG=$(sed -n 's/.*"tag"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$req" | head -n 1)
  rm -f -- "$req"
  BEGIN=$(now) OLD=""
  exec >"$U/laatste.log" 2>&1
  chmod 644 "$U/laatste.log"
  if ! [[ $TAG =~ $TAG_RE ]]; then
    TAG=""
    echo "Ongeldige tag in de aanvraag."
    status afgebroken voorbereiden
    exit 1
  fi

  stap "Voorbereiden: $TAG"
  status bezig voorbereiden
  OLD=$(git -C "$SRC" rev-parse HEAD)
  origin=$(git -C "$SRC" remote get-url origin)
  echo "Nu: $OLD, bron: $origin"
  if ! git -C "$SRC" fetch -q --tags origin ||
    ! new=$(git -C "$SRC" rev-parse --verify -q "refs/tags/$TAG^{commit}"); then
    echo "Tag $TAG niet gevonden bij $origin. Er is niets veranderd."
    status afgebroken voorbereiden
    exit 1
  fi
  if [ "$new" = "$OLD" ]; then
    echo "Deze installatie staat al op $TAG."
    status gelukt controle
    exit 0
  fi
  tmp_new=$(mktemp) tmp_old=$(mktemp)
  trap 'rm -f "$tmp_new" "$tmp_old"' EXIT
  git -C "$SRC" show "$new:infra/single/install.sh" >"$tmp_new"
  git -C "$SRC" show "$OLD:infra/single/install.sh" >"$tmp_old"

  stap "Back-up"
  status bezig backup
  b=$DATA_ROOT/backup/zelfupdate-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$DATA_ROOT/backup"
  install -d -m 700 "$b"
  chown 10001:10001 "$DATA_ROOT/backup" "$b" 2>/dev/null || true
  cp -p "$ENV_FILE" "$b/env"
  printf '%s\n' "$OLD" >"$b/commit"
  if ! backup_db "$b"; then
    echo "De back-up van de database lukte niet. Er is niets veranderd."
    rm -rf -- "$b"
    status afgebroken backup
    exit 1
  fi
  echo "Back-up in $b"

  stap "Bijwerken naar $TAG ($new)"
  status bezig bijwerken
  PLATFORM_REPO=$origin PLATFORM_SRC_REF=$new PLATFORM_ROOT=$PLATFORM_ROOT bash "$tmp_new" </dev/null || rc=$?

  # 3: de app draait, maar een extra dienst (mediaworker, office, …) startte niet; install.sh
  # zegt welke. Dat is geen reden om terug te rollen: de vorige versie had hetzelfde probleem.
  if [ "$rc" = 3 ]; then
    echo "Let op: install.sh van $TAG meldt een dienst die niet startte (zie hierboven)."
    rc=0
  fi
  if [ "$rc" = 0 ]; then
    stap "Controle"
    status bezig controle
    if health && [ "$(git -C "$SRC" rev-parse HEAD)" = "$new" ]; then
      echo "Gelukt: $TAG draait."
      status gelukt controle
      opruimen
      exit 0
    fi
    echo "De controle na het bijwerken faalde."
  else
    echo "install.sh van $TAG stopte met code $rc."
  fi

  stap "Terugrollen naar $OLD"
  status bezig terugrollen
  restore "$b"
  if PLATFORM_REPO=$origin PLATFORM_SRC_REF=$OLD PLATFORM_ROOT=$PLATFORM_ROOT bash "$tmp_old" </dev/null && health; then
    echo "De vorige versie draait weer, met de database en .env van vóór de update."
    status teruggerold terugrollen
    exit 1
  fi
  echo "Terugrollen lukte niet. Back-up: $b (env, platform.db, commit)."
  status mislukt terugrollen
  exit 1
}

# Alles in main en pas daarna uitvoeren: bash leest dit bestand dan in één keer, ook als
# install.sh het tijdens de update vervangt.
main "$@"
