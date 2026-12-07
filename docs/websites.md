# Websites volgen (plugin `websites`)

Stand: 7-12-2026. Vraag van Jonas: changedetection.io vervangen. Websites om de zoveel tijd laten
ophalen, de versies bewaren, de verschillen tonen en bijhouden, en het liefst werken met de
Chrome-extensie van changedetection.io (of een eigen extensie die later meer kan).

## Wat het doet

- **Websites** in het hoofdmenu (groep Meer): een lijst met labels; per website de verschillen
  tussen twee versies (standaard de laatste twee), alle versies met hun tekst, Nu controleren,
  Pauzeren, Wijzigen en Verwijderen. Een blauw bolletje = een wijziging die je nog niet zag.
- Per website: adres, naam (leeg = titel van de pagina), label, hoe vaak (5 minuten tot 1 week,
  standaard elk uur), een **filter** (CSS-selector zoals `#prijs` of `div.product > span`, of
  XPath zoals `//div[@id='prijs']`), regels die je wilt **negeren** (bv. een datum of teller) en
  of je een **melding** wilt. Met **Voorbeeld** zie je meteen welke tekst de server overhoudt.
- Bij een wijziging: een melding (soort `website`, met een link naar de verschillen). Staan de
  plugins `ntfy` of `mail` aan, dan gaat ze ook daarheen (haak `notification_added`).

## Hoe

- `app/websites.py`: ophalen (httpx, hoogstens 5 MB, doorverwijzingen gevolgd, alleen tekst, HTML,
  JSON en XML), vergelijken op de sha256 van de tekst, snapshot bewaren, melding. De taak
  `app.websites:loop` kijkt elke 20 s welke websites aan de beurt zijn (hoogstens 20 per ronde,
  4 tegelijk). In het cluster draait de taak op elke node; een website wordt eerst geclaimd
  (UPDATE van `next_check_at` met de oude waarde in de WHERE), zodat er één node ophaalt.
- `app/websites_text.py`: alleen de standaardbibliotheek. HTML wordt tekst (script, style, svg en
  head vallen weg; een nieuwe regel na elk blokelement). JSON wordt ingesprongen met gesorteerde
  sleutels. Verschillen met `difflib`, met 3 regels context.
- Tabellen `web_watch` en `web_snapshot` (**migratie 0046**). Hoogstens 100 versies per website.
  Weg met de gebruiker of de website (CASCADE). Uit of verwijderd: de tabellen en gegevens blijven.
- Plugin-optie **Alleen adressen op internet** (standaard uit): dan haalt de server niets uit het
  eigen netwerk op (ook niet na een doorverwijzing).
- Er draait **geen browser**: een pagina die haar inhoud alleen met JavaScript opbouwt, ziet de
  server leeg. Vaak heeft zo'n site een JSON-adres dat je wel kunt volgen.

## De Chrome-extensie

Gekozen: **compatibel met de bestaande extensie** van changedetection.io (Chrome Web Store,
`kefcfmgmlhmankjmnbijimhofdjekbop`, broncode Apache-2.0 op GitHub). Waarom: ze werkt meteen, komt
met updates uit de Web Store, en een eigen extensie vraagt ofwel de ontwikkelaarsmodus (geen
automatische updates, waarschuwing bij elke start) ofwel een eigen account in de Web Store. Wat de
extensie doet, is klein en vast, dus het nabouwen is weinig werk. Een eigen extensie kan later
nog altijd, op dezelfde API (bv. met "toon de verschillen van deze pagina").

Wat de extensie verwacht (gelezen in haar broncode, versie 0.3.2):

| Stap | Extensie | Platform |
|---|---|---|
| Koppelen | op een tabblad dat eindigt op `#api` leest ze `document.getElementById("api-key").textContent`; basis = adres zonder `/settings` | pagina `/websites/settings#api` met `<code id="api-key">`; basis wordt `https://<host>/websites` |
| Testen | `GET <basis>/api/v1/systeminfo` met `x-api-key` | `{version, watch_count, processors: [text_json_diff]}` |
| Labels | `GET <basis>/api/v1/tags` | `{uuid: {uuid, title}}` (vaste uuid per label) |
| Toevoegen | `POST <basis>/api/v1/watch` `{url, tag?, processor?, include_filters?}` | 201 `{uuid}`; `include_filters[0]` wordt het filter |
| Openen | `<basis>/edit/<uuid>` | pagina `/websites/edit/<id>` |

De extensie roept aan vanaf `chrome-extension://…` zonder cookies: de routes onder
`/websites/api/v1/` geven CORS (`Access-Control-Allow-Origin: *`, preflight 204) en kennen alleen
de **API-sleutel** (per gebruiker, versleuteld bewaard in setting `websites_keys`, zoeken op de
sha256). De sleutel geeft alleen toegang tot je eigen gevolgde websites. Een nieuwe sleutel maakt
de oude meteen ongeldig. Andere processors (bv. `restock_diff`) geven 400.

## API

Zie de kop van `api/app/routers/websites.py`.
