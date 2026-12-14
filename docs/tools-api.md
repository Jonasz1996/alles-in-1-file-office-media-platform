# Tools: de API op één plek

Alle routes van /tools, met invoer, grenzen en foutcodes. De uitleg per tool staat in
[`tools.md`](tools.md), de handleiding in [`handleiding/tools.md`](handleiding/tools.md). Fouten
hebben de vorm `{"detail": {"code", "message"}}`; de web-app vertaalt `code`.

## Algemeen

- **Inloggen:** elke route vraagt een sessie. Snelkoppelingen wijzigen en de vertaalinstellingen
  zijn alleen voor beheerders.
- **Groottegrens vooraf** (`app/bodylimit.py`): onder `/api/v1/tools/` weigert de server een te
  grote body meteen met 413 `too_large`, nog vóór het uploaden (PDF 501 MB, omzetten 201 MB,
  audio en video omzetten 4 GB, OCR 51 MB, vertalen 3 MB, de rest 1 MB).
- **Zware tools** (PDF, omzetten, favicon, collage, animatie, foto-informatie, archieven, OCR): hooguit 1 per gebruiker en 2
  op de server tegelijk (`pdf_tools.SLOTS`; in `.env`: `TOOLS_SLOTS_TOTAL`, `TOOLS_SLOTS_PER_USER`), anders meteen 429 `rate_limited`. Te zien in
  `/metrics` (`platform_tools_running`, `platform_tools_slots_total`, `platform_tools_slots_per_user`, `platform_tools_runs_total{kind}`, `platform_tools_seconds{kind}`, `platform_tools_pdf_op_seconds{op}`, `platform_tools_translate_total{kind}`, `platform_tools_translate_chars_total{kind}`, `platform_tools_translate_errors_total{kind,code}`, `platform_tools_convert_total{format}`,
  `platform_tools_refused_total`).
- **Werkprocessen:** PDF en omzetten draaien in een eigen proces met een geheugengrens; een
  kapot bestand laat hooguit dat proces vallen. Tijdelijke mappen ruimt `app/tmpclean.py` op.
- **Bron:** een upload (`file`/`files`) of een bestand uit Bestanden (`id`/`ids`), met de
  gewone leesrechten. Opslaan naast het origineel vraagt schrijfrecht in die map (anders komt
  het in je eigen hoofdmap).

## Routes

