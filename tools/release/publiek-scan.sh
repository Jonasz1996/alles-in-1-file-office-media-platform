#!/usr/bin/env bash
# Lokaal dezelfde export en scan als de org-workflow publish-to-public.yml (jbogaert-labs/.github),
# vóór een dry-run van .github/workflows/publiceer.yml:
#
#   tools/release/publiek-scan.sh            # export in een tijdelijke map, scan, map weg
#   KEEP=1 tools/release/publiek-scan.sh     # de export blijft staan om na te kijken
#   GITLEAKS=uit tools/release/publiek-scan.sh   # zonder gitleaks (geen download)
#
# Neemt de bestanden die git kent (ook nieuwe, niet genegeerde), dan .publicignore en de vaste
# uitsluitingen, dan .github/public-workflows/ als workflows, dan het patroon van de org-workflow
# met .release-allow. Nodig: git, rsync, grep; gitleaks wordt opgehaald (versie zoals de org).
set -euo pipefail

top=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d /tmp/publiek-scan.XXXXXX)
[ "${KEEP:-}" = 1 ] || trap 'rm -rf "$work"' EXIT
# Zelfde regex als publish-to-public.yml (blocked_patterns)
PAT='(^|[^0-9])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}|jbogaert\.be|pikaosz4|Jonasz1996'
GL=8.28.0

cd "$top"
mkdir -p "$work/co" "$work/export"
git ls-files -co --exclude-standard -z | rsync -a --from0 --files-from=- ./ "$work/co/"
cat >"$work/always" <<'X'
.git/
.claude/
CLAUDE.md
.env
.env.*
*.pem
*.key
.github/workflows/
.github/public-workflows/
.publicignore
.release-allow
X
cd "$work/co"
touch .publicignore
rsync -a --exclude-from="$work/always" --exclude-from=.publicignore ./ "$work/export/"
if [ -d .github/public-workflows ]; then
  mkdir -p "$work/export/.github/workflows"
  cp -a .github/public-workflows/. "$work/export/.github/workflows/"
fi
echo "Export: $(find "$work/export" -type f | wc -l) bestanden in $work/export"

for f in CHANGELOG.md README.md LICENSE; do
  [ -f "$work/export/$f" ] || { echo "FOUT: $f ontbreekt in de export" >&2; exit 1; }
done

if [ "${GITLEAKS:-aan}" != uit ]; then
  curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GL}/gitleaks_${GL}_linux_x64.tar.gz" \
    | tar xz -C "$work" gitleaks
  "$work/gitleaks" dir "$work/export" --redact --no-banner --exit-code 1 \
    || { echo "FOUT: gitleaks vond mogelijke geheimen" >&2; exit 1; }
fi

grep -rnIE "$PAT" "$work/export" >"$work/hits.txt" || true
if [ -f .release-allow ]; then
  # Geen commentaar in .release-allow: elke regel is een regex (een fout erin maakt de org-scan
  # stil "schoon"). Hier faalt een kapotte regex hard.
  rc=0
  grep -vEf .release-allow "$work/hits.txt" >"$work/hits2.txt" || rc=$?
  [ "$rc" -le 1 ] || { echo "FOUT: .release-allow bevat een ongeldige regex" >&2; exit 1; }
  mv "$work/hits2.txt" "$work/hits.txt"
fi
if [ -s "$work/hits.txt" ]; then
  echo "FOUT: interne IP's/hostnamen ($(wc -l <"$work/hits.txt") regels):" >&2
  sed "s|$work/export/||" "$work/hits.txt" | head -50 >&2
  exit 1
fi
echo "Leak scan schoon"
