# Losse containers vervangen door het platform

Doel (Jonas, 30/11): IT-Tools, Stirling PDF en LibreTranslate (en dergelijke) als ingebouwde
functies in het platform, zodat die containers weg kunnen. Dit is de stand per container: wat
het platform al doet, wat nog ontbreekt en wanneer de container weg kan.

De containers zelf staan niet in deze repository (ze draaien naast het platform, in
ClusterForge). Weghalen doet Jonas zelf, als de lijst hieronder voor hem klopt.

## IT-Tools

| IT-Tools | In het platform (/tools) |
|----------|--------------------------|
| Token, hash, bcrypt*, UUID/ULID, wachtwoord, HMAC, password strength | Wachtwoord, Hash (met HMAC), UUID en ULID, Wachtwoordsterkte |
| Encrypt/decrypt tekst*, BIP39*, RSA-sleutels* | niet (zie onder) |
| OTP-codegenerator, Basic-auth | TOTP-codes, Basic-auth |
| JWT parser | JWT lezen |
| Base64 (tekst en bestand), URL encode/parse, HTML-entities | Base64, URL, HTML-entities |
| JSON prettify/minify, JSON diff, JSON ↔ CSV, JSON → YAML, TOML ↔ JSON, XML formatter, SQL prettify, Markdown → HTML | JSON, JSON vergelijken, CSV ↔ JSON, JSON naar YAML, TOML, XML, SQL opmaken, Markdown naar HTML |
| Case converter, slugify, text statistics, diff, lorem ipsum, list converter | Schrijfwijze, Regels bewerken, Tekst tellen, Tekstverschil (per regel of per woord), Lorem ipsum, Lijsten vergelijken |
| Text to binary / unicode, NATO-alfabet, Romeinse cijfers, numeronym, string obfuscator, Unicode-tekens | Tekst als bits, NATO-alfabet, Romeinse cijfers, Numeronym, Tekst verbergen, Tekens bekijken |
| Integer base converter, color converter, math evaluator, unit/temperature, percentage, IBAN validator | Talstelsels, Kleur, Rekenmachine, Eenheden, Percentage, IBAN controleren |
| Date-time converter, crontab, ETA/chronometer* | Tijdstempel, Datums, Cron |
| IPv4 subnet, IPv6 ULA, MAC generator, chmod, docker run → compose | IPv4-subnet, IPv6, MAC-adressen, chmod, docker run naar compose |
| HTTP status codes, MIME types, user-agent parser, keycode info | HTTP-statuscodes, MIME-types, User-agent lezen, Toetscodes |
| QR-code (ook wifi) | QR-code (SVG en PNG); daarbovenop Streepjescode (Code 128, EAN-13) |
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
| OCR, crop, multi-page layout, scale to page size, remove blank pages | Tekstherkenning (OCR), Bijsnijden, Per vel of boekje, Schalen naar A4, Lege pagina's weg (deel 8) |
| Extract images, add image/stamp, flatten | Afbeeldingen eruit, Logo of afbeelding erop, Formulier vastzetten (deel 8) |
| Sign (getekende handtekening), add pages from another PDF | Handtekening zetten, Pagina's invoegen |
| OCR op een afbeelding (image → text) | Tekst uit afbeelding (ook vanuit Bestanden) |
| Compare, get info on PDF | PDF's vergelijken, PDF-info |
| Redact (zoekwoorden en vakken), remove metadata | PDF weglakken (zoekwoorden, getekende vakken of met getallen), PDF-metadata wissen |
| Select pages met voorbeelden | Paginavoorbeelden bij kiezen en weghalen |
| Add password, sign with certificate (digitaal), change metadata (nieuwe waarden), repair | niet: pypdfium2 kan niet versleutelen, ondertekenen of metadata schrijven (wissen kan wel) |

**Kan weg:** zodra de stapel tot en met de paginavoorbeelden gemerged is, tenzij Jonas een
wachtwoord zetten, digitaal ondertekenen of metadata wijzigen nodig heeft (dat zou een extra bibliotheek vragen, zoals pikepdf).

## LibreTranslate

Het platform doet de pagina, de bestanden (txt, md, srt, vtt) en de instellingen zelf, maar het
vertalen zelf gaat nog naar een LibreTranslate-server. **Kan weg:** pas als de eigen
vertaalmotor er is (OPUS-MT-modellen in het platform; zie deel 3 van [tools.md](tools.md)).

## Stand 30/11 laat

Alles hierboven zit in de stapel PR's van de Tools-thread (zie `docs/backlog-tools.md`, rondes 1
tot 6; de merge-volgorde staat onderaan dat bestand). Na die merge:

| Container | Kan weg? | Wat er nog ontbreekt |
|-----------|----------|----------------------|
| IT-Tools | ja | alleen wat met een sterretje staat (encryptie, RSA, bcrypt, BIP39, stopwatch) |
| Stirling PDF | ja, tenzij je het hieronder nodig hebt | wachtwoord zetten, digitaal ondertekenen, metadata nieuwe waarden geven |
| LibreTranslate | nee | de eigen vertaalmotor (OPUS-MT): de modellen zijn vanuit de bouwomgeving niet op te halen |

Extra's die geen van de drie had: favicon-pakket, collage, foto-informatie, kleuren uit een
afbeelding, tekst op foto's, exact formaat.
