# Workouts (plugin `workouts`, vervangt wger)

Jonas (8-12): Sport krijgt twee tabbladen. **Activiteiten** is de bestaande tracker voor GPX en
TCX (plugin `sport`, `docs/sport.md`); **Workouts** is de vervanger van
[wger](https://wger.de): krachttraining bijhouden. Beide zijn een eigen plugin en elk kan los aan
of uit; de tabbladen staan er alleen als er minstens twee aan staan. Staat alleen Workouts aan,
dan opent Sport meteen Workouts. Jonas (13-12): alles van wger erbij zodat wger uit kan, plus
eigen extra's; het voedingsdeel is de aparte plugin `voeding` (tabblad Voeding, `docs/voeding.md`).

## Wat het doet

- **Oefeningen**: 56 standaardoefeningen (Nederlands en Engels, per categorie: borst, rug, benen,
  schouders, armen, buik, cardio, overig; met materiaal) voor iedereen, en eigen oefeningen per
  gebruiker. Per oefening noteer je gewicht en herhalingen, alleen herhalingen, tijd of afstand.
  Een standaardoefening kan niemand wijzigen; een eigen oefening die in een schema of training
  staat, kan niet weg.
- **Schema's** (wger: routines): dagen (Push, Pull, Benen, …) met oefeningen en per oefening de
  sets, herhalingen ("8-12" mag), het gewicht en de rust. Archiveren verbergt een schema bij het
  starten.
- **Trainingen** (wger: workout sessions en logs): leeg starten of vanuit een dag van een schema;
  dan staan de sets klaar (gewicht uit het schema, anders wat je de vorige keer deed). Per set
  gewicht, herhalingen (of seconden of meters), RIR en gedaan. De pagina bewaart vanzelf (1,5 s na
  een wijziging) en toont per oefening wat je de vorige keer deed. Begin, einde, indruk (zwaar,
  gewoon, goed) en notities.
- **Voortgang** per oefening: de zwaarste set, het geschatte maximum (Epley, tot 12
  herhalingen), het volume en de meeste herhalingen per training, met records en een grafiek.
- **Overzicht**: trainingen per week (12 weken), totalen, laatste gewicht, snel starten per dag.
- **Lichaam**: gewicht per dag (grafiek, csv-import, ook de export van wger) met BMI en
  energieverbruik (Mifflin-St Jeor × activiteit), **lichaamsmaten** per soort (taille, borst,
  vetpercentage, … met eenheid en grafiek) en **voortgangsfoto's** (in Bestanden onder
  Sport/Voortgangsfoto's, met previews; twee naast elkaar vergelijken).

## Alles van wger, en meer (13-12)

- **Spieren**: elke oefening heeft hoofdspieren en spieren die meehelpen (17 groepen); de 56
  standaardoefeningen hebben ze al. Zoeken en filteren op spier, en op andere namen (aliassen).
- **Schema's**: supersets (zelfde letter = om de beurt), RIR per oefening, start- en einddatum,
  op welke weekdagen elke dag valt, kopiëren, **sjablonen** (5×5, volledig lichaam, push/pull/
  benen, boven/onder, thuis zonder materiaal), in je agenda (iCal, `GET /routines/{id}/ical`) en
  afdrukken of pdf (via de browser).
- **Progressie** (beter dan wger's regels per week): per oefening `linear` (+x kg als alle sets
  lukten), `double` (eerst herhalingen tot de bovenkant van "8-12", dan +x kg) of `week` (elke n
  weken +x kg). Bij het starten rekent de server het gewicht uit (`app/workouts/progress.py`).
- **Gym-modus**: één oefening tegelijk met grote invoervelden; afvinken start de **rusttimer**
  (rust uit het schema, anders de standaardrust; piept en trilt aan het einde) en gaat bij een
  superset naar de volgende oefening. **Schijvencalculator**: welke schijven per kant (stang en
  schijven in de instellingen).
- **Records**: na afronden een melding per nieuw record (zwaarste set, geschat 1RM, meeste
  herhalingen; de eerste keer telt niet).
- **Kalender**: per maand de trainingen, de geplande dagen (uit de weekdagen van je schema's),
  je gewicht en (met de plugin sport) je activiteiten.
- **Statistieken**: sets en volume per spier met een **spierkaart** (hulpspier = halve set),
  reeks weken na elkaar, totaal opgetild, gemiddelde duur, wat je het vaakst doet.
- **Trofeeën** (21, berekend, geen tabel): aantal trainingen, reeksen, tonnen, vroege vogel,
  nachtuil, weekend, bankdrukken je eigen gewicht, squat 1,5×, deadlift 2×, 30 keer gewogen.
- **Instellingen** per gebruiker (setting `workouts:<id>`): kg of lb (bewaard wordt altijd kg),
  lengte, geboortejaar, geslacht, activiteit, doel per week, stang, schijven, rust, geluid.
- **Exporteren**: alle sets, gewicht en maten als csv, of alles als json.

Bewust niet: de gym-beheerfuncties van wger (gyms, leden, contracten) en wger's publieke
oefeningendatabank met foto's.

## Overnemen uit wger

Sport → Workouts → **Overnemen uit wger**: het adres van wger en de API-sleutel (in wger: je naam
→ Instellingen → API-sleutel, `/user/api-key`). De sleutel wordt niet bewaard. Via de REST-API v2:

| wger | wordt |
| --- | --- |
| `weightentry` (in kg of lb volgens `userprofile`) | lichaamsgewicht (kg) |
| `routine` + `routine/{id}/structure` (wger 2.3+) | schema's: dagen (rustdagen niet), sets/herhalingen/gewicht/rust van de eerste week |
| `workoutsession` | trainingen: begin, einde, notities, indruk |
| `workoutlog` | sets: herhalingen (of seconden/meters volgens de eenheid), gewicht (lb → kg), RIR |
| `exerciseinfo/{id}` | dezelfde naam als een standaard- of eigen oefening wordt die; anders een eigen oefening (Nederlandse naam, anders Engels; categorie, materiaal en spieren) |
| slots met meer oefeningen, `rir_configs`, `start`/`end` | supersets, RIR, start en einde van het schema |
| `measurement-category` + `measurement` | lichaamsmaten |
| `gallery` | voortgangsfoto's (het beeld gaat naar Bestanden; alleen van dezelfde host als wger) |

Sets zonder sessie komen samen in één training per dag. Opnieuw overnemen maakt niets dubbel:
een training onthoudt zijn sessie (`wger_id`), een schema wordt vervangen, gewicht per dag
overschreven, maten per dag overschreven, foto's onthouden hun `wger_id`. Een wger ouder dan 2.3
heeft geen routines in de API: dan komen schema's niet mee. Voeding neem je over in Sport →
Voeding (`docs/voeding.md`).

Na het overnemen toont de dialoog per soort **in wger** naast **hier**, om te vergelijken voor
je wger uitzet (trainingen kunnen hier meer zijn: sets zonder sessie worden één training per
dag).

### wger uitzetten (pas na Jonas' ok)

1. Back-up van wger (database-dump en de map `media`).
2. Sport → Workouts → Overnemen uit wger, en Sport → Voeding → Overnemen uit wger.
3. Vergelijk de kolommen in wger en hier; kijk een paar trainingen, schema's en foto's na.
4. Pas dan wger stoppen (en na een tijdje weghalen); de back-up houden.

## Techniek

- Server: `api/app/routers/workouts.py` en `workouts_meer.py` (`/api/v1/workouts`),
  `api/app/workouts/` (standard.py: standaardoefeningen met vaste uuid5-id's, spieren en
  sjablonen; stats.py: 1RM en volume; progress.py: progressie; photos.py: foto's naar Bestanden;
  wger.py: overnemen). Tests: `api/tests/test_workouts.py` (met een nep-wger),
  `test_workouts_meer.py`, `test_workouts_progress.py`, `e2e/test_workouts_web.py`,
  `e2e/test_workouts_meer_web.py`.
- Tabellen (migratie 0058): `workout_exercise`, `workout_routine`, `workout_routine_item`,
  `workout_session`, `workout_set`, `body_weight`. Migratie 0063: kolommen voor spieren,
  supersets, RIR, progressie, planning en rust, en de tabellen `workout_measure_cat`,
  `workout_measure`, `workout_photo`. Ze blijven als de plugin uit staat.
- Web: `web/src/workouts/` (één lazy chunk op `/sport/workouts/:view?/:id?`), de tabbladen in
  `web/src/sport/SportTabs.tsx`.
