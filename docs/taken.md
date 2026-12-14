# Taken (plugin `taken`)

Stand: 7-12-2026. Vraag van Jonas: Microsoft To Do vervangen, met alle functies en de bestaande
taken erbij, zodat To Do weg kan. De plugin hangt aan de agenda (`requires=("agenda",)`): een
takenlijst is een agenda waarin alleen taken passen, een taak is een VTODO. Zo blijven Tasks.org
(met DAVx⁵) en Thunderbird dezelfde taken zien via CalDAV, zoals voorheen bij Agenda → Taken.

## Wat het doet

- **Taken** in het hoofdmenu (groep Start), pagina `/taken`:
  - links de **slimme lijsten** Mijn dag, Belangrijk, Gepland, Aan mij toegewezen, Alle en
    Voltooid (aan of uit bij Instellingen, lege eventueel vanzelf verborgen), de standaardlijst
    **Taken** en je eigen en gedeelde lijsten, in **groepen** (per gebruiker);
  - in het midden de taken met een rond vinkje, een ster en een regel met de lijst, Mijn dag,
    stappen ("1 van 3"), vervaldatum (rood als te laat), herinnering, herhalen, notitie, bijlagen,
    categorieën en aan wie ze toegewezen is; voltooide taken onder **Voltooid** (in te klappen of
    te verbergen per lijst);
  - rechts het **detailvenster**: titel, **stappen** (afvinken, hernoemen, verplaatsen,
    promoveren tot taak), Mijn dag, **herinnering** (later vandaag, morgen, volgende week, of een
    datum en tijd), **vervaldatum** (vandaag, morgen, volgende week, of een datum), **herhalen**
    (dagelijks, werkdagen, wekelijks, maandelijks, jaarlijks of aangepast: om de n
    dagen/weken/maanden/jaren, op welke dagen, een aantal keer), **categorieën**, **toewijzen**
    (in een gedeelde lijst), **bijlagen** en een **notitie**; onderaan verplaatsen, kopiëren en
    verwijderen.
- **Mijn dag** begint elke dag leeg; wat er gisteren in stond, staat bij **Suggesties** (met wat
  te laat is, vandaag vervalt, binnenkort komt en onlangs toegevoegd is). Optie: taken die vandaag
  (of eerder) vervallen vanzelf in Mijn dag.
- **Gepland** in groepen: Eerder, Vandaag, Morgen, Later deze week, Later.
- **Sorteren** per lijst (eigen volgorde, belangrijkheid, vervaldatum, alfabetisch,
  aanmaakdatum); **eigen volgorde** door te slepen (of Alt+pijl omhoog/omlaag). Een taak naar een
  lijst in de zijbalk slepen verplaatst haar; naar Mijn dag, Belangrijk of Gepland zet het dat
  aan.
- **Contextmenu** (rechtsklik, lang indrukken, Shift+F10) op een taak: Mijn dag, belangrijk,
  voltooid, vervalt vandaag/morgen, vervaldatum weg, verplaatsen naar, kopiëren naar,
  verwijderen.
- **Lijstmenu**: hernoemen, kleur, naar groep, delen (zoals een agenda: lezen of bewerken, met
  iemand of een groep), lijst verlaten, kopie maken, afdrukken, exporteren (JSON, CSV voor
  Excel), voltooide verbergen, verwijderen.
- **Zoeken** in titel, notitie, categorieën en stappen, over alle lijsten.
- **Herinneringen** komen als melding in het platform (en via ntfy of mail als die plugins aan
  staan), naar wie de taak toegewezen is, anders naar iedereen die de lijst ziet.
- **Afvinken van een herhalende taak** werkt zoals in To Do: deze taak is af (zonder herhaling)
  en er komt een nieuwe voor de volgende keer, met de stappen weer open en de herinnering mee
  verschoven.
- **Toewijzen** in een gedeelde lijst geeft de ander een melding ("… wees je een taak toe").
- Instellingen zoals in To Do: nieuwe taken bovenaan, taken met een ster bovenaan, bevestigen
  voor verwijderen, de slimme lijsten.
- Sneltoetsen op de pagina: N (taak toevoegen), / (zoeken), Shift+N (nieuwe lijst), Shift+D (Mijn
  dag), Escape (details sluiten).
- Wat een ander in een gedeelde lijst doet (of jij in een ander tabblad) verschijnt meteen
  (gebeurtenis `taken`); wat Tasks.org of Thunderbird via CalDAV doet, zie je als je terugkomt naar
  het tabblad of na twee minuten.

## Hoe

