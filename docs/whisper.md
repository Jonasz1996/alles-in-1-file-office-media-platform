# Automatische ondertitels met Whisper

Idee van Jonas (30-11-2026): ondertitels lokaal maken met Whisper op de RTX 3060 Ti, binnen het
GPU-venster (:20-:35). Zelfde opzet als de AI-upscaling (`docs/fase-11/ai-upscaling.md`).

## Onderdelen

| Waar | Wat |
|------|-----|
| `api/app/arr/whisper.py` | instellingen (`arr_settings` → `whisper`), token (alleen sha256), de kaart delen met de upscaler, "automatisch" |
| `api/app/routers/arr_whisper.py` | rij voor beheerders, instellingen, en de API van de ondertitelaar (`/api/v1/whisper`) |
| `api/migrations/versions/0025_whisper.py` | tabel `arr_whisper` (de rij) |
| `infra/ondertitelaar/` | de container: whisper.cpp met CUDA, ffmpeg, `ondertitelaar.py` (alleen standaardbibliotheek) |
| `web/src/admin/WhisperBlock.tsx` | /beheer → Media → Automatische ondertitels |
| `web/src/media/WhisperButton.tsx` | knop **Ondertitels maken** op de pagina van een film of aflevering (beheerders) |

## Werking

1. Een beheerder zet een video in de rij (knop), of de app doet het zelf met **Automatisch**:
   elke 30 minuten hooguit 5 films/afleveringen **zonder ondertitel in de doeltaal** (standaard
   Nederlands; zonder doeltaal: zonder enige ondertitel), de nieuwste eerst, en niet als het
   geluid al in die taal is. Zoeken er bronnen (OpenSubtitles, plugin Extra ondertitelbronnen),
   dan pas als die al zochten en niets vonden. Met **Eerst vertalen** vertaalt het platform eerst
   een ondertitel in een andere taal als die er is, zonder de kaart (`docs/ondertitels.md`).
   Elke video één keer.
2. De ondertitelaar vraagt elke minuut werk (`claim`). De app geeft alleen werk als het aan staat,
   het venster open is (`seconds_left`) en de upscaler de kaart niet gebruikt (een upscale-job
   `running` die zich in de laatste 3 minuten meldde). Andersom krijgt de upscaler geen werk
   zolang een Whisper-job bezig is. Eén job tegelijk; een job die al liep gaat voor (hervatten).
3. ffmpeg haalt alleen de audio uit de video (rechtstreeks via `/source`, met het token), mono
   16 kHz. De audio gaat in stukken van 5 minuten door `whisper-cli` op de GPU. Voor elk stuk:
   genoeg tijd over in het venster (vorige stuk × 1,5) en genoeg vrij videogeheugen? Anders
   stoppen tot het volgende venster.
4. Na het eerste stuk ligt de taal vast (`detected`), zodat de hele film in één taal blijft.
5. Klaar: de stukken samen (tijden verschoven, opnieuw genummerd, ruis als "♪" of "[Music]" en
   dubbele regels weg) en als `PUT /result?lang=<taal>` naar de app. Die zet
   `<naam>.<taal>.whisper.srt` naast de video, als de eigenaar van de video (zoals OpenSubtitles).
   De scanner koppelt hem aan de video (`whisper` in de naam is een onbekend woord en telt niet
   mee voor de taal) en de speler toont hem.

## Grenzen

- Whisper zelf vertaalt alleen naar het Engels. Naar een andere doeltaal (Nederlands) vertaalt
  het platform het resultaat daarna met de vertaalmotor van Tools → Vertalen (taak
  `ondertitels.vertalen`, `api/app/arr/subfill.py`): `<naam>.nl.whisper.srt`.
- Een `.whisper.srt` telt als ondertitel in die taal: de bronnen zoeken voor die taal daarna
  niet meer.
- Het model komt van huggingface.co (`WHISPER_MODEL_URL`); met `WHISPER_MODEL_SHA256` controleert
  de ondertitelaar het.
- Single-node zonder kaart: alles blijft werken; zonder ondertitelaar blijft de rij gewoon staan.

## Cluster (ClusterForge)

Geen wijziging aan het ClusterForge-template nodig: de migratie 0025 loopt mee met de gewone
update, en de ondertitelaar is (zoals de upscaler) een losse container op jbogaertmedia2 die met
`PLATFORM_URL` naar de VIP praat.
