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
| `nas-smb` SMB (Windows-shares) | 445 | **eigen** SMB2-server (dialect 2.1, ondertekend) in het API-proces; geen Samba, geen FUSE | ±1-2 dagen | 445/tcp publiceren |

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
**Proxmox en gewone `mount` (bug 6 van 6/12).** Proxmox controleert een NFS-opslag met
`showmount -e` en koppelt zonder opties: de client probeert eerst NFSv4 (de server antwoordt
PROG_MISMATCH 3..3) en zoekt dan via de **portmapper** (poort 111, TCP en UDP) MOUNT en NFS v3.
De server heeft daarom een eigen portmapper (PMAP v2 GETPORT/DUMP, RPCBIND v3/v4 GETADDR/DUMP)
en **NLM** (lockd, programma 100021) dat elk slot toestaat, zodat koppelen zonder `nolock` werkt.
Instellingen van de plugin: **Poort van de portmapper** (111, 0 = uit) en **Extern adres** (het IP
dat clients gebruiken, bv. de VIP; achter Docker ziet de app alleen zijn eigen adres). Een client
met één gebruiker kan `/platform` koppelen. In Proxmox: Datacenter → Opslag → Toevoegen → NFS,
server = de VIP, export `/platform` (of `/<e-mailadres>`), NFS-versie 3. Auth is AUTH_SYS (root
van Proxmox); toegang gaat per IP in **Clients**.

Symlinks en hard links bestaan niet. Windows: de NFS-client van Windows werkt ook, maar SMB is daar
handiger.

### SMB

Eerst gedacht: Samba in een eigen container op een FUSE-weergave (met `/dev/fuse` in de LXC).
Gebouwd is een **eigen SMB2-server** (`app/nas/smb.py`, dialect 2.1), net als bij NFS: niets extra
in de LXC, alleen poort 445. Windows 10/11, macOS en Linux spreken 2.1. Elk bericht is
**ondertekend** (HMAC-SHA256; Windows 11 eist dat); versleuteld (SMB 3) is het niet, dus alleen
in het LAN.

- **Inloggen (bug 5 van 6/12)**: als gebruikersnaam het e-mailadres, de naam (display name, bv.
  `Jonas`) of het deel vóór de @ (alleen als dat bij precies één account past). Als wachtwoord het
  **gewone wachtwoord**: bij elke geslaagde aanmelding op de website (en bij een wachtwoordwijziging)
  bewaart de haak `password_verified` de NT-hash, gebonden aan de huidige wachtwoordhash; een nieuw
  wachtwoord of een reset maakt de oude ongeldig. Een app-wachtwoord werkt ook (hieronder).
- **Inloggen**: NTLMv2 (`app/nas/ntlm.py`) met het e-mailadres en een **app-wachtwoord**. SMB
  stuurt het wachtwoord zelf niet mee; daarom bewaart de server bij het maken van een
  app-wachtwoord ook de NT-hash (haak `app_password_created`, setting `nas_smb`), maar alleen als
  de plugin aan staat. Een app-wachtwoord van vóór het aanzetten werkt dus niet voor SMB: maak een
  nieuw. Geen apart SMB-wachtwoord nodig.
- **Share**: `\\<server>\platform` (Windows: Verkenner → Netwerkverbinding maken), macOS
  `smb://<server>/platform`, Linux
  `mount -t cifs //<server>/platform /mnt/platform -o username=<e-mail>,vers=2.1`.
- Hoofdletters maken niet uit (zoals in Windows). Geen named streams, geen oplocks;
  CHANGE_NOTIFY meldt niets (Verkenner ververst bij F5). De lijst van shares (`\\<server>`
  zonder share) werkt niet: gebruik het volledige pad.
- Schrijven gaat naar een tijdelijk bestand en staat in Bestanden bij het sluiten; overschrijven
  houdt de oude inhoud als versie, verwijderen gaat naar de prullenbak.
