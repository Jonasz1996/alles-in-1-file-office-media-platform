# QR-codes (plugin `qr-codes`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): een QR-code-generator in het
platform, zodat een losse QR-app niet meer nodig is.

## Wat het doet

Pagina **/qr** (menu **Meer → QR-codes**):

| Soort | Wat erin staat |
|---|---|
| Link | de link (zonder `https://` vult de pagina het aan) |
| Tekst | vrije tekst |
| Wifi | `WIFI:T:WPA;S:<naam>;P:<wachtwoord>;;` (WPA, WEP of open; verborgen netwerk) |
| Contact | vCard 3.0 (naam, bedrijf, functie, gsm, telefoon, e-mail, website, adres, notitie) |
| E-mail | `mailto:` met onderwerp en bericht |
| Sms | `SMSTO:<nummer>:<bericht>` |
| Telefoon | `tel:` |
| Locatie | `geo:<breedte>,<lengte>` (komma of punt), met een naam |
| Afspraak | iCalendar `VEVENT` (titel, begin, einde, plaats, omschrijving) |

Uiterlijk: kleur van de punten en van de drie hoeken (ogen), achtergrond of doorzichtig, punten
vierkant / afgerond / rondjes, hoeken vierkant / afgerond / rond, rand (standaard 4 punten zoals de
norm vraagt), foutcorrectie (L/M/Q/H). Een logo in het midden (PNG, JPG, SVG, WebP, hooguit 2 MB)
zet de foutcorrectie op minstens Q (H vanaf 20% breedte) en laat het vlak eronder vrij. Te weinig
contrast geeft een waarschuwing. De stijl (zonder logo) onthoudt de browser.

Bewaren als **PNG** (256 tot 4096 px) of **SVG**, naar de pc of in een map van Bestanden (dezelfde
vraag als bij Tools).

## Hoe

- Server: `POST /api/v1/qr-codes/matrix {text, ecc, boost}` → `{size, version, ecc, rows}`
  (`api/app/routers/qr_codes.py`, segno dat al in de app zit voor 2FA). Alleen de modules; te
  lang geeft 422 `qr_too_long`. Niet voor gasten.
- Browser: `web/src/qr/content.ts` (de inhoud per soort) en `web/src/qr/render.ts` (de SVG met
  stijl, ogen en logo); de PNG tekent een canvas uit die SVG.
- De snelle QR-tool bij **Tools → IT-tools** (plugin `tools`) blijft bestaan.

## Uit

Plugin uit: de route `/api/v1/qr-codes/*` is weg (404), het menu-item en de pagina ook. Er is niets
opgeslagen op de server.
