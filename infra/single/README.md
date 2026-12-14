# Eerste versie op één node

Zonder cluster, zonder SSH en zonder Ansible: alles gebeurt in de console van één
Debian- of Ubuntu-container. Het platform draait daarin als één Docker-container
(API en web-app samen, database en bestanden in `/tank/platform`). Het cluster van 3 nodes
(`infra/ansible`) komt later; de data gaat dan mee.

## Container in Proxmox

- Debian 13-template, **Unprivileged** aan
- Zonder optionele onderdelen (`OFFICE=uit ANALYSE=uit`): minimum 2 cores, 2 GB RAM (het bouwen
  bij de eerste installatie), rootdisk 10 GB + je bestanden; aanbevolen 4 cores, 4 GB, 20 GB +
  je bestanden. Met alles (office, mediaworker, gezichten): minimum 2 cores, 4 GB, 30 GB;
  aanbevolen 4 cores, 8 GB, 50 GB + je bestanden. Swap 0. Gemeten in rust: ±400 MB RAM en 2,5 GB
  schijf zonder optionele onderdelen (zie de vereisten in `docs/install.nl.md`).
- Mount point `/tank` van 700 GB op je ZFS-opslag (optioneel; zonder komt de data op de rootdisk,
  in `/opt/platform/data/platform`: lees dan dat pad waar hieronder `/tank/platform` staat. Het
  script zet de map als `DATA_ROOT` in `/opt/platform/.env`)
- Options → Features: **nesting** en **keyctl** aan
- Vast IP

## Installeren

Open in Proxmox de **Console** van de container, log in als root en plak:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
```

Het script installeert Docker, bouwt het platform en start het op poort 80, met office
(OnlyOffice Docs, zie Office hieronder) als tweede container ernaast en de mediaworker (ffmpeg,
zie Media hieronder) als derde. Open daarna
`http://<ip-van-de-container>` in je browser: bij het eerste bezoek maak je het
beheerdersaccount aan met de eenmalige setup-code die het script aan het eind toont (ook in
`docker compose logs platform`) en zet je meteen 2FA aan (verplicht; houd een authenticator-app zoals
Aegis of Google Authenticator bij de hand). Doe dat voordat je de poort in je router
openzet, anders kan iemand anders je voor zijn.

Een andere poort kiezen kan bij de eerste installatie met `curl … | PORT=8080 bash` (het
commando hierboven, met `PORT=8080` vóór `bash`), of later in `/opt/platform/.env` (daarna het
script opnieuw draaien).

## Bijwerken naar 0.8.1 (gezichten en zoeken op beeld)

Versie 0.8.1 maakt fase 6 af met twee dingen die op deze server zelf rekenen, zonder internet:

- **gezichten**: het platform vindt gezichten op je foto's en stelt voor wie het is ("Is dit
  Eva?"). Niets wordt vanzelf bevestigd;
- **zoeken op beeld**: je vindt foto's op wat erop staat ("hond op het strand"), of vanuit een
  eigen foto met **Meer zoals deze**.

0.8.1 staat net als 0.8.0 op de branch `claude/stappenplan-uitwerken-lu4uv3`, niet op `main`. Je
werkt dus bij met hetzelfde commando als bij 0.8.0 (de uitleg over het adres en `PLATFORM_BRANCH`
staat daar, hieronder):

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

Wat er bij het bijwerken van 0.8.0 naar 0.8.1 gebeurt (draai je nog 0.7.1 of ouder, dan komt wat
0.8.0 bracht in dezelfde run erbij; zie "Bijwerken naar 0.8.0" hieronder):

- **de analyse gaat aan.** In `/opt/platform/.env` komen `ANALYSE=aan`, één keer een eigen
  sleutel `ANALYSE_WORKER_KEY`, `MODELLEN_ROOT=/opt/platform/modellen`,
  `SLEUTELS_ROOT=/opt/platform/sleutels/gezichten` en `BEELD=aan`. Een regel die er al staat,
  blijft zoals hij is;
- het haalt de twee modellen voor gezichten op (±39 MB, met hun sha256 nagekeken) en zet hun
  licenties ernaast. Is er minder dan 105 MB vrij in `/tank/platform`, dan zegt het
  `Let op: weinig ruimte in … voor de gezichten …` en gaat het gewoon door;
- het maakt de gewone reservekopie van de database, bouwt het nieuwe platform en start het. Kwam
  je van 0.8.0 van `59e0250`, dan krijgt de database bij de start migratie 0011 en 0012
  (seconden; de tabellen voor gezichten en zoeken op beeld);
- daarna haalt het **één keer** de bron van het model voor zoeken op beeld op (SigLIP 2 van
  Google, ±1,55 GB, met de sha256 nagekeken). Het zet die om in een aparte container zonder
  netwerk (`analyse-omzetten`) en gooit de bron weg. Het model zelf is ±400 MB, in
  `/opt/platform/modellen/siglip2-b32-256`. Daarvoor moet er ±2,5 GB vrij zijn in `/opt/platform`
  en 1 GB in `/tank/platform`. Een volgende run haalt niets meer op: staat het model er met de
  juiste sha256, dan doet het script niets. Alleen na een mislukte omzetting probeert het opnieuw;
- het start de container `platform-analyse-1`: zonder netwerk, alleen-lezen, met hooguit 3 GB
  geheugen en 1 core;
- lukt een download, de omzetting of de start niet, dan zegt het script `Let op: …` en werkt het
  platform gewoon verder. De volgende run probeert het opnieuw;
- de eindtekst zegt `Gezichten (de container analyse): aan; elke gebruiker zet het zelf aan
  (Account → Foto's).` en `Zoeken op beeld: het model staat klaar; elke gebruiker zet het zelf
  aan.`, elk met het commando om het uit te zetten.

**Daarna staat het voor elke gebruiker nog uit.** Niemand ziet iets nieuws tot hij het zelf aanzet
bij Account → Foto's: **Gezichten herkennen in mijn foto's** (eerst komt een tekst over wat dat
betekent) en **Zoeken op beeld**. De container rekent dan op de achtergrond alleen de foto's van
die gebruiker. Op `/beheer` → **Zoeken en foto's** (Alt+9) staan de stand en de knoppen: bij
Gezichten **Gezichtsherkenning toestaan**, bij Zoeken op beeld **Zet uit voor iedereen**,
**Beeldindex wissen** en **Opnieuw berekenen**. Gebruik je het platform voor anderen dan je
gezin, lees dan eerst `docs/runbooks/gezichten.md`, "De wet (AVG)".

