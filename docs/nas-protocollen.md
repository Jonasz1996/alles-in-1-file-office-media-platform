# Het platform als NAS: SFTP, FTP, SMB en NFS

Stand: 1-12-2026, thread "Pluginsysteem bouwen". Wens van Jonas: het platform zelf als NAS kunnen
gebruiken via SMB, NFS en (S)FTP, met gebruikers en rechten in /beheer, **elk protocol een eigen
plugin** (docs/plugins.md).

## Uitgangspunten

- **Dezelfde bestanden als in de app.** Geen tweede opslag: elk protocol werkt op de boom van de
  gebruiker, via dezelfde functies als /api/v1/files en WebDAV (`app/routers/files.py`). Quotum,
  versies (overschrijven houdt de oude als versie), prullenbak (verwijderen gaat erheen), zoeken,
  previews en live updates werken dus vanzelf.
- **Inloggen** met het e-mailadres en een **app-wachtwoord** (Account → App-wachtwoorden), zoals
  WebDAV. Het gewone wachtwoord werkt niet: met 2FA zou dat een achterdeur zijn.
- **Rechten per gebruiker en per protocol**: uit, lezen, of lezen en schrijven, in
  **Beheer → NAS**. Standaard heeft niemand toegang: aanzetten opent een poort, toegang geef je
  bewust.
- **Plugin uit = nul kost**: geen poort open, geen code geladen (richtlijn 1). De protocollen staan
  standaard **uit**; de gedeelde plugin **NAS-toegang** (rechten, de pagina in /beheer) is klein.
- **Alleen in het LAN.** Nginx Proxy Manager stuurt alleen HTTP door; deze poorten zet je niet open
  naar internet.

## De plugins

| Plugin | Poort (in de container) | Hoe | Werk | Wat ClusterForge moet doen |
|---|---|---|---|---|
| `nas` NAS-toegang | – | rechten (setting `nas_access`), Beheer → NAS, het gedeelde bestandslaagje `app/nas/vfs.py` | klein | niets |
| `nas-sftp` SFTP | 2222 | asyncssh (bibliotheek, pure Python) in het API-proces; hostsleutel in DATA_ROOT/nas | ±1 dag | poort 2222 publiceren |
| `nas-ftp` FTP en FTPS | 2121 + passief 30000-30009 | eigen asyncio-server; FTPS (AUTH TLS) met het certificaat van het platform | ±1 dag | 2121 en 30000-30009 publiceren |
| `nas-nfs` NFS | 2049 (MOUNT en NFS samen, TCP) | **eigen** NFSv3-server in user space (de nfsd van de kernel kan niet in een unprivileged LXC) | ±3-4 dagen | 2049/tcp publiceren |
| `nas-smb` SMB (Windows-shares) | 445 | Samba in een eigen container, op een FUSE-weergave van de bestanden | ±3-5 dagen, risico | 445 publiceren, `/dev/fuse` in de LXC |

### SFTP (eerst)

Het nuttigste en veiligste: één poort, versleuteld, werkt met WinSCP, FileZilla, Cyberduck,
`sftp`/`sshfs` op Linux en macOS, en de bestandsbeheerders van Android. Alleen SFTP: geen shell,
geen port forwarding, geen scp.

### FTP en FTPS

Voor oude apparaten (scanners, camera's, mediaspelers). FTPS met expliciete TLS; gewoon FTP alleen
als je het aanzet (wachtwoorden onversleuteld). Passieve modus met een vaste, kleine poortreeks.

### NFS

De NFS-server van de kernel heeft rechten nodig die een unprivileged LXC niet heeft. Daarom een
eigen NFSv3-server (`app/nas/nfs.py`: RPC/XDR, MOUNT en NFS op **dezelfde** TCP-poort) die op
dezelfde bestandslaag werkt. NFS kent geen wachtwoorden: toegang gaat per **IP-adres of subnet →
platformgebruiker** (instelling **Clients** van de plugin, één regel per client:
`192.168.10.0/24 jonas@…`), met het recht uit Beheer → NAS-toegang (lezen, of lezen en schrijven).
Koppelen zonder portmapper en zonder lockd:

    mount -t nfs -o vers=3,proto=tcp,port=2049,mountport=2049,mountproto=tcp,nolock \
        <server>:/ /mnt/platform

`<server>:/` is de enige gebruiker van die client; anders `<server>:/<e-mailadres>`. Schrijven komt
eerst in een tijdelijk bestand en staat in Bestanden na COMMIT (of `sync`), of na 3 s zonder
schrijven; overschrijven houdt de oude inhoud als versie, verwijderen gaat naar de prullenbak.
Symlinks en hard links bestaan niet. Windows: de NFS-client van Windows werkt ook, maar SMB is daar
handiger.

### SMB

Samba heeft een echte bestandsboom nodig. Die hebben we niet (de inhoud staat als blobs met de
boom in de database), dus komt er een FUSE-weergave van de boom per gebruiker, met Samba erop in een
eigen container (`compose.smb.yaml`). Daarvoor moet `/dev/fuse` in de LXC en in die container
(ClusterForge: `lxc.mount.entry` en `devices:`). Samba kan app-wachtwoorden niet zelf controleren:
per gebruiker komt er een apart **SMB-wachtwoord** (Account), dat als NT-hash wordt bewaard. Het
meeste werk en het meeste risico; daarom als laatste.

## ClusterForge en de firewall

- De platform-stack moet de poorten van de plugins die je gebruikt publiceren; de VIP van
  keepalived dekt ze vanzelf (de app luistert op alle adressen). Een poort publiceren zonder dat de
  plugin aan staat, kost niets: er luistert dan niets.
- De firewall (thread "Firewall stapsgewijs dichtzetten"): deze poorten alleen vanuit het LAN.
- Single install: `infra/single/compose.yaml` publiceert 2222 (SFTP; `SFTP_PORT` in `.env` kiest de
  poort op de host), 2121 (FTP; `FTP_PORT`), 30000-30009 (passief FTP) en 2049 (NFS; `NFS_PORT`).
  Bij NFS moet de poort op de host gelijk zijn aan die in de mount-opties.
- FTP achter Docker-NAT: vul bij de plugin het **Extern adres** in (het IP van de server of de VIP),
  anders geeft PASV een intern adres. EPSV (de meeste moderne clients) heeft dat niet nodig.

## Volgorde

1. `nas` + `nas-sftp` (één PR).
2. `nas-ftp`.
3. `nas-nfs`.
4. `nas-smb`.
