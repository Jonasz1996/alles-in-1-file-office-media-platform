# Camera's (plugin `camera`)

Stand: 7-12-2026 (bijgewerkt 8-12, opnemer 1.2.0: opnames beheren). Vraag van Jonas: motionEye vervangen door een eigen camera-plugin in media.
RTSP- en ONVIF-camera's opnemen met bewegingsdetectie en een tijdlijn in de web-app. De video staat
op een **aparte lokale schijf** (de 1 TB M.2-SSD van de Domotica-PI, arm64), **niet** in de
SeaweedFS-replicatie: video drie keer kopiëren kost te veel ruimte. Bewaartijd per camera.

## Hoe het in elkaar zit

```
camera's ──RTSP──▶ camera-opnemer (los, bv. CT op de Pi) ──▶ /data op de SSD
                         ▲  HTTP :8640, Bearer-token
                         │
   web-app ──▶ platform (plugin camera) ── geeft door: live beeld, tijdlijn, video, beheer
```

- **De opnemer** (`infra/camera/opnemer.py`): één Python-bestand, alleen de standaardbibliotheek,
  plus `ffmpeg`. Draait als container (`infra/camera/Dockerfile`, `debian:bookworm-slim`, arm64 en
  amd64) of als gewoon proces (`infra/camera/camera-opnemer.service`). Hij houdt de instellingen
  van de camera's (`config.json`), de opnames en de bewegingen (`events.db`, sqlite) bij zich.
- **De plugin** in het platform (`app/camera.py`, `app/routers/camera.py`, web `src/camera/`):
  bewaart zelf niets over camera's. Hij geeft door aan de opnemer met het adres en token uit
  **Beheer → Plugins → Camera's**, en zet bewegingen om in meldingen (belletje, en via de haken
  ook ntfy en mail). Uit = geen routes, geen taak, geen tab; de opnemer neemt gewoon door op.

Geen kant-en-klare NVR (geen Frigate, motionEye of ZoneMinder): alleen ffmpeg.

## Per camera

| Instelling | Wat |
|---|---|
| Merk | zet de ONVIF-poort, zegt waar je ONVIF en RTSP aanzet, en geeft voorbeeldadressen |
| Stream om op te nemen | RTSP (of http) van de hoofdstream; gebruiker en wachtwoord apart |
| Stream voor beweging en live | de substream (kleiner); leeg = de hoofdstream |
| ONVIF-adres | optioneel: de opnemer vraagt de stream-adressen zelf op (en de substream) |
| Opnemen | **alleen bij beweging** (standaard), **altijd**, of **niet** (alleen live en meldingen) |
| Bewaren | dagen (standaard 7) |
| Gevoeligheid | % van het beeld dat moet bewegen (standaard 1 %) |
| Melding bij beweging | hoogstens één per camera per 5 minuten |
| Zichtbaar voor alle gebruikers | anders alleen beheerders; gasten nooit |

## Merken: ONVIF-poort en stream-adressen

Bugfixronde 8/12 punt 10: "Stream-adressen opvragen" op poort 80 van een Reolink gaf "ONVIF: fout
404". Daar antwoordt de webserver, maar ONVIF zit op **8000**. Kies je in het beheer een merk, dan
staat de poort goed; vul je het IP in, dan vult "Voorbeeld invullen" de hoofd- en substream in
(`web/src/camera/brands.ts`).

| Merk | ONVIF | Hoofdstream | Substream |
|---|---|---|---|
| Reolink | 8000 | `rtsp://IP:554/h264Preview_01_main` (4K/H.265: `h265Preview_01_main`) | `…/h264Preview_01_sub` |
| Hikvision (HiLook, Annke) | 80 | `rtsp://IP:554/Streaming/Channels/101` | `…/Channels/102` |
| Dahua (Amcrest) | 80 | `rtsp://IP:554/cam/realmonitor?channel=1&subtype=0` | `…&subtype=1` |
| TP-Link Tapo (VIGI) | 2020 | `rtsp://IP:554/stream1` | `…/stream2` |
| Axis | 80 | `rtsp://IP:554/axis-media/media.amp` | `…?resolution=640x360` |
| Foscam | 888 | `rtsp://IP:88/videoMain` (soms poort 554) | `…/videoSub` |
| Uniview | 80 | `rtsp://IP:554/unicast/c1/s0/live` | `…/s1/live` |

