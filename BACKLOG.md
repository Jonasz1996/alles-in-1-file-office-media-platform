# Backlog

Werklijst van de thread "Backlog zelfstandig afwerken" (gestart 30-11-2026). Elk punt wordt een
eigen PR met groene CI en een testlijst van hoogstens 5 stappen. De PR's staan op elkaar, in de
volgorde van deze lijst. Werk dat al in een andere open PR zit (Tools-tab, Torrents, Android-
afspelen, client-apps, zoek-perf/belasting/OpenAPI, ClusterForge-template) staat hier niet. De
Tools-thread houdt een eigen lijst bij in `docs/backlog-tools.md` (op zijn stapel).

Status: `open`, `bezig`, `PR #n` (klaar, wacht op test/merge), `gemerged`.

## Ideeën van Jonas (30-11) — gaan voor

| # | Idee | Stand | Status |
|---|------|-------|--------|
| J1 | Verder kijken waar je gebleven was, over alle toestellen heen | **Al gebouwd** (fase 5 M7 + fase 11): de voortgang staat op de server per profiel (`/api/v1/media/progress`), rij "Verder kijken" op /media, en de Android-app stuurt ook offline voortgang door (PR #24). Geen nieuwe PR. | overgeslagen |
| J2 | Profielen per gebruiker met kindermodus | **Al gebouwd** (fase 11 stap 7): profielen met pincode en kinderslot (leeftijdsgrens), `/api/v1/media/profiles`, beheerder zet een grens per account. Geen nieuwe PR. | overgeslagen |
| J3 | Automatische ondertitels lokaal met Whisper, op de RTX 3060 Ti binnen het GPU-venster (:20-:35) | **Nieuw.** Zelfde opzet als de upscaler: een eigen worker op jbogaertmedia2 vraagt werk alleen binnen het venster, draait Whisper op de GPU en zet een `.srt` naast de video. Instellen op /beheer → Media; knop "Ondertitels maken" bij een film of aflevering. | PR #49 |
| J4 | Fotobibliotheek met gezichts- en objectherkenning (Immich vervangen) | **Grotendeels gebouwd** (fase 6): foto's, tijdlijn, kaart, albums, gezichten/personen en zoeken op beeld (SigLIP), plus automatisch uploaden van de camera in de Android-app. Staat in het cluster nog uit (container analyse). Wat nog ontbreekt t.o.v. Immich: automatische labels per foto (objecten zoals "hond", "strand") om op te bladeren. Gebouwd als pagina **Ontdekken** (personen, plaatsen, dingen) op wat er al is; echte labels per foto pas als de drempels van zoeken op beeld (BZ4) betrouwbaar zijn. | PR #53 |

## Werklijst

| # | Soort | Punt | Status |
|---|-------|------|--------|
| 1 | security, feature | **Inloggen via Authentik (OIDC/SSO).** Eigen OIDC-client (authorization code + PKCE, ID-token via JWKS met pyjwt, geen nieuwe bibliotheek). Knop op de inlogpagina, koppelen aan een bestaand account op e-mail, optioneel nieuwe accounts aanmaken, Authentik-groep → beheerder. Instellen op /beheer → Beveiliging. Werkt alleen als het aan staat; single-node zonder Authentik blijft gelijk. | PR #46 (Tools-thread) |
| 2 | security | **Beveiligingslog.** Aanmeldingen (wachtwoord, SSO), mislukte pogingen, 2FA en wachtwoord gewijzigd, beheeracties op accounts, gedeelde links; tonen op /beheer → Beveiliging met filter, bewaartermijn instelbaar. | PR #71 |
| 3 | security | **Wachtwoord raden over veel IP's afremmen.** Inloggen heeft nu alleen een limiet per IP; er komt een teller per account (zoals bij de 2FA-codes) met oplopende wachttijd, zonder te verraden of een account bestaat. | PR #62 |
| 4 | integratie | **ClusterForge-integratie: gezondheid met details.** `GET /health/details` (met een token uit de .env) met database, opslag (mount schrijfbaar), worker, schijfruimte, versie en migratiestand, zodat de ClusterForge-check en -UI de echte toestand van de app zien in plaats van alleen "poort open". | Tools-thread (met /metrics) |
| 5 | security | **Afhankelijkheden bijhouden.** Dependabot (GitHub zelf, geen extra tool) voor pip/uv, npm, Gradle en GitHub Actions, wekelijks en gegroepeerd, met de basisbranch als doel. | PR #56 |
| 6 | docs | **Documentatie-index.** `docs/README.md` met alle handleidingen en runbooks per onderwerp, en de README bovenaan bijwerken met wat het platform nu allemaal kan. | PR #57 |
| 7 | feature | **Meldingen in de app.** Een belletje: iets met je gedeeld, een taak klaar of mislukt, opslag bijna vol, nieuwe aanmelding vanaf een onbekend apparaat. Zoals Nextcloud-meldingen, zonder e-mail. | PR #85 |
| 8 | feature | **Passkeys (WebAuthn).** Inloggen met een passkey als tweede factor of zonder wachtwoord; eigen verificatie (ES256/RS256, attestation "none") met `cryptography`, geen py_webauthn. Staat al in het stappenplan. | PR #99 |
| 9 | UX | **Opslaglimiet zichtbaar.** Account toonde de balk al; nu ook een waarschuwing bovenaan Bestanden vanaf 90 % van de limiet. | PR #64 |
| 10 | tests | **Tests voor beveiliging.** Tests voor het beveiligingslog en de accountteller, e2e voor de inlogpagina (de nep-IdP voor SSO zit al in PR #46). | in de PR's van 2 en 3 |
| 11 | feature | **Agenda en contacten (CalDAV/CardDAV).** Vervangt Nextcloud Agenda/Contacten: eigen DAV-server op de bestaande WebDAV-basis, werkt met DAVx⁵ en Thunderbird; eenvoudige weergave in de web-app. | PR #76 (server) + PR (web-app /agenda) |
| 12 | performance | **Statische bestanden voorgecomprimeerd.** De web-build levert `.br`/`.gz` naast de bestanden en de server geeft die rechtstreeks, met lange cache voor bestanden met een hash in de naam. | al gebouwd (fase 3: vite schrijft .br/.gz, app en nginx geven ze met immutable cache) |

## Werklijst 2 (30-11, na punt 1-12)

Gecontroleerd tegen wat er al is: versies, prullenbak met bewaartermijn, wachtwoord/vervaldatum
op links, uploadlinks en een limiet op linkwachtwoorden bestaan al en staan hier dus niet.

| # | Soort | Punt | Status |
|---|-------|------|--------|
| 13 | feature | **Recent.** Pagina met je laatst gewijzigde en geüploade bestanden over alle mappen heen, nieuwste bovenaan (zoals "Recent" in Nextcloud). Favorieten zijn niet nodig: tags per gebruiker met een filter in Zoeken bestaan al. | PR #100 |
| 14 | feature | **Agenda's delen.** Een agenda delen met een groep of gebruiker (lezen of bewerken), net als mappen; DAVx⁵ toont dan ook de gedeelde agenda. | PR (Agenda) |
| 15 | feature | **Meldingen bij taken.** Melding als een import, upscaling of ondertitel-taak die jij startte klaar is of mislukt (punt 7 deed delen, verzoeken, opslag en aanmeldingen). | PR #101 |
| 16 | integratie | **Beheerdersmelding bij weinig schijfruimte.** Beheerders krijgen een melding als de datamap meer dan 80 % vol is (dezelfde grens als de waarschuwing op /beheer) (één keer per dag), zodat het ook in het cluster opvalt voor uploads mislukken. | PR #102 |
| 17 | feature | **Afspraken maken in de web-app.** /agenda toont nu alleen; afspraak toevoegen, wijzigen en verwijderen (schrijft gewone iCalendar naar dezelfde agenda, dus DAVx⁵ ziet het meteen). | PR #103 |
| 18 | feature | **Contacten bewerken in de web-app.** Contact toevoegen en wijzigen (naam, telefoon, e-mail) als vCard. | PR #104 |
| 19 | tests | **e2e voor passkeys met een virtuele sleutel.** Chromium heeft een virtuele authenticator (CDP WebAuthn): toevoegen, uitloggen, inloggen met de passkey, echt in de browser. | PR #105 |
| 20 | tests | **iCalendar-tests.** Randgevallen voor de agenda: herhalingen (RRULE met UNTIL/COUNT), hele dagen, tijdzones, lange regels. | PR #106 |
| 21 | UX | **Markdown-notities.** Opgemaakt tonen en bewerken van `.md` bestond al (viewer/TextView.tsx); erbij komt **Nieuw → Notitie** (een leeg `Nieuwe notitie.md`, ook zonder office), dat meteen opent om te typen. Vervangt Nextcloud Notities. | PR #107 |
| 22 | security | **Overzicht van alle openbare links voor de beheerder.** Op /beheer → Beveiliging: alle actieve lees- en uploadlinks van iedereen, met eigenaar, vervaldatum en een knop intrekken. | PR #108 |
| 23 | docs | **Aan de slag (voor gezinsleden).** Korte handleiding: inloggen, app installeren, foto's automatisch uploaden, delen, passkey toevoegen, agenda op de telefoon. | PR #109 |
| 24 | performance | **Mappen tellen zonder N+1.** Nagaan of de lijst van een map per kind extra queries doet (grootte, aantal, deelstatus) en die bundelen; meten met `e2e/perf/belasting.py`. | PR #117 |

## Werklijst 3 (30-11 avond, na punt 13-24)

Gecontroleerd tegen wat er al is: er zijn nog geen favorieten, opmerkingen of activiteit bij
bestanden; de QR-code van 2FA kan hergebruikt worden. Punt 14 (agenda's delen) schuift mee.

| # | Soort | Punt | Status |
|---|-------|------|--------|
| 25 | feature | **Favorieten.** Een ster bij mappen en bestanden en een lijst Favorieten naast Recent (zoals in Nextcloud). Migratie 0031. | PR #123 |
| 26 | UX | **QR-code bij een openbare link.** In het deelvenster een QR-code om de link met een telefoon te scannen; dezelfde eigen QR-maker als bij 2FA. | PR #125 |
| 27 | feature | **Agenda en contacten importeren en exporteren.** Een `.ics` of `.vcf` inlezen op /agenda (overstappen van Google of Nextcloud) en alles als bestand downloaden. | PR #127 |
| 28 | feature | **Taken afvinken.** Taken (VTODO) uit de agenda tonen in de web-app, afvinken en toevoegen; DAVx⁵ en Tasks.org zien hetzelfde. | PR #130 |
| 29 | tests | **e2e voor beheer en agenda.** Browser-tests voor het linkoverzicht (punt 22), afspraken en contacten bewerken (17, 18) en Nieuw → Notitie (21). | PR #132 |
| 30 | docs | **Handleiding voor de beheerder.** Accounts maken en blokkeren, de resetcode, opslag en bewaartermijn, back-up, links en het beveiligingslog, in gewone taal. | PR #133 |
| 31 | security | **Veiligheidskoppen getest.** Eén test die bij elke soort antwoord (pagina, API, bestand, openbare link, WebDAV) de koppen nagaat: CSP, HSTS op https, nosniff, frame-ancestors, referrer-policy. | PR (test_veiligheidskoppen) |
| 32 | feature | **Activiteit.** Per map en voor jezelf: wie wat toevoegde, wijzigde, verwijderde of deelde, de nieuwste eerst (zoals Nextcloud Activiteit). Migratie. | PR (Samenwerken) |
| 33 | feature | **Opmerkingen bij bestanden.** Een gesprekje onder een bestand of map voor wie erbij mag, met een melding voor de anderen. Migratie. | PR (Samenwerken) |
| 34 | integratie | **Agenda-abonnementen.** Een iCal-adres (feestdagen, school, sportclub) toevoegen als agenda die alleen leest en elk uur ververst. | PR (Agenda) |

## Werklijst 4 (30-11 nacht, na punt 25-34 en 14)

| # | Soort | Punt | Status |
|---|-------|------|--------|
| 35 | feature | **Adresboeken delen.** Zoals agenda's (punt 14): een adresboek delen met iemand of een groep, lezen of bewerken; in CardDAV als `gedeeld-<id>`. | PR (Agenda) |
| 36 | UX | **Een gedeelde agenda verlaten.** Wie een agenda kreeg, kan hem onder Verbinden zelf weghalen (nu kan alleen de eigenaar stoppen). | PR (Agenda) |
| 37 | feature | **Herinneringen bij afspraken.** Een melding in het belletje een kwartier (of de VALARM-tijd) voor een afspraak begint, ook voor gedeelde agenda's. | PR (Agenda) |
| 38 | UX | **Opmerkingen zichtbaar in de lijst.** Een klein tekstballon-icoon met het aantal bij mappen en bestanden met opmerkingen; klikken opent het gesprek. | PR (werklijst 4) |
| 39 | UX | **Activiteit filteren.** Alleen wat anderen deden, of alleen één soort (toegevoegd, verwijderd, gedeeld); onthouden per gebruiker. | PR (werklijst 4) |
| 40 | security | **Limieten op opmerkingen en abonnementen.** Hooguit 30 opmerkingen per minuut per gebruiker en 20 abonnementen per gebruiker; de beheerder ziet abonnementen met fouten. | PR (werklijst 4) |
| 41 | perf | **Activiteit zonder verrassingen.** Een test dat GET /activity en het schrijven bij een bulkactie (1000 bestanden) een vast aantal queries doen, en de index op (owner_id, at) echt gebruikt wordt (PostgreSQL EXPLAIN). | PR (werklijst 4) |
| 42 | tests | **Abonnementen end-to-end.** Een nep-iCal-server in de e2e-harnas (beheerder, eigen netwerk) en de knoppen Abonneren, Nu verversen en Opzeggen in de browser. | PR (werklijst 4) |
| 43 | docs | **Beheerdershandleiding bijwerken.** Activiteit (90 dagen), opmerkingen, abonnementen (de regel voor het eigen netwerk) en gedeelde agenda's in docs/beheer.md. | PR (werklijst 4) |
| 44 | feature | **Versies van tekst vergelijken.** In Versies… van een tekst- of markdownbestand: de verschillen met de huidige versie naast elkaar. | PR (werklijst 4) |
| 45 | integratie | **ClusterForge: achtergrondwerk op één node.** Het verversen van abonnementen (en andere lussen zonder job-rij) alleen op de node die de leider is, zodat drie nodes niet drie keer ophalen. | PR (werklijst 4) |
| 46 | UX | **Startpagina Vandaag.** Afspraken en taken van vandaag, de laatste bestanden en nieuwe opmerkingen op één pagina, als je wilt de eerste pagina na het inloggen. | open |

## Klaar

(nog niets)
