# Dashboard met widgets (plugin `dashboard`)

Vraag van Jonas (6-12): een dashboard met widgets. Tab **Dashboard** vooraan in het menu
(`/dashboard`), per gebruiker een eigen indeling.

## Widgets

| Soort | Wat | Voorwaarde |
|-------|-----|------------|
| `clock` | klok en datum | |
| `continue` | verder kijken en volgende aflevering | media |
| `newmedia` | nieuw in media | media |
| `recent` | recente bestanden | geen gast |
| `agenda` | vandaag in de agenda | plugin agenda, geen gast |
| `tasks` | taken van vandaag | plugin agenda, geen gast |
| `notices` | meldingen (elke minuut ververst) | |
| `storage` | mijn opslag en limiet | geen gast |
| `links` | snelkoppelingen: één per regel `Naam \| adres` (http(s) of een pad in de app) | |
| `note` | notitie (vrije tekst) | |
| `system` | systeemstatus (elke minuut) | beheerder |

**Aanpassen**: widgets toevoegen, naar voren/achteren, grootte (klein, middel, volle breedte),
titel en opties, weghalen. **Standaard terugzetten** wist de eigen indeling.

## Opslag

Setting `dashboards` = `{user_id: {"widgets": [{id, type, size, options}]}}`, geen migratie.
`GET/PUT /api/v1/dashboard`. De server kent de soorten niet (alleen vorm en grenzen: hooguit 40
widgets, 10 opties van 4.000 tekens); een onbekende soort slaat de web-app over. Een nieuwe widget
is dus alleen web: een regel in `KINDS` (`web/src/dashboard/layout.ts`), een tak in `body()` en
de teksten.
