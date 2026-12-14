# Overdracht (plugin `overdracht`): de Gokapi-vervanger

Vraag van Jonas (7-12): "volgende dat moet worden omgezet is gokapi / een soort WeTransfer: geen
limiet op filesize, kiezen hoeveel download + log ervan". Zelf gebouwd als plugin (functie,
ingebouwd, standaard **aan**). Migratie 0048 (tabellen `transfer` en `transfer_log`), taak
`app.overdracht:loop`, router `app/routers/overdracht.py`, web `web/src/overdracht/`.

## Wat het doet

- **Versturen** (Bestanden → Overdracht → *Bestanden versturen*): bestanden of een hele map
  uploaden en een link `/o/<token>` delen. Per link: hoeveel keer downloaden (leeg = onbeperkt),
  vervaldatum (1 dag tot 90 dagen of nooit), wachtwoord, bestanden naar de prullenbak na afloop,
  en een melding bij elke download.
- **Geen grens op de bestandsgrootte**: hervatbaar uploaden (tus, zoals in Bestanden), maar
  zonder `MAX_UPLOAD_BYTES`. Alleen je quotum en de schijf tellen.
- **Log**: elke opening, download (telt / hervat), zip, upload en fout wachtwoord, met tijd,
  IP-adres en user-agent. Wissen kan per overdracht.
- **Downloadpagina**: per bestand of alles als zip (telt als één download). Een hervatte
  download (Range verder dan 0) en HEAD tellen niet. Het maximum is atomair: twee tegelijk geven
  nooit één te veel.
- **Directe link** per bestand (de hotlink van Gokapi): alleen zonder wachtwoord, telt als
  download.
- **Ontvangstlink** (*Ontvangstlink maken*, de File Request van Gokapi): iemand zonder account
  stuurt bestanden naar jou, met een maximum aantal bestanden en GB, vervaldatum, wachtwoord en
  bericht. De bestanden komen in Bestanden → Overdrachten → Ontvangen.
- **Bewerken**: titel, bericht, grenzen, vervaldatum, wachtwoord; de teller op 0 zetten zet een
  afgelopen overdracht weer open. Bestanden toevoegen kan in de overdracht of gewoon in de map in
  Bestanden.
- Een beheerder ziet met *Van iedereen tonen* de overdrachten van alle gebruikers.

## Aanvullingen 13-12 (Gokapi en transfer.sh)

Vraag van Jonas (13-12): "heeft media ook alles wat transfer.sh / Gokapi heeft, en bedenk extra
features". Verschillenlijst: `/mnt/project-files/overdracht/verschillen-gokapi-transfersh.md`.
Migratie 0066 (kolommen in `transfer` en `transfer_log`, tabel `transfer_link`).

- **QR-code** van elke link (eigen encoder in de browser, `web/src/overdracht/qrcode.ts`,
  getest tegen python-qrcode): ook de link van een versleutelde overdracht gaat zo nooit naar de
  server.
- **Eind-tot-eind-versleuteling** (`web/src/overdracht/e2e.ts`): AES-256-GCM in de browser, in
  stukken van 1 MiB (iv = 8 willekeurige bytes per bestand + volgnummer; het laatste stuk is
  gemerkt, zodat afknippen opvalt). De sleutel staat alleen in het `#k=`-deel van de link en in
  de browser van de eigenaar (localStorage). Bestanden heten op de server `<willekeur>.e2e`; de
  echte namen staan versleuteld in `e2e_meta`. Geen zip, geen directe link, geen virusscan of
  preview (de server ziet alleen versleutelde bytes). Ontsleutelen gebeurt tijdens het
  downloaden: in Chromium rechtstreeks naar een bestand (showSaveFilePicker), elders in het
  geheugen.
- **Uploaden met curl** (zoals transfer.sh): `curl -u <e-mail>:<app-wachtwoord> -T foto.jpg
  https://<server>/api/v1/overdracht/curl/`, koppen `Max-Downloads`, `Max-Days`, `X-Password`,
  `X-Title`. Antwoord: de link; `X-Url-Delete` haalt hem weer weg (`curl -X DELETE`), met een
  sleutel afgeleid van het servergeheim.
- **Plakken** (Ctrl+V) in het formulier: afbeeldingen, bestanden of tekst (als tekstbestand).
- **Log**: filteren op soort, wissen ouder dan 2/7/14/30 dagen; kolom via (web, directe link,
  curl, SFTP, SMB, FTP, NFS) en welke link per ontvanger.
- **Laatste keuzes onthouden** per browser (aantal downloads, vervaldatum, prullenbak, melding,
  versleutelen).

Extra's (niet in Gokapi):

- **Link per ontvanger** (`transfer_link`): elk een naam en een eigen maximum; het maximum van de
  overdracht telt ook. Beide tellers gaan in dezelfde transactie omhoog.
