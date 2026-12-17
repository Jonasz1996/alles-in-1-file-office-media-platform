# Demogegevens, schermafbeeldingen en de demo-GIF

[English](README.md) · Nederlands

De schermafbeeldingen en de GIF in de README en op de documentatiesite komen van een lege
demoserver met verzonnen gegevens, nooit van een echte installatie: geen echte namen, adressen,
IP's of hostnamen.

```bash
cd web && npm ci && npm run build && cd ..
tools/demo/demo.sh                 # schermafbeeldingen + docs/assets/demo.gif
DEMO_GIF=uit tools/demo/demo.sh    # alleen schermafbeeldingen
```

`demo.sh` start de API op `127.0.0.1:18080` met een nieuwe datamap in `/tmp`, zet de verplichte
tweestapsverificatie uit voor de demobeheerder en start `maak.mjs`, dat:

- de beheerder `admin@example.com` maakt (wachtwoord `demo-wachtwoord-123`, alleen voor de demo);
- verzonnen mappen en bestanden toevoegt (*Documents*, *Photos/Holiday 2026* met gegenereerde
  foto's, *Projects*, …);
- schermafbeeldingen neemt in het Engels en het Nederlands (1440×900 op schaal 2×) in
  `docs/assets/screenshots/`;
- met `--video` een korte rondleiding opneemt die `demo.sh` met ffmpeg omzet naar
  `docs/assets/demo.gif` (8 fps, 960 px breed).

Nodig: `uv`, `python3`, Node met Playwright, en `ffmpeg` voor de GIF. De datamap wordt achteraf
verwijderd.