**Liever niet.** Zonder de analyse: `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3
ANALYSE=uit bash`. Dan komt `ANALYSE=uit` in `.env`, en ook een volgende run zonder `ANALYSE`
laat hem uit: geen download, geen container, en verder doet het script wat 0.8.0 deed. Alleen
zoeken op beeld niet (geen download van 1,55 GB): `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3
BEELD=uit bash`. Ook dat blijft in `.env` staan; een model dat er al is, blijft staan. Meer over
de container, elke melding en wat er in welke map staat: "Gezichten en zoeken op beeld: de
container analyse" hieronder, en `docs/runbooks/analyse.md`.

**Terug naar 0.8.0** kan ook met de analyse aan: zie hieronder, bij 0.8.0.

## Bijwerken naar 0.8.0 (zoeken en foto's)

Versie 0.8.0 is de kern van fase 6: zoeken in de inhoud van documenten, ook van scans met OCR
(tekstherkenning: het platform haalt de letters uit een plaatje), plaatsnamen en een kaart,
dubbele bestanden, personen die je zelf aanwijst, herinneringen en slimme albums. Gezichten
vanzelf herkennen en zoeken op wat er op een foto staat, kwamen met 0.8.1 (hierboven). 0.8.0 en
0.8.1 staan niet op `main`, maar op de branch `claude/stappenplan-uitwerken-lu4uv3`. Tot ze op
`main` staan, werk je zo bij (en geldt dit ook voor elk ander commando hieronder met
`curl … | bash`):

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

Het adres kiest het script en `PLATFORM_BRANCH` de code die het ophaalt; laat geen van beide
weg. Zonder `PLATFORM_BRANCH` haalt het script `main` op, en daar staat nog niets; draai het dan
gewoon opnieuw met `PLATFORM_BRANCH`. De eindtekst van het script noemt de commando's met het
adres en `PLATFORM_BRANCH` van de branch waarmee je het draaide; die kun je zo overnemen. Het
tabblad **Office** op `/beheer` noemt altijd de commando's van `main`: zet daar zolang hetzelfde
adres en `PLATFORM_BRANCH=…` in. Een instelling erbij gaat net zo:
`… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 OFFICE=uit bash`.

Wat er bij het bijwerken van 0.7.1 naar 0.8.0 gebeurt, in deze volgorde (draai je nog 0.7.0 of
ouder, kijk dan ook bij "Van 0.7.0 of 0.6.0" hieronder):

- `PLAATSEN=aan` komt in `/opt/platform/.env`, als hij er nog niet staat. Dan haalt het script
  twee bronnen op naar `/tank/platform/geo` (±16 MB: de landen van Natural Earth en de plaatsen
  van GeoNames, elk met een vaste sha256). De app maakt er bij de start `places.sqlite` van
  (±1 minuut). Lukt het ophalen niet, dan zegt het script `Plaatsnamen: niet geladen` en gaat het
  gewoon door; de volgende run probeert het opnieuw. Liever zonder plaatsnamen:
  `… | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLAATSEN=uit bash`;
- het laat open documenten opslaan en maakt dan een **reservekopie** van de database, terwijl de
  oude app nog draait: `/tank/platform/backup/platform-0009-<tijd>.db`, zonder `/tank`
  `/opt/platform/data/platform/backup/platform-0009-<tijd>.db` (rechten 600). Lukt die
  niet, dan stopt het script daar: er is dan nog niets veranderd, en de app draait zoals hij
  draaide;
- het bouwt het nieuwe platform en start het; de database krijgt bij de start migratie 0010 tot en
  met 0012 (seconden; 0011 en 0012 zijn de tabellen voor gezichten en zoeken op beeld van 0.8.1,
  hierboven). Zoeken op naam werkt meteen. De inhoud van documenten, de plekken en de hashes van
  foto's komen op de achtergrond (voor 20.000 documenten en 55.000 foto's ±15–20 minuten werk
  voor één core, geschat); de stand staat op `/beheer` → **Zoeken en foto's**. Gescande pagina's
  in PDF's leest OCR daarna ook op de achtergrond, na de tekst; dat gaat langzamer (zie
  `docs/runbooks/zoeken.md`) en kan op dezelfde tab uit (**OCR uitzetten**);
- de eindtekst zegt dat, met de stand van de plaatsnamen en waar de reservekopie staat.

Daarna, op `/beheer` → **Zoeken en foto's** (Alt+9): de zoekmachine (`FTS5 (snel)`, of
`LIKE (langzamer)` tijdens een herbouw), hoeveel bestanden al gelezen zijn, wat mislukte, en de
knoppen **Index herbouwen**, **Mislukte opnieuw** en **Achtergrondwerk pauzeren**. Hoe snel zoeken
op jouw machine is, meet `dc exec -T platform python -m app.cli bench --los` (een paar minuten,
±1,1 GB tijdelijk in `/tank/platform/cache`); de uitkomst staat daarna op dezelfde tab, bij
**Zoekbench**.

Per schemaversie blijft de nieuwste kopie staan; de kopie van 0.7.1 (`platform-0009-…`) gaat dus
nooit weg door een volgende update. De kopie heeft geen gezichten en geen beeld (die rekent de app
na het terugzetten opnieuw), maar verder de hele database: bewaar hem net zo afgeschermd als de
`.env`. Hoe je hem terugzet, de index herbouwt en zoeken meet: `docs/runbooks/zoeken.md`.