- **Alleen vanaf deze IP-adressen of netwerken** (`allowed_ips`, CIDR, één per regel).
- **Beschikbaar vanaf** (`available_from`): tot dan geeft de link "nog niet beschikbaar" (stand
  "Wacht").
- **Bandbreedtegrens** per download (`rate_kbps`), ook voor de zip; Range blijft werken.
- **Meldingen**: een dag vóór het verlopen (alleen voor links die langer dan twee dagen lopen) en
  als een overdracht afloopt, naast de bestaande melding bij elke download of upload.

### Via de NAS-protocollen (SFTP, SMB, FTP, NFS)

*Ook via SFTP, SMB, FTP en NFS* in een overdracht maakt een eigen login `o-xxxxxx` met een
wachtwoord van 20 tekens (één keer getoond; argon2 in `nas_secret`, NT-hash voor SMB in
`nas_nt`). Die login ziet alleen de map van de overdracht, als wortel en alleen lezen
(`app/overdracht_nas.py`: `TransferVfs` voor SFTP/FTP, `TransferIdVfs` voor SMB/NFS).

- Elke keer dat de inhoud van een bestand geopend wordt, telt dat als download (zelfde atomaire
  UPDATE als op het web, log met via SFTP/SMB/FTP/NFS en melding). Opnieuw lezen van hetzelfde
  bestand vanaf hetzelfde IP binnen 10 minuten telt niet opnieuw (clients lezen in stukken).
- Vervaldatum, *beschikbaar vanaf*, IP-adressen en het maximum gelden ook. Na het laatste
  toegelaten bestand mag een lopende sessie dat bestand nog afmaken, nieuwe niet.
- SMB: `\\<host>\overdracht` (elke share-naam geeft dezelfde map) met de login. NFS kent geen
  wachtwoord: `mount <host>:/o-xxxxxx` werkt alleen als de overdracht IP-adressen heeft, en
  alleen vanaf die adressen.
- Niet voor ontvangstlinks en niet voor versleutelde overdrachten (422). *Nieuw wachtwoord*
  maakt een nieuwe login; *Uitzetten* wist ze.
- Alleen in het LAN: de NAS-poorten staan niet open naar buiten (docs/nas-protocollen.md).

## Hoe het gebouwd is

De bestanden zijn gewone bestanden in Bestanden (`Overdrachten/<titel> (datum)`), zodat
ontdubbeling, quotum, virusscan, previews en de prullenbak vanzelf meekomen. Een ontvangstlink
uploadt via een gewone uploadlink (tabel `share`, label "Overdracht: …") die alleen de plugin
kent: het token daarvan gaat nooit naar buiten, de pagina gebruikt het token van de overdracht.
De sleutel van de publieke pagina is dezelfde soort als die van `/s/<token>` (12 uur, vervalt
met het wachtwoord), maar hoort bij de overdracht.

Elke minuut zet de taak verlopen of opgebruikte overdrachten dicht; met *bestanden naar de
prullenbak* gaat de map naar de prullenbak (tot die geleegd wordt). Het log blijft tot je de
overdracht verwijdert. Logregels van de toegang maskeren `/o/<token>` en de directe link.

## Gokapi tegenover Overdracht

| Gokapi | Hier |
|---|---|
| Aantal downloads, dagen, onbeperkt | ja (vervaldatum vrij te kiezen) |
| Wachtwoord | ja (argon2, met slot tegen raden) |
| Hotlink | directe link per bestand |
| Delen: kopiëren, mail, QR, deelmenu | kopiëren, mailen, QR, deelmenu van de gsm |
| Map of meerdere bestanden, slepen | ja (submappen blijven) |
| Ontdubbeling | ja (blobs) |
| Bewerken, vervangen, verwijderen | ja; vervangen = in de map in Bestanden |
| Downloaden zonder te tellen | de eigenaar opent de map in Bestanden |
| File Requests (titel, max bestanden/grootte, vervaldatum, notitie) | ontvangstlinks |
| Log (download, upload, ...) | per overdracht, met IP en user-agent |
| Gebruikers, rollen, API-sleutels, OIDC | die van het platform (app-wachtwoorden, SSO) |
| QR-code | ja (in de browser) |
| Eind-tot-eind-versleuteling | ja (13-12) |
| Plakken uit het klembord | ja (13-12) |
| Log opruimen ouder dan x dagen | ja (13-12) |
| Downloadlimiet via SFTP/SMB/FTP/NFS | ja (13-12, eigen login per overdracht) |
| S3 | bewust niet: de bestanden zijn gewone bestanden van het platform (SeaweedFS met kopieën, quotum, virusscan); SeaweedFS spreekt zelf S3 |

transfer.sh: uploaden met curl, Max-Downloads, Max-Days en de verwijder-URL zitten erin (13-12).

## Uit

Plugin uit = geen routes (`/api/v1/overdracht…` 404), geen taak, geen tab; links geven 404. De
bestanden blijven in Bestanden en de tabellen blijven staan; aanzetten brengt alles terug.
