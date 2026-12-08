#!/usr/bin/with-contenv bash
# shellcheck shell=bash
# Browser (plugin chromium, docs/browser.md, Jonas 8-12): bestandsbeheer in de browser-container.
#
# - Thunar met GVFS: je NAS als map (smb://, ook sftp:// en davs://), zonder mount en zonder
#   extra rechten voor de container. Plus uitpakken (xarchiver, 7zip): rechtsklik op een zip,
#   "Hier uitpakken", bv. voor een eigen extensie.
# - De mappen Downloads (uploads en downloads, ook in het zijpaneel) en Extensies, en een
#   bladwijzer per adres uit BROWSER_NAS in de zijbalk van Thunar.
# - Eigen extensies: elke uitgepakte map in Extensies (met manifest.json) laadt Chromium bij elke
#   start, zonder ontwikkelaarsmodus (Debian's /etc/chromium.d).
# - Chromium uit het startmenu met dezelfde vlaggen als bij de start (zonder --no-sandbox start
#   hij hier niet: "No usable sandbox"), en altijd gemaximaliseerd.
#
# Het image heeft geen Thunar: dit script zet de pakketten erbij als ze ontbreken (de eerste
# start na het (opnieuw) maken van de container, ±1 minuut, met internet). Lukt dat niet, dan
# draait de browser gewoon, zonder Thunar. Alles wat je instelt staat in /config en blijft.
set -u

PAKKETTEN=(thunar thunar-archive-plugin xarchiver 7zip gvfs-backends)
GEBRUIKER="${PUID:-1000}:${PGID:-1000}"

ontbreekt=()
for p in "${PAKKETTEN[@]}"; do
  if ! dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed"; then
    ontbreekt+=("$p")
  fi
done
if [ "${#ontbreekt[@]}" -gt 0 ]; then
  echo "browser: bestandsbeheer installeren: ${ontbreekt[*]}"
  export DEBIAN_FRONTEND=noninteractive
  # Een bron die niet antwoordt (bv. nodesource) mag de rest niet tegenhouden
  apt-get update -qq || echo "browser: niet elke pakketbron antwoordde"
  if apt-get install -y -qq --no-install-recommends "${ontbreekt[@]}" > /dev/null; then
    echo "browser: bestandsbeheer staat klaar"
  else
    # Eén pakket dat ontbreekt mag de andere niet tegenhouden (Thunar zonder uitpakken is al iets)
    for p in "${ontbreekt[@]}"; do
      apt-get install -y -qq --no-install-recommends "$p" > /dev/null ||
        echo "browser: $p installeren lukte niet (geen internet?); de browser werkt wel"
    done
  fi
  apt-get clean
  rm -rf /var/lib/apt/lists/*
fi

# De hardening van het image opnieuw, voor wat er net bij kwam: geen xdg-open of exo-open (een
# website start zo geen programma's) en geen terminals
if [ "${HARDEN_DESKTOP:-false}" = "true" ]; then
  for b in xdg-open exo-open xterm uxterm xfce4-terminal lxterminal; do
    bestand="$(command -v "$b" 2>/dev/null || true)"
    if [ -n "$bestand" ]; then chmod 0000 "$bestand"; fi
  done
fi

# Mappen en bladwijzers (Thunar en het opslaan-venster van Chromium lezen dezelfde lijst)
for map in /config/Downloads /config/Extensies /config/.config/gtk-3.0; do
  if [ ! -d "$map" ]; then
    mkdir -p "$map"
    chown "$GEBRUIKER" "$map"
  fi
done
bladwijzers=/config/.config/gtk-3.0/bookmarks
touch "$bladwijzers"
voeg_toe() {
  awk -v u="$1" '$1 == u { gevonden = 1 } END { exit !gevonden }' "$bladwijzers" ||
    printf '%s %s\n' "$1" "$2" >> "$bladwijzers"
}
voeg_toe "file:///config/Downloads" "Downloads"
voeg_toe "file:///config/Extensies" "Extensies"
# BROWSER_NAS: één of meer adressen, gescheiden door spaties, bv. smb://192.168.10.203/media.
# Geen wachtwoord in het adres: Thunar vraagt het bij het openen.
read -r -a adressen <<< "${BROWSER_NAS:-}"
for adres in "${adressen[@]}"; do
  case "$adres" in
    smb://* | sftp://* | ftp://* | dav://* | davs://* | nfs://*) ;;
    *)
      echo "browser: BROWSER_NAS: '$adres' overgeslagen (begin met smb://, sftp:// of davs://)"
      continue
      ;;
  esac
  case "$adres" in
    *[!A-Za-z0-9._~%/:@+-]*)
      echo "browser: BROWSER_NAS: ongeldige tekens in een adres, overgeslagen"
      continue
      ;;
  esac
  rest="${adres#*://}"
  case "${rest%%/*}" in
    *:*@*)
      echo "browser: BROWSER_NAS: geen wachtwoord in het adres, overgeslagen"
      continue
      ;;
  esac
  pad="${rest#*/}"
  if [ "$pad" = "$rest" ]; then pad=""; fi
  pad="${pad%/}"
  voeg_toe "$adres" "NAS${pad:+ ${pad##*/}}"
