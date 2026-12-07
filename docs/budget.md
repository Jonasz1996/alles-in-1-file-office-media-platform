# Budget (plugin `budget`)

Stand: 7-12-2026. Vraag van Jonas: Actual Budget vervangen ("budget planner bijhouden"), met minstens
alles wat Actual doet en met het overnemen van zijn bestaande budget, zodat Actual uit kan.

## Wat het doet

- **Budget** in het hoofdmenu (groep Thuis), niet voor gasten. Meerdere budgetten per gebruiker;
  een budget kan gedeeld worden met andere gebruikers van het platform (Instellingen →
  Meewerken: zij mogen alles behalve verwijderen en kiezen wie meewerkt).
- **Maand**: het envelopbudget zoals in Actual. Per categorie wat je budgetteert, wat eruit ging
  (klik: de transacties) en het saldo; per groep de totalen; bovenaan **Te budgetteren** met de
  opbouw (over van vorige maand, inkomsten, tekort van vorige maand, gebudgetteerd, opzij).
  - Bedragen typ je in de cel; rekenen mag ("100+25").
  - **Invullen**: zoals vorige maand, wat vorige maand uitging, gemiddelde van 3 maanden, volgens
    de doelen, of alles op 0.
  - **Geld verplaatsen** tussen enveloppen of van/naar Te budgetteren.
  - **Opzijzetten voor volgende maand** (Actual: "hold for next month").
  - Per categorie: naam, groep, verbergen, **tekort meenemen** (Actual: "rollover overspending"),
    een **doel** (elke maand een bedrag, of een bedrag tegen een maand) en notities. Verwijderen
    kan met "transacties en budget gaan naar" een andere categorie.
- **Rekeningen**: voor het budget (elke uitgave krijgt een categorie) en buiten het budget
  (sparen, beleggen, lening: alleen het saldo telt), sluiten, notities.
  - Transacties met begunstigde, categorie, notities, afgepunt; **splitsen** over categorieën;
    **overschrijvingen** tussen rekeningen (twee helften die samen veranderen; tussen twee
    rekeningen van het budget zonder categorie, naar buiten het budget met).
  - Zoeken, "Zonder categorie", lopend saldo per rekening, meerdere tegelijk een categorie geven,
    afpunten of verwijderen.
  - **Afstemmen** met de bank: het saldo volgens de bank; wat afgepunt is wordt vastgezet
    (afgestemd), een verschil wordt een correctie.
  - **Bankbestand overnemen**: CSV (kolommen worden geraden op gangbare Nederlandse, Franse en
    Engelse namen, getest met een KBC-export; anders kies je ze zelf), OFX/QFX, QIF en
    CAMT.053. Elke regel krijgt een vaste sleutel: opnieuw overnemen geeft geen dubbele.
- **Regels**: als begunstigde/mededeling is/bevat/begint met, of bedrag is/groter/kleiner, dan
  categorie, begunstigde of mededeling. De laatste regel die past, wint. Daarnaast onthoudt elke
  begunstigde de categorie die hij de vorige keer kreeg. "Toepassen op transacties zonder
  categorie" doet het achteraf.
- **Begunstigden** (Instellingen): hernoemen, samenvoegen, vaste categorie.
- **Vaste transacties**: huur, loon, abonnementen; elke dag/week/maand/jaar (of om de zoveel).
  Ze staan als "gepland" in de maand en onder Binnenkort. Met **vanzelf** boekt de server ze op de
  dag zelf, anders met Nu boeken; Overslaan schuift één keer op. **Vaste kosten uit Thuis**
  (plugin `thuis-kosten`) neem je in één keer over als vaste transacties.
- **Rapporten**: vermogen per maand (bezit en schulden), inkomsten en uitgaven per maand, en
  uitgaven en inkomsten per categorie, over 6/12/24 maanden, dit of vorig jaar. Elke grafiek ook
  als tabel.
- **Exporteren**: alle transacties als CSV (puntkomma, Excel-vriendelijk).

## Overnemen uit Actual

In Actual: **Instellingen → Exporteren** geeft een zip met `db.sqlite` en `metadata.json`. In
het platform: Budget → Nieuw budget → Overnemen uit Actual (of Instellingen → Nog een budget
overnemen). Het wordt een nieuw budget; bestaande budgetten blijven.

Wat mee komt: rekeningen (voor/buiten het budget, gesloten), groepen en categorieën (ook
samengevoegde, via `category_mapping`), begunstigden (via `payee_mapping`), alle transacties met
splitsingen, overschrijvingen, afgepunt/afgestemd en notities, de bedragen per maand
(`zero_budgets`), tekort meenemen (de `carryover` van de laatste maand), opzij per maand
(`zero_budget_months.buffered`), eenvoudige regels en vaste transacties (één datum met een
interval). Wat niet mee komt: regels met voorwaarden of acties die hier niet bestaan en vaste
transacties met een ingewikkeld patroon (de teller staat in het antwoord: `rules_skipped`,
`schedules_skipped`), en de verwijderde rijen (`tombstone`). Gelezen met de standaardbibliotheek
(`sqlite3`, alleen lezen); de zip mag hoogstens 300 MB zijn.

## Hoe

- Bedragen in **centen** (gehele getallen), uitgaven negatief, zoals Actual.
- Tabellen (**migratie 0050**): `budget_book`, `budget_account`, `budget_group`,
  `budget_category`, `budget_payee`, `budget_tx` (met `parent_id` voor splitsingen,
  `transfer_id` voor de andere helft, `imported_id` tegen dubbel overnemen), `budget_month`
  (gebudgetteerd per categorie per maand), `budget_rule`, `budget_schedule`. Alles weg met het
  boek (CASCADE); uit of verwijderd: de tabellen en gegevens blijven.
- `app/budget/calc.py` rekent de maanden uit, van de eerste maand met gegevens tot de gevraagde
  (hoogstens 600): saldo = mee van vorige maand + gebudgetteerd + activiteit; een positief saldo
  gaat altijd mee, een negatief alleen met "tekort meenemen", anders gaat het van Te budgetteren
  van de volgende maand af.
- `app/budget/imports.py` (CSV/OFX/QIF/CAMT), `app/budget/actual.py` (Actual-zip),
  `app/budget/schedules.py` (vaste transacties; de taak `app.budget.schedules:loop` kijkt elke 15
  minuten; in het cluster claimt één node een vaste transactie met een voorwaardelijke UPDATE),
  `app/budget/reports.py`, `app/routers/budget.py` (de routes staan bovenaan dat bestand).
- Web: `web/src/budget/` (lazy chunk, woordenboek `budget`). De eerste lading groeit alleen met
  de route en het menu-item (budget 108,1 KB).

## Wat bewust niet

- **Bankkoppeling** (Actual: GoCardless/SimpleFIN): vraagt een account bij een derde partij en
  GoCardless neemt geen nieuwe gebruikers meer aan; een bankbestand overnemen werkt met elke bank.
- **Tracking-budget** (de tweede budgetsoort van Actual, zonder Te budgetteren): niet als aparte
  soort. Een tracking-budget uit Actual komt binnen als envelopbudget, met dezelfde bedragen per
  maand (`reflect_budgets`); de rapporten tonen inkomsten en uitgaven zoals daar.
- Overnemen uit YNAB: alleen Actual is gevraagd (Actual kan zelf YNAB inlezen en weer
  exporteren).
