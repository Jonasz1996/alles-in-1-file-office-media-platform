# Afspelen: hoe de server direct, remux of transcode kiest

Dit document legt uit wat er gebeurt tussen "Afspelen" in de browser en het eerste beeld, en
waarom een toestel direct, remux of transcode krijgt. Voor het oplossen van een video die op één
toestel niet speelt: zie [het runbook](../runbooks/media.md#een-video-speelt-niet-op-één-toestel-afspeeldiagnose).

## In het kort

1. De speler meet wat de browser kan: het **clientprofiel** (`web/src/player/caps.ts`).
2. Hij stuurt dat met `POST /api/v1/media/{node}/play` naar de server.
3. De server legt het profiel naast de **probe** van het bestand (container, codecs, keyframes) en
   kiest met vaste regels: **direct**, **remux** of **transcode** (`api/app/media/decide.py`).
4. De speler kiest de **engine** die bij het antwoord past: het bestand, MSE/MMS of native HLS
   (`web/src/player/engine.ts`).
5. Speelt het toch niet, dan valt de speler één keer terug op MSE en meldt dat aan de server.

## 1. Het clientprofiel

Het profiel zegt per codec-string (bv. `avc1.640028`, `mp4a.40.2`, `ac-3`) of de browser hem kan:

| Veld | Betekenis | Gemeten met |
|------|-----------|-------------|
| `mse` | in segmenten via MediaSource (of ManagedMediaSource) | `MediaSource.isTypeSupported` |
| `file` | als gewoon bestand in `<video src>` | `canPlayType` |
| `smooth`, `power` | vloeiend en zuinig | `navigator.mediaCapabilities.decodingInfo` |

Daarnaast: `engines` (`mse`, `mms`, `native_hls`), de containers die als bestand spelen (`file`),
`track_switch` (kan de browser zelf van audiospoor wisselen) en de grootste maat (`max`).

De server vult het aan met een **basisprofiel** per soort client (`web`, `ios-safari`, `webos-5`,
`android-exo`, `windows-webview2`) in `api/app/media/profile.py`: wat de meting niet ziet, komt
daar vandaan; wat de meting wel zegt, wint.

### De regel voor native HLS

`native_hls` staat alleen aan als de browser **geen** MSE of MMS heeft (`caps.ts`), en de server
telt native HLS ook alleen mee zonder MSE/MMS (`decide.plays`).

Waarom: Chrome op Android zegt `"maybe"` op `canPlayType("application/vnd.apple.mpegurl")` en
`"probably"` op AC-3/E-AC-3 als bestand, maar MSE speelt die audio niet. Vroeger rekende de
server dan "AC-3 kan via native HLS" en kopieerde het geluid in de remux. De speler kreeg een
mime die MSE weigerde, viel terug op native HLS, en dat speelde niet (2026-11-29, PR #17). Met
de regel krijgt Android-Chrome een remux met AAC via MSE.

Alleen een oude iPhone (iOS vóór 17.1, geen MMS) gebruikt nog native HLS.

## 2. De beslissing (Keuze 19)

`decide(probe, profiel, keuze, policy, budget)` loopt de regels in deze volgorde af. Zodra een
regel lukt, is dat het plan; de **reasons** zeggen waarom het niet beter kon.

1. **Geen video** (muziek): MP3 direct, anders `audio` (FLAC of AAC in fMP4) via MSE, anders
   direct als de browser het bestand speelt.
2. **Direct**, als alles klopt:
   - container mp4/mov/m4v of webm, en die staat in `file` van het profiel;
   - de videocodec speelt als bestand (en vloeiend, binnen `max`, niet interlaced, bitrate ok);
   - de audiocodec speelt als bestand;
   - geen ondertitel die ingebrand moet worden;
   - het gekozen audiospoor is het eerste, of de browser kan zelf wisselen (`track_switch`).
3. **Remux** (alleen de verpakking verandert naar fMP4-segmenten, het beeld blijft):
   - de videocodec past in fMP4 (H.264, HEVC, AV1, VP9) en speelt via MSE/MMS;
   - de keyframe-index is klaar en de sprongen zijn niet te lang (≤ 20 s);
   - geen ondertitel om in te branden;
   - het geluid wordt **gekopieerd** als het in fMP4 past (AAC, Opus, FLAC, AC-3, E-AC-3) én via
     MSE speelt; anders **omgezet** naar AAC 160k (of Opus 128k). Dan staat `audio_codec` in de
     reasons.
4. **Transcode** (beeld opnieuw coderen), als de policy het toelaat en er budget is. Te veel
   tegelijk: een lagere trede (`budget`) of 503 `media_busy`.

Een weigering is een fout met een code: 415 `media_unsupported`, 422 `media_hdr`,
403 `media_public_transcode`, 409 `media_probe_pending`, 503 `media_busy`.

### Veelvoorkomende reasons

| Reason | Betekenis |
|--------|-----------|
| `container` | de browser speelt deze container niet als bestand (bv. MKV) |
| `video_codec` | de videocodec speelt niet (of past niet in fMP4) |
| `audio_codec` | het geluid speelt niet zoals het is: het wordt omgezet |
| `audio_track` | een ander audiospoor en de browser kan zelf niet wisselen |
| `subtitle_burn` | een beeldondertitel (PGS, VobSub) moet ingebrand worden |
| `quality` | de kijker koos een lagere kwaliteit |
| `not_smooth`, `bitrate`, `too_large` | de browser kan het niet vloeiend aan |
| `keyframes_missing`, `gop_too_long` | de sprongpunten zijn (nog) niet bekend of te ver uit elkaar |

## 3. De engine in de browser

`engineKind` (`web/src/player/engine.ts`) kiest uit het antwoord van de server:

1. een adres `file` of `audio`: **het bestand** (`<video src>`);
2. een `map.json` en MSE speelt het mime: **MSE** (of MMS op Safari);
3. een `master.m3u8` en de browser kent HLS: **native HLS**;
4. anders: niet af te spelen (de speler toont de fout en de diagnose).

MSE gaat altijd voor native HLS. De tests per browser staan in `engine.test.ts`.

## 4. Terugvallen

- **Fout bij het bestand of native HLS** (`media_decode`): heeft de browser MSE, dan vraagt de
  speler één keer opnieuw, nu zonder bestand en zonder native HLS (`withoutFile`), en speelt de
  remux via MSE (PR #17).
- **Stil of zonder beeld** bij direct afspelen: na 3 s geen gedecodeerd geluid
  (`webkitAudioDecodedByteCount`) of geen beeld (`videoWidth` 0) telt als `media_decode`, met
  dezelfde terugval (PR #26). Zo speelt een .mp4 met AC-3 op Android toch, met AAC.

## 5. Wat je ziet bij een probleem

- **De i-knop** in de speler (ook bij een fout: "Info (diagnose)") toont engine, modus,
  reasons, container, codecs, mime, wat MSE en `canPlayType` zeggen, terugval en foutcode. De
  regels zijn te kopiëren.
- **De log van de server**, logger `uvicorn.error.afspelen`:
  - bij elke play: `afspelen node=… client="Chrome 142" base=web engines=mse,hls … -> remux (container)`;
  - bij een terugval of mislukte start meldt de speler zelf: `afspeelmelding node=… fallback
    engine=file mode=direct fout=media_decode videofout=4 ontbrak=audio op=3.2s`
    (`POST …/play-report`, alleen vaste woorden, hooguit 10 per minuut per gebruiker).
  - zodra het eerste beeld er is: `afspeelmelding node=… started engine=mse mode=remux … eerste_beeld=1234ms`
    (de tijd van Afspelen tot het eerste beeld; ook in de i-knop).
- **/beheer → Media → Afspeellog** toont dezelfde regels (de laatste 100).

Geen sid, token of bestandsnaam in de log.

## 6. Op de gsm

- Het scherm blijft aan zolang er gespeeld wordt (Screen Wake Lock).
- Volledig scherm met een liggende video draait naar liggend.
- Vergrendelscherm en melding van Android: titel, hoes, knoppen en een tijdbalk (Media Session).
- Dubbeltik links/rechts = 10 s terug/vooruit, in het midden = volledig scherm.
- Afspeelsnelheid 0,5× tot 2× via de knop `1×`.
