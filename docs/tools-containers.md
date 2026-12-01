# Losse containers vervangen door het platform

Doel (Jonas, 30/11): IT-Tools, Stirling PDF en LibreTranslate (en dergelijke) als ingebouwde
functies in het platform, zodat die containers weg kunnen. Dit is de stand per container: wat
het platform al doet, wat nog ontbreekt en wanneer de container weg kan.

De containers zelf staan niet in deze repository (ze draaien naast het platform, in
ClusterForge). Weghalen doet Jonas zelf, als de lijst hieronder voor hem klopt.

## IT-Tools

| IT-Tools | In het platform (/tools) |
|----------|--------------------------|
| Token, hash, bcrypt*, UUID/ULID, wachtwoord, HMAC | Wachtwoord, Hash (met HMAC), UUID en ULID |
| Encrypt/decrypt tekst*, BIP39*, RSA-sleutels* | niet (zie onder) |
| OTP-codegenerator, Basic-auth | TOTP-codes, Basic-auth |
| JWT parser | JWT lezen |
| Base64 (tekst en bestand), URL encode/parse, HTML-entities | Base64, URL, HTML-entities |
| JSON prettify/minify, JSON ↔ CSV, JSON → YAML, XML formatter | JSON, CSV ↔ JSON, JSON naar YAML, XML |
| Case converter, slugify, text statistics, diff, lorem ipsum, list converter | Schrijfwijze, Regels bewerken, Tekst tellen, Tekstverschil, Lorem ipsum |
| Text to binary / unicode, NATO-alfabet, Romeinse cijfers | Tekst als bits, NATO-alfabet, Romeinse cijfers |
| Integer base converter, color converter, math evaluator, unit/temperature | Talstelsels, Kleur, Rekenmachine, Eenheden |
| Date-time converter, crontab, ETA/chronometer* | Tijdstempel, Datums, Cron |
| IPv4 subnet, IPv6 ULA, MAC generator, chmod, docker run → compose | IPv4-subnet, IPv6, MAC-adressen, chmod, docker run naar compose |
| HTTP status codes, MIME types | HTTP-statuscodes, MIME-types |
| QR-code (ook wifi) | QR-code |
| Regex tester | Reguliere expressie |

\* Niet gebouwd, met reden: encryptie, RSA en bcrypt vragen `crypto.subtle` (alleen op https;
het platform draait in het LAN op http) of een eigen implementatie van iets waar een fout echt
schade doet. BIP39, ETA en de stopwatch gebruikt hier niemand. Zegt Jonas dat hij er een mist,
dan komt die erbij.

**Kan weg:** na de PR met deel 7 van [tools.md](tools.md).

## Stirling PDF

| Stirling PDF | In het platform |
|--------------|-----------------|
| Merge, split, select/rearrange pages, remove pages, rotate | PDF's samenvoegen, PDF splitsen, Pagina's kiezen of herschikken, Pagina's weghalen, PDF draaien |
| Compress, images → PDF, PDF → images | PDF kleiner maken, Afbeeldingen naar PDF, PDF naar afbeeldingen |
| Page numbers, watermark, remove password, extract text | Paginanummers, Watermerk, Wachtwoord eraf, Tekst eruit |
| Office ↔ PDF | Documenten omzetten (via de office-server) |
| OCR, crop, multi-page layout, scale, blank pages, metadata, extract images, add image/stamp, flatten | volgt in de volgende PR (deel 8) |
| Add password, sign with certificate, compare, repair | nog niet: pypdfium2 kan niet versleutelen of ondertekenen |

**Kan weg:** na deel 8, tenzij Jonas een wachtwoord zetten of digitaal ondertekenen nodig heeft.

## LibreTranslate

Het platform doet de pagina, de bestanden (txt, md, srt, vtt) en de instellingen zelf, maar het
vertalen zelf gaat nog naar een LibreTranslate-server. **Kan weg:** pas als de eigen
vertaalmotor er is (OPUS-MT-modellen in het platform; zie deel 3 van [tools.md](tools.md)).