- Een **lijst** is een `DavCollection` (soort calendar) met `components="VTODO"`: de agenda toont
  er geen afspraken in en biedt ze niet aan bij een nieuwe afspraak (`forEvents` in
  `web/src/agenda/api.ts`). De standaardlijst "Taken" (slug `taken`) maakt de plugin zelf; een
  agenda met afspraken waarin ook taken staan (bv. "Persoonlijk"), toont Taken ook, maar weghalen
  kan daar niet.
- Een **taak** is een VTODO (`app/taken/vtodo.py`): SUMMARY, DESCRIPTION, STATUS/COMPLETED,
  PRIORITY (ster = 1, zoals Tasks.org), DUE (dag, of dag en tijd uit een andere app), RRULE,
  CATEGORIES, X-APPLE-SORT-ORDER (eigen volgorde), VALARM (herinnering), ATTACH (bijlagen) en
  X-PLATFORM-ASSIGNEE (toegewezen). Een wijziging herschrijft alleen wat Taken beheert; de rest
  (eigen velden van andere apps) blijft staan. Een **stap** is een VTODO met RELATED-TO naar de
  taak, zoals subtaken in Tasks.org.
- **Mijn dag**, groepen, de sortering en de instellingen zijn per gebruiker: instelling
  `taken:<gebruiker>` (geen migratie). Een nieuwe dag zet Mijn dag leeg en bewaart de vorige bij
  de suggesties.
- **Herinneringen**: taak `app.taken.herinneringen:loop` (elke minuut, in het cluster op één
  node via `app.singleton`); `reminded_for` op het object houdt het bij één melding per tijdstip.
  Melding soort `reminder` (dezelfde als bij afspraken), toewijzen soort `todo`.
- **Bijlagen** komen in Bestanden van wie ze toevoegt, map `Taken/<lijst>`; de taak verwijst er
  met `ATTACH:urn:uuid:<node>` naar. Wie de lijst ziet, kan ze via de taak openen. Weghalen bij de
  taak laat het bestand staan.
- Alles gaat via dezelfde weg als CalDAV (`caldav.store_object`): dezelfde rechten (lezen of
  bewerken), etags en synchronisatie.

## Overnemen uit Microsoft To Do

Taken → Overnemen:

- **Rechtstreeks**: aanmelden bij Microsoft met een code (device code, `Tasks.Read`, alleen
  lezen). Het platform haalt alle lijsten, taken, stappen (checklist), notities, vervaldatums,
  herinneringen, herhalingen, categorieën, belangrijkheid, voltooid (met datum), links en
  bijlagen (tot 25 MB per bijlage) op via Microsoft Graph. Het token wordt niet bewaard. Standaard
  met de publieke app "Microsoft Graph Command Line Tools"; wil je een eigen app-registratie, zet
  dan de client-id bij Beheer → Plugins → Taken (persoonlijke accounts, openbare clientstromen
  aan, machtiging Tasks.Read). De lijst "Taken" van To Do komt in de lijst Taken.
- **Bestand**: JSON (wat Graph Explorer geeft voor `/me/todo/lists` of de taken van een lijst,
  of een export van Taken), CSV (bv. uit Excel; kolommen zoals Titel, Lijst, Vervaldatum,
  Herinnering, Belangrijk, Voltooid, Herhalen, Categorieën, Stappen met `|` ertussen, Notitie; ook
  Engelse namen) of iCalendar (.ics met VTODO's).
- Opnieuw overnemen dubbelt niets: elke taak krijgt een vaste UID (`import-` + hash van de bron),
  dus een tweede keer werkt ze bij.

## API

`api/app/routers/taken.py` (bovenaan het overzicht van alle routes). De web-app staat in
`web/src/taken/` (pagina, detailvenster, vensters, `model.ts` met de logica zonder DOM).

## Testen

- `api/tests/test_taken.py`: VTODO lezen en schrijven, lijsten en Mijn dag, stappen, herhalen,
  volgorde, herinneringen (één keer), delen en toewijzen, alleen lezen, suggesties, voorkeuren,
  export, overnemen (JSON, CSV, iCalendar, Microsoft met een nagebootste Graph), bijlagen.
- `web/src/taken/model.test.ts`: adressen, sorteren, Gepland, datums, herhalingen.
- `e2e/test_taken_web.py`: Mijn dag, stap, vervaldatum, herhalen, ster, afvinken (volgende keer),
  eigen lijst, overnemen uit CSV.

## Wat bewust niet

- Geen synchronisatie in twee richtingen met Microsoft: overnemen is eenmalig (of opnieuw, zonder
  dubbels). Daarna is het platform de bron; To Do kan uit.
- Geen gemarkeerde e-mails uit Outlook en geen taken uit Planner (die zitten niet in To Do zelf).
- Geen thema's of achtergronden per lijst (wel een kleur); geen "Toegevoegd aan Mijn dag" als
  sortering (de volgorde van Mijn dag is de eigen volgorde).