| Route | Invoer | Antwoord | Foutcodes (naast de algemene) |
|-------|--------|----------|-------------------------------|
| `GET /api/v1/tools/shortcuts` | | `{items, can_edit}` | |
| `PUT /api/v1/tools/shortcuts` | `{items: [{name, url, description}]}`, hooguit 50, alleen http(s) | `{items, can_edit}` | 403 (geen beheerder), 422 |
| `POST /api/v1/tools/qr` | `{text}` (1 tot 2000 tekens) | SVG | 422 |
| `POST /api/v1/tools/pdf/{op}` | multipart: `files` en/of `ids` (hooguit 100, samen 500 MB), `opts` (JSON), `save` | PDF, zip of `201 {nodes}`; `info`/`inspect` geven JSON | `pdf_unreadable`, `pdf_password`, `pdf_pages`, `pdf_too_many`, `pdf_image`, `pdf_ocr`, `pdf_ocr_locked`, `pdf_ocr_pages`, `pdf_no_images`, `pdf_no_bookmarks`, `pdf_no_attachments`, `pdf_no_text`, `pdf_redact_none`, `pdf_redact_many`, `pdf_timeout` (504) |
| `POST /api/v1/tools/convert/image` | multipart: `file` of `id` (200 MB), `opts` (JSON), `mode` download/copy/replace, `logo` (een afbeelding, 20 MB, met `opts.logo`) | afbeelding of `201 NodeOut` | `convert_unreadable`, `convert_too_big`, `convert_failed`, `convert_ext`, `convert_logo` |
| `POST /api/v1/tools/convert/info` | multipart: `file` of `id` | `{format, width, height, mode, frames, icc, icc_name, bits, alpha, dpi, exif, gps, place}` | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/favicon` | multipart: `file` of `id` (200 MB), `opts` (`fit` pad/crop, `background` #rrggbb, `name`), `save` (met `id`) | zip of `201 NodeOut` ("<naam> favicon.zip") | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/collage` | multipart: `files` en/of `ids` (2 tot 20, samen 200 MB), `opts` (`layout` row/column/grid, `size`, `gap`, `cols`, `background`, `format` jpg/png/webp, `radius` (ronde hoeken, 0 tot 50 % van de korte kant), `caption` (onderschrift, hooguit 200 tekens), `order` (indexen in eerst de uploads, dan de ids)), `save` (alleen met `ids`) | JPG, PNG of WebP, of `201 NodeOut` naast de eerste | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/animate` | multipart: `files` en/of `ids` (2 tot 100, samen 200 MB), `opts` (`size` 50 tot 1000, `delay` ms per beeld 20 tot 10000, `loop` true/false, `direction` forward/reverse/bounce, `background`, `format` gif/webp, `colors` (2 tot 256, alleen GIF: minder kleuren, kleiner), `fade` (0 tot 5 tussenbeelden die overvloeien), `order` zoals bij collage; alle beelden samen hooguit 40 megapixel), `save` (alleen met `ids`) | GIF of WebP (`animatie.<ext>`), of `201 NodeOut` naast de eerste | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/ocr` | multipart: `file` of `id` (50 MB) | `{text, words}` | `pdf_ocr`, `pdf_image` |
| `GET/PUT /api/v1/tools/translate/config` | adres en sleutel van LibreTranslate (beheer) | | |
| `POST /api/v1/tools/translate` | `{text, source, target}` (20.000 tekens) | `{text, detected}` | 503 `translate_off`, `translate_unreachable`; 502 `translate_failed` |
| `POST /api/v1/tools/translate/file` | multipart: `file` of `id` (2 MB), `source`, `target` | het vertaalde bestand | `translate_format` en die van hierboven |
| `POST /api/v1/tools/archive/pack` | `{ids, name, format}` | `201 NodeOut` | `too_many`, `album`, 413 `archive_too_big`, `no_room` |
| `POST /api/v1/tools/archive/extract` | `{id}` | `201 NodeOut` (de nieuwe map) | `archive_unreadable`, `archive_too_many`, `archive_empty`, 413 |
| `POST /api/v1/tools/media/convert` | multipart: `file` of `id` (4 GB), `opts` (JSON: `target` mp4/mov/mkv/webm/gif/mp3/m4a/aac/ogg/opus/flac/wav, `video`, `audio`, `height` 0 of 144 tot 2160, `quality` hoog/normaal/klein, `audio_k` 32 tot 320, `fps` 0 tot 60, `start_s`, `end_s`, `speed` 0.5/1/1.5/2, `mono`, `normalize`), `mode` download/copy (copy: naast het origineel, alleen met `id`) | `202 JobOut` (`{id, name, target, state, percent, error, result, download}`); de mediaworker zet om, hooguit 2 tegelijk op de server en 10 onafgewerkte per gebruiker | 403 `read_only`, 404, 413, 422 `not_a_file`, `convert_unreadable`, `convert_no_video`, `convert_no_audio`, 429 `rate_limited`, 503 `convert_no_worker` |
| `GET /api/v1/tools/media/jobs` | | `[JobOut]` van jezelf, nieuwste eerst (in het geheugen: na een herstart weg) | |
| `GET /api/v1/tools/media/jobs/{job_id}/download` | | het bestand (mode download, state done; een uur klaar) | 404 |
| `DELETE /api/v1/tools/media/jobs/{job_id}` | | 204: stoppen en weghalen | 404 |
| `GET /api/v1/tools/mac/vendor` | `?mac=` (een MAC-adres of de eerste helft, 6 tot 12 hexcijfers, met of zonder `:`, `-` of `.`) | `{prefix, vendor, address, block}`, `vendor` null als niemand het blok heeft; `local` bij een lokaal beheerd adres (willekeurig, privé-wifi). De lijsten van de IEEE komen bij het eerste gebruik en na 30 dagen opnieuw | 422 `invalid_input`, 503 `mac_no_data` |

Documenten omzetten gebruikt de office-route van fase 4
(`POST /api/v1/office/files/{id}/convert-to`).

## Voorbeelden met curl

Inloggen geeft een access-token (een kwartier geldig; met 2FA ook `"code"`). Zet het in een
variabele en stuur het mee als `Authorization: Bearer`. `jq` haalt het token uit het antwoord.

```sh
SERVER=http://192.0.2.10
TOKEN=$(curl -s "$SERVER/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"email": "jij@example.org", "password": "..."}' | jq -r .access_token)
```

Twee PDF's samenvoegen (de volgorde is die van de `files`):

