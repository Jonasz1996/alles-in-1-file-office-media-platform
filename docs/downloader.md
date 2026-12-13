# Downloader (plugin `downloader`)

Jonas 13-12: "een downloader plugin waarmee je alles kan downloaden (onder andere torrent die we
al hebben), die we kunnen laten scannen door ClamAV (vinkje aan of niet), en laten downloaden naar
ergens in de cloud of ergens op pc". Vervangt pyLoad (de aparte container kan weg).

Ingebouwd en standaard aan. Uit: geen routes, geen taak, geen menu-item; de tabellen (0060) en
wat er al gedownload is, blijven.

## Wat het kan

- **Links plakken** in Bestanden → Downloader (`/downloader`): één per regel, of gewoon een stuk
  tekst (een mail, een forumbericht): de links worden eruit gehaald, zonder dubbele, hooguit 500
  per keer. Een linklijst (.txt) openen kan ook. Alle links van één keer vormen een **pakket**
  met één bestemming en dezelfde vinkjes (zoals in pyLoad).
- **Bestemming**: een map in Bestanden (de mappenkiezer; ook een gedeelde map met schrijfrecht),
  of **mijn pc**: de server downloadt het en de browser haalt het op als het klaar is (vanzelf als
  de pagina open staat, anders met de knop "Opslaan op pc"). De server houdt die bestanden
  `bewaar_dagen` (standaard 7) dagen bij.
- **http(s)**: hervatten na een pauze, een netwerkfout of een herstart (Range met If-Range op de
  ETag of Last-Modified: veranderde het bestand op de server, dan begint het opnieuw). Kent de
  server Range en is het bestand groter dan 8 MB, dan in **stukken tegelijk** (optie, standaard
  4). De naam komt uit Content-Disposition of uit het adres. Gebruiker en wachtwoord kunnen in
  het adres (`https://naam:wachtwoord@…`).
- **ftp en ftps** (`ftp://naam:wachtwoord@host/pad`, zonder naam anoniem): hervatten met REST
  (kan de server dat niet, dan van voor af aan).
- **Video's van websites**: YouTube, Vimeo, Dailymotion, Twitch, TikTok, Instagram, VRT MAX, … gaan
  via de YouTube-helper (`POST /video`, yt-dlp; vraagt `YOUTUBE=aan`). Ook een gewone link die een
  webpagina blijkt in plaats van een bestand, probeert de downloader daarna als video. Per pakket:
  de video, of alleen het geluid als mp3.
- **Torrents** (magnet-links en adressen op `.torrent`): via Media → Torrents, met de qBittorrent
  van mediabeheer (dezelfde weg als "Zelf toevoegen"). Zoals daar alleen voor een beheerder en
  alleen naar een map in Bestanden; de voortgang komt van de torrent en staat ook op de pagina
  Torrents.
- **ClamAV** (vinkje per pakket, alleen als de plugin virusscan aan staat): elk bestand gaat eerst
  door clamd, vóór het in Bestanden of op de pc komt. Besmet: weggegooid, stand "Besmet" met de
  naam van wat ClamAV vond, en een melding. Groter dan de grens van de virusscan: niet gescand (dat
  staat erbij). Een schone uitslag wordt bewaard zoals bij de gewone virusscan (Bestanden toont
  hem). Torrents gaan buiten dit vinkje om; met de virusscan aan worden ze daarna gewoon in de
  achtergrond nagekeken zoals elk nieuw bestand.
- **Uitpakken** (vinkje, alleen naar Bestanden en met de plugin tools aan): zip, 7z, rar, tar…
  komen uitgepakt in een map naast het archief (de tools van Bestanden, met dezelfde grenzen).
  Van een archief in delen alleen het eerste deel. Archieven met een wachtwoord nog niet.
- Pauzeren, hervatten en opnieuw proberen per download of per pakket; een netwerkfout probeert hij
  vanzelf opnieuw (5 keer, telkens langer wachten). Klaar of mislukt: een melding (belletje, en
  met ntfy of mail ook daar).

## Opties (Beheer → Plugins → Downloader)

| Optie | Standaard | |
|---|---|---|
| Downloads tegelijk | 3 | voor iedereen samen |
| Stukken per download | 4 | 1 = nooit in stukken |
| Snelheidsgrens (KB/s) | 0 | voor alle downloads samen; 0 = geen |
| Grootste download (GB) | 0 | 0 = geen grens |
| Bestanden voor de pc bewaren (dagen) | 7 | |
| Ook adressen in het eigen netwerk | uit | uit: niets van 192.168.…, localhost, … (ook niet na een doorverwijzing; ook in de YouTube-helper) |

## Hoe het werkt

- `app/downloader/links.py`: links vinden en hun soort (http, ftp, video, torrent).
- `app/downloader/fetch.py`: het downloaden zelf. Per link een werkmap `downloader/werk/<id>/` met
  `plan.json` en een bestand per stuk; aan het einde één bestand in `out/`.
- `app/downloader/service.py`: de wachtrij (taak `loop`, op één node tegelijk via app.singleton).
  Bij het begin gaat wat nog "bezig" stond terug in de wachtrij (de stukken blijven: hervatten).
  Pauzeren en weghalen gebeuren in de database; de wachtrij ziet het binnen een seconde. Klaar:
  ClamAV, dan `place_file` (rechten, quotum en versies zoals een upload) of de map `downloader/pc/`.
  Elke 10 minuten opruimen: pc-bestanden na de bewaartijd, pakketten die al 30 dagen klaar zijn,
  werkmappen zonder download.
- `app/routers/downloader.py`: de API (zie de docstring). Het bestand voor de pc gaat via een
  kortlevende link met een eigen soort token, zoals de downloadlink van Bestanden.
- De eigen map `downloader` staat in `data_dirs` (Platform bijwerken zet hem klaar met eigenaar
  10001). In het cluster ligt hij op de gedeelde datamap, zodat een andere node kan hervatten.

## Uitrol

- Migratie 0060 (twee nieuwe tabellen).
- Video's: de YouTube-helper opnieuw bouwen (nieuw eindpunt `/video`).
- Niets nieuws te openen in de firewall: de server haalt zelf op (uitgaand).

## Wat (nog) niet (pyLoad wel)

- Accounts bij filehosters (premium), captcha's, Click'n'Load en DLC-containers.
- Archieven met een wachtwoord uitpakken.
- Een planning (alleen 's nachts downloaden).
