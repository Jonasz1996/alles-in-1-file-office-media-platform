# Printserver (plugin `printserver`)

Stand: 13-12-2026, thread "Printserver-plugin bouwen". Vraag van Jonas: een printserver als plugin,
met alle bekende, veelgebruikte protocollen, een keuze uit drivers en deelopties per printer.

## De keuze: CUPS voor de drivers, de rest eigen code

Een printerdriver is het werk van tientallen jaren: PDF omzetten naar PostScript, PCL of het
rasterformaat van één bepaald model, met de juiste papierladen, kleurprofielen en dubbelzijdig.
Dat zelf bouwen kost maanden en zou slechter werken dan wat er al is. Daarom draait **CUPS 2.4
met cups-filters** als ruggengraat voor de drivers, in een **eigen container**
(`infra/printserver`). De container brengt ruim 18.000 PPD's mee (Gutenprint, HPLIP, Foomatic/
OpenPrinting, brlaser, splix, foo2zjs, Epson ESC/P-R, Brother P-touch, Ricoh, Kyocera, Samsung,
Canon...) en maakt zelf een driver voor printers die IPP Everywhere of AirPrint spreken.

CUPS luistert **alleen op een Unix-socket** in een gedeelde map; geen netwerkpoort, geen
webinterface, geen eigen aankondiging, geen eigen gebruikers. Alles wat toestellen zien, is eigen
code in het API-proces van het platform:

| Deel | Waar | Wat |
|---|---|---|
| IPP en IPPS | `app/printserver/front.py` | de voordeur op poort 631 (http en TLS op dezelfde poort), login, rechten, de eigenaar van de opdracht, alleen de bewerkingen die een toestel nodig heeft |
| IPP-codering | `app/printserver/ipp.py` | lezen en schrijven zonder verlies (RFC 8010) |
| LPD en raw | `app/printserver/lpd.py` | LPD/LPR (RFC 1179) op 515, raw ("JetDirect") op 9100-9109, één poort per printer |
| SMB | `app/printserver/smbprint.py` + `app/nas/smb.py` | print-shares in de eigen SMB2-server van `nas-smb` (haak `smb_printer`) |
| Aankondigen | `infra/printserver/mdns.py` | eigen mDNS/DNS-SD (alleen de standaardbibliotheek, geen avahi): AirPrint, Mopria, IPP Everywhere; zoekt ook printers in het netwerk |
| Beheer | `app/routers/printserver.py`, `app/printserver/config.py` | printers, drivers, rechten (setting `printserver`, geen migratie) |
| CUPS bijsturen | `app/printserver/serve.py`, `app/printserver/cups.py` | de wachtrijen in CUPS gelijk houden met Beheer |
| Web | `web/src/printers/` | pagina **Printers** (Tools → Netwerk & systemen), rechtsklik **Afdrukken…** in Bestanden |

Het platform is de bron: CUPS krijgt zijn wachtrijen uit de setting. Na een failover naar een node
waar CUPS nog niets weet, zet de taak ze er binnen enkele seconden opnieuw in.

## Protocollen en poorten

| Protocol | Poort | Voor | Login |
|---|---|---|---|
| IPP (http) en IPPS (TLS) | 631/tcp (optie `ipp_port`) | Windows, macOS, iPhone/iPad, Android, Linux, ChromeOS | Basic-auth: e-mailadres of naam, wachtwoord of app-wachtwoord |
| AirPrint, Mopria, IPP Everywhere | 5353/udp (mDNS, de container) | printers vanzelf zien op telefoons en Macs | zoals IPP |
| LPD/LPR | 515/tcp (optie `lpd_port`) | oudere toestellen, Windows "LPR-poort", scanners | geen: per IP |
| raw (JetDirect) | 9100-9109/tcp, per printer | Windows "Standaard TCP/IP-poort", toestellen die alleen naar 9100 sturen | geen: per IP |
| SMB | 445/tcp (plugin `nas-smb`) | `smb://server/<printer>` (macOS, Linux), Windows met een lokale poort `\\server\<printer>` | NTLM zoals de NAS |

