# Printserver van het platform (plugin printserver, docs/printserver.md).
#
# CUPS voor de drivers en de wachtrijen, met de gangbare open drivers van Ubuntu (HP, Brother,
# Epson, Samsung/Xerox, Canon/Kyocera/Ricoh via Gutenprint en Foomatic, labelprinters). CUPS
# luistert NIET op het netwerk: alleen op zijn socket in de map die het platform met deze container
# deelt (/run/cups). Toestellen praten met het platform (IPP/AirPrint 631, LPD 515, raw 9100,
# SMB), dat de rechten nakijkt en doorgeeft.
#
# mdns.py (eigen code, alleen de standaardbibliotheek van Python) kondigt de printers aan in het
# netwerk (AirPrint, Mopria, IPP Everywhere) en zoekt printers voor Beheer. Geen avahi, geen D-Bus.
#
# Ubuntu en niet Debian: CUPS 2.4 en cups-filters 2.0 (driverloos printen) in dezelfde LTS.
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      cups cups-daemon cups-client cups-filters cups-core-drivers cups-ppdc \
      ghostscript poppler-utils qpdf \
      printer-driver-gutenprint printer-driver-hpcups printer-driver-postscript-hp \
      printer-driver-brlaser printer-driver-splix printer-driver-foo2zjs printer-driver-escpr \
      printer-driver-ptouch printer-driver-pxljr printer-driver-c2esp printer-driver-min12xxw \
      printer-driver-m2300w printer-driver-sag-gdi printer-driver-fujixerox printer-driver-oki \
      openprinting-ppds foomatic-db-compressed-ppds \
      smbclient python3-minimal util-linux ca-certificates \
 && apt-get upgrade -y \
 && rm -rf /var/lib/apt/lists/* \
 # De standaardconfig van het pakket mag niet blijven staan: die luistert op localhost:631
 && rm -f /etc/cups/cupsd.conf /etc/cups/cups-files.conf \
 # "driverless" van cups-filters zoekt printers met avahi (ippfind), dat er hier niet is: elke
 # driverlijst gaf dan een foutregel. Zonder driver (IPP Everywhere) doet cupsd zelf.
 && rm -f /usr/lib/cups/driver/driverless /usr/lib/cups/driver/driverless-fax \
      /usr/lib/cups/backend/driverless /usr/lib/cups/backend/driverless-fax

# Eigen config elders: /etc/cups is een volume (wachtrijen en PPD's blijven bij een herstart), dus
# zet entrypoint.sh deze bestanden er bij elke start opnieuw in (een update van het image telt)
COPY cupsd.conf cups-files.conf local.types local.convs /usr/local/share/printserver/
COPY mdns.py /usr/local/lib/printserver/mdns.py
COPY entrypoint.sh /usr/local/bin/printserver-start

# De uid van het platform (de map platform/ in /run/cups is van hem)
ENV PLATFORM_UID=10001 \
    PLATFORM_DIR=/run/cups/platform

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["lpstat", "-h", "/run/cups/cups.sock", "-r"]

ENTRYPOINT ["/usr/local/bin/printserver-start"]