**Terug naar 0.8.1 van `ae163ac`.** Werkt 0.8.2 niet goed, ga dan eerst hierheen terug: alles
van 0.8.1 blijft, ook met de analyse aan. Het zijn deze commando's, in deze volgorde en met de
volledige commit van 0.8.1 (`dc` uit Handige commando's hieronder; de uitleg per stap staat in
`docs/runbooks/zoeken.md`, "Terug naar 0.8.1 van `ae163ac`"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e 'ae163ac69470343de7bc8d876db1a48e7da9331e^{commit}' && echo "goed: 0.8.1 is er"
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/ae163ac69470343de7bc8d876db1a48e7da9331e/infra/single/install.sh -o /root/platform-install-0.8.1.sh && echo "goed: het script is er"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0012
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=ae163ac69470343de7bc8d876db1a48e7da9331e bash < /root/platform-install-0.8.1.sh
```

Zeggen de tweede en de derde regel niet allebei "goed", stop dan. `db-backup` maakt eerst een
verse kopie (`platform-0066-<tijd>.db`). `db-downgrade` noemt wat er weggaat (de opmerkingen, de passkeys, agenda's en adresboeken, de pagina Torrents, live tv, alle sportactiviteiten, de keuze voor
kopieën per bibliotheek, het logboek van de account-resets en de gevolgde films en series van
0.8.3; 0013 en 0014 doen op SQLite niets) en vraagt om "ja". Eindigt het met `De WAL is
niet leeg` (exitcode 3), draai dan `dc run --rm --no-deps platform python -m app.cli db-checkpoint`
tot het `De WAL is leeg.` zegt. Weer vooruit: het commando van de branch hieronder, zonder
`PLATFORM_SRC_REF`.

**Terug naar 0.8.0 van `59e0250`.** Werkt 0.8.1 niet goed, ga dan eerst hierheen terug en niet
naar 0.7.1: alles van 0.8.0 blijft. Dat gaat ook met de analyse aan. Het zijn deze commando's, in
deze volgorde en met de volledige commit van 0.8.0 (`dc` uit Handige commando's hieronder; de
uitleg per stap staat in `docs/runbooks/zoeken.md`, "Terug naar 0.8.0 van `59e0250`"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '59e0250ba63d31c41b92f7ec8430446810db8a74^{commit}' && echo "goed: 0.8.0 is er"
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/59e0250ba63d31c41b92f7ec8430446810db8a74/infra/single/install.sh -o /root/platform-install-0.8.0.sh && echo "goed: het script is er"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0010
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=59e0250ba63d31c41b92f7ec8430446810db8a74 bash < /root/platform-install-0.8.0.sh
```

Zeggen de tweede en de derde regel niet allebei "goed", stop dan. `db-backup` maakt eerst een
verse kopie (`platform-0066-<tijd>.db`). `db-downgrade` noemt wat er weggaat (de opmerkingen, de passkeys, agenda's en adresboeken, de pagina Torrents, de app-wachtwoorden, live tv, Sport, wat 0.8.3 bijbracht,
de beeldindex, de gezichten en wie welk bestand uploadde; stond de analyse nooit aan, dan alleen dat laatste) en
vraagt om "ja". Eindigt het met `De WAL is niet leeg` (exitcode 3), draai dan
`dc run --rm --no-deps platform python -m app.cli db-checkpoint` tot het `De WAL is leeg.` zegt.
Weer vooruit: het commando van de branch hieronder, zonder `PLATFORM_SRC_REF`.

Wat er van 0.8.1 overblijft. Het script van 0.8.0 kent de analyse niet: het haalt de container
`platform-analyse-1` weg wanneer het platform start. De regels `ANALYSE`, `ANALYSE_WORKER_KEY`,
`MODELLEN_ROOT`, `SLEUTELS_ROOT` en `BEELD` blijven in `.env` staan, en de mappen
`/opt/platform/modellen` en `/opt/platform/sleutels/gezichten` ook; 0.8.0 doet er niets mee. Wil
je de sleutels kwijt, gooi dan die map weg (wat dat betekent: `docs/runbooks/gezichten.md`). Weer
vooruit naar 0.8.1: de modellen worden niet opnieuw gehaald, want ze staan er al met de juiste
sha256. Zoeken op beeld staat daarna voor iedereen weer uit, en de gevonden gezichten zijn weg
(personen die je zelf benoemde of bevestigde, blijven). Wie gezichten aan had, krijgt een nieuwe
scan.

**Terug naar 0.7.1.** Alleen als 0.8.0 niet goed werkt. Het zijn deze commando's, in deze
volgorde en met de volledige commit van 0.7.1 (`dc` uit Handige commando's hieronder; de uitleg
per stap staat in `docs/runbooks/zoeken.md`, "Terug naar 0.7.1"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1^{commit}' && echo "goed: 0.7.1 is er"
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1/infra/single/install.sh -o /root/platform-install-0.7.1.sh && echo "goed: het script is er"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-backup
dc run --rm --no-deps platform python -m app.cli db-downgrade 0009
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=80d5bb8ce9cd937534f06a5bc5e4f54ec8509ad1 bash < /root/platform-install-0.7.1.sh
```

Zeggen de tweede en de derde regel niet allebei "goed", stop dan: de rest pas als de commit en het
script er zijn. Het script komt van de commit van 0.7.1 zelf, niet van de branch: zo draait het
oude script met het oude image. `db-backup` maakt eerst een verse kopie van de database zoals hij
nu is (`platform-0066-<tijd>.db`). `db-downgrade` noemt wat er weggaat (de opmerkingen, de passkeys, agenda's en adresboeken, de pagina Torrents, de app-wachtwoorden, live tv, Sport, wat 0.8.3 bijbracht, de beeldindex, de
gezichten, wie welk bestand uploadde, de zoekindex, de plekken van foto's, de hashes voor
duplicaten, de personen die je met de hand benoemde en de regels van slimme albums) en vraagt om
"ja"; bestanden, delingen en albums blijven. Lukt de downgrade niet,
zet dan die verse kopie terug en blijf op 0.8.0 (`docs/runbooks/zoeken.md`). Weer vooruit: het
commando van de branch, zonder `PLATFORM_SRC_REF`:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 bash
```

## Van 0.7.0 of 0.6.0: delen, foto's en media (0.7.1 en 0.7.0)

Draai je nog 0.7.0 of 0.6.0, dan komt wat 0.7.1 en 0.7.0 brachten in dezelfde run erbij, met het
commando hierboven bij 0.8.0.

Wat er bij het bijwerken van 0.7.0 naar 0.7.1 gebeurt:

- het script laat open documenten opslaan, bouwt het nieuwe platform en start het; de database
  krijgt bij de start twee indexen (migratie 0009); `.env`, office en media blijven zoals ze waren;
- **delen**: kiezen deelt niet meer meteen. Je kiest eerst wie, dan de rechten ("Kan bekijken" of
  "Kan bewerken"), en pas **Delen** deelt; sluiten met iemand op de lijst vraagt eerst;
- **foto's**: elke foto krijgt een thumbnail, ook HEIC, RAW, TIFF, PSD en JPEG 2000 (of telt op
  `/beheer` als "zonder preview"); eerst de thumbnails, dan de grote versies, en wat iemand
  bekijkt gaat voor. `/beheer` → **Taken** heeft een statusregel **Foto's en video's** met
  **Alles nalopen** (ook `dc exec -T platform python -m app.cli previews-recheck`);
- terug naar 0.7.0: het schema eerst naar 0008, met de app gestopt (`docs/fotos-indexeren.md`,
  "Database: migratie 0009").

Wat er bij het bijwerken van 0.6.0 naar 0.7.0 gebeurt (van 0.6.0 komt 0.8.0 in dezelfde run):

- het script laat open documenten opslaan, bouwt het nieuwe platform en start het; de database
  gaat bij de start vanzelf naar het nieuwe schema;
- **media staat daarna aan**: `MEDIA_SANDBOX=aan`, `MAX_UPLOAD_BYTES` (50 GB) en
  `MEDIA_WORKER_KEY` komen in `/opt/platform/.env` (rechten 600), de mappen
  `/tank/platform/media` en `/tank/platform/import` komen erbij, en de mediaworker start als
  container `platform-media-1` na de app, uit hetzelfde image (er wordt niets extra
  opgehaald). De eindtekst zegt `Media: aan (afgeschermd).`, of waarom niet; lukt iets met media
  niet, dan stopt het script niet en werkt de rest door;
- **media doet niets met je bestanden** tot je het zelf gebruikt: geen bibliotheek, geen import,
  geen sleutel van TMDB, en MusicBrainz staat uit;
- daarna staan **Media** en **Muziek** in het menu, en `/beheer` heeft het tabblad **Media**
  (Alt+8). Een map wordt een bibliotheek met **Als bibliotheek gebruiken**; een bestaande
  verzameling komt binnen met de import (zie Media hieronder). Voorbeeldbeelden van video's maakt
  nu de mediaworker;
- office blijft zoals het was (aan of uit), net als inloggen, 2FA, je bestanden en hun versies.
  Liever zonder media: `/beheer` → Media → Instellingen → **Media aan** uitvinken. Terug naar
  0.6.0: zie Media hieronder ("Terug naar 0.6.0");
- daarna één keer op de LXC: de status, de meting, de belastingtest en een film op telefoon en
  laptop (de lijst in `docs/fase-5/README.md`, "Op de LXC"; de commando's in
  `docs/runbooks/media.md`).

## Van 0.5.0: office komt erbij (0.6.0)

Draai je nog 0.5.0 (fase 3), dan komt office in dezelfde run erbij, met het commando hierboven.

Kijk vóór het bijwerken één keer of Docker in de container office aankan (één commando, in
`docs/runbooks/office.md`, "Vóór het bijwerken naar 0.6.0").

Wat er bij het bijwerken van 0.5.0 naar 0.6.0 gebeurt:

- het script laat open werk opslaan (in 0.5.0 is er nog niets), bouwt het nieuwe platform en
  start het; de database gaat bij de start vanzelf naar het nieuwe schema;
- **office staat daarna aan**: `OFFICE=aan` en twee nieuwe geheimen komen in
  `/opt/platform/.env` (rechten 600), het image van OnlyOffice wordt opgehaald (±1 GB, eerst van
  Docker Hub, anders van `mirror.gcr.io`; het script wil 8 GB vrij) en start als tweede
  container. Liever niet: zet `OFFICE=uit` ervoor; het platform werkt dan precies als 0.5.0,
  en weer aan kan later met `OFFICE=aan`;
- na 2 à 3 minuten (de fonts van OnlyOffice; zolang zegt `/beheer` "Start op…") kun je
  bewerken: **Bewerken** bij docx, xlsx en pptx, **Nieuw** → Document, Werkblad of Presentatie,
  PDF-voorbeelden met opmaak, **Downloaden als PDF**, en het tabblad **Office** op `/beheer`;
- bestaande kantoordocumenten tot 20 MB krijgen op de achtergrond een PDF-voorbeeld, één voor
  één; OnlyOffice is dan een tijd druk (een groter document krijgt het als iemand erom vraagt);
- inloggen, 2FA, je bestanden en hun versies blijven gelijk. Terug naar 0.5.0: liever office uit;
  anders de stappen in het runbook ("De app terugrollen").

## Van buiten bereikbaar maken (HTTPS)

1. Laat je domein (bijv. `app.voorbeeld.nl`) met een A-record naar je publieke IP-adres
   wijzen en stuur in je router poort **80 en 443** door naar de container: publiek 80
   naar `PORT` en publiek 443 naar `HTTPS_PORT` van de container (standaard ook 80 en 443;
   zie `/opt/platform/.env`). Het installatiescript noemt aan het eind de juiste poorten.
2. Vul op `/beheer` bij **HTTPS** het domein in en klik op Opslaan.

Buiten moeten het echt poort 80 en 443 zijn, ook als je in de container andere poorten
gebruikt: Let's Encrypt controleert het domein altijd via poort 80, en het doorsturen van
`http://` naar `https://` gaat naar het domein zonder poortnummer, dus naar 443.

Het platform vraagt dan zelf een certificaat aan bij Let's Encrypt en vernieuwt het op tijd;
er hoeft niets herstart te worden. Lukt het niet, dan staat op `/beheer` waarom (meestal
DNS of de router) en probeert het platform het later vanzelf opnieuw. Gaat de https-poort
niet open (bijvoorbeeld omdat een ander programma hem gebruikt), dan blijft http gewoon
werken en staat ook dat op `/beheer`. Met **Testmodus** probeer je het eerst bij de
test-omgeving van Let's Encrypt; browsers vertrouwen dat certificaat niet, maar je loopt
dan niet tegen de limieten aan.

Zodra https werkt, gaat `http://<domein>` vanzelf naar `https://`. Via het IP-adres in je LAN
blijft http werken.

### Achter een reverse proxy (Nginx Proxy Manager)

Doet een reverse proxy zoals Nginx Proxy Manager (NPM) het certificaat, dan laat je het veld
HTTPS op `/beheer` leeg. Vanaf 0.8.2:

1. Zet in `/opt/platform/.env` het adres van de proxy, bijvoorbeeld
   `TRUSTED_PROXIES=192.168.1.2`. Een netwerk mag ook (`192.168.1.0/24`), meer adressen
   met komma's. Daarna `docker compose up -d` in `/opt/platform`.
2. Maak in NPM een Proxy Host naar `http://<IP van de container>:<PORT>`. Zet **Websockets
   Support** aan: de editor van office gebruikt een WebSocket. Het certificaat zet je op het
   tabblad SSL.

Alleen van die adressen gelooft het platform `X-Forwarded-For` en `X-Forwarded-Proto`. Dan
kloppen het IP van de gebruiker (limieten en log) en https (cookies, adressen en de WebSocket
van office). `*` mag niet: dan kan elk apparaat zelf zeggen welk IP het heeft. Leeg is de
standaard: geen proxy, en die koppen tellen nooit.

## Wat er draait

Zonder `/tank` staat wat hier in `/tank/platform` staat in `/opt/platform/data/platform`
(`DATA_ROOT` in `/opt/platform/.env`).

| Onderdeel | Waar |
|-----------|------|
| Platform (web-app en API) | poort `PORT` (http, standaard 80) en `HTTPS_PORT` (https, standaard 443) van de container, in Docker 8080 en 8443 |
| Database (SQLite) | `/tank/platform/platform.db` |
| Bestanden | `/tank/platform/blobs`, op inhoud opgeslagen en ontdubbeld |
| Uploads die nog lopen | `/tank/platform/uploads` |
| Certificaten | `/tank/platform/tls` |
| Instellingen | `/opt/platform/.env` |
| Office (OnlyOffice Docs) | de container `platform-office-1`, zonder eigen poort: alleen het platform praat ermee, over het interne netwerk `platform_office` |
| PDF-voorbeelden van documenten | `/tank/platform/office` |
| Gegevens van office | de Docker-volumes `platform_office-lib`, `platform_office-data`, `platform_office-logs` en `platform_office-fonts` (niet in `/tank`) |
| Instellingen van office | `/opt/platform/.env`: `OFFICE`, `OFFICE_JWT_SECRET`, `OFFICE_LINK_SECRET` en eventueel `OFFICE_IMAGE` (de pin) |
| Mediaworker (ffmpeg) | de container `platform-media-1`, zonder netwerk en zonder je bestanden: hij krijgt alleen wat de app hem geeft, over de socket in het Docker-volume `platform_media-run` |
| Cache van media | `/tank/platform/media` (standaard hooguit 20 GB) |
| Import | `/tank/platform/import`, in de app `/data/import` |
| Instellingen van media | `/opt/platform/.env`: `MEDIA_SANDBOX`, `MAX_UPLOAD_BYTES` en `MEDIA_WORKER_KEY`; de rest op `/beheer` → Media |
| Reservekopieën van de database | `/tank/platform/backup` (rechten 700): vóór elke update één, `platform-<schemaversie>-<tijd>.db` (rechten 600), zonder gezichten en beeld; per schemaversie blijft de nieuwste |
| Plaatsnamen en landen | `/tank/platform/geo`: de twee bronnen en `places.sqlite` |
| Instellingen van zoeken | `/opt/platform/.env`: `PLAATSEN`; de rest op `/beheer` → Zoeken en foto's |
| Analyse (gezichten en zoeken op beeld; sinds 0.8.1 standaard aan) | de container `platform-analyse-1` (niet met `ANALYSE=uit`), zonder netwerk en zonder je bestanden; hij krijgt per opdracht alleen een preview van de app, over de socket in het Docker-volume `platform_analyse-run` |
| Modellen van de analyse | `/opt/platform/modellen` (`MODELLEN_ROOT`, van root, alleen-lezen in de container), met hun licenties ernaast |
| Sleutels van gezichten | `/opt/platform/sleutels/gezichten` (`SLEUTELS_ROOT`, rechten 700, van de app), bewust niet in `/tank` |
| Instellingen van de analyse | `/opt/platform/.env`: `ANALYSE`, `ANALYSE_WORKER_KEY`, `MODELLEN_ROOT`, `SLEUTELS_ROOT` en `BEELD` (de laatste vier alleen als de analyse ooit aan stond); de rest op `/beheer` → Zoeken en foto's |

Bijwerken: draai het installatiescript opnieuw (met de branch: zie hierboven). Het laat eerst de
open documenten opslaan, maakt een reservekopie van de database (vanaf 0.8.0), vervangt dan het
platform en werkt pas daarna de mediaworker en office bij. Had je de
eerste versie met Traefik, PostgreSQL en SeaweedFS al geïnstalleerd, dan ruimt het script die
containers op; de oude mappen `/tank/postgres`, `/tank/seaweedfs` en `/tank/traefik` mag je
daarna weghalen.

Handige commando's. Plak eerst dit in de console (of zet het in `/root/.bashrc`); `dc` is dan
`docker compose` met precies de bestanden die het installatiescript gebruikt:

```bash
dc() {
  local d=/opt/platform/src/infra/single
  local f=(-f "$d/compose.yaml")
  local limits
  limits=$(docker info --format '{{.MemoryLimit}} {{.CPUCfsQuota}}')
  if docker container inspect platform-office-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.office.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.office-limits.yaml")
    fi
  fi
  if docker container inspect platform-media-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.media.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.media-limits.yaml")
    fi
  elif [ -f "$d/compose.media-local.yaml" ] && grep -qx 'MEDIA_SANDBOX=uit' /opt/platform/.env; then
    f+=(-f "$d/compose.media-local.yaml")
  fi
  if docker container inspect platform-analyse-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.analyse.yaml")
    if [ "$limits" = "true true" ]; then
      f+=(-f "$d/compose.analyse-limits.yaml")
    fi
  fi
  if docker container inspect platform-qbittorrent-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.arr.yaml")
  fi
  if docker container inspect platform-youtube-1 >/dev/null 2>&1; then
    f+=(-f "$d/compose.youtube.yaml")
  fi
  docker compose --project-directory "$d" --env-file /opt/platform/.env "${f[@]}" "$@"
}
```

```bash
dc ps
dc logs -f platform
dc logs --tail 100 office
dc logs --tail 100 media
dc exec -T platform python -m app.cli media-status --sessions
dc logs --tail 100 analyse
dc exec -T platform python -m app.cli analyse-status
```

Iets veranderen (aan, uit, bijwerken, opnieuw starten) doe je met het installatiescript, niet
met `docker compose up` of `down`. Vooral nooit `docker compose up -d` met alleen
`compose.yaml`: dan start het platform zonder de instellingen van office en media (geen editor
en geen worker meer) en blijven DS en de worker los draaien. Draai daarna gewoon het
installatiescript opnieuw; dat zet het recht. Nooit `dc exec media` of `dc exec analyse` zonder
`env -i` (zie `docs/runbooks/media.md` en `docs/runbooks/analyse.md`).

## Office: documenten bewerken in de browser

Met office open je Word-, Excel- en PowerPoint-bestanden (en de ODF-varianten) in de browser,
ook met meer mensen tegelijk, en krijgen ze een PDF-voorbeeld. Het is OnlyOffice Docs (de
"DS") in een tweede container naast het platform. DS heeft geen eigen poort en geen uitgang
naar internet: alleen het platform praat ermee, en de browser komt er via het platform, dus
via dezelfde poorten 80 en 443.

**Wat het kost.** Het image is ±3,1 GB. Bij een update staan het oude en het nieuwe even naast
elkaar; daarom wil het script minstens 8 GB vrij voor Docker als het een image moet ophalen. DS krijgt hooguit 2 GB geheugen
en 2 cores, als de kernel van de container die grenzen kan zetten (anders zonder grens). In de
proef was de piek 894 MB. Na elke start maakt DS 2 à 5 minuten zijn fonts; dan is hij even
druk.

**Aan en uit.** Office staat standaard aan (`OFFICE=aan` in `/opt/platform/.env`). Uitzetten:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | OFFICE=uit bash
```

Het script laat eerst de open documenten opslaan en haalt dan de container van DS weg. Het
platform werkt verder zoals in fase 3: geen knop Bewerken, voorbeelden zoals vroeger. De
volumes van DS blijven staan. Weer aanzetten: hetzelfde commando met `OFFICE=aan`.

Lukt het ophalen van het image niet (Docker Hub en `mirror.gcr.io` allebei onbereikbaar), of
start DS daarna niet, dan breekt er niets: draait er al een DS, dan blijft die op zijn versie;
anders start het platform zonder editor en zegt het script dat. Draai het later opnieuw.

**Waar de data staat.** De documenten zelf staan gewoon in het platform (`/tank/platform`):
wat je in de editor opslaat, komt in het bestand. De PDF-voorbeelden staan in
`/tank/platform/office`. DS bewaart zijn eigen spullen in vier Docker-volumes (zie de tabel
hierboven). Die staan niet in `/tank` en dus niet
in de ZFS-snapshot; er staat niets in dat het platform niet zelf ook heeft, behalve werk dat
nog niet opgeslagen is (hieronder).

**Niet-opgeslagen werk.** Kan DS een document niet aan het platform teruggeven (bijvoorbeeld
omdat het platform net bijgewerkt werd terwijl iemand aan het werk was), dan bewaart DS het in
het volume `platform_office-lib`. Het platform haalt zulke documenten vanzelf op: bij zijn
start, als DS weer gezond is, en verder elke 10 minuten. Is het bestand intussen niet
veranderd, dan komt het werk gewoon in het bestand; anders als herstelkopie bij de eigenaar.
Lukt ook dat niet (quotum vol, te groot), dan staat het op `/beheer` → Office onder **Niet
opgeslagen**, met **Terugzetten** en **Verwijderen**.

**Office start op.** Na elke start van DS (een update, office weer aan, een herstart van de
machine) antwoordt hij na 5 à 15 seconden, maar dan bouwt hij nog zijn fonts. Daarna herstart
hij zichzelf, 2 à 3 minuten na de start (op een drukke machine tot ±12 minuten), en wat dan
open is in de editor, is weg. Daarom wacht het platform op die herstart: zolang zegt `/beheer`
"Start op…", kan bewerken nog niet ("De editor is nu niet bereikbaar") en komen er geen nieuwe
PDF-voorbeelden. Een PDF-voorbeeld dat er al is en de rest van het platform werken gewoon. In
de eerste 5 minuten geeft `/beheer` geen melding als DS nog niet antwoordt. Ziet het platform
de herstart na 15 minuten nog niet, dan kan bewerken toch weer (met een waarschuwing in het
log van de app).

**Office onbereikbaar.** Meldt `/beheer` dat office onbereikbaar is (na 2 minuten), kijk dan:

```bash
dc ps office
dc logs --tail 100 office
```

- Draait de container niet, of start hij steeds opnieuw: draai het installatiescript opnieuw.
  Wat opgeslagen is, blijft. Wat in een open editor na het laatste tussentijds opslaan getypt
  was (hooguit ±5,5 minuten), is na een crash of geheugentekort van DS weg; werk dat DS nog had
  maar niet kwijt kon, staat op `/beheer` → Office onder "Niet opgeslagen".
- Meldt `/beheer` dat office verkeerd ingesteld is: het geheim van DS en dat van het platform
  verschillen. Beide komen uit `OFFICE_JWT_SECRET` in `/opt/platform/.env`; verander dat niet
  met de hand, en draai het installatiescript opnieuw.
- Te weinig geheugen: `docker inspect --format '{{.State.OOMKilled}}' platform-office-1` geeft
  dan `true`. Geef de container in Proxmox meer geheugen.

Meer, zoals terugrollen en het meten van de belasting, staat in `docs/runbooks/office.md`.

## Media: video en muziek

Met media worden mappen met films, series, video's of muziek een **bibliotheek**: met posters,
"verder kijken", ondertitels, een speler die op telefoon, laptop en tv werkt, en een muziekbalk
die doorspeelt terwijl je verder klikt. Kan een browser een bestand niet zelf afspelen, dan zet
het platform het tijdens het kijken om (met ffmpeg, op de CPU).

**De mediaworker.** ffmpeg leest vreemde bestanden, en daar zitten soms fouten in. Daarom draait
het in een eigen container, `platform-media-1`: zonder netwerk, zonder toegang tot je bestanden,
als een eigen gebruiker en met hooguit 3 GB geheugen en 3 cores (als de kernel die grenzen kan
zetten, zoals bij office). De app geeft hem per opdracht alleen het bestand dat nodig is. Het is
hetzelfde image als het platform; er wordt niets extra opgehaald.

**Aan en uit.** Media staat aan na het bijwerken, met de worker in zijn eigen container
(`MEDIA_SANDBOX=aan` in `/opt/platform/.env`). De eindtekst van het script zegt
`Media: aan (afgeschermd).`, of waarom niet. Uitzetten zonder iets weg te halen: `/beheer` →
**Media** → Instellingen → **Media aan**. Start de worker in zijn container niet, dan is er een
nooduitgang die ffmpeg in de app zelf laat draaien, zonder afscherming:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | MEDIA_SANDBOX=uit bash
```

Alleen tijdelijk; weer terug met `MEDIA_SANDBOX=aan`. Lukt het starten van de worker niet, dan
stopt het script niet: het platform werkt verder, en video's spelen dan alleen als de browser het
bestand zelf kan.

**Uploads tot 50 GB.** Een film is groot: `MAX_UPLOAD_BYTES` in `.env` staat op 50 GB. Een hele
verzameling zet je er sneller in met de import (hieronder).

**Je verzameling importeren.** Zet de mappen op de Proxmox-host in `/tank/platform/import` en geef
ze daar aan het platform:

```bash
chown -R 110001:110001 <pad-op-de-host>/platform/import
```

(de container is unprivileged: uid 10001 in de app is 110001 op de host). Kijk in de LXC met
`ls -ln /tank/platform/import` of er `10001 10001` staat, en kies dan op `/beheer` → Media →
**Importeren** de map, de eigenaar en **Kopiëren** of **Verplaatsen**. Hoe je het pad op de host
vindt en de rest: `docs/runbooks/media.md`.

**Metadata.** Zonder meer haalt het platform titels, jaren en afleveringen uit de namen van je
bestanden en uit `.nfo`-bestanden. Met een (gratis) sleutel van TMDB komen er posters en
beschrijvingen bij; die zet je op `/beheer` → Media → Online metadata (versleuteld bewaard, nooit
in `.env`). Neem daar het API Read Access Token (de lange, die met `eyJ` begint). Versleuteld wil
zeggen: met een sleutel die uit het app-geheim in `/data` komt. Dat beschermt een losse kopie van
`platform.db`, niet een kopie van heel `/data` of een snapshot van `/tank/platform`: daar staan de
database en het geheim samen in. Bewaar die dus net zo afgeschermd als de `.env`.

**Terug naar 0.6.0.** Liever niet: zet media uit op `/beheer` (hierboven), dan werkt de rest
gewoon door. Moet de code echt terug, dan zijn het deze commando's, in deze volgorde en met de
volledige commit van 0.6.0 (`dc` uit Handige commando's hierboven; de uitleg per stap staat in
`docs/runbooks/media.md`, "Terug naar 0.6.0"):

```bash
git -C /opt/platform/src fetch -q origin
git -C /opt/platform/src cat-file -e '263abd74d914a9811901e7570ed410866364f4b5^{commit}' && echo "goed: 0.6.0 is er"
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh -o /root/platform-install.sh && echo "goed: het script is er"
dc stop platform media
dc run --rm --no-deps platform python -m app.cli db-downgrade 0007
PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 PLATFORM_SRC_REF=263abd74d914a9811901e7570ed410866364f4b5 bash < /root/platform-install.sh
```

Zeggen de tweede en de derde regel niet allebei "goed", stop dan: de rest pas als de commit en het
script er zijn. Het script komt eerst in een bestand, vóór er iets stopt: `curl … | bash` met een
adres dat er niet is, geeft één regel van curl en doet verder niets, en dan stond de app al stil
met het schema terug. `db-downgrade` vraagt om "ja". Daarna zijn de bibliotheken, de voortgang en de
afspeellijsten weg; je bestanden, ook de films en muziek, blijven. Weer vooruit: het script zonder
`PLATFORM_SRC_REF`. Het adres is dat van de branch, zoals bij het bijwerken hierboven; staat 0.8.0
op `main`, dan mag `main` in het adres, zonder `PLATFORM_BRANCH`.

Meer, zoals de status lezen, de cache opruimen en de belastingtest op de LXC, staat in
`docs/runbooks/media.md`.

## Gezichten en zoeken op beeld: de container analyse

Sinds 0.8.1 vindt het platform gezichten op je foto's, als voorstel bij de personen, en kun je
foto's zoeken op wat erop staat. Het installatiescript zet de analyse standaard aan (zie
"Bijwerken naar 0.8.1" hierboven). Voor elke gebruiker staat het daarna nog uit, tot hij het zelf
aanzet bij Account → Foto's.