IPPS gebruikt het certificaat van het platform (`tls_dir`), anders een eigen certificaat in de
map van de plugin (DATA_ROOT/printserver). Het adres van een printer is `ipp://<server>:631/printers/<naam>`
(ook `/ipp/print/<naam>`).

## Drivers

Per printer, in het formulier van Beheer:

- **Zonder driver (IPP Everywhere/AirPrint)**: de standaard voor printers van na ±2015. CUPS vraagt
  de printer zijn eigenschappen en maakt er zelf de driver mee. Alleen met een `ipp://`- of
  `ipps://`-adres. Antwoordt de printer niet (uit, geen IPP), dan meldt Beheer dat en probeert de
  taak het elke minuut opnieuw.
- **Uit de lijst**: zoeken op merk of model in de PPD's van de container.
- **Eigen PPD**: een .ppd (of .ppd.gz) van de fabrikant uploaden, hoogstens 4 MB; bewaard in
  de map van de plugin (`plugins.state_dir`: DATA_ROOT/printserver/ppd) op zijn sha256.
- **Algemeen PostScript** en **algemeen PCL**: voor oudere laserprinters.
- **Raw**: niets omzetten; het toestel stuurt al het juiste formaat (bv. een Windows-pc met de
  driver van de fabrikant).

## Het adres van de printer

`ipp://` en `ipps://` (aanbevolen), `http(s)://`, `socket://IP:9100`, `lpd://IP/wachtrij` en
`smb://` (een printer die een Windows-pc deelt). **Zoeken in het netwerk** vindt IPP-printers via
mDNS en vult het adres en "zonder driver" in; **Controleren** vraagt een adres zijn merk, model en
mogelijkheden. Geef printers een vast IP in de DHCP-server.

Niet: USB-printers (de container draait in een LXC zonder USB) en `dnssd://`-adressen (dat vraagt
avahi in de container; gebruik het IP).

## Delen per printer

- **Protocollen**: IPP/AirPrint (standaard aan), **Aankondigen in het netwerk** (Bonjour/mDNS),
  LPD, een raw-poort (9100-9109) en SMB. Elke printer is ook de naam van zijn LPD-wachtrij en
  SMB-share.
- **Wie mag printen**: *iedereen in het LAN* (zonder login), *iedereen met een account* (geen
  gasten) of *gekozen gebruikers en groepen*. Beheerders mogen altijd. Lezen (staat, papier,
  inkt) mag iedereen die de poort bereikt.
- **Standaardinstellingen**: papier (A4, Letter, A5, A3, Legal), enkel- of dubbelzijdig, kleur.
- **Standaardprinter**: wat toestellen voorstellen en wat Afdrukken in Bestanden eerst kiest.

### Toestellen zonder login

LPD en raw kennen geen login, en de IPP-driver van Windows vraagt geen wachtwoord (hij geeft het
op na een 401). De plugin-optie **Toestellen zonder login** koppelt een IP of subnet aan een
gebruiker: `192.168.10.20 jo@voorbeeld.be; 192.168.10.0/24 an@voorbeeld.be` (de smalste regel
wint). Dat toestel print dan als die gebruiker, met diens rechten. Voor een printer met toegang
*iedereen in het LAN* is het niet nodig; zulke opdrachten staan op naam van `anoniem@<IP>`.

Mislukte aanmeldingen tellen per IP mee in de teller van WebDAV en de NAS (dezelfde blokkering).

## Verbinden

De pagina **Printers** toont per printer de adressen en de stappen; kort:

- **iPhone, iPad, Mac**: de printer staat er vanzelf (AirPrint). Mac zonder Bonjour:
  Systeeminstellingen → Printers → + → IP, protocol IPP, wachtrij `printers/<naam>`.
