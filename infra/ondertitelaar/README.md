# Automatic subtitles with Whisper on the RTX 3060 Ti

English · [Nederlands](README.nl.md)

The subtitler listens to films and episodes and puts a subtitle as
`<name>.<language>.whisper.srt` next to the video. It runs **locally** on the card with
[whisper.cpp](https://github.com/ggml-org/whisper.cpp) (MIT, with CUDA) and the open model
`large-v3-turbo`. Nothing leaves the network, except fetching the model once.

It only uses the card in the window of /beheer → Media → Automatic subtitles (by default minute
**20 to 35** of every hour) and **never at the same time as the upscaler**: whoever is busy goes
first. Design and workings: `docs/whisper.md`.

Everything below happens on the GPU node (192.168.1.20), in the platform LXC.

## 1. The card in the LXC

First do steps 1 to 3 of `infra/upscaler/README.md` (driver on the host, the card to the LXC,
NVIDIA container toolkit). If you already run the upscaler, this has been done.

## 2. Starting the subtitler

1. On /beheer → Media → Automatic subtitles: **Create token for the subtitler** and copy the
   token. Also turn it **On** there and check that the window is 20 to 35.
2. In the platform LXC on the GPU node:

```bash
cd /opt/platform/src/infra/ondertitelaar   # or wherever the repo is
cp .env.example .env && nano .env          # PLATFORM_URL and WHISPER_TOKEN
docker compose up -d --build               # the first time ±10 min (building whisper.cpp)
docker compose logs -f
```

3. Choose a film with the **Create subtitles** button on its page. In the next window it first
   fetches the model (±1.6 GB, once), then you see the job running on /beheer.

## What to expect

- `large-v3-turbo` on an RTX 3060 Ti: a 2-hour film in a few minutes (estimate; still to be
  measured on the card). Video memory ±2-3 GB; the limit is on /beheer (default 3072 MB).
- Temporary space in `work/`: only the audio (mono 16 kHz, ±230 MB for 2 hours).
- It recognises the language itself (on the first piece of 5 minutes); choose a fixed language on
  /beheer if that goes wrong. "Translate to English" always gives an English subtitle.
- A Whisper subtitle is not perfect: names and songs sometimes go wrong. If OpenSubtitles later
  finds a better one, delete the `.whisper.srt`.

## Problems

The log of this container is in Dutch; the messages are quoted as they appear.

- `de app weigert het token` (the app refuses the token): create a new token on /beheer and put
  it in `.env`.
- `te weinig vrij videogeheugen` (too little free video memory): AI-verslag is overrunning; it
  tries the next window.
- `sha256 klopt niet` (sha256 does not match): `WHISPER_MODEL_SHA256` in `.env` does not fit the
  model; leave it empty or set the right value (the log shows the sha256 of a fetched model).
- `Permission denied: '/work/…'` (before 8/12): the folder for `work/` or `models/` on the host
  was owned by root. Since bugfix round 1 of 8/12 the container starts as root, sets those
  folders to uid 10002 (`WHISPER_UID`) itself and then works as that user: rebuilding the image
  (`docker compose up -d --build`, or the role in ClusterForge) is enough. If it still starts as
  another user, it works in the container's /tmp and the log says so.
- A job that fails three times in a row on the same error is given up (`mislukt: …` (failed) in
  the log, with the reason on /beheer). That way it does not keep the card busy for the
  upscaler.
- `niets te doen (…)` (nothing to do): the reason is in brackets (off, outside the window,
  nothing in the queue, or the card belongs to the upscaler).
