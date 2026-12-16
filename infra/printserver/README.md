# infra/printserver: CUPS for the plugin Print server

English · [Nederlands](README.nl.md)

See `docs/printserver.md`. This container only supplies the **drivers**: CUPS 2.4 with
cups-filters, Ghostscript and over 18,000 PPDs (Gutenprint, HPLIP, Foomatic/OpenPrinting,
brlaser, splix, foo2zjs, Epson ESC/P-R, P-touch...). Everything devices see (IPP/IPPS, AirPrint,
LPD, raw 9100, SMB, logins and permissions) is the platform's own code in its API process.

- CUPS listens **only on `/run/cups/cups.sock`**: no network port, no web interface, no browsing
  (`cupsd.conf`). The platform shares that folder (volume `printserver-run`, in the app
  `/run/printserver`) and steers CUPS via IPP over the socket.
- `mdns.py` (standard library only, no avahi) announces the printers the platform puts in
  `/run/cups/platform/announce.json` (AirPrint, Mopria, IPP Everywhere) and looks for printers in
  the network when Admin asks (`browse.request` → `discovered.json`). It runs as the platform's
  user (`PLATFORM_UID`, default 10001) with `no_new_privs`.
- `network_mode: host` is needed for mDNS (multicast 224.0.0.251:5353). Another responder on the
  same machine (Avahi) may stay: the port is shared (SO_REUSEPORT).
- The cups-filters drivers that ask avahi (`driverless`) are removed: driverless printing works
  through CUPS itself (`-m everywhere` with an ipp:// address).

| Setting | Default | What |
|---|---|---|
| `PLATFORM_UID` | 10001 | owner of `/run/cups/platform` and user of `mdns.py` |
| `PLATFORM_DIR` | `/run/cups/platform` | the files between the platform and `mdns.py` |
| `TZ` | – | time zone of the jobs |

Volumes: `/run/cups` (shared with the app), `/etc/cups` (the queues; the platform puts them back
anyway) and `/var/spool/cups` (jobs still waiting).

Building and starting in the single install: `PRINTSERVER=aan` in `.env` and `install.sh` (see
`infra/single/compose.printserver.yaml`). In the cluster ClusterForge builds and starts it on the
node with the VIP.

Trying it by hand (on a test machine):

    docker build -t platform-printserver:local infra/printserver
    docker run -d --name ps --network host --init -v /tmp/psrun:/run/cups platform-printserver:local
    lpstat -h /tmp/psrun/cups.sock -r      # "scheduler is running"
    lpinfo -h /tmp/psrun/cups.sock -m | wc -l
