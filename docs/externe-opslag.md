# Externe opslag (plugin `extern`)

Stand: 7-12-2026. Wens van Jonas: in Bestanden een tabblad naast *Gedeeld met mij* om naar
SMB, (S)FTP en NFS te verbinden, de verbinding op te slaan en de bestanden te zien en te bewerken
zoals in Bestanden, binnen de rechten die je op de server hebt.

Dit is de **client-kant**. De servers (het platform zelf als NAS) zijn de plugins `nas-*`
(docs/nas-protocollen.md).

## Wat het kan

- **Verbindingen** per gebruiker: SMB (Windows-shares, Samba, TrueNAS, Synology), SFTP, FTPS
  (expliciet TLS), FTP en NFSv3. Naam, server, poort, share of export, startmap, gebruiker,
  (domein), wachtwoord, bij SFTP ook een privésleutel, bij NFS uid en gid. **Testen** vóór het
  bewaren; een verbinding kan **alleen-lezen** staan.
- **Bladeren** in Bestanden → *Externe opslag*: mappen openen, kruimelpad, grootte en datum.
- **Openen** (afbeeldingen, pdf, video met doorspoelen via Range, …) in een nieuw tabblad,
  **downloaden**, **tekstbestanden bewerken** (tot 2 MB) en een **nieuw tekstbestand**.
- **Uploaden** van de pc, **nieuwe map**, **hernoemen**, **verwijderen** (ook mappen met inhoud;
  op de server zelf, dus zonder prullenbak: de web-app zegt dat).
- **Kopiëren naar Bestanden** (bestanden en mappen, met inhoud; bestaat het al, dan wordt de oude
  inhoud een versie) en **uit Bestanden hierheen** (een map of bestand).
- Rechten: wat de server toestaat (de login op de server), plus *alleen lezen* per verbinding.
  Gasten hebben het tabblad niet.

## Hoe

| Soort | Hoe | Opmerking |
|---|---|---|
| SMB | **eigen** SMB2/3-client (`app/extern/smb.py`): dialect 2.0.2, 2.1, 3.0, 3.0.2; NTLMv2 in SPNEGO; ondertekenen (HMAC-SHA256 / AES-CMAC); versleutelen (AES-128-CCM) als share of sessie het eist; **share leeg = de hele server** (Jonas 7-12): `/` toont de schijf-shares via srvsvc NetrShareEnum op IPC$, `/<share>/…` werkt in die share | geen Kerberos; een server die alléén 3.1.1 toelaat werkt niet (Windows en Samba laten standaard 2.1 en 3.0.2 toe) |
| SFTP | asyncssh (dezelfde bibliotheek als de server `nas-sftp`) | sleutel van de server wordt de eerste keer onthouden; daarna weigert de verbinding een andere (zoals `ssh`) |
| FTP/FTPS | ftplib (standaardbibliotheek) in een thread; MLSD, anders LIST (unix en DOS) | FTPS: vingerafdruk van het certificaat onthouden vóór het wachtwoord gaat; gewoon FTP stuurt het wachtwoord onversleuteld |
| NFS | **eigen** NFSv3-client over TCP (`app/extern/nfs.py`), AUTH_SYS | MOUNT-poort via de portmapper (111), anders dezelfde poort als NFS. Een unprivileged LXC kan niet koppelen: de app praat zelf NFS |

- Verbindingen staan in de setting `extern` (per gebruiker), het wachtwoord en de sleutel
  versleuteld met AES-GCM uit het app-geheim (zoals mail en ntfy). **Geen tabel, geen migratie.**
  Het wachtwoord gaat nooit terug naar de browser.
- Fouten worden vaste codes (`extern_auth`, `extern_unreachable`, `extern_host_key`, …): nooit
  de tekst van de server in een antwoord of log.
- Een link om te openen of te downloaden is 10 minuten geldig en hoort bij één pad
  (`POST /api/v1/extern/{id}/link`); het antwoord heeft `Content-Security-Policy: sandbox`.
- Een kleine pool houdt een verbinding 60 s open na gebruik, zodat bladeren snel gaat.

## NFS en de "secure"-poort

Een Linux-NFS-server weigert standaard verbindingen van een bronpoort boven 1023. De app probeert
een lage poort, maar draait niet als root. Zet dus op de server `insecure` bij de export
(`/etc/exports`), of bij TrueNAS in de NFS-dienst **Allow non-root mount**. NFS kent geen
wachtwoord: de server vertrouwt het IP-adres van het platform (en de uid/gid uit de verbinding).

## API

Zie de kop van `api/app/routers/extern.py`. Tests: `api/tests/test_extern.py` (alle vier de
soorten tegen de eigen NAS-servers) en `api/tests/test_extern_samba.py` (tegen een echte Samba,
SMB 2.1 en 3.0.2 met versleuteling; alleen als `smbd` er is).

## Niet (nog)

- WebDAV als soort (kan later: dezelfde vorm); S3.
- Office-documenten rechtstreeks op de server openen in OnlyOffice: eerst *Kopiëren naar
  Bestanden*, daar bewerken.
- Delen van een verbinding met andere gebruikers (elke gebruiker maakt zijn eigen).
