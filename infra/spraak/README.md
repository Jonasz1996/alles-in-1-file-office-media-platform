# Speech service for Jarvis

English · [Nederlands](README.nl.md)

The container `spraak` belongs to the plugin **Jarvis** (docs/jarvis.md). It turns speech into
text (whisper.cpp, the same engine as the subtitler) and text into speech (Piper). Everything on
the processor: **no graphics card**. The RTX 3060 Ti stays with the subtitler, the upscaler and
AI-verslag; the UHD 630 and the RTX 3080 Ti are never used.

The language model itself (the answers) is the existing Ollama of the AI assistant: Jarvis never
loads another model there and changes nothing about keep_alive.

## Starting

On an ordinary node (or on the platform's own LXC), with ±1 GB free memory and 4 cores:

```sh
cd infra/spraak
cp .env.example .env        # fill in SPRAAK_TOKEN: openssl rand -hex 32
docker compose up -d --build
```

Then in the platform: turn on **Admin → Plugins → Jarvis** and fill in:

- *Address of the speech service*: `http://<ip of the node>:8089`
- *Token of the speech service*: the same as `SPRAAK_TOKEN`

The first start fetches the whisper model (±190 MB) and the two default voices (±60 MB each)
from Hugging Face. The firewall must allow `huggingface.co` and `cdn-lfs.huggingface.co` (and
`cas-bridge.xethub.hf.co`) for that; after that no internet is needed. Self-hosting is possible
with `SPRAAK_MODEL_URL` and `SPRAAK_VOICE_URL`.

## Settings (.env)

| Variable | Default | What |
|---|---|---|
| `SPRAAK_TOKEN` | (required) | The secret between platform and service |
| `SPRAAK_MODEL` | `small-q5_1` | `base-q5_1` faster, `medium-q5_0` better but ±3x slower |
| `SPRAAK_MODEL_SHA256` | empty | Check the model after fetching it |
| `SPRAAK_THREADS` | `4` | Cores for whisper |
| `SPRAAK_VOICES` | `nl_BE-nathalie-medium,en_GB-alan-medium` | Voices that are ready right away |
| `SPRAAK_CPUS` | `4` | At most this many cores for the container |

Other voices: see <https://rhasspy.github.io/piper-samples/> (e.g. `nl_BE-rdh-medium`,
`nl_NL-mls-medium`, `en_US-ryan-high`). Choose them per language in the plugin; they arrive by
themselves at first use.

## Privacy

The service keeps nothing: the audio and the text stay in the memory of one request. The log
only mentions how long a piece of audio was and how long the conversion took. Only the app talks
to the service (with the token); the browser never directly.

## In ClusterForge

A stack `spraak` with this folder, one replica, port 8089 in the LAN only, and a volume for
`/models`. No GPU reservation.