- **Printers** (plugin `printserver`, 13-12): een printer met SMB aan is ook een print-share
  `\\<server>\<naam>` (haak `smb_printer`); wat erin geschreven wordt, gaat bij het sluiten als
  opdracht naar CUPS. Wie mag printen, zegt de printer, niet NAS-toegang. Zie `docs/printserver.md`.
- In Docker luistert de server als gewone gebruiker op 445: dat mag in een container met een
  eigen netwerk (Docker zet `ip_unprivileged_port_start=0`). Met `network_mode: host` niet; kies
  dan een andere poort in de plugin en zet 445 erop door.

## Shares (plugin nas-shares)

Plugin **Delen via NAS** (`nas-shares`, vereist `nas`) maakt van één eigen map een losse share met
een eigen naam, zodat je niet de hele boom hoeft te koppelen.

- Aanmaken: rechtsklik op een eigen map in Bestanden → *Delen via NAS…*, of de knop *Delen via
  NAS* bij een eigen bibliotheek in Media of Games. De naam wordt voorgesteld uit de mapnaam
  (`Mijn films` → `Mijn-films`), uniek gemaakt en mag gewijzigd worden.
- Opslag: setting `nas_shares` (geen migratie). API `/api/v1/nas/shares` (lijst, `/for/{map}`,
  aanmaken, verwijderen); de beheerder ziet alle shares.
- SMB: `\\<host>\<naam>` geeft een tree met die map als wortel; `..` kan er niet uit.
- NFS: `mount <host>:/<naam>`; `showmount -e` toont de shares. Rechten blijven die van de
  gebruiker (NFS-login + toegang tot de map).
- SFTP/FTP kennen geen shares: de dialoog toont het pad van de map in de gewone boom.
- Optie *Alleen shares*: SMB en NFS bieden dan alleen nog de shares aan, niet meer de hele boom.
- Host in de paden: de optie *Extern adres* van NFS, anders de hostnaam van de webpagina.
- Meer opties (13-12, `PATCH /api/v1/nas/shares/{id}`): **vervaldatum** (daarna geven SMB en
  NFS de share niet meer; een bestaande NFS-koppeling blijft tot ze opnieuw koppelt), **alleen
  lezen** (ook voor wie schrijfrecht heeft; via NFS kan een handle het niet per share afdwingen,
  dus alleen te koppelen door wie alleen leesrecht heeft) en **IP-adressen of netwerken** die
  mogen koppelen (CIDR, één per regel).
- Een maximum aantal downloads via de NAS gaat met een overdracht (*Ook via SFTP, SMB, FTP en
  NFS*, docs/overdracht.md): een eigen login `o-xxxxxx` die alleen die map ziet en elke download
  telt.
- WebDAV-sync van een map zit al in de plugin *Nextcloud-apps en WebDAV*.

## ClusterForge en de firewall

- De platform-stack moet de poorten van de plugins die je gebruikt publiceren; de VIP van
  keepalived dekt ze vanzelf (de app luistert op alle adressen). Een poort publiceren zonder dat de
  plugin aan staat, kost niets: er luistert dan niets.
- De firewall (thread "Firewall stapsgewijs dichtzetten"): deze poorten alleen vanuit het LAN.
- Single install: `infra/single/compose.yaml` publiceert 2222 (SFTP; `SFTP_PORT` in `.env` kiest de
  poort op de host), 2121 (FTP; `FTP_PORT`), 30000-30009 (passief FTP), 2049 (NFS; `NFS_PORT`) en 445 (SMB; `SMB_PORT`).
  Bij NFS moet de poort op de host gelijk zijn aan die in de mount-opties; SMB moet op de host 445
  zijn (Windows kent geen andere poort).
- FTP achter Docker-NAT: vul bij de plugin het **Extern adres** in (het IP van de server of de VIP),
  anders geeft PASV een intern adres. EPSV (de meeste moderne clients) heeft dat niet nodig.

## Volgorde

1. `nas` + `nas-sftp` (één PR).
2. `nas-ftp`.
3. `nas-nfs`.
4. `nas-smb`.