- **Reolink**: bij nieuwe firmware staan ONVIF en RTSP uit. Aanzetten in de Reolink-app (tandwiel
  → More Features → Advanced Network Settings → Server Settings) of in Reolink Client (Device
  Settings → Network → Advanced → Server Settings).
- **Hikvision**: ONVIF aanzetten en een aparte ONVIF-gebruiker maken (Configuration → Network →
  Advanced Settings → Integration Protocol).
- **Tapo**: een camera-account in de Tapo-app (Advanced Settings → Camera Account), niet je
  TP-Link-ID.

Is er op de gegeven poort geen ONVIF (404, verbinding geweigerd), dan probeert de opnemer (1.1)
zelf kort de poorten van de andere merken (80, 8000, 2020, 888, 8080, 8899). Werkt er een, dan
zet het beheer die poort in het veld ("ONVIF gevonden op poort …", daarna bewaren). De fout zegt
nu wat er mis is: geen ONVIF op die poort, niets op die poort, geen antwoord van de camera, of
gebruiker/wachtwoord fout (met de poort waar ONVIF wel antwoordde). Geeft de camera via ONVIF
zijn fabrikant, dan kiest het beheer het merk vanzelf.

## Onbereikbaar: in het log, op de pagina en als melding

Bugfixronde 8/12 punt 11: het log toonde alleen "record gestopt (1)".

- **Log van de opnemer**: bij elke stop de laatste foutregel van ffmpeg, zonder wachtwoord, met
  wat ze betekent, bv. `voordeur: detect gestopt (1): method DESCRIBE failed: 401 Unauthorized
  (gebruiker of wachtwoord klopt niet); opnieuw over 4 s`. Ook een ONVIF-fout bij het starten
  komt in het log (`start niet: …`). Betekenissen: 401/403 gebruiker of wachtwoord, 404 pad
  bestaat niet, verbinding geweigerd (staat RTSP aan?), time-out/geen route (onbereikbaar),
  ongeldige data (geen video op dat adres), verbinding verbroken, 5xx (fout in de camera).
- **/status** (1.1): per camera `down_since` (geen beeld sinds, na `CAMERA_DOWN_AFTER_S`, standaard
  60 s) en `reason` (die betekenis). Het beheer toont "Onbereikbaar sinds … : reden", de pagina een
  grijs label "Onbereikbaar sinds 07:59" op de camera. Een opnemer 1.0 zegt dat niet zelf: dan
  geldt het laatste live beeld (ouder dan 2 minuten = onbereikbaar).
- **Melding**: is een camera (of de opnemer zelf) **5 minuten** onbereikbaar, dan krijgen de
  beheerders één melding "Camera Voordeur onbereikbaar sinds 08/12 07:59 (reden)" (soort
  `camera_offline`), en "weer bereikbaar" als hij terug is. Via de haken komt ze ook als
  pushmelding (plugin ntfy) en op het centrale ntfy-topic `media` (plugin ntfy-media, hoog; het
  "weer bereikbaar" alleen als het probleem gemeld was). De taak kijkt elke 30 s; de stand staat in
  de setting `camera_events` (sleutel `down`). Een camera die je uitzet, telt niet mee.

## Opnames beheren (opnemer 1.2.0)

Jonas 8-12: de opnames op de opnemer beheren vanuit media. Op `/camera`, onder de tijdlijn van een
camera, het blok **Opnames**:

- bovenaan wat de opnames van die camera innemen, de bewaartijd en hoeveel er vrij is op de schijf
  van de opnemer;
- de opnames van de gekozen dag: stukken die op elkaar volgen (hoogstens 30 s ertussen) staan als
  één opname met begin, einde, lengte en grootte. Per opname: **afspelen** (in de speler bovenaan),
  **downloaden** (één mp4, met een naam als `Tuin 08-12-2026 14.58-15.10.mp4`) en **naar Bestanden
  kopiëren** (kies een map; de taak `camera.clip` zet de mp4 erin en je krijgt een melding met een
  link; via de shares van Bestanden ziet de NAS hem ook);
- de beheerder kan ook **vastzetten** (de opnemer ruimt het niet op: niet bij de bewaartijd, niet
  bij "alleen bij beweging" en niet als de schijf vol raakt; blauw in de tijdlijn) en
  **verwijderen** (na bevestigen; vastgezette stukken en het stuk dat nog geschreven wordt
  blijven staan);
- **Eigen stuk kiezen**: van/tot op die dag, met dezelfde knoppen;
- **Alle dagen**: per dag de lengte, grootte en bewegingen, met Bekijken en (beheerder) alles van
  die dag verwijderen.

