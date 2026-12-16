# infra/printserver: CUPS voor de plugin Printserver

[English](README.md) · Nederlands

Zie `docs/printserver.md`. Deze container levert alleen de **drivers**: CUPS 2.4 met cups-filters,
Ghostscript en ruim 18.000 PPD's (Gutenprint, HPLIP, Foomatic/OpenPrinting, brlaser, splix,
foo2zjs, Epson ESC/P-R, P-touch...). Alles wat toestellen zien (IPP/IPPS, AirPrint, LPD, raw 9100,
SMB, logins en rechten) is eigen code in het API-proces van het platform.

- CUPS luistert **alleen op `/run/cups/cups.sock`**: geen netwerkpoort, geen webinterface, geen
  browsing (`cupsd.conf`). Het platform deelt die map (volume `printserver-run`, in de app
  `/run/printserver`) en stuurt CUPS bij via IPP over de socket.
- `mdns.py` (alleen de standaardbibliotheek, geen avahi) kondigt de printers aan die het platform
  in `/run/cups/platform/announce.json` zet (AirPrint, Mopria, IPP Everywhere) en zoekt printers in
  het netwerk op vraag van Beheer (`browse.request` → `discovered.json`). Hij draait als de
  gebruiker van het platform (`PLATFORM_UID`, standaard 10001) met `no_new_privs`.
- `network_mode: host` is nodig voor mDNS (multicast 224.0.0.251:5353). Een andere responder op
  dezelfde machine (Avahi) mag blijven: de poort is gedeeld (SO_REUSEPORT).
- De drivers van cups-filters die avahi vragen (`driverless`), zijn weg: zonder driver werkt via
  CUPS zelf (`-m everywhere` met een ipp://-adres).

| Instelling | Standaard | Wat |
|---|---|---|
| `PLATFORM_UID` | 10001 | eigenaar van `/run/cups/platform` en gebruiker van `mdns.py` |
| `PLATFORM_DIR` | `/run/cups/platform` | de bestanden tussen het platform en `mdns.py` |
| `TZ` | – | tijdzone van de opdrachten |

Volumes: `/run/cups` (gedeeld met de app), `/etc/cups` (de wachtrijen; het platform zet ze er
toch opnieuw in) en `/var/spool/cups` (opdrachten die nog wachten).

Bouwen en starten in de single: `PRINTSERVER=aan` in `.env` en `install.sh` (zie
`infra/single/compose.printserver.yaml`). In het cluster bouwt en start ClusterForge hem op de node
met de VIP.

Met de hand proberen (op een testmachine):

    docker build -t platform-printserver:local infra/printserver
    docker run -d --name ps --network host --init -v /tmp/psrun:/run/cups platform-printserver:local
    lpstat -h /tmp/psrun/cups.sock -r      # "scheduler is running"
    lpinfo -h /tmp/psrun/cups.sock -m | wc -l
