# Handleiding voor de beheerder

Wat je als beheerder op het platform doet, in gewone taal. Alles staat op **/beheer** (alleen
voor beheerders). Voor gezinsleden is er [aan-de-slag.md](aan-de-slag.md); installeren en bijwerken
staan in [infra/single/README.md](../infra/single/README.md) (één container) en
[runbooks/cluster.md](runbooks/cluster.md) (het cluster).

## Accounts

- **Nieuwe gebruiker** (op /beheer → Gebruikers): naam, e-mailadres, een eerste wachtwoord (minstens
  het aantal tekens dat er staat), de rol (gebruiker of beheerder) en eventueel een **quotum** in GB
  (leeg = de standaard van de server, 0 = onbeperkt). Geef het eerste wachtwoord persoonlijk door;
  de gebruiker kiest daarna een eigen wachtwoord. Stuur hem ook [aan-de-slag.md](aan-de-slag.md).
- **Blokkeren**: de gebruiker kan niet meer inloggen en wordt overal uitgelogd; zijn bestanden en
  delingen blijven. **Blokkade opheffen** maakt dat ongedaan.
- **Verwijderen…** haalt het account en al zijn bestanden definitief weg, op de achtergrond. Dat
  kan alleen bij een geblokkeerd account en kan niet terug.
- **2FA uitzetten**: voor wie zijn telefoon kwijt is maar zijn wachtwoord nog weet.
- **Groepen** (/beheer → Groepen): mensen samen, zodat je een map in één keer met "Gezin" deelt.

## Huisstijl: eigen logo en achtergrond

In **Overzicht → Huisstijl** kies je een eigen logo (bovenbalk en inlogscherm) en een achtergrond
voor elke pagina, zoals bij Nextcloud. De achtergrond vult altijd het hele scherm (de langste kant
wordt afgeknipt); de pagina's staan erop op een half doorzichtig paneel in de kleur van het thema.
Daaronder kies je een **accentkleur** (knoppen, links, selectie); de tekst op knoppen wordt vanzelf
wit of zwart. PNG, JPEG of WebP; het logo hooguit 1 MB, de
achtergrond hooguit 5 MB. Geen SVG: die kan script bevatten. **Standaard terugzetten** haalt ze
weer weg. Ze staan in de database, dus in het cluster zien alle nodes hetzelfde
(API: `api/app/routers/branding.py`).

## Iemand kan niet meer inloggen

1. De gebruiker klikt op de inlogpagina op **Wachtwoord vergeten of kan niet inloggen?** en krijgt
   een code zoals `RESET-7KQ2-M9XD-4TNB-H3VA` (24 uur geldig).
2. Jij plakt die code in de console van de container (Proxmox-console, niet via ClusterForge):

   ```bash
   docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account RESET-7KQ2-M9XD-4TNB-H3VA
   ```

3. Je ziet voor welk account het is en een **tijdelijk wachtwoord** (één uur geldig). Geef dat
   door; bij het inloggen kiest de gebruiker meteen een nieuw wachtwoord en zet hij 2FA opnieuw aan.

