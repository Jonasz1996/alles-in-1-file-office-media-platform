# Workouts (plugin `workouts`, vervangt wger)

Jonas (8-12): Sport krijgt twee tabbladen. **Activiteiten** is de bestaande tracker voor GPX en
TCX (plugin `sport`, `docs/sport.md`); **Workouts** is de vervanger van
[wger](https://wger.de): krachttraining bijhouden. Beide zijn een eigen plugin en elk kan los aan
of uit; de tabbladen staan er alleen als ze allebei aan staan. Staat alleen Workouts aan, dan
opent Sport meteen Workouts.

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
- **Gewicht**: lichaamsgewicht per dag, grafiek, importeren uit een csv (datum, gewicht; komma of
  puntkomma; ook de export van wger).

## Overnemen uit wger

Sport → Workouts → **Overnemen uit wger**: het adres van wger en de API-sleutel (in wger: je naam
→ Instellingen → API-sleutel, `/user/api-key`). De sleutel wordt niet bewaard. Via de REST-API v2:

| wger | wordt |
| --- | --- |
| `weightentry` (in kg of lb volgens `userprofile`) | lichaamsgewicht (kg) |
| `routine` + `routine/{id}/structure` (wger 2.3+) | schema's: dagen (rustdagen niet), sets/herhalingen/gewicht/rust van de eerste week |
| `workoutsession` | trainingen: begin, einde, notities, indruk |
| `workoutlog` | sets: herhalingen (of seconden/meters volgens de eenheid), gewicht (lb → kg), RIR |
| `exerciseinfo/{id}` | dezelfde naam als een standaard- of eigen oefening wordt die; anders een eigen oefening (Nederlandse naam, anders Engels; categorie en materiaal) |

Sets zonder sessie komen samen in één training per dag. Opnieuw overnemen maakt niets dubbel:
een training onthoudt zijn sessie (`wger_id`), een schema wordt vervangen, gewicht per dag
overschreven. Een wger ouder dan 2.3 heeft geen routines in de API: dan komen schema's niet mee.
Voeding en lichaamsmaten van wger komen niet mee (niet gevraagd).

## Techniek

- Server: `api/app/routers/workouts.py` (`/api/v1/workouts`), `api/app/workouts/` (standard.py:
  de standaardoefeningen met vaste uuid5-id's, gezet bij de eerste vraag; stats.py: 1RM en
  volume; wger.py: overnemen). Tests: `api/tests/test_workouts.py` (met een nep-wger),
  `e2e/test_workouts_web.py`.
- Tabellen (migratie 0058): `workout_exercise`, `workout_routine`, `workout_routine_item`,
  `workout_session`, `workout_set`, `body_weight`. Ze blijven als de plugin uit staat.
- Web: `web/src/workouts/` (één lazy chunk op `/sport/workouts/:view?/:id?`), de tabbladen in
  `web/src/sport/SportTabs.tsx`.
