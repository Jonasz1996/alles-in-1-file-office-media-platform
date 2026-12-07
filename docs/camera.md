# Camera's (plugin `camera`)

Stand: 7-12-2026. Vraag van Jonas: motionEye vervangen door een eigen camera-plugin in media.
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
| Stream om op te nemen | RTSP (of http) van de hoofdstream; gebruiker en wachtwoord apart |
| Stream voor beweging en live | de substream (kleiner); leeg = de hoofdstream |
| ONVIF-adres | optioneel: de opnemer vraagt de stream-adressen zelf op (en de substream) |
| Opnemen | **alleen bij beweging** (standaard), **altijd**, of **niet** (alleen live en meldingen) |
| Bewaren | dagen (standaard 7) |
| Gevoeligheid | % van het beeld dat moet bewegen (standaard 1 %) |
| Melding bij beweging | hoogstens één per camera per 5 minuten |
| Zichtbaar voor alle gebruikers | anders alleen beheerders; gasten nooit |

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
dan `CAMERA_MIN_FREE_GB` vrij heeft, de oudste stukken van alle camera's. Een camera die je
weghaalt: zijn opnames blijven nog 7 dagen.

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
| Gezondheid | `GET /health` zonder token → `{"ok": true, "version": "1.0.0"}` |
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
| `GET /status` | schijf (`total`, `free`, `min_free`) en per camera: neemt op, kijkt, beweging, bytes, eerste opname, laatste fouten |
| `GET /events?after=<id>&limit=` | nieuwe bewegingen (de taak van de plugin volgt hiermee) |
| `GET /cameras/<id>/live.jpg` | het laatste beeld |
| `GET /cameras/<id>/timeline?from=&to=` | `segments` (naam, begin, einde, grootte) en `events`, hoogstens 3 dagen |
| `GET /cameras/<id>/segments/<dag>/<stuk>.mp4` | een stuk video (met Range) |
| `GET /cameras/<id>/events/<id>.jpg` | het beeld van een beweging |
| `POST /onvif/probe` | `{"host", "port", "username", "password"}` → profielen met stream-adressen |
| `GET /onvif/discover` | ONVIF-camera's in het netwerk (WS-Discovery) |

### API van het platform

| Route | Wie |
|---|---|
| `GET /api/v1/camera/cameras` | ingelogd: de camera's die je mag zien + een sleutel voor beelden (12 uur) |
| `GET /api/v1/camera/cameras/{id}/timeline?from=&to=` | idem |
| `GET /api/v1/camera/media/{sleutel}/{id}/live.jpg`, `…/segments/{dag}/{stuk}`, `…/events/{id}.jpg` | voor `<img>` en `<video>` |
| `GET/PUT /api/v1/admin/camera/config`, `GET …/status`, `POST …/onvif/probe`, `GET …/onvif/discover` | beheerder |

## Wat (nog) niet

- Geen maskers (delen van het beeld negeren) en geen herkenning van personen of auto's.
- Live is een beeld per seconde, geen echte video-stream.
- Eén opnemer per platform.