```sh
curl -s "$SERVER/api/v1/tools/pdf/merge" -H "Authorization: Bearer $TOKEN" \
  -F files=@deel1.pdf -F files=@deel2.pdf -o samen.pdf
```

Een foto naar WebP, hooguit 1600 px, zonder plaatsgegevens:

```sh
curl -s "$SERVER/api/v1/tools/convert/image" -H "Authorization: Bearer $TOKEN" \
  -F file=@foto.heic -F 'opts={"format": "webp", "max_side": 1600, "strip": "gps"}' -o foto.webp
```

Een collage van twee foto's naast elkaar, 600 px hoog:

```sh
curl -s "$SERVER/api/v1/tools/convert/collage" -H "Authorization: Bearer $TOKEN" \
  -F files=@a.jpg -F files=@b.jpg -F 'opts={"layout": "row", "size": 600}' -o collage.jpg
```

Met een bestand uit Bestanden in plaats van een upload: `-F ids=<id>` (PDF, collage) of
`-F id=<id>` (omzetten). Bij een fout is het antwoord JSON (`-o` schrijft dan die JSON weg; met
`-f` stopt curl met een foutcode).

## PDF-bewerkingen (`op`)

Een bereik (`spec`): `1-3, 5, 8-` (8- tot het einde), `5-1` (achteruit), `r` (alles omgekeerd),
`even` en `oneven` (of `odd`). Leeg is alle pagina's.

Een wachtwoord (`password`) geldt bij elke bewerking voor de (eerste) PDF. De tabel volgt
`OPS` in `app/routers/pdf_tools.py`; een test controleert dat elke bewerking erin staat.

