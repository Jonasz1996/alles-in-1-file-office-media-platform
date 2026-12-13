# Thuis (plugins `thuis` en `thuis-*`)

Een nieuwe tab **Thuis** in het bovenmenu (7-12), voor alles rond het huishouden. Elk onderdeel is
een eigen plugin (Beheer → Plugins), standaard aan; uit = geen routes, geen taken, geen menu-item.
Alle onderdelen hebben de basisplugin `thuis` nodig.

| Plugin | Pagina | Vervangt | Wat |
| --- | --- | --- | --- |
| `thuis` | `/thuis` | – | Overzicht, herinneringen, agenda "Thuis", taak `app.thuis.herinneringen:loop` |
| `thuis-voertuigen` | `/thuis/voertuigen` | LubeLogger | Tanken, onderhoud, herstellingen, keuring, verzekering, verbruik l/100 km, kosten per jaar |
| `thuis-planten` | `/thuis/planten` | Plant-it | Dagboek (12 soorten + meting), status, verzorging, plantengids, winterrust, foto's, tabbladen Dagboek en Overzicht, CSV-export |
| `thuis-inventaris` | `/thuis/inventaris` | Homebox | Dingen met locatie, serienummer, bonnetje en garantie |
| `thuis-onderhoud` | `/thuis/onderhoud` | – | Terugkerende klussen (om de N dagen/weken/maanden/jaar) |
| `thuis-kosten` | `/thuis/kosten` | – | Abonnementen en vaste kosten, per maand/jaar, contracteinde met opzegtermijn |
| `thuis-recepten` | `/thuis/recepten` | Mealie, Nextcloud Cookbook | Recepten (ook van een website via JSON-LD of microdata), categorieën en labels, gereedschap, voedingswaarde, schalen, kookwekker, afdrukken, boodschappenlijst, weekmenu, export als Cookbook-zip |
| `thuis-documenten` | `/thuis/documenten` | – | Documentenkluis: identiteitskaart, rijbewijs, polissen… met vervaldatum |
| `thuis-verbruik` | `/thuis/verbruik` | – | P1-meter en andere sensoren uit Home Assistant, per uur/dag/week/maand/jaar |

## Opslag

Eén migratie (0049) voor alle onderdelen: `home_item` (een ding: soort + JSON-gegevens),
`home_log` (de log per ding: tanken, water, gedaan, meterstand…), `home_reminder`
(herinneringen) en `net_result` (Netwerk testen). De velden per soort staan in
`api/app/thuis/kinds.py`; de routes worden per onderdeel gemaakt door `app/thuis/crud.py`.

Foto's en bestanden van een ding staan gewoon in **Bestanden → Thuis → <onderdeel> → <naam>**
(gemaakt bij de eerste upload), dus ze tellen mee in quota, back-ups, delen en zoeken.

## Herinneringen

- Vaste herinneringen volgen het ding zelf (keuring, verzekering, onderhoud om de N maanden,
  water geven en bemesten vanaf de laatste keer, garantie, betalingen, contracteinde, vervaldatum
  van een document). Ze passen zich aan als de gegevens of de log veranderen.
- Eigen herinneringen kunnen erbij, eenmalig of terugkerend.
- Op voorhand (lead days), op de dag zelf en als het te laat is komt er één melding (belletje),
  en via de kernhaak `notification_added` ook ntfy/mail als de gebruiker dat aan heeft.
- Met de optie **agenda** (standaard aan) en de plugin `agenda` staat elke herinnering ook als
  dagafspraak in de agenda "Thuis" (CalDAV, dus ook op de telefoon).

## Overnemen

- **LubeLogger**: rechtstreeks via de API (adres + gebruiker/wachtwoord of API-sleutel; alleen
  beheerder): voertuigen, tankbeurten, onderhoud, herstellingen, upgrades, taksen, km-standen en
  herinneringen. Of een CSV-export per voertuig. Opnieuw overnemen maakt geen dubbels.
