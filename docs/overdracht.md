# Overdracht (plugin `overdracht`): de Gokapi-vervanger

Vraag van Jonas (7-12): "volgende dat moet worden omgezet is gokapi / een soort WeTransfer: geen
limiet op filesize, kiezen hoeveel download + log ervan". Zelf gebouwd als plugin (functie,
ingebouwd, standaard **aan**). Migratie 0047 (tabellen `transfer` en `transfer_log`), taak
`app.overdracht:loop`, router `app/routers/overdracht.py`, web `web/src/overdracht/`.

## Wat het doet

- **Versturen** (Bestanden → Overdracht → *Bestanden versturen*): bestanden of een hele map
  uploaden en een link `/o/<token>` delen. Per link: hoeveel keer downloaden (leeg = onbeperkt),
  vervaldatum (1 dag tot 90 dagen of nooit), wachtwoord, bestanden naar de prullenbak na afloop,
  en een melding bij elke download.
- **Geen grens op de bestandsgrootte**: hervatbaar uploaden (tus, zoals in Bestanden), maar
  zonder `MAX_UPLOAD_BYTES`. Alleen je quotum en de schijf tellen.
- **Log**: elke opening, download (telt / hervat), zip, upload en fout wachtwoord, met tijd,
  IP-adres en user-agent. Wissen kan per overdracht.
- **Downloadpagina**: per bestand of alles als zip (telt als één download). Een hervatte
  download (Range verder dan 0) en HEAD tellen niet. Het maximum is atomair: twee tegelijk geven
  nooit één te veel.
- **Directe link** per bestand (de hotlink van Gokapi): alleen zonder wachtwoord, telt als
  download.
- **Ontvangstlink** (*Ontvangstlink maken*, de File Request van Gokapi): iemand zonder account
  stuurt bestanden naar jou, met een maximum aantal bestanden en GB, vervaldatum, wachtwoord en
  bericht. De bestanden komen in Bestanden → Overdrachten → Ontvangen.
- **Bewerken**: titel, bericht, grenzen, vervaldatum, wachtwoord; de teller op 0 zetten zet een
  afgelopen overdracht weer open. Bestanden toevoegen kan in de overdracht of gewoon in de map in
  Bestanden.
- Een beheerder ziet met *Van iedereen tonen* de overdrachten van alle gebruikers.

## Hoe het gebouwd is

De bestanden zijn gewone bestanden in Bestanden (`Overdrachten/<titel> (datum)`), zodat
ontdubbeling, quotum, virusscan, previews en de prullenbak vanzelf meekomen. Een ontvangstlink
uploadt via een gewone uploadlink (tabel `share`, label "Overdracht: …") die alleen de plugin
kent: het token daarvan gaat nooit naar buiten, de pagina gebruikt het token van de overdracht.
De sleutel van de publieke pagina is dezelfde soort als die van `/s/<token>` (12 uur, vervalt
met het wachtwoord), maar hoort bij de overdracht.

Elke minuut zet de taak verlopen of opgebruikte overdrachten dicht; met *bestanden naar de
prullenbak* gaat de map naar de prullenbak (tot die geleegd wordt). Het log blijft tot je de
overdracht verwijdert. Logregels van de toegang maskeren `/o/<token>` en de directe link.

## Gokapi tegenover Overdracht

| Gokapi | Hier |
|---|---|
| Aantal downloads, dagen, onbeperkt | ja (vervaldatum vrij te kiezen) |
| Wachtwoord | ja (argon2, met slot tegen raden) |
| Hotlink | directe link per bestand |
| Delen: kopiëren, mail, QR, deelmenu | kopiëren, mailen, deelmenu van de gsm |
| Map of meerdere bestanden, slepen | ja (submappen blijven) |
| Ontdubbeling | ja (blobs) |
| Bewerken, vervangen, verwijderen | ja; vervangen = in de map in Bestanden |
| Downloaden zonder te tellen | de eigenaar opent de map in Bestanden |
| File Requests (titel, max bestanden/grootte, vervaldatum, notitie) | ontvangstlinks |
| Log (download, upload, ...) | per overdracht, met IP en user-agent |
| Gebruikers, rollen, API-sleutels, OIDC | die van het platform (app-wachtwoorden, SSO) |
| S3, eind-tot-eind-versleuteling | niet: de opslag is die van het platform (SeaweedFS) |

## Uit

Plugin uit = geen routes (`/api/v1/overdracht…` 404), geen taak, geen tab; links geven 404. De
bestanden blijven in Bestanden en de tabellen blijven staan; aanzetten brengt alles terug.
