# Externe opslag (plugin `extern`)

Stand: 8-12-2026 (bugfixronde 1: SMB 3.1.1, shares ophalen, SMB-foutcodes). Wens van Jonas: in Bestanden een tabblad naast *Gedeeld met mij* om naar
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
| SMB | **eigen** SMB2/3-client (`app/extern/smb.py`): dialect 2.0.2, 2.1, 3.0, 3.0.2 en **3.1.1** (8-12: preauth-integriteit SHA-512, sleutels uit de preauth-hash); NTLMv2 in SPNEGO; ondertekenen (HMAC-SHA256 / AES-CMAC); versleutelen (AES-128-GCM bij 3.1.1, AES-128-CCM bij 3.0.x) als share of sessie het eist; **share leeg = de hele server** (Jonas 7-12): `/` toont de schijf-shares via srvsvc NetrShareEnum op IPC$, `/<share>/…` werkt in die share | geen Kerberos |
| SFTP | asyncssh (dezelfde bibliotheek als de server `nas-sftp`) | sleutel van de server wordt de eerste keer onthouden; daarna weigert de verbinding een andere (zoals `ssh`) |
| FTP/FTPS | ftplib (standaardbibliotheek) in een thread; MLSD, anders LIST (unix en DOS) | FTPS: vingerafdruk van het certificaat onthouden vóór het wachtwoord gaat; gewoon FTP stuurt het wachtwoord onversleuteld |
| NFS | **eigen** NFSv3-client over TCP (`app/extern/nfs.py`), AUTH_SYS | MOUNT-poort via de portmapper (111), anders dezelfde poort als NFS. Een unprivileged LXC kan niet koppelen: de app praat zelf NFS |

- Verbindingen staan in de setting `extern` (per gebruiker), het wachtwoord en de sleutel
  versleuteld met AES-GCM uit het app-geheim (zoals mail en ntfy). **Geen tabel, geen migratie.**
  Het wachtwoord gaat nooit terug naar de browser.
- Fouten worden vaste codes (`extern_auth`, `extern_unreachable`, `extern_host_key`, …): nooit
  de tekst van de server in een antwoord of log. Bij SMB komen er twee vaste namen bij, in
  `params`: `nt_status` (bv. `STATUS_LOGON_FAILURE`, `STATUS_ACCESS_DENIED`,
  `STATUS_BAD_NETWORK_NAME`) en `step` (`connect`, `negotiate`, `login`, `shares`, `share`).
  De web-app toont ze onder de melding ("SMB-code STATUS_LOGON_FAILURE, bij inloggen"), met een
  tip voor wat je op de server nakijkt.
- Een link om te openen of te downloaden is 10 minuten geldig en hoort bij één pad
  (`POST /api/v1/extern/{id}/link`); het antwoord heeft `Content-Security-Policy: sandbox`.
- Een kleine pool houdt een verbinding 60 s open na gebruik, zodat bladeren snel gaat.

## SMB: shares ophalen en fouten (TrueNAS)

In het formulier staat bij SMB de knop **Shares ophalen** (`POST /api/v1/extern/shares`, met
de gegevens uit het formulier; bij bewerken met het bewaarde wachtwoord). Zoals Dolphin met
`smb://gebruiker@server/`: de server geeft zijn schijf-shares (via IPC$, met dezelfde login), je
kiest er een of *Hele server*. Verborgen shares (`naam$`) staan er niet bij.

| Melding (code) | Stap | Wat het is | Nakijken |
|---|---|---|---|
| De server weigert de login (`extern_auth`, meestal `STATUS_LOGON_FAILURE`) | inloggen | gebruiker of wachtwoord fout | TrueNAS: een lokale gebruiker met *Samba Authentication* aan; het wachtwoord nog eens opnieuw zetten als SMB later is aangezet (TrueNAS bewaart de SMB-hash pas dan); domein leeg laten |
| De server verbreekt de verbinding meteen (`extern_closed`) | kennismaken | *hosts allow* / *hosts deny* van de SMB-dienst: Samba stuurt een negatieve NetBIOS-sessie en sluit, nog voor het inloggen | het IP-adres van het platform toelaten (of de lijst leeg), firewall |
| De server geeft zijn lijst met shares niet (`extern_no_share_list`) | lijst met shares ophalen | IPC$ of srvsvc geweigerd (bv. *hosts allow* op IPC$, of een gebruiker zonder rechten op de lijst) | de naam van de share zelf invullen |
| Deze share bestaat niet (`extern_no_share`, `STATUS_BAD_NETWORK_NAME`) | share openen | tikfout in de naam | Shares ophalen |
| De server weigert dit (`extern_denied`, `STATUS_ACCESS_DENIED`) | share openen | de share weigert deze gebruiker | ACL van de share en de map, *hosts allow* van de share |

Een server die alleen 3.1.1 toelaat (Samba met `server min protocol = SMB3`, wat Samba als
3.1.1 leest; ook een strenge TrueNAS of Windows) werkt sinds 8-12; eerder niet.
Getest tegen een echte Samba met alleen 3.1.1 en versleuteling verplicht
(`api/tests/test_extern_samba.py`, `e2e/test_extern_shares.py`).

## NFS en de "secure"-poort

Een Linux-NFS-server weigert standaard verbindingen van een bronpoort boven 1023. De app probeert
een lage poort, maar draait niet als root. Zet dus op de server `insecure` bij de export
(`/etc/exports`), of bij TrueNAS in de NFS-dienst **Allow non-root mount**. NFS kent geen
wachtwoord: de server vertrouwt het IP-adres van het platform (en de uid/gid uit de verbinding).

## API

Zie de kop van `api/app/routers/extern.py`. Tests: `api/tests/test_extern.py` (alle vier de
soorten tegen de eigen NAS-servers) en `api/tests/test_extern_samba.py` (tegen een echte Samba,
SMB 2.1, 3.0.2 en 3.1.1 met versleuteling, hosts deny, IPC$ geweigerd, shares ophalen via de API;
alleen als `smbd` er is). `e2e/test_extern_shares.py`: het formulier met Shares ophalen en de
foutcode met de tip.

## Niet (nog)

- WebDAV als soort (kan later: dezelfde vorm); S3.
- Office-documenten rechtstreeks op de server openen in OnlyOffice: eerst *Kopiëren naar
  Bestanden*, daar bewerken.
- Delen van een verbinding met andere gebruikers (elke gebruiker maakt zijn eigen).