- **Plant-it** (server 0.x): rechtstreeks via de API (adres + API-sleutel; alleen beheerder):
  planten met status en einddatum (dood/geschonken → archief), botanische info en verzorging,
  het hele dagboek (alle 12 soorten), herinneringen (water/bemesten/sproeien/verpotten → het
  vaste ritme van de plant, de rest eigen herinneringen), foto's met datum en beschrijving, en de
  avatar als hoofdfoto. Zonder herinnering wordt de waterfrequentie geschat uit de laatste beurten;
  daarna vult de plantengids aan wat nog leeg is. Of een CSV (ook onze eigen export).
  Plant-it 1.0 is een losse Android-app zonder server en zonder export: niet over te nemen.
- **Homebox**: een CSV-export (kolommen `HB.*`) of eigen kolommen.
- **Recepten**: een adres van een receptensite (schema.org/Recipe in JSON-LD, anders
  microdata).
- **Nextcloud Cookbook** (`app/thuis/cookbook.py`): Cookbook bewaart elk recept als map
  `Recipes/<naam>/` met `recipe.json` (schema.org) en `full.jpg`. Wie zijn Nextcloud-bestanden al
  naar Bestanden haalde, kiest die map (of één receptmap): elk recipe.json wordt een recept,
  full.jpg de foto (gekopieerd naar Thuis/Recepten/<naam>/foto.jpg). Draait Cookbook nog, dan kan
  het ook via zijn API (`/index.php/apps/cookbook/api/v1/recipes`, gebruiker + app-wachtwoord;
  alleen beheerder). Beide onthouden het Cookbook-id (`source` = `cookbook:<id>`): opnieuw
  overnemen zet niets dubbel, ook niet tussen beide manieren.
- **Terug exporteren**: `GET /api/v1/thuis/recepten/export` geeft een zip in de vorm van Cookbook
  (`<naam>/recipe.json` + `full.jpg`), die Cookbook, Mealie en Tandoor kunnen inlezen; één recept:
  `GET /api/v1/thuis/recepten/{id}/recipe.json`.

## Planten (Plant-it-vervanger)

Vergelijking met Plant-it en wat erbij kwam: zie de PR "Planten: alles van Plant-it en meer".

- **Status** (gekocht, geplant, levend, geschonken, dood) + einddatum. Dood of geschonken = geen
  herinneringen meer.
- **Verzorging**: licht, luchtvochtigheid, temperatuur min/max, pH min/max, giftig voor katten en
  honden, familie, geslacht, synoniemen.
- **Plantengids** (`app/thuis/plantgids.py`, `GET /api/v1/thuis/planten/gids?q=`): ~65 gewone
  kamer-, balkon- en tuinplanten met richtwaarden en een tip (NL/EN), ingebouwd: geen internet en
  geen API-sleutel (Plant-it gebruikt Trefle/FloraCodex). Vult alleen lege velden in.
- **Ritmes**: water, bemesten en sproeien om de zoveel dagen, verpotten om de zoveel maanden,
  vanaf de laatste keer. **Winterrust** (nov–feb): water en sproeien om de dubbele tijd, bemesten
  schuift naar 1 maart.
- **Dagboek** van alle planten (`GET .../dagboek?plant=&soort=&van=&tot=`), **Overzicht**
  (`GET .../overzicht`: planten per status en locatie, gebeurtenissen per soort), **groei** (log
  "meting" met de hoogte in cm), **CSV-export** (`GET .../export.csv`, opnieuw in te lezen).
- Bulk: water geven of bemesten voor meerdere planten tegelijk (`POST .../water {ids, kind}`).
- Weer (plugin `weer`): vorst, hitte en regen voor buitenplanten (locatie met "buiten", "tuin"…).

## Verbruik (Home Assistant)

Plugin-opties `ha_url` (bv. `http://192.168.x.x:8123`) en `ha_token` (long-lived access token,
geheim). Per meter kies je een sensor; de taak leest elke 15 minuten de stand. "Geschiedenis uit
Home Assistant" haalt de recorder-historie op (tot de bewaartermijn van HA). Tellers
(kWh, m³) tonen het verschil per periode, vermogen (W) het gemiddelde en het hoogste.