done
chown "$GEBRUIKER" "$bladwijzers"

# Eigen extensies. Debian's chromium leest bij elke start /etc/chromium.d (als gebruiker abc,
# met /bin/sh); de laatste --load-extension telt, dus Debian's eigen map komt hier mee. Dezelfde
# map geeft altijd dezelfde extensie-ID, dus haar instellingen (in het profiel) blijven.
cat > /etc/chromium.d/platform-extensies <<'SH'
# Browser (plugin chromium, infra/browser/init/50-bestanden.sh): elke uitgepakte extensie in
# /config/Extensies laden: een map met manifest.json, of één map dieper (een zip die in een eigen
# map uitpakte). De vlaggen gaan zonder aanhalingstekens naar Chromium: een naam met een spatie of
# een ander teken krijgt een link met een veilige naam.
pe_lijst=""
for pe_manifest in /usr/share/chromium/extensions/*/manifest.json \
  /config/Extensies/*/manifest.json /config/Extensies/*/*/manifest.json; do
  [ -f "$pe_manifest" ] || continue
  pe_map="${pe_manifest%/manifest.json}"
  case "$pe_map" in
    /config/Extensies/*/*) [ -f "${pe_map%/*}/manifest.json" ] && continue ;;
  esac
  case "$pe_map" in
    *[!A-Za-z0-9._/-]*)
      mkdir -p /config/.config/platform-extensies
      pe_link="/config/.config/platform-extensies/$(printf '%s' "$pe_map" | cksum | cut -d ' ' -f 1)"
      ln -sfn "$pe_map" "$pe_link"
      pe_map="$pe_link"
      ;;
  esac
  pe_lijst="${pe_lijst:+$pe_lijst,}$pe_map"
done
if [ -n "$pe_lijst" ]; then
  export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --load-extension=$pe_lijst"
fi
unset pe_lijst pe_manifest pe_map pe_link
SH
chmod 0644 /etc/chromium.d/platform-extensies

# Chromium opent gemaximaliseerd op het bureaublad (--start-maximized en de opgeslagen stand
# negeert de vensterbeheerder van Selkies daar; een regel in rc.xml, openbox-formaat, niet).
# Op Wayland leest hij /etc/xdg/labwc, op X11 /etc/xdg/openbox.
for map in /etc/xdg/labwc /etc/xdg/openbox; do
  mkdir -p "$map"
  cat > "$map/rc.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<!-- Browser (plugin chromium, infra/browser/init/50-bestanden.sh): Chromium gemaximaliseerd -->
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <applications>
    <application class="chromium" type="normal">
      <maximized>yes</maximized>
    </application>
    <application class="Chromium" type="normal">
      <maximized>yes</maximized>
    </application>
  </applications>
</openbox_config>
XML
done

# Chromium uit het startmenu (of na sluiten opnieuw openen) zoals de autostart van het image
cat > /usr/local/bin/browser-chromium <<'SH'
#!/bin/bash
# Browser (plugin chromium): Chromium met de vlaggen van het image en CHROME_CLI
# shellcheck disable=SC2086
exec /usr/bin/wrapped-chromium ${CHROME_CLI:-} "$@"
SH
chmod 0755 /usr/local/bin/browser-chromium
if [ -f /usr/share/applications/chromium.desktop ]; then
  sed -i 's#^Exec=/usr/bin/chromium#Exec=/usr/local/bin/browser-chromium#' \
    /usr/share/applications/chromium.desktop
fi
