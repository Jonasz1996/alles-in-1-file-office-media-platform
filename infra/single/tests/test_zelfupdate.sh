#!/usr/bin/env bash
# zelfupdate.sh (plugin updates, docs/updates.md) met een echte git-repo, een nep-install.sh per
# versie en een nep-docker/curl: gelukt, terugrollen (database en .env terug), een tag die er
# niet is, een ongeldige tag, en terugrollen dat zelf faalt. Draait in de job infra van CI.
#
#   bash infra/single/tests/test_zelfupdate.sh
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
script=$here/../zelfupdate.sh
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fails=0
ok() { printf 'ok    %s\n' "$1"; }
fout() {
  printf 'FOUT  %s\n' "$1"
  fails=$((fails + 1))
}
check() {
  local name=$1
  shift
  if "$@"; then ok "$name"; else fout "$name"; fi
}

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@invalid GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@invalid
export ZU_TEST_DIR=$work

# De nep-install.sh: checkt de gevraagde ref uit (zoals de echte), schrijft op wat hij deed en
# volgt het scenario in $ZU_TEST_DIR/scenario
fake_install() {
  cat <<'SH'
#!/usr/bin/env bash
set -euo pipefail
versie=@VERSIE@
echo "install $versie ref=$PLATFORM_SRC_REF repo=$PLATFORM_REPO" >>"$ZU_TEST_DIR/installs.log"
git -C "$PLATFORM_ROOT/src" checkout -q --detach "$PLATFORM_SRC_REF"
scenario=$(cat "$ZU_TEST_DIR/scenario")
data=$(sed -n 's/^DATA_ROOT=//p' "$PLATFORM_ROOT/.env")
if [ "$versie" = nieuw ]; then
  # De nieuwe versie migreert de database en zet iets in .env, en faalt dan misschien
  echo gemigreerd >"$data/platform.db"
  echo "NIEUW=1" >>"$PLATFORM_ROOT/.env"
  case "$scenario" in nieuw-faalt | alles-faalt) exit 1 ;; esac
  [ "$scenario" = health-faalt ] && echo nee >"$ZU_TEST_DIR/health"
else
  echo ja >"$ZU_TEST_DIR/health"
  [ "$scenario" = alles-faalt ] && exit 1
fi
exit 0
SH
}

origin=$work/origin.git
git init -q --bare -b main "$origin"
seed=$work/seed
git init -q -b main "$seed"
mkdir -p "$seed/infra/single"
fake_install | sed 's/@VERSIE@/oud/' >"$seed/infra/single/install.sh"
git -C "$seed" add -A && git -C "$seed" commit -q -m oud
OUD=$(git -C "$seed" rev-parse HEAD)
fake_install | sed 's/@VERSIE@/nieuw/' >"$seed/infra/single/install.sh"
git -C "$seed" commit -q -am nieuw
NIEUW=$(git -C "$seed" rev-parse HEAD)
git -C "$seed" tag v2.0.0
git -C "$seed" push -q "$origin" main --tags

bin=$work/bin
mkdir -p "$bin"
# docker: geen draaiende app (dan een gewone kopie van de database); de rest opschrijven
cat >"$bin/docker" <<'SH'
#!/bin/sh
echo "docker $*" >>"$ZU_TEST_DIR/docker.log"
exit 0
SH
cat >"$bin/curl" <<'SH'
#!/bin/sh
[ "$(cat "$ZU_TEST_DIR/health" 2>/dev/null)" = ja ]
SH
printf '#!/bin/sh\nexit 0\n' >"$bin/chown"
chmod +x "$bin"/*

setup() {
  rm -rf "${work:?}/root" "${work:?}/data" "$work/installs.log" "$work/docker.log"
  export PLATFORM_ROOT=$work/root
  mkdir -p "$PLATFORM_ROOT" "$work/data/updates"
  git clone -q "$origin" "$PLATFORM_ROOT/src"
  git -C "$PLATFORM_ROOT/src" checkout -q --detach "$OUD"
  git -C "$PLATFORM_ROOT/src" tag -d v2.0.0 >/dev/null 2>&1 || true
  printf 'DATA_ROOT=%s\nPORT=8080\n' "$work/data" >"$PLATFORM_ROOT/.env"
  echo origineel >"$work/data/platform.db"
  echo ja >"$work/health"
  echo "$1" >"$work/scenario"
  printf '{"tag": "%s", "door": "a@b", "op": "nu"}' "$2" >"$work/data/updates/aanvraag.json"
}

run() {
  set +e
  PATH="$bin:$PATH" ZELFUPDATE_HEALTH_TRIES=2 ZELFUPDATE_HEALTH_SLEEP=0 bash "$script"
  code=$?
  set -e
}

state() { sed -n 's/.*"state":"\([^"]*\)".*/\1/p' "$work/data/updates/status.json"; }
head_is() { [ "$(git -C "$PLATFORM_ROOT/src" rev-parse HEAD)" = "$1" ]; }
backups() { find "$work/data/backup" -mindepth 1 -maxdepth 1 -type d -name 'zelfupdate-*' 2>/dev/null | wc -l; }