**De container.** Het zoeken naar gezichten draait in een eigen container, `platform-analyse-1`,
uit hetzelfde image als het platform: zonder netwerk, alleen-lezen, als een eigen gebruiker
(10003), zonder capabilities, en met hooguit 3 GB geheugen en 1 core (als de kernel die grenzen
kan zetten, zoals bij office en media). Hij kan je bestanden niet openen: de app geeft hem per
foto alleen de preview, en krijgt alleen kaders en getallen terug. Twee kleine modellen van
OpenCV (YuNet, MIT, en SFace, Apache-2.0) staan in `/opt/platform/modellen`; de container mag ze
alleen lezen.

**Wat het script doet** (standaard; wat de schakelaars bewaren staat in
`docs/runbooks/gezichten.md` en `docs/runbooks/analyse.md`): het haalt de modellen (±39 MB, met
hun sha256 nagekeken), zet de licenties ernaast, maakt `/opt/platform/sleutels/gezichten`, zet één
keer een eigen sleutel `ANALYSE_WORKER_KEY` in `.env`, en start de container. Stond de analyse uit
(`ANALYSE=uit` in `.env`), dan zet dit commando hem weer aan:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/claude/stappenplan-uitwerken-lu4uv3/infra/single/install.sh | PLATFORM_BRANCH=claude/stappenplan-uitwerken-lu4uv3 ANALYSE=aan bash
```

Staat er minder dan 105 MB vrij in `/tank/platform`, dan zegt het script
`Let op: weinig ruimte in … voor de gezichten (105 MB aangeraden; ±90 MB per 100.000 gezichten). De analyse gaat door.`
Lukt een download of de start niet, dan zegt het script `Let op: …` en werkt het platform gewoon
verder; het volgende script probeert het opnieuw. De stand:
`dc exec -T platform python -m app.cli analyse-status` (de eerste regel is `Analyse: ok`, of
`down` met de reden).

**Zoeken op beeld.** Met de analyse aan haalt het script ook het model voor zoeken op beeld op
(SigLIP 2 van Google, Apache-2.0; ±1,55 GB, met hun sha256 nagekeken), zet het één keer om in een
container zonder netwerk en gooit de bron daarna weg; het model zelf is ±400 MB, in
`/opt/platform/modellen/siglip2-b32-256`. Er moet ±2,5 GB vrij zijn in `/opt/platform` en 1 GB in
`/tank/platform`; anders zegt het script `Let op: …` en werkt de rest gewoon. Dat ophalen en
omzetten gebeurt één keer: staat het model er met de juiste sha256, dan haalt een volgende run
niets op. Niet willen: `curl … | BEELD=uit bash` (dat blijft in `.env` staan; een model dat er al
staat, blijft staan). Meer: `docs/runbooks/analyse.md`, "Zoeken op beeld".

Zonder `ANALYSE=uit` ziet een gebruiker de schakelaars bij Account → Foto's. Elke gebruiker zet
zoeken op beeld zelf aan (standaard uit). Dan bekijkt de container op de achtergrond alleen de eigen
foto's van die gebruiker, en vindt hij ze op `/zoeken` in de stand "Wat er op de foto staat" met
woorden ("hond op het strand"), of vanuit een eigen foto met "Meer zoals deze" in het infopaneel. Er
gaat niets naar buiten. Is het te traag of draait de container niet, dan krijgt hij de treffers van
gewoon zoeken met een melding. Op `/beheer` → Zoeken en foto's staat de stand, met de knoppen om het
voor iedereen uit te zetten en de beeldindex te wissen. Hoe snel het op deze CPU is, meet
`dc exec -T platform python -m app.cli beeld-bench` (het runbook, BZ9).

**Uit:** hetzelfde commando met `ANALYSE=uit`. Dat komt in `.env` en blijft: ook een volgende
run zonder `ANALYSE` laat hem uit. Dan geen download en geen container meer; de modellen blijven
in `/opt/platform/modellen` tot je die map zelf weggooit. Zet je hem uit nadat hij aan stond, dan
verdwijnen de schakelaars bij Account → Foto's, en zeggen `/beheer` en `/zoeken` dat het op deze
server uit staat en hoe het weer aan gaat. Terug naar 0.8.0 (hierboven) gaat ook met de analyse
aan: het script van 0.8.0 haalt de container weg, en de modellen, de sleutels en `.env` blijven;
weer vooruit wordt er niets opnieuw gehaald. Meer, ook wat elke melding betekent:
`docs/runbooks/analyse.md`.

## Kan niet inloggen (wachtwoord of 2FA kwijt)

Wie zijn wachtwoord, zijn telefoon met de authenticator-app of zijn herstelcodes kwijt is, klikt op
de inlogpagina op **Wachtwoord vergeten of kan niet inloggen?** en vult zijn login (het
e-mailadres) in. De server geeft dan een **code** zoals `RESET-7KQ2-M9XD-4TNB-H3VA`, 24 uur
geldig. Die code is willekeurig en hoort bij een openstaand reset-verzoek in de database (alleen
de hash staat er): niemand kan zelf een code voor een naam verzinnen. Het antwoord is voor elke
login hetzelfde, ook zonder account; dat ziet pas de beheerder. De gebruiker geeft de code aan de
beheerder, die hem in één commando plakt, in de console van de container:

```bash
docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account RESET-7KQ2-M9XD-4TNB-H3VA
```

De CLI zoekt het verzoek op, toont voor welk account het is en meteen het tijdelijke wachtwoord.
Een onbekende, verlopen of al gebruikte code, of een login zonder account, meldt hij zonder iets
te veranderen. Een beheerder kan in plaats van de code ook het e-mailadres geven.

Dat zet 2FA uit (met de herstelcodes en een blokkade na foute codes), meldt het account overal af
en toont een **tijdelijk wachtwoord** dat één uur werkt (`--minuten 30` voor korter, hoogstens
1440). Bij het inloggen kiest de gebruiker eerst een eigen wachtwoord en zet daarna 2FA opnieuw
aan; tot dan kan het account niets anders. Bestanden, mappen, versies, delingen en instellingen
blijven zoals ze waren. Elke reset komt in het logboek: `python -m app.cli reset-log` toont de
laatste 50, met wanneer het tijdelijke wachtwoord gebruikt en vervangen werd. Is het verlopen, dan
zegt de inlogpagina dat, en vraagt de gebruiker een nieuwe code.

Is alleen 2FA weg en weet je je wachtwoord nog, dan kan het ook met `reset-2fa` (zonder tijdelijk
wachtwoord), of door een andere beheerder op `/beheer`. Hetzelfde helpt als je 2FA geblokkeerd is
na te veel foute codes.

In het cluster (ClusterForge) is het hetzelfde commando, op de node waar het platform draait
(alleen daar geeft `docker ps -qf label=com.docker.compose.service=platform` een id). Draai het in
de Proxmox-console van die node, niet als ClusterForge-commando: dan komt het tijdelijke
wachtwoord in het logboek van ClusterForge. Draait het cluster een versie zonder `reset-account`,
gebruik dan `infra/cluster/noodreset.py` (de uitleg staat bovenaan dat script).

## Back-up

Alles staat in `/tank/platform`. Een ZFS-snapshot van het mount point op de Proxmox-host is
een geldige back-up: de database overleeft een snapshot zoals een stroomstoring. De volumes van
office horen er niet bij; wat daar nog niet opgeslagen is, zet het platform binnen enkele
minuten zelf in `/tank/platform` (zie "Niet-opgeslagen werk").
Vanaf 0.8.0 maakt het installatiescript vóór elke update ook een kopie van de database in
`DATA_ROOT/backup`: `/tank/platform/backup`, zonder `/tank` `/opt/platform/data/platform/backup`
(zie "Bijwerken naar 0.8.0 (zoeken en foto's)"). Dat is een vangnet voor de update, geen
back-up: hij staat op dezelfde schijf.
Sinds 0.8.1 staan twee dingen bewust niet in `/tank`, maar in `/opt/platform` op de rootdisk: de
modellen (`/opt/platform/modellen`; die haalt het script zo weer op) en de sleutels van gezichten
(`/opt/platform/sleutels/gezichten`). Een snapshot van `/tank` heeft de sleutels dus niet: zo zijn
gewiste gezichten in die snapshot niet meer te lezen. Een backup van de hele container heeft ze
wel; hoe je ze daar uit houdt, staat in `docs/runbooks/gezichten.md`.
Offsite-backups volgen in fase 1 deel 2.
