# Agenda en contacten (CalDAV en CardDAV)

Het platform bewaart zelf agenda's en adresboeken, zodat telefoon, Thunderbird en
de agenda van macOS of iOS ermee kunnen synchroniseren. Het is een eigen server
(`api/app/routers/caldav.py`), geen Radicale of Nextcloud. De adressen zijn
dezelfde als bij Nextcloud, dus apps die Nextcloud kennen vinden alles vanzelf.

## Verbinden

Je hebt een **app-wachtwoord** nodig (Account → App-wachtwoorden). Je gewone
wachtwoord werkt hier niet, zodat tweestapsverificatie niet omzeild kan worden.

| App | Wat invullen |
|-----|--------------|
| DAVx⁵ (Android) | "Aanmelden met URL en gebruikersnaam": `https://media.jbogaert.be`, je e-mailadres, het app-wachtwoord |
| iOS / macOS | Instellingen → Agenda → Account → Andere → CalDAV-account; server `media.jbogaert.be`. Contacten idem met CardDAV |
| Thunderbird | Nieuwe agenda → Op het netwerk: `https://media.jbogaert.be/remote.php/dav/` |

Rechtstreekse adressen, als een app daarom vraagt:

- Agenda's: `https://<server>/remote.php/dav/calendars/<e-mail>/`
- Adresboeken: `https://<server>/remote.php/dav/addressbooks/users/<e-mail>/`
- `/.well-known/caldav` en `/.well-known/carddav` sturen door naar `/remote.php/dav/`.

De eerste keer staan er een agenda "Persoonlijk" en een adresboek "Contacten"
klaar. Apps kunnen er meer maken (MKCALENDAR/MKCOL), hernoemen en een kleur geven.

## Wat de server doet

- Bewaart elke afspraak, taak of kaart als de tekst die de app stuurde (iCalendar
  of vCard), tot 1 MB per item.
- Synchroniseert met `sync-collection` (alleen wat veranderde sinds de vorige keer),
  plus `calendar-multiget`, `addressbook-multiget` en een eenvoudige `calendar-query`
  (per soort onderdeel, zonder tijdfilter).
- Bewaakt ETags (If-Match, If-None-Match), zodat twee toestellen elkaars wijziging
  niet zomaar overschrijven, en weigert twee items met hetzelfde UID in één agenda.
- Haalt begin, einde en titel uit elk item voor een latere agendaweergave in de
  web-app. Een herhalende afspraak (RRULE) rekent de web-app uit voor de maand die je bekijkt
  (`app/recur.py`): elke dag, week (op gekozen dagen), maand (bv. de tweede dinsdag of de
  laatste vrijdag) of jaar, met een einddatum of een aantal keer, overgeslagen keren (EXDATE) en
  een keer die je in je app verzette. De tijd blijft die van de eerste keer, ook na de overgang
  naar zomer- of wintertijd.

In de web-app staat alles op **/agenda** (accountmenu → Agenda en contacten): je
afspraken per maand, je contacten met zoeken, en een tabblad Verbinden met de adressen
om te kopiëren. Alleen lezen: toevoegen en wijzigen doe je in de app.

Niet (nog): agenda's delen met anderen, uitnodigingen per e-mail (scheduling),
vrij/bezet-opvragen, en afspraken maken in de web-app.

## Opslag en back-up

Twee tabellen in de database (`dav_collection`, `dav_object`, migratie 0028). Ze
gaan mee in de gewone back-up. Terugzetten naar een versie vóór 0028 gooit ze weg
(`app.cli db downgrade` waarschuwt daarvoor).

## Afspraken maken in de web-app

Op **/agenda** kun je ook zelf een afspraak maken (knop **Nieuwe afspraak**), en een afspraak
wijzigen of verwijderen door op de titel te klikken. Het platform schrijft gewone iCalendar in
dezelfde agenda, dus je telefoon (DAVx⁵) en Thunderbird zien het bij de volgende
synchronisatie. Herinneringen en andere velden die een app zette, blijven staan; alleen titel,
tijden, plaats en beschrijving veranderen.

Een **herhalende** afspraak staat op elke dag waarop hij valt, maar wijzigen doe je in je
agenda-app; een **taak** ook. Wijzigde iemand de afspraak intussen op een ander toestel, dan vraagt de web-app je
om opnieuw te laden in plaats van die wijziging te overschrijven.

## Contacten maken in de web-app

Op het tabblad **Contacten** maak je een contact met **Nieuw contact**, en klik je op een naam om
hem te wijzigen of te verwijderen. Het platform schrijft een vCard 3.0 in hetzelfde adresboek.
Alleen naam, e-mailadressen, telefoonnummers en organisatie veranderen; een foto, adres of
verjaardag die je telefoon zette, blijft staan.

## Importeren en exporteren

Op /agenda → **Verbinden** staat bij elke agenda en elk adresboek **Exporteren** (de hele agenda
als `.ics`, de contacten als `.vcf`) en **Importeren** (een `.ics` of `.vcf` van Google, Outlook
of Nextcloud). De server splitst het bestand per UID in losse items, zoals CalDAV en CardDAV ze
bewaren, met de tijdzones die ze gebruiken. Een item zonder UID krijgt er een uit zijn inhoud, dus
hetzelfde bestand nog eens importeren maakt niets dubbel; een item met een UID dat er al is, wordt
overschreven. Wat niet past (een taak in een agenda zonder taken) wordt overgeslagen en geteld.
API: `GET/POST /api/v1/agenda/collections/{id}/export|import` (hooguit 5000 items, 10 MB).

## Taken