De volledige uitleg (ook in het cluster) staat in
[infra/single/README.md](../infra/single/README.md#kan-niet-inloggen-wachtwoord-of-2fa-kwijt).

## Opslag

- **/beheer → Opslag** toont hoeveel ruimte alles inneemt (na ontdubbelen), per gebruiker, met
  eerdere versies en de prullenbakken apart.
- **Bewaartermijn van de prullenbak**: na hoeveel dagen het platform weggegooide bestanden vanzelf
  definitief wist (0 = pas als de gebruiker zijn prullenbak leegt). Elk uur ruimt het op.
- Is de schijf voor meer dan 80 % vol, dan krijgen beheerders een melding bij het belletje (één
  per dag). Ruim dan op of geef de container meer ruimte.
- Gebruikers zien zelf een waarschuwing bovenaan Bestanden vanaf 90 % van hun quotum.

## Beveiliging

Op **/beheer → Beveiliging**:

- **2FA verplicht voor iedereen**: wie nog geen 2FA heeft, moet het na het inloggen eerst aanzetten.
- **HTTPS** met een eigen domein en Let's Encrypt, als het platform niet achter Nginx Proxy
  Manager staat. De HSTS-header stuurt normaal de reverse proxy (NPM/ClusterForge), niet de app.
  Zonder proxy: zet `HSTS=true` in `/opt/platform/.env` (`PLATFORM_HSTS`), dan stuurt de app hem
  zelf over https met dit certificaat.
- **Openbare links**: alle links waarmee gebruikers iets met mensen zonder account delen, met
  eigenaar, wachtwoord en vervaldatum. **Intrekken** werkt meteen. Het adres zelf zie je niet.
- **Beveiligingslog**: aanmeldingen (gelukt, mislukt, op slot), wachtwoorden en 2FA, accounts en
  links, 180 dagen bewaard. Veel "mislukt" bij één account betekent dat iemand een wachtwoord
  probeert te raden; het account gaat dan vanzelf even op slot.
- **Agenda-abonnementen**: alle iCal-adressen die gebruikers als agenda volgen, met eigenaar, het
  aantal items en de laatste ophaling of de fout; de fouten staan bovenaan. **Weghalen** haalt
  het abonnement bij de gebruiker weg; **Opnieuw proberen** (bij een fout) haalt het meteen op,
  met de rechten van de eigenaar. Een bron van een plugin staat er in gewone taal
  ("Afvalkalender (recycleapp.be)" in plaats van `afval:recycleapp?…`). Een abonnement dat nog
  nooit iets ophaalde en een fout heeft, is een **mislukte poging** (vóór 8-12 kon een
  afvalkalender die bij het toevoegen misliep half blijven staan): bovenaan staat dan
  **Mislukte pogingen opruimen**, dat alleen die weghaalt (nooit vanzelf). De server haalt elk
  adres elk uur op, zelf (niet de browser van de gebruiker). Daarom geldt:
  - alleen `http(s)://` en `webcal://`, geen adres met een wachtwoord erin, hooguit 10 MB en
    20 seconden, en elke doorverwijzing wordt opnieuw nagekeken;
  - een adres in het **eigen netwerk** (192.168.…, 10.…) kan alleen een beheerder kiezen, zodat
    een gebruiker via de server geen diensten in het LAN kan aftasten; loopback (127.0.0.1) en
    link-local (169.254.…) kunnen nooit;
  - hooguit 20 abonnementen per gebruiker;
  - zuinig: de server vraagt met de ETag en Last-Modified van de vorige keer; zegt de bron
    "niets veranderd" (304) of is de inhoud dezelfde, dan blijft alles staan zoals het was
    (migratie 0037).

## Taken en meldingen

- **/beheer → Taken**: wat het platform op de achtergrond doet (voorbeelden maken, indexeren,
  media). Mislukte taken kun je in één keer opnieuw starten.
- Wie een upscaling of ondertitels startte, krijgt een melding als dat klaar of mislukt is.
- **NAS-sync** (/beheer → Opslag): gewone bestanden in twee richtingen met een map op de NAS, per
  gebruiker aan te zetten; verwijderd gaat aan de andere kant 30 dagen naar de prullenbak of naar
  `.verwijderd/`. Per bibliotheek kies je gewone opslag of een **NAS-map** (één kopie, op de NAS).
  Alleen met `NAS_DIR` in .env. Runbook: `docs/runbooks/nas-sync.md` (migratie 0039 en 0040).
- **AI-vergroten** (Bestanden, rechtsklik op een foto of video): ook gewone gebruikers kunnen een
  eigen foto (×2 of ×4) of video (AI 4K) in de rij van de upscaler zetten, hooguit 20 tegelijk per
  gebruiker. Stijl *natuurlijk* (foto's, film) of *animatie* (tekeningen, tekenfilm). De
  upscaler werkt alleen van :20 tot :35 (instelbaar op /beheer → Media) (migratie 0038).
- Herinneringen bij afspraken: een kwartier voor het begin (of op de tijd van de herinnering in
  de agenda-app) een melding, voor de eigenaar en wie de agenda gedeeld kreeg. Een cluster stuurt
  er ook maar één.

## Samenwerken

- **Activiteit** (/activiteit): wie wat toevoegde, wijzigde, verplaatste, weggooide of deelde,
  in je eigen bestanden en in wat met je gedeeld is. De regels blijven **90 dagen** staan en gaan
  daarna vanzelf weg (elk uur opgeruimd). Een bulkactie op veel bestanden geeft hooguit 200
  regels; de laatste zegt hoeveel er nog bij hoorden.
- **Opmerkingen** bij mappen en bestanden: wie het mag zien, mag meepraten; de schrijver of de
  eigenaar haalt een opmerking weg. Hooguit 30 per minuut per gebruiker (elke opmerking geeft
  meldingen). Opmerkingen gaan mee weg met het bestand; van een verwijderd account blijft de
  tekst staan zonder naam.
- **Gedeelde agenda's en adresboeken**: een gebruiker deelt ze zelf onder Agenda → Verbinden, om
  te lezen of te bewerken, met iemand of een groep. Wie een agenda kreeg, kan hem zelf
  **verlaten**, behalve als hij via een groep kwam: haal de gebruiker dan uit de groep of vraag
  de eigenaar. Meer in [agenda-contacten.md](agenda-contacten.md).

## Back-up

- Alles staat in de datamap (`/tank/platform`, of `/opt/platform/data/platform` zonder `/tank`).
  Een **ZFS-snapshot** daarvan op de Proxmox-host is een geldige back-up.
- Vóór elke update maakt het installatiescript een kopie van de database in de map `backup`
  ernaast. Dat is een vangnet voor de update, geen back-up: hij staat op dezelfde schijf.
- Agenda's, contacten, taken, opmerkingen en de activiteit zitten in de database, dus ook in de
  snapshot. Een abonnement wordt na een herstel gewoon weer opgehaald. Een gebruiker kan
  zijn agenda en contacten ook zelf exporteren op /agenda → Verbinden.
- In het cluster: zie [runbooks/cluster.md](runbooks/cluster.md).

## Als er iets misgaat

De runbooks per onderdeel staan in [README.md](README.md#runbooks-als-er-iets-misgaat): media,
office, zoeken, gezichten, het cluster en replicatie.
