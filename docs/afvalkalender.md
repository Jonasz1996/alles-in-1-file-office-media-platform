# Afvalkalender en eigen iCal-abonnementen

Jonas 7-12: in de agenda ontbrak de afvalkalender van de losse Agenda-app
(http://192.168.105.172:5269, feed `/ics`), en hij wil eigen ICS/iCal-feeds kunnen volgen met
per feed een naam, kleur en verversinterval.

## Eigen iCal-abonnementen (plugin `agenda`)

Bestond al (BACKLOG punt 34, `app/subscriptions.py`). Nieuw:

- `dav_collection.refresh_minutes` (migratie 0047): hoe vaak het abonnement ververst, 15 minuten
  tot een week; leeg = elk uur zoals vroeger. De achtergrondtaak kijkt elke 5 minuten.
- `POST /api/v1/agenda/subscriptions` neemt `color` (`#rrggbb`) en `refresh_minutes`.
- `PATCH /api/v1/agenda/collections/{id}`: naam, kleur en (alleen bij een abonnement)
  interval achteraf wijzigen.
- Web: Agenda → Verbinden → "Abonneren op een agenda": kleur, interval en een knop Wijzigen per
  abonnement. De kleur kleurt de afspraken in de maand.

## Afvalkalender (plugin `afvalkalender`, vereist `agenda`)

- `app/afval.py` praat met de API van recycleapp.be (`api.fostplus.be/recyclecms/public/v1`,
  kop `x-consumer: recycleapp.be`, geen sleutel): postcodes, straten, ophalingen.
- Het adres wordt een gewoon abonnement met `source_url = afval:recycleapp?zip=…&street=…&nr=…`
  en standaard `refresh_minutes = 1440` (dagelijks). `app/subscriptions.py` haalt zo'n adres
  niet zelf op maar via het nieuwe haakpunt `agenda_source` van de plugin (`app.afval:source`).
  Plugin uit = de haak is weg: de oude ophaaldagen blijven staan, `refresh_error` zegt waarom.
- Inhoud zoals de losse app: 180 dagen vooruit vanaf vandaag, hele-dagafspraken, soort afval in
  SUMMARY en CATEGORIES, een VALARM om 18:00 Belgische tijd de avond ervoor (absolute TRIGGER,
  ook in DAVx⁵/Thunderbird). Het belletje van het platform geeft die herinnering ook.
- Routes: `GET /api/v1/afval/postcodes?q=`, `GET /api/v1/afval/straten?postcode=&q=`,
  `POST /api/v1/afval`. Mislukt het eerste ophalen, dan blijft er niets staan (sinds 8-12 ook
  bij een onverwachte fout). Een half abonnement van daarvoor toont Beheer → Beveiliging als
  mislukte poging, met **Opnieuw proberen** en **Mislukte pogingen opruimen**
  (`api/app/routers/admin_agenda.py`).
- Web: Agenda → Verbinden → "Afvalkalender" (eigen chunk `WasteCalendar.tsx`, alleen als de
  plugin aan staat).

Tijdelijk de oude feed: een beheerder kan bij "Abonneren op een agenda" ook
`http://192.168.105.172:5269/ics` volgen (adres in het eigen netwerk mag alleen de beheerder).