Op /agenda → **Taken** staan de taken (VTODO) uit je agenda's: dezelfde als in Tasks.org (via
DAVx⁵) of Thunderbird. Toevoegen met een titel en eventueel een datum, afvinken, terugzetten en
weggooien. Afvinken zet `STATUS:COMPLETED`, `COMPLETED` en `PERCENT-COMPLETE:100` en verhoogt
`SEQUENCE`; herinneringen, prioriteit en de rest blijven zoals de app ze schreef. Open taken eerst,
op datum; een open taak met een datum in het verleden staat in het rood ("te laat").
API: `GET/POST /api/v1/agenda/tasks`, `PUT /api/v1/agenda/tasks/{id}/done`, `DELETE
/api/v1/agenda/tasks/{id}` (met If-Match, 409 agenda_changed als de telefoon sneller was).

## Abonneren op een agenda

Onder **Agenda → Verbinden → Abonneren op een agenda** plak je een iCal-adres (`webcal://…` of
`https://….ics`), bijvoorbeeld de feestdagen, de schoolkalender of die van de sportclub. Het
platform haalt de agenda meteen op en daarna elk uur (`app/subscriptions.py`); je ziet hem in de
web-app en in je agenda-app (DAVx⁵, Thunderbird) als een gewone agenda, maar alleen om te lezen:
CalDAV weigert schrijven met 403 en de web-app toont geen knoppen om te wijzigen.

- Wat uit de bron verdwijnt, verdwijnt ook hier; een ongewijzigde afspraak blijft dezelfde.
- Lukt het ophalen niet, dan blijft de vorige inhoud staan en zie je de reden onder Verbinden.
- **Nu verversen** haalt hem meteen opnieuw op; **Opzeggen** haalt de agenda en zijn afspraken weg.
- Veiligheid: alleen `http(s)`, hooguit 10 MB en 20 seconden, en nooit een adres op de server
  zelf (loopback) of link-local. Een adres in het eigen netwerk (bv. `192.168.x.x`) mag alleen de
  beheerder kiezen, zodat een gebruiker via de server geen diensten in het LAN kan aftasten.

API: `POST /api/v1/agenda/subscriptions {url, name?}`, `POST /api/v1/agenda/collections/{id}/refresh`
en `DELETE /api/v1/agenda/collections/{id}` (alleen voor een abonnement).

Per gebruiker kunnen er hooguit 20 abonnementen zijn. De beheerder ziet ze allemaal onder
**Beheer → Beveiliging → Agenda-abonnementen**, met de fouten bovenaan, en kan er een weghalen.

## Herinneringen

**Zoeken**: het veld **Zoeken in de agenda** boven de maand vindt afspraken en taken op titel of
plaats, in alle maanden en alle agenda's die je ziet (ook gedeelde en abonnementen). Wat nog
komt staat eerst; een herhalende afspraak staat er één keer in.

**Verjaardagen**: staat er een verjaardag (BDAY) bij een contact, dan toont de agenda die op
de dag zelf, met de leeftijd als het geboortejaar bekend is ("Eva wordt 36"); 29 februari staat
in een gewoon jaar op de 28e. Het vinkje **Verjaardagen** naast de maand zet ze aan of uit (in
deze browser); Vandaag volgt die keuze.

Voor een afspraak begint, komt er een melding in het belletje (en in de app, als die open
staat): standaard een kwartier ervoor, of op de tijd van de herinnering (VALARM) die je in je
agenda-app instelde, hooguit een dag vooruit. De eigenaar krijgt hem en iedereen met wie de
agenda gedeeld is. Geen herinnering zonder VALARM voor een afspraak van de hele dag of uit een
abonnement. Een herhalende afspraak krijgt er een voor elke keer. Elke afspraak krijgt er één, ook in
een cluster met meer nodes; verschuift hij, dan komt er een nieuwe voor het nieuwe begin
(`app/reminders.py`, migratie 0036).

## Agenda's en adresboeken delen

Onder **Agenda → Verbinden → Agenda's en adresboeken delen** deel je een eigen agenda of
adresboek met iemand of met een groep, om te **lezen** of te **bewerken** (tabel `dav_share`, migratie 0035). De ander krijgt een
melding en ziet de agenda:

- in de web-app, in de maand en bij Taken (met "van <naam>" onder Verbinden → Met jou gedeeld);
- in zijn agenda-app als `…/calendars/<eigen login>/gedeeld-<id>/`, met als naam
  "<agenda> (<eigenaar>)". DAVx⁵ en Thunderbird vinden hem vanzelf bij de volgende synchronisatie.

Met leesrecht weigert CalDAV schrijven (403) en toont de web-app geen knoppen; met bewerkrecht
mag de ander afspraken en taken maken, wijzigen en verwijderen. De agenda hernoemen of
weghalen blijft voor de eigenaar. Een abonnement deel je altijd om te lezen.

Een adresboek gaat net zo: de ander ziet de contacten in de web-app en in zijn contacten-app als
`…/addressbooks/users/<eigen login>/gedeeld-<id>/`; met bewerkrecht mag hij contacten toevoegen
en wijzigen.

Wie iets gedeeld kreeg, haalt het zelf weg met **Verlaten** onder Met jou gedeeld. Kwam de
deling via een groep, dan beslist de eigenaar (de API geeft dan `via_group`).

API: `GET`/`POST /api/v1/agenda/collections/{id}/shares` (`{user_id | group_id, permission}`;
nog eens posten wijzigt het recht), `DELETE /api/v1/agenda/shares/{id}` en, om te verlaten,
`DELETE /api/v1/agenda/collections/{id}/share`.
