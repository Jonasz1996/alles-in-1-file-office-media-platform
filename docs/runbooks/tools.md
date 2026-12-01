# Runbook: Tools (/tools)

Wat de functies achter de tab **Tools** nodig hebben, welke grenzen er gelden, en wat je doet
als er iets misgaat. Wat elke tool doet, staat in [../tools.md](../tools.md).

Alles draait in de container van de app zelf: er komt geen container bij, en er zijn geen
nieuwe instellingen in `.env`. Alleen Vertalen heeft een adres nodig (hieronder).

## Wat waar draait

| Tool | Waar | Nodig |
|------|------|-------|
| Hulpjes (tekst, data, hashes, …) | in de browser | niets |
| QR-code | app (`segno`) | niets |
| PDF-tools | eigen proces per verzoek (`app.pdftools.work`) | pypdfium2, Pillow (al in de app); OCR: de mediaworker |
| Afbeeldingen omzetten | eigen proces per verzoek (`app.convert.work`) | Pillow, pillow-heif |
| Archieven | app, in een thread (zipfile, tarfile; 7z, rar en tar.zst met libarchive) | libarchive (in het image) |
| Documenten omzetten | de office-server (fase 4) | office aan |
| Vertalen | een server met de API van LibreTranslate | adres (en eventueel sleutel) |

Een "eigen proces" krijgt hooguit 2 GB geheugen (`RLIMIT_AS`) en 10 minuten. Een kapotte of
kwaadaardige PDF of afbeelding laat dan alleen dat proces vallen, niet de app.

## Grenzen

| Wat | Grens | Melding |
|-----|-------|---------|
| PDF-tools, omzetten en archieven samen | 2 tegelijk op de server, 1 per gebruiker | 429 "Even te druk" |
| PDF-tools | 500 MB per verzoek, 2000 pagina's | 413 / 422 |
| Afbeeldingen omzetten | 200 MB per bestand; pixels zoals de previews | 413 / 422 convert_too_big |
| Uitpakken | 10.000 items, 20 GB, het quotum, de helft van de vrije schijf min 2 GB | 422 / 413 |
| Inpakken | 50.000 items, 20 GB, de helft van de vrije schijf min 2 GB | 422 too_many / 413 |
| Documenten omzetten | 10 per 10 minuten per gebruiker (office) | 429 |
| Vertalen | 20.000 tekens per tekst, 2 MB per bestand | 413 / 422 |

Tijdelijke bestanden staan in `<DATA_ROOT>/blobs/.tmp` (naast de opslag) en worden na elk
verzoek weggegooid. Wat na een crash blijft staan, ruimt de app zelf op (zie Tijdelijke bestanden).

## Vertalen instellen

1. Log in als beheerder en open **Tools → Vertalen → Instellingen**.
2. Vul het adres van de LibreTranslate-server in, zoals de app hem ziet. Een naam als
   `http://libretranslate:5000` werkt alleen als die in hetzelfde Docker-netwerk zit; neem anders
   het IP-adres in het LAN, bijvoorbeeld `http://192.168.10.x:5000`.
3. Heeft de server een API-sleutel, vul die in. De sleutel wordt versleuteld bewaard en is daarna
   niet meer te zien; leeg laten bewaart de oude.

Bewaard in de tabel `setting`, rij `tools_translate`. Weghalen zet Vertalen uit:

```sql
DELETE FROM setting WHERE key = 'tools_translate';
```

**"De vertaalserver is niet bereikbaar":** test vanuit de container van de app, niet vanaf je
pc. De naam van de container hangt af van je installatie (single of ClusterForge):

```bash
docker exec -it <app-container> python -c "import urllib.request; print(urllib.request.urlopen('http://ADRES:5000/languages', timeout=5).read()[:200])"
```

## Problemen

- **"Even te druk; probeer het zo opnieuw" (429):** je hebt zelf al een zware bewerking lopen, of er lopen al twee (PDF,
  omzetten of archieven). Even wachten. Gebeurt het steeds, kijk dan in de logboeken van de app
  of er één blijft hangen; na 10 minuten stopt die vanzelf.
- **"Dit duurde te lang; probeer minder pagina's" (pdf_timeout):** de PDF is te groot voor 10 minuten. Splits hem eerst,
  of kies minder pagina's. Bij tekstherkenning (OCR): kies alleen de pagina's die je nodig hebt
  (enkele seconden per pagina).
- **"Tekstherkenning lukte niet" (pdf_ocr):** de mediaworker staat uit, is niet bereikbaar of
  heeft geen OCR (in /beheer zie je de mogelijkheden van de worker). Is hij even druk (de
  zoekindex gaat vóór), dan krijg je "Even te druk" (429): later opnieuw.
- **Uitpakken geeft "te groot" terwijl het quotum ruim is:** de schijf van de server is bijna
  vol. Uitpakken heeft tijdelijk twee keer de ruimte nodig. Maak ruimte vrij, of pak uit op je pc.
- **Documenten omzetten zegt dat office uit staat of niet bereikbaar is:** zie [office.md](office.md).
- **Snelkoppelingen weg of kapot:** ze staan in de tabel `setting`, rij `tools_shortcuts`.
  `DELETE FROM setting WHERE key = 'tools_shortcuts';` maakt de lijst leeg.

## Beveiliging

- Alles achter `/api/v1/tools/` vraagt een login. Wat met een bestand uit Bestanden werkt,
  controleert dezelfde rechten als Bestanden (lezen voor een kopie, schrijven voor vervangen).
- Namen uit een archief komen nooit als pad op de schijf: elk bestand krijgt een eigen
  tijdelijke naam. Paden met `..`, links en apparaten vallen weg.
- Het adres van Vertalen kan alleen een beheerder zetten. De app stuurt er alleen de tekst
  heen, nooit een login of cookie.

## Tijdelijke bestanden

Elke tool werkt in een eigen map onder `<data>/blobs/.tmp` en ruimt die zelf op. Wat een kill
(OOM, stroom weg) achterliet, ruimt `app/tmpclean.py` op: standalone bij het starten alles, in
het cluster bij het starten alleen wat ouder is dan 6 uur (de datamap is gedeeld; een andere node
kan nog bezig zijn), en op elke node elk uur wat ouder is dan 6 uur. Zie je daar toch veel staan,
kijk dan naar de log-regel "oude tijdelijke bestanden opgeruimd".
