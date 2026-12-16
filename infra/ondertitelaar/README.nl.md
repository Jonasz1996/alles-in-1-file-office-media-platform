# Automatische ondertitels met Whisper op de RTX 3060 Ti

[English](README.md) · Nederlands

De ondertitelaar luistert naar films en afleveringen en zet een ondertitel als
`<naam>.<taal>.whisper.srt` naast de video. Hij draait **lokaal** op de kaart met
[whisper.cpp](https://github.com/ggml-org/whisper.cpp) (MIT, met CUDA) en het open model
`large-v3-turbo`. Er gaat niets naar buiten, behalve één keer het model ophalen.

Hij gebruikt de kaart alleen in het venster van /beheer → Media → Automatische ondertitels
(standaard minuut **20 tot 35** van elk uur) en **nooit tegelijk met de upscaler**: wie bezig is,
gaat voor. Ontwerp en werking: `docs/whisper.md`.

Alles hieronder gebeurt op de GPU-node (192.168.1.20), in de LXC van het platform.

## 1. De kaart in de LXC

Doe eerst de stappen 1 tot 3 van `infra/upscaler/README.md` (driver op de host, de kaart naar de
LXC, NVIDIA container toolkit). Heb je de upscaler al draaien, dan is dit al gebeurd.

## 2. De ondertitelaar starten

1. Op /beheer → Media → Automatische ondertitels: **Token voor de ondertitelaar maken** en het
   token kopiëren. Zet daar ook **Aan** en kijk of het venster 20 tot 35 is.
2. In de LXC van het platform op de GPU-node:

```bash
cd /opt/platform/src/infra/ondertitelaar   # of waar de repo staat
cp .env.example .env && nano .env          # PLATFORM_URL en WHISPER_TOKEN
docker compose up -d --build               # de eerste keer ±10 min (whisper.cpp bouwen)
docker compose logs -f
```

3. Kies een film met de knop **Ondertitels maken** op zijn pagina. In het volgende venster haalt
   hij eerst het model op (±1,6 GB, één keer), daarna zie je de job op /beheer lopen.

## Wat je kunt verwachten

- `large-v3-turbo` op een RTX 3060 Ti: een film van 2 uur in enkele minuten (schatting; nog te
  meten op de kaart). Videogeheugen ±2-3 GB; de grens staat op /beheer (standaard 3072 MB).
- Tijdelijke ruimte in `work/`: alleen de audio (mono 16 kHz, ±230 MB voor 2 uur).
- De taal herkent hij zelf (op het eerste stuk van 5 minuten); kies op /beheer een vaste taal als
  dat misgaat. "Vertalen naar het Engels" geeft altijd een Engelse ondertitel.
- Een ondertitel van Whisper is niet perfect: namen en liedjes gaan soms mis. Vindt
  OpenSubtitles later een betere, verwijder dan de `.whisper.srt`.

## Problemen

- `de app weigert het token`: maak een nieuw token op /beheer en zet het in `.env`.
- `te weinig vrij videogeheugen`: het AI-verslag loopt uit; hij probeert het volgende venster.
- `sha256 klopt niet`: `WHISPER_MODEL_SHA256` in `.env` past niet bij het model; leeg laten of
  de juiste waarde zetten (de log toont de sha256 van een opgehaald model).
- `Permission denied: '/work/…'` (voor 8/12): de map voor `work/` of `models/` op de host was van
  root. Sinds bugfixronde 1 van 8/12 start de container als root, zet hij die mappen zelf op uid
  10002 (`WHISPER_UID`) en werkt hij daarna als die gebruiker: de image opnieuw bouwen
  (`docker compose up -d --build`, of de rol in ClusterForge) is genoeg. Start hij toch als een
  andere gebruiker, dan werkt hij in /tmp van de container en zegt de log dat.
- Een job die drie keer na elkaar op dezelfde fout stukloopt, geeft hij op (`mislukt: …` in de
  log, met de reden op /beheer). Zo houdt hij de kaart niet bezet voor de upscaler.
- `niets te doen (…)`: tussen haakjes staat waarom (uit, buiten het venster, niets in de rij, of
  de kaart is van de upscaler).