| `op` | Wat | Opties |
|------|-----|--------|
| `merge` | alle bronnen achter elkaar (PDF's en afbeeldingen door elkaar) | `interleave` (precies twee PDF's, voorkanten en achterkanten om en om), `reverse` (standaard `true`: achterkanten van achter naar voor) |
| `insert` | de pagina's van de tweede PDF in de eerste | `after` (0 = vooraan), `spec` (van de tweede) |
| `pages` | alleen deze pagina's, in deze volgorde (ook herschikken) | `spec` |
| `remove` | deze pagina's weg | `spec` |
| `split` | een PDF per pagina, per aantal, per bereik of per bladwijzer (zip) | `mode` each/every/ranges/bookmarks, `n`, `spec`, `level` 1 tot 3 (fout `pdf_no_bookmarks`) |
| `rotate` | draaien | `angle` 90/180/270 en `spec`, of `pages` (`{"3": 90}` per pagina) |
| `images` | afbeeldingen naar één PDF | `size` a4/letter/fit, `margin` (mm), `landscape` |
| `to_images` | elke pagina als afbeelding (zip) | `format` png/jpg, `dpi`, `spec` |
| `compress` | kleiner: elke pagina als JPEG opnieuw | `dpi`, `quality`, `gray` (grijstinten) |
| `unlock` | het wachtwoord eraf | `password` |
| `stamp` | paginanummers of een watermerk | `kind` numbers/text, `text` (`{n}`, `{total}`, `{date}`), `position`, `size`, `opacity`, `start`, `spec` |
| `text` | de tekst eruit als .txt | |
| `crop` | marges eraf | `top`, `right`, `bottom`, `left` (mm), `spec` |
| `nup` | 2, 4, 6 of 9 pagina's per vel, of een boekje | `n` 2/4/6/9, `booklet` (alleen bij 2: volgorde voor een geniet boekje, aangevuld tot een viervoud) |
| `scale` | elke pagina naar een formaat | `size` a4/letter, `landscape` |
| `blank` | (bijna) lege pagina's weg | `level` (%) |
| `add_blank` | lege pagina's invoegen | `spec` (na welke, leeg = na elke), `count` 1 tot 10; of `to_multiple` 2/4 (achteraan aanvullen tot een veelvoud) |
| `ocr` | een onzichtbare tekstlaag over scans (via de mediaworker) | `layers` |
| `extract_images` | de afbeeldingen eruit (zip) | `spec` |
| `add_image` | een afbeelding (logo, handtekening) op de pagina's; de tweede bron is de afbeelding | `position`, `width` (mm), `margin` (mm), `opacity`, `spec` |
| `flatten` | formuliervelden en opmerkingen vast in de pagina | |
| `redact` | weglakken (de pagina wordt een beeld) | `find`, `match_case`, `boxes`, `dpi` |
| `strip_meta` | de metadata eraf | |
| `protect` | een wachtwoord en/of rechten erop (AES-256) | `user_password` (om te openen), `owner_password` (zonder: een willekeurig), `print`, `copy`, `modify`, `annotate`, `forms` (standaard `true`) |
| `metadata` | titel, auteur en zo wijzigen (ook in de XMP) | `title`, `author`, `subject`, `keywords`, `creator`, `producer`; weggelaten = zo laten, `""` = weghalen |
| `repair` | herstellen: opnieuw opbouwen; lukt dat niet, dan de pagina's naar een nieuwe PDF | |
| `sanitize` | opschonen | `js` (standaard `true`), `files` (bijlagen, standaard `true`), `links`, `xmp` |
| `remove_annots` | alle opmerkingen weg | `forms` (ook de formuliervelden) |
| `overlay` | de pagina's van de tweede PDF over of onder die van de eerste (briefpapier) | `mode` over/under, `repeat` cycle/first/once |
| `single_page` | alle pagina's onder elkaar op één lange pagina | |
| `split_size` | in delen van hooguit zoveel MB (zip) | `max_mb` 0,1 tot 500 (standaard 10) |
| `attach` | de andere bronnen als bijlage in de eerste PDF | (`names` vult de route in) |
| `attachments` | de bijlagen eruit, elk een eigen bestand (fout `pdf_no_attachments`) | |
| `bookmarks` | de bladwijzers vervangen (een lege lijst: alle weg) | `toc` (`[{title, level, page}]`) |
| `export` | naar Word, Excel, CSV, HTML of Markdown (fout `pdf_no_text` zonder tekstlaag: eerst `ocr`) | `format` docx/xlsx/csv/html/md |
| `recolor` | kleuren aanpassen (de pagina's worden beelden) | `mode` invert/gray/bw/sepia/contrast, `dpi`, `threshold` (bij bw, 1 tot 254) |
| `scan` | laten lijken op een scan | `color`, `dpi`, `strength` licht/normaal/sterk |
| `remove_images` | alle afbeeldingen eruit, tekst en vormen blijven (fout `pdf_no_images`) | |
| `javascript` | alle JavaScript in de PDF als tekst | |
| `info` | aantal pagina's en of er een wachtwoord op zit (JSON) | |
| `inspect` | alles over de PDF (JSON) | |
| `thumbs` | paginavoorbeelden als data-URL's (JSON) | `height` 40 tot 200, `start`, `count` (de web-app vraagt eerst 12, dan de rest) |

## Opties bij omzetten (`opts` van convert/image)

`format`, `quality`, `target_kb` (hooguit zoveel KB), `max_side` of `percent`, `size {w, h, fit: crop|pad|stretch}`, `rotate`,
`flip`, `straighten` (rechtzetten, -45 tot 45 graden, met bijsnijden), `crop {x, y, w, h}` of `aspect`, `auto` (automatisch verbeteren: contrast en kleurzweem), `warmth` (kleurtemperatuur, -100 kouder tot 100 warmer), `gray`, `sepia`, `invert`, `blur` (0 tot 10) en `pixelate` (0 tot 20) in % van de korte kant, `brightness`, `contrast`, `sharpness`, `saturation` (verzadiging, 0 grijs tot 300, 100 = gelijk), `denoise` (ruis verminderen, 0 tot 3), `vignette` (hoeken donkerder, 0 tot 100), `gamma` (20 tot 500 %, 100 = gelijk), `posterize` (1 tot 7 bits per kleur), `effect` (`emboss`, `contour`, `edges` of `sketch`), `keep_color {color, tolerance}` (één kleur behouden, de rest grijs; tolerantie 1 tot 90 graden),
`mark {text, position (ook `tile`: herhaald en schuin over de hele foto), size, opacity}`, `logo {position, size (% van de breedte, 5 tot 80), opacity}` (met het bestand `logo`), `transparent {color, tolerance}` (één kleur doorzichtig, marge 0 tot 100 %), `round`, `border {size, color}`, `strip` (`gps` of `all`), `shift_date` (minuten, + of -, hooguit 100 jaar: DateTime, DateTimeOriginal en DateTimeDigitized). Volgorde in de werker:
rechtzetten (EXIF), bijsnijden, exact formaat of verkleinen, draaien, spiegelen en scheefstand, bewerken,
doorzichtige kleur, rond, tekst erop, kader, metadata. Een test controleert dat elke optie hier
staat.
