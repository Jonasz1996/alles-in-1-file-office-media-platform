# Spraakdienst voor Jarvis

[English](README.md) · Nederlands

De container `spraak` hoort bij de plugin **Jarvis** (docs/jarvis.md). Hij zet spraak om naar
tekst (whisper.cpp, dezelfde motor als de ondertitelaar) en tekst naar spraak (Piper). Alles op
de processor: **geen grafische kaart**. De RTX 3060 Ti blijft van de ondertitelaar, de upscaler
en het AI-verslag; de UHD 630 en de RTX 3080 Ti worden nooit gebruikt.

Het taalmodel zelf (de antwoorden) is de bestaande Ollama van de AI-assistent: Jarvis laadt
daar nooit een ander model en verandert niets aan keep_alive.

## Starten

Op een gewone node (of op de LXC van het platform zelf), met ±1 GB vrij geheugen en 4 kernen:

```sh
cd infra/spraak
cp .env.example .env        # SPRAAK_TOKEN invullen: openssl rand -hex 32
docker compose up -d --build
```

Daarna in het platform: **Beheer → Plugins → Jarvis** aanzetten en invullen:

- *Adres van de spraakdienst*: `http://<ip van de node>:8089`
- *Token van de spraakdienst*: hetzelfde als `SPRAAK_TOKEN`

De eerste start haalt het whisper-model (±190 MB) en de twee standaardstemmen (±60 MB elk) van
Hugging Face. De firewall moet daarvoor `huggingface.co` en `cdn-lfs.huggingface.co` (en
`cas-bridge.xethub.hf.co`) toelaten; daarna is er geen internet meer nodig. Zelf hosten kan met
`SPRAAK_MODEL_URL` en `SPRAAK_VOICE_URL`.

## Instellingen (.env)

| Variabele | Standaard | Wat |
|---|---|---|
| `SPRAAK_TOKEN` | (verplicht) | Het geheim tussen platform en dienst |
| `SPRAAK_MODEL` | `small-q5_1` | `base-q5_1` sneller, `medium-q5_0` beter maar ±3x trager |
| `SPRAAK_MODEL_SHA256` | leeg | Het model controleren na het ophalen |
| `SPRAAK_THREADS` | `4` | Kernen voor whisper |
| `SPRAAK_VOICES` | `nl_BE-nathalie-medium,en_GB-alan-medium` | Stemmen die meteen klaarstaan |
| `SPRAAK_CPUS` | `4` | Hoogstens zoveel kernen voor de container |

Andere stemmen: zie <https://rhasspy.github.io/piper-samples/> (bv. `nl_BE-rdh-medium`,
`nl_NL-mls-medium`, `en_US-ryan-high`). Kies ze per taal in de plugin; ze komen bij het eerste
gebruik vanzelf binnen.

## Privacy

De dienst bewaart niets: de audio en de tekst blijven in het geheugen van één verzoek. De log
noemt alleen hoe lang een stuk audio was en hoe lang het omzetten duurde. Alleen de app praat met
de dienst (met het token); de browser nooit rechtstreeks.

## In ClusterForge

Een stack `spraak` met deze map, één replica, poort 8089 alleen in het LAN, en een volume voor
`/models`. Geen GPU-reservering.