- **Android**: Instellingen → Verbonden apparaten → Afdrukken → Standaard afdrukservice (of de app
  Mopria): de printer verschijnt vanzelf.
- **Windows 10/11**: Printer toevoegen → "staat niet in de lijst" → "gedeelde printer selecteren
  op naam" → `http://<server>:631/printers/<naam>`. Geen wachtwoordvraag: zet het IP van de pc in
  *Toestellen zonder login*, of geef de printer toegang *iedereen in het LAN*.
  Via SMB: lokale printer → nieuwe poort *Local Port* `\\<server>\<naam>` → de driver van de
  fabrikant op de pc (de server stuurt dan door zonder omzetten; kies driver *raw* of laat CUPS
  het formaat herkennen). `\\<server>\<naam>` direct openen (Point-and-Print) werkt niet: daarvoor
  is de spoolss-RPC van Windows nodig, die de eigen SMB-server niet heeft.
- **Linux**: de printer staat er vanzelf (cups-browsed), of
  `lpadmin -p <naam> -E -v ipp://<server>:631/printers/<naam> -m everywhere`.
- **Vanuit het platform**: Bestanden → rechtsklik op een PDF, afbeelding of tekstbestand →
  **Afdrukken…** (printer, aantal, pagina's, papier, dubbelzijdig, kleur).

## Opdrachten

Iedereen ziet zijn eigen opdrachten (bezig en afgewerkt) op de pagina Printers en kan ze annuleren;
een beheerder ziet en annuleert die van iedereen. CUPS bewaart afgewerkte opdrachten een dag
(`PreserveJobHistory 1d`), de documenten zelf niet (`PreserveJobFiles No`). Een testpagina per
printer staat in Beheer.

## Installeren

### Single

In `/opt/platform/.env`: `PRINTSERVER=aan`, dan `install.sh` opnieuw (of `docker compose ... up -d`
met `compose.printserver.yaml`). Daarna Beheer → Plugins → **Printserver** aanzetten.
`compose.printserver.yaml` publiceert 631 (`IPP_PORT`), 515 (`LPD_PORT`) en 9100-9109, en deelt
het volume `printserver-run` (de socket van CUPS) met de app. De container draait met
`network_mode: host` voor mDNS (multicast); CUPS zelf luistert alleen op de socket.

### Cluster (ClusterForge)

Het template `media-platform` bouwt de container mee als de parameter **Printserver** aan staat,
start hem alleen op de node met de VIP (zoals de app) en zet de poorten 631, 515 en 9100-9109
alleen open vanuit het LAN, met de parameter **Printerpoorten alleen vanaf** (zoals *NAS-poorten
alleen vanaf*). Vul bij de plugin het **Extern adres** in (de VIP): dat adres gaat in AirPrint en
in de printer-URI's. Opdrachten die bij een failover nog in de wachtrij stonden, gaan verloren
(de spool is per node); de printers zelf komen vanzelf terug.

## Wat bewust niet

- Geen Point-and-Print voor Windows (spoolss-RPC, drivers uitdelen): IPP of een lokale poort werkt
  zonder.
- Geen USB, geen fax, geen webinterface van CUPS, geen printerbeheer over IPP (CUPS-Add-Modify-
  Printer en dergelijke weigert de voordeur: printers beheer je in de web-app).
- Geen quota of kostenplaatsen per gebruiker (kan later uit de opdrachtgeschiedenis).
- Niet naar internet: de poorten alleen in het LAN; Nginx Proxy Manager stuurt ze niet door.

## Testen

`api/tests/test_printserver.py` (een nep-CUPS op een Unix-socket): IPP heen en terug zonder
verlies, rechten en toestellen zonder login, wachtrijen naar CUPS, zonder driver, de voordeur
(IPP, IPPS, iconen), LPD en raw, printen uit Bestanden en opdrachten, SMB. De container zelf is
met de hand getest (PDF naar PostScript, raw ongewijzigd, 18.084 PPD's in 1,9 s, mDNS-antwoorden
en zoeken).
