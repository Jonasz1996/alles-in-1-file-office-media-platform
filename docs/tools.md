# Tools (/tools)

Een tab **Tools** in de balk bovenaan, voor iedereen die is ingelogd (ook een gast). Doel: de
functies van IT-Tools, Stirling PDF en LibreTranslate zelf in het platform, zodat die containers
weg kunnen. Alles is zelf gebouwd, zonder extra bibliotheken.

## Deel 1: hulpjes in de browser en snelkoppelingen

Alles draait in de browser: wat je invult, gaat niet naar de server. Uitzondering: de QR-code
(de server maakt de SVG met `segno`, dat er al was voor 2FA).

| Groep | Tools |
|-------|-------|
| Tekst | regex, schrijfwijze (camelCase, slug, …), regels bewerken, tekst tellen, tekstverschil, lorem ipsum |
| Data en formaten | Base64 (ook bestanden), URL coderen en in stukken, HTML-entities, JSON, CSV ↔ JSON |
| Beveiliging | JWT lezen, hashes (MD5, SHA-1, SHA-256, SHA-512, HMAC), UUID v4/v7 en ULID, wachtwoord, QR-code (ook wifi) |
| Getallen, tijd en kleur | tijdstempel, talstelsels, kleur (hex/rgb/hsl en contrast) |
| Netwerk en systeem | IPv4-subnet, chmod |

De hashes zijn eigen code (`web/src/tools/lib/hash.ts`), niet `crypto.subtle`: die bestaat alleen
op https, en het platform draait in het LAN ook op gewoon http. Kopiëren werkt om dezelfde reden
ook zonder `navigator.clipboard`.

**Snelkoppelingen**: bovenaan /tools, naar diensten die nog niet in het platform zitten (een
andere container). Een beheerder past ze aan met **Snelkoppelingen bewerken**; ze staan in de
tabel `setting`, rij `tools_shortcuts` (geen migratie).

API (`api/app/routers/tools.py`):

- `GET /api/v1/tools/shortcuts` → `{items, can_edit}`
- `PUT /api/v1/tools/shortcuts` `{items}` (beheerder; hooguit 50, alleen http(s))
- `POST /api/v1/tools/qr` `{text, ecc}` → `image/svg+xml`

Een nieuwe tool: een regel in `web/src/tools/registry.ts`, een component, en
`tools.items.<id>` in `web/src/i18n/areas/tools.{nl,en}.ts`.

## Deel 2: PDF-tools (Stirling-achtig)

Twaalf bewerkingen in de groep **PDF** op /tools: samenvoegen (ook met afbeeldingen ertussen),
splitsen (per pagina, per aantal, per bereik), pagina's kiezen of herschikken, pagina's weghalen,
draaien, kleiner maken, afbeeldingen naar PDF (A4, Letter of zo groot als de foto), PDF naar
afbeeldingen (PNG/JPG), paginanummers, watermerk, wachtwoord eraf en de tekst eruit.

- Bronnen: van je computer (uploaden) of uit Bestanden: kies PDF's of foto's en dan
  **PDF-tools…** in het actiemenu (`/tools/pdf-…?ids=`).
- Resultaat: downloaden, of (met bestanden uit Bestanden) **Opslaan in Bestanden**: naast het
  eerste bestand, met de bewerking in de naam ("rapport (gedraaid).pdf"); het origineel blijft.
- Het werk doet `api/app/pdftools/work.py` in een eigen proces (geheugen hooguit 2 GB, 10 min),
  met alleen pypdfium2 en Pillow die er al waren. Hooguit 2 tegelijk (anders 429), samen 500 MB.
- Kleiner maken zet elke pagina opnieuw als JPEG (sterk bij scans en foto's; tekst wordt beeld).
  Wordt het niet kleiner, dan komt het origineel terug.

API: `POST /api/v1/tools/pdf/{op}` (multipart: `files`, `ids`, `opts` als JSON, `save`) en
`POST /api/v1/tools/pdf/info` (aantal pagina's).