Een clip is hoogstens een dag; één stuk komt rechtstreeks van de schijf, meer stukken zet de
opnemer met ffmpeg achter elkaar zonder hercoderen (`-c copy`, bijna geen CPU op de Pi). Met een
oudere opnemer zegt het blok dat hij bijgewerkt moet worden; de tijdlijn blijft werken.

**Uitrollen**: de opnemer moet opnieuw gebouwd (ClusterForge-rol `camera`, of op de Pi
`cd infra/camera && docker compose up -d --build`). Daarna zegt `GET /health` `"version": "1.2.0"`.

## Hoe de opnemer werkt

Per camera twee ffmpeg-processen, elk opnieuw gestart als het stopt (wachttijd 2 s tot 60 s):

1. **opnemen**: `-c:v copy` (niet decoderen, bijna geen CPU), stukken van `CAMERA_SEGMENT_S`
   seconden (standaard 60) als `rec/<camera>/<JJJJ-MM-DD>/<UUMMSS>.mp4` in UTC. Gefragmenteerde
   mp4: ook het lopende stuk speelt af, en een stroomonderbreking kost hoogstens dat ene stuk.
   Audio wordt AAC (camera's sturen vaak G.711, dat niet in mp4 kan).
2. **kijken**: de substream gedecodeerd op `CAMERA_DETECT_FPS` (standaard 3): een grijs beeld van
   160×90 naar de bewegingsdetectie, en `live/<camera>.jpg` (640 breed) voor het live beeld.

**Beweging**: het deel van de pixels dat meer dan 25 (van 255) verandert tegenover het vorige
beeld. Boven de gevoeligheid, 2 beelden na elkaar = begin; 10 s niets = einde. Meer dan 85 % van
het beeld tegelijk anders is het licht (IR aan, wolk), geen beweging. Het beeld bij een beweging
is dat van het drukste moment.

**Opruimen** (elke minuut): ouder dan de bewaartijd weg; bij "alleen bij beweging" elk stuk
zonder beweging (10 s marge ervoor en erna), 2 minuten nadat het dicht is; en als de schijf minder
dan `CAMERA_MIN_FREE_GB` vrij heeft, de oudste stukken van alle camera's. Nooit wat vastgezet is
(tabel `pin` in `events.db`). Een camera die je weghaalt: zijn opnames blijven nog 7 dagen.

**Op een Raspberry Pi**: opnemen kost bijna niets; het kijken decodeert. Gebruik daarom de
substream voor beweging en live (een Pi 4/5 doet zo makkelijk 4 tot 8 camera's). H.265-camera's
nemen gewoon op, maar niet elke browser speelt H.265 af: kies H.264 in de camera als het kan.

## De interface voor ClusterForge (rol `camera`)

Een CT (of host) die **alleen de opnemer** draait. Niets van het platform zelf.

| | |
|---|---|
| Image | `docker build -t platform-camera infra/camera` (arm64 en amd64; bouwt op de Pi zelf) |
| Zonder Docker | `apt install python3 ffmpeg`, `infra/camera/opnemer.py` + `camera-opnemer.service` |
| Poort | `CAMERA_PORT` (standaard **8640**, TCP), alleen in het LAN |
| Netwerk | `network_mode: host` (ONVIF zoeken = multicast 239.255.255.250:3702) |
| Opslag | `/data` in de container = een lokale map op de SSD, eigenaar uid **10001** |
| Gezondheid | `GET /health` zonder token → `{"ok": true, "version": "1.2.0"}` |
| Stoppen | SIGTERM; ffmpeg sluit het lopende stuk af (`stop_grace_period: 20s`) |

Omgeving:

| Variabele | Standaard | Wat |
|---|---|---|
| `CAMERA_TOKEN` | (verplicht, ≥ 16 tekens) | hetzelfde token als in Beheer → Plugins → Camera's |
| `CAMERA_DATA` | `/data` | opnames, beelden, `config.json`, `events.db` |
| `CAMERA_PORT` | `8640` | |
| `CAMERA_BIND` | `0.0.0.0` | |
| `CAMERA_SEGMENT_S` | `60` | lengte van één stuk |
| `CAMERA_MIN_FREE_GB` | `20` | zoveel blijft vrij op de schijf |
| `CAMERA_DETECT_FPS` | `3` | beelden per seconde voor beweging en live |
| `CAMERA_DOWN_AFTER_S` | `60` | zo lang geen beeld = onbereikbaar in `/status` |

ClusterForge zet daarna in het platform (Beheer → Plugins → Camera's, of de setting `plugins`,
`camera.options`): `recorder_url` = `http://<IP van de camera-CT>:8640` en `token` = `CAMERA_TOKEN`.
De opnemer hoeft het platform niet te kunnen bereiken: alleen het platform praat met hem. Eén
opnemer per platform.

Voorbeeld (`infra/camera/compose.yaml`):

```bash
cd infra/camera && cp .env.example .env   # CAMERA_TOKEN=$(openssl rand -hex 24), CAMERA_DATA_DIR=/srv/camera
mkdir -p /srv/camera && chown 10001:10001 /srv/camera
docker compose up -d --build
curl -s http://127.0.0.1:8640/health
```

### HTTP-API van de opnemer

Alles behalve `/health` vraagt `Authorization: Bearer <CAMERA_TOKEN>`. Tijden zijn Unix-seconden.

| Route | Wat |
|---|---|
| `GET /health` | leeft hij? |
| `GET /config` | de camera's, zonder wachtwoorden (`has_password`) |
| `PUT /config` | `{"cameras": [...]}` alles in één keer; leeg wachtwoord = het oude houden |
| `GET /status` | `now`, schijf (`total`, `free`, `min_free`) en per camera: neemt op, kijkt, beweging, bytes, eerste opname, laatste live beeld, `down_since` + `reason`, laatste fouten |
| `GET /events?after=<id>&limit=` | nieuwe bewegingen (de taak van de plugin volgt hiermee) |
| `GET /cameras/<id>/live.jpg` | het laatste beeld |
| `GET /cameras/<id>/timeline?from=&to=` | `segments` (naam, begin, einde, grootte), `events` en (1.2) `pins`, hoogstens 3 dagen |
| `GET /cameras/<id>/hours` | 1.2: per uur (UTC) `segments`, `seconds`, `bytes`, `events`; met `bytes` in totaal, `pins` en `retention_days` |
| `GET /cameras/<id>/clip.mp4?from=&to=` | 1.2: een stuk tijd (hoogstens een dag) als één mp4; één stuk rechtstreeks (met Range), meer met ffmpeg achter elkaar |
| `POST /cameras/<id>/pins` | 1.2: `{"from", "to", "note"}` vastzetten; `DELETE /cameras/<id>/pins/<pin>` = losmaken |
| `POST /cameras/<id>/delete` | 1.2: `{"from", "to"}` verwijderen → `deleted`, `bytes`, `pinned` en `open` (bleven staan), `events` |
| `GET /cameras/<id>/segments/<dag>/<stuk>.mp4` | een stuk video (met Range) |
| `GET /cameras/<id>/events/<id>.jpg` | het beeld van een beweging |
| `POST /onvif/probe` | `{"host", "port", "username", "password"}` → `info`, profielen met stream-adressen, en `port` (waar ONVIF antwoordde) |
| `GET /onvif/discover` | ONVIF-camera's in het netwerk (WS-Discovery) |

### API van het platform

| Route | Wie |
|---|---|
| `GET /api/v1/camera/cameras` | ingelogd: de camera's die je mag zien (met `offline`, `offline_since`, `bytes`, `retention_days`) + een sleutel voor beelden (12 uur), de schijf (`disk`) en `manage` (opnemer ≥ 1.2.0) |
| `GET /api/v1/camera/cameras/{id}/timeline?from=&to=`, `…/live.jpg`, `…/hours` | idem |
| `POST /api/v1/camera/cameras/{id}/copy` | idem: `{"from", "to", "folder_id"}` → 202 `{"name"}`; de taak `camera.clip` zet de mp4 in die map |
| `GET /api/v1/camera/media/{sleutel}/{id}/live.jpg`, `…/segments/{dag}/{stuk}`, `…/events/{id}.jpg`, `…/clip.mp4?from=&to=[&download=1]` | voor `<img>`, `<video>` en `<a download>` |
| `GET/PUT /api/v1/admin/camera/config`, `GET …/status`, `POST …/onvif/probe`, `GET …/onvif/discover` | beheerder |
| `POST /api/v1/admin/camera/cameras/{id}/pins`, `DELETE …/pins/{pin}`, `POST …/delete` | beheerder: vastzetten, losmaken, verwijderen |

## Wat (nog) niet

- Geen maskers (delen van het beeld negeren) en geen herkenning van personen of auto's.
- Live is een beeld per seconde, geen echte video-stream.
- Eén opnemer per platform.