echo "== gelukt"
setup ok v2.0.0
run
check "exit 0" test "$code" = 0
check "status gelukt" test "$(state)" = gelukt
check "code op de tag" head_is "$NIEUW"
check "aanvraag opgeruimd" test ! -e "$work/data/updates/aanvraag.json"
check "één back-up" test "$(backups)" = 1
b=$(find "$work/data/backup" -mindepth 1 -maxdepth 1 -name 'zelfupdate-*')
check "back-up: database van vóór de update" grep -qx origineel "$b/platform.db"
check "back-up: .env en commit" test -f "$b/env" -a "$(cat "$b/commit")" = "$OUD"
check "de bron is de git-remote van de server" grep -q "repo=$origin" "$work/installs.log"
check "logboek geschreven" grep -q "Gelukt" "$work/data/updates/laatste.log"

echo "== nieuwe versie faalt: terugrollen"
setup nieuw-faalt v2.0.0
run
check "exit 1" test "$code" = 1
check "status teruggerold" test "$(state)" = teruggerold
check "code terug op de vorige commit" head_is "$OUD"
check "database teruggezet" grep -qx origineel "$work/data/platform.db"
not_new() { ! grep -q '^NIEUW=' "$PLATFORM_ROOT/.env"; }
check ".env teruggezet" not_new
check "app gestopt vóór het terugzetten" grep -q "compose .* stop -t 60 platform" "$work/docker.log"
check "eerst nieuw, dan oud" test "$(cut -d' ' -f2 "$work/installs.log" | tr '\n' ' ')" = "nieuw oud "

echo "== controle faalt na het bijwerken: terugrollen"
setup health-faalt v2.0.0
run
check "status teruggerold" test "$(state)" = teruggerold
check "code terug" head_is "$OUD"

echo "== terugrollen faalt ook: mislukt, back-up blijft"
setup alles-faalt v2.0.0
run
check "status mislukt" test "$(state)" = mislukt
check "back-up blijft staan" test "$(backups)" = 1

echo "== tag bestaat niet: niets veranderd"
setup ok v9.9.9
run
check "status afgebroken" test "$(state)" = afgebroken
check "geen install" test ! -e "$work/installs.log"
check "geen back-up" test "$(backups)" = 0
check "database onveranderd" grep -qx origineel "$work/data/platform.db"

echo "== ongeldige tag (optie of pad): geweigerd vóór git"
setup ok "--upload-pack=touch $work/pwned"
run
check "status afgebroken" test "$(state)" = afgebroken
check "niets uitgevoerd" test ! -e "$work/pwned" -a ! -e "$work/installs.log"

echo "== geen aanvraag: niets"
setup ok v2.0.0
rm -f "$work/data/updates/aanvraag.json" "$work/data/updates/status.json"
run
check "exit 0 zonder status" test "$code" = 0 -a ! -e "$work/data/updates/status.json"

echo "== drie back-ups bewaard"
setup ok v2.0.0
mkdir -p "$work/data/backup"
for t in 20260101T000000Z 20260102T000000Z 20260103T000000Z 20260104T000000Z; do mkdir -p "$work/data/backup/zelfupdate-$t"; done
run
check "nog drie" test "$(backups)" = 3
check "de oudste weg" test ! -d "$work/data/backup/zelfupdate-20260101T000000Z"

if [ "$fails" -gt 0 ]; then
  echo "$fails fout(en)"
  exit 1
fi
echo "alles in orde"
