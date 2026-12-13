# Voeding (plugin `voeding`, het voedingsdeel van wger)

Jonas (13-12): wger moet uit kunnen, dus ook het voedingsdeel. Een eigen plugin (los aan of uit),
het tabblad **Voeding** in Sport naast Activiteiten en Workouts (`docs/workouts.md`).

## Wat het doet

- **Dagboek**: per dag wat je at (tijd, maaltijd, hoeveelheid in gram of porties), met de
  totalen tegenover de doelen van je plan (energie, eiwit, koolhydraten, vet, vezels). Geplande
  maaltijden van het plan met één klik als gegeten.
- **Voedingsmiddelen**: waarden per 100 g (of ml): energie, eiwit, koolhydraten (waarvan
  suikers), vet (waarvan verzadigd), vezels, zout, en een portie (bijv. 1 snee = 35 g).
  Favorieten en wat je vaak eet staan bovenaan. Zoeken in **Open Food Facts** (open databank,
  geen sleutel; server-side, User-Agent zonder gegevens van de gebruiker) of met de
  **streepjescode** (camera via BarcodeDetector in Chrome op Android, of de cijfers typen).
- **Plannen** (wger: nutrition plans): doelen per dag, vanaf/tot, alleen bijhouden of met vaste
  maaltijden (naam, tijd, voedingsmiddelen met gram). Het plan van een dag is het jongste plan dat
  op die dag loopt.
- **Overzicht**: energie per dag en het gemiddelde tegenover de doelen (7 tot 365 dagen).
- Het energieverbruik per dag (BMI, Mifflin-St Jeor) staat bij Workouts → Lichaam.

## Overnemen uit wger

Sport → Voeding → **Overnemen uit wger** (adres + API-sleutel, niet bewaard):

| wger | wordt |
| --- | --- |
| `nutritionplan` | plan: naam (`description`), doelen, alleen bijhouden, start en einde |
| `meal` + `mealitem` | maaltijden van het plan, gram (een portie via `ingredientweightunit` wordt gram) |
| `nutritiondiary` | dagboek: dag, tijd, maaltijd, gram, opmerking |
| `ingredient/{id}` | voedingsmiddel (bron wger; natrium × 2,5 = zout); dezelfde streepjescode als een eigen wordt die |

Opnieuw overnemen maakt niets dubbel (plannen en dagboek onthouden hun `wger_id`; maaltijden van
een plan worden vervangen). De dialoog toont per soort **in wger** naast **hier**.

## Techniek

- Server: `api/app/routers/voeding.py` (`/api/v1/voeding`), `api/app/voeding/off.py` (Open Food
  Facts), `api/app/voeding/wger.py`. Tests: `api/tests/test_voeding.py`,
  `e2e/test_workouts_meer_web.py`.
- Tabellen (migratie 0064): `food_item`, `food_plan`, `food_meal`, `food_meal_item`, `food_log`.
  Ze blijven als de plugin uit staat. Een voedingsmiddel dat in het dagboek of een plan staat,
  gaat alleen weg na bevestigen (`?force=true`; die regels gaan mee).
- Web: `web/src/voeding/` (één lazy chunk op `/sport/voeding/:view?`).
- Firewall: `world.openfoodfacts.org` (443) voor zoeken en streepjescodes.
