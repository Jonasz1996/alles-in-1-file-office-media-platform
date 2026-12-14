# Testlijst client-apps (stapel van de thread "Client-apps afwerken")

Per PR of branch, in de volgorde van mergen, wat er veranderde en hoe je het test (hooguit 5
stappen). Android: installeer de APK van de laatste branch die je test (de versie staat in
Instellingen → Apps → Platform); elke versie bevat alles van de branches erboven. Desktop:
installeer het installatiebestand uit de release `clients`.

| # | Branch / PR | Versie | Wat |
|---|---|---|---|
| 1 | #19 | Android 0.2, desktop 0.2.0 | audio/ondertitels, muziek, profielen, offline, Chromecast; update-check |
| 2 | #24 | Android 0.2.1 | offline voortgang naar het platform |
| 3 | #25 | — | JVM-tests in de Android-workflow |
| 4 | #27 | — | runbook client-apps |
| 5 | #33 | Android 0.2.2 | ondertitels naar de Chromecast |
| 6 | #37 | Android 0.2.3 | offline alleen via wifi, vrije ruimte |
| 7 | pip | Android 0.2.4 | beeld-in-beeld |
| 8 | sha | Android 0.2.5, desktop 0.2.1 | sha256-controle van updates (+ server `/api/v1/apps/sha256`) |
| 9 | zoeken | Android 0.2.6 | zoeken in een bibliotheek (+ server `?q=`) |
| 10 | http | Android 0.2.7 | waarschuwing bij http naar een publiek adres |
| 11 | docs | — | runbook cluster, CHANGELOG |
| 12 | sso-ontwerp | — | ontwerp SSO voor de apps |
| 13 | tests2 | — | offline-wachtrij getest |
| 14 | muziek | Android 0.2.8 | muziekwachtrij, herhalen, willekeurig |
| 15 | ondertitelstijl | Android 0.2.9 | grootte en donker vlak voor ondertitels |
| 16 | tv | Android 0.2.10 | Android TV |
| 17 | posters | Android 0.2.11 | posters in een vaste cache |
| 18 | backup | Android 0.2.12 | login niet in de back-up |
| 19 | herstel | Android 0.2.13 | speler herstelt na een failover |
| 20 | spoelen | Android 0.2.14 | dubbeltik om te spoelen |
| 21 | volgende | Android 0.2.15 | volgende aflevering met aftellen |
| 22 | slaaptimer | Android 0.2.16 | slaaptimer voor muziek |
| 23 | snelkoppelingen | Android 0.2.17 | snelkoppelingen op het icoon |
| 24 | autostart | desktop 0.2.2 | starten bij aanmelden |
| 25 | contract | Android 0.2.18 | contracttests app ↔ server |
| 26 | runbook2 | — | runbook uitgebreid |
| 27 | uitloggen | Android 0.2.19 | uitloggen ruimt op |
| 28 | testlijst | — | dit bestand |
| 29 | kwaliteit | Android 0.2.20 | kwaliteit kiezen, 720p op mobiele data |
| 30 | aftiteling | Android 0.2.21 | aftellen vanaf de aftiteling |
| 31 | hoofdstukken | Android 0.2.22 | hoofdstukken in de speler |
| 32 | seizoen | Android 0.2.23 | seizoen offline |
| 33 | toegankelijk | Android 0.2.24 | TalkBack voor posters en muziekbalk |
| 34 | tooltip | desktop 0.2.3 | tooltip met de laatste synchronisatie |
| 35 | desktoptests | — | contracttests desktop ↔ server |
| 36 | tvgids | Android 0.2.25 | live tv: nu en straks |
| 37 | sso-server (op #46) | server | app-code en `/api/v1/auth/oidc/app-token` |
| 38 | sso-app | Android 0.2.26, desktop 0.2.4 | inloggen via Authentik in de apps |
| 39 | ondertitelsync | Android 0.2.27 | vertraging van ondertitels |
| 40 | wachtrij | Android 0.2.28 | muziek hierna of achteraan |
| 41 | sorteren | Android 0.2.29 | sorteren in een bibliotheek |
| 42 | pauze | desktop 0.2.5 | synchronisatie pauzeren |
| 43 | foutmeldingen | Android 0.2.30 | fouten van de speler in gewone taal |
| 44 | opslag | Android 0.2.31 | offline opslag en alles wissen |
| 45 | delen | Android 0.2.32 | delen naar het platform |
| 46 | contract2 | — | contracttests live tv en item |
| 47 | muziekzoeken | Android 0.2.33 | muziek zoeken (+ server `?q=` op albums) |
| — | readme, runbook-sso | — | README Android, runbook SSO |
| 48 | bestanden | Android 0.2.34 | nieuwe map, hernoemen, prullenbak |
| 49 | fotos | Android 0.2.35 | foto's bekijken |
| 50 | muziekoffline | Android 0.2.36 | muziek offline per album |
| 51 | zoekalles | Android 0.2.37 | zoeken over alle bibliotheken |
| 52 | sso-cluster (op sso-server) | server | app-code ondertekend, werkt op elke node |
| 53 | meldingen | desktop 0.2.6 | melding bij een conflict |
| 54 | contract3 | — | contracttests profielen en ondertitel-vertraging |
| 55 | webosupdate | webOS 1.0.1 | melding bij een nieuwere tv-app (+ server `/apps/versions`) |
| 56 | appscluster | server | `/apps` na een failover |
| 57 | paginas | Android 0.2.38 | grote mappen in pagina's |
| 58 | bekijken | Android 0.2.39 | pdf en tekst in de app |
| 59 | uploads | Android 0.2.40 | uploads met voortgang |
| 60 | auto | Android 0.2.41 | muziek in Android Auto |
| 61 | rusttests | — | meer tests voor de desktop-app |
| 62 | bandbreedte | desktop 0.2.7 | grens voor uploaden en downloaden |
| 63 | widget | Android 0.2.42 | widget "Verder kijken" |
| 64 | vergrendeling | Android 0.2.43 | app vergrendelen |
| 65 | beheerapps | server + web | /apps: status van het ophalen |
| 66 | mappen | desktop 0.2.8 | meer dan één map |
| 67 | handleiding2 | docs | handleiding bijgewerkt |
| 68 | deellink | Android 0.2.44 | link delen vanuit Bestanden |
| 69 | bewaren | Android 0.2.45 | opslaan op telefoon |
| 70 | mapopenen | desktop 0.2.9 | map openen |
| 71 | overslaan | desktop 0.2.10 | .platformignore |
| 72 | conflicten | desktop 0.2.11 | conflicten in het venster |
| 73 | bestandensorteren | Android 0.2.46 | sorteren in Bestanden |
| 74 | recent | Android 0.2.47 | recente zoekopdrachten |
| 75 | appcodelimiet | server (op sso-cluster) | test: app-code raden geeft 429 |
| 76 | uploaddienst | Android 0.2.48 | uploads lopen door buiten het scherm |
| 77 | meldingtoestaan | Android 0.2.49 | meldingen vragen bij de eerste upload |
| 78 | gedeeld | Android 0.2.50 | gedeeld met mij |
| 79 | prullenbak | Android 0.2.51 | prullenbak, terugzetten |
| 80 | links | Android 0.2.52 | links beheren, vervaldatum |
| 81 | bestandenzoeken | Android 0.2.53 | bestanden zoeken |
| 82 | logboek | desktop 0.2.12 | logboek |
| 83 | voortgang | desktop 0.2.13 | voortgang per bestand |
| 84 | runbook3 | docs | runbook: bestanden in de apps |
| 85 | uploadtest | tests | melding na een upload getest |
| 86 | verplaatsen | Android 0.2.54 | verplaatsen en kopiëren |
| 87 | openenmet | Android 0.2.55 | openen met een andere app |
| 88 | miniaturen | Android 0.2.56 | miniaturen in Bestanden |
| 89 | versies | Android 0.2.57 | versies, contract prullenbak en versies |
| 90 | bewerken | Android 0.2.58 | bewerken in de browser |
| 91 | foutmelding | desktop 0.2.14 | melding als synchroniseren mislukt |
| 92 | docs9 | docs | handleiding en runbook bijgewerkt |
| 93 | pakketten | docs | testen per pakket |

Branches heten voluit `claude/project-thread-krh9f8-<naam>`; elke branch staat op de vorige.

## Testrondes

Alles in één keer testen hoeft niet. Na het mergen kun je in rondes testen; per ronde één APK (die
van de laatste branch van de ronde) en het platform met alles tot daar. Rijen met alleen tests of
documentatie (3, 4, 11–13, 25, 26, 28, 35, 46, 54, 61) vragen niets: groen in Actions is genoeg.

| Ronde | Rijen | Wat installeren | Waar vooral op letten |
|---|---|---|---|
| A. Spelen | 1–2, 5–10, 15–21, 29–31, 39, 43 | APK van `…-foutmeldingen` | de speler: sporen, ondertitels, kwaliteit, spoelen, volgende, fouten |
| B. Offline | 6, 32, 44, 50 | APK van `…-muziekoffline` | downloaden, wifi, opslag, muziek zonder verbinding |
| C. Muziek | 14, 22, 27, 40, 47 | APK van `…-muziekzoeken` | wachtrij, slaaptimer, zoeken |
| D. Bibliotheek en zoeken | 9, 17, 33, 36, 41, 51 | APK van `…-zoekalles` | zoeken, sorteren, posters, TalkBack, live tv |
| E. Bestanden | 45, 48, 49 | APK van `…-fotos` | delen, beheren, foto's |
| F. Toestel | 16, 18, 23 | dezelfde APK, ook op de tv | Android TV, back-up, snelkoppelingen |
| G. Desktop | 8, 24, 34, 42, 53, 62, 66 | desktop 0.2.8 | autostart, tooltip, pauze, conflicten |
| H. Inloggen via Authentik | 37–38, 52 | eerst #46, `…-sso-server`, `…-sso-cluster` op het platform | Android en desktop, ook met een failover |
| I. Tv en cluster | 55, 56, 65 | webOS 1.0.1, cluster | update-melding, `/apps` na een failover |

De laatste APK (`…-zoekalles` of later) bevat alles: wie maar één keer wil installeren, neemt die en
loopt de rondes af.

## Testen per pakket

De stapel gaat als zes PR's naar GitHub (elk op de vorige), plus één PR voor SSO op de server. Test
per pakket de rijen hieronder; de testrondes A–I hierboven blijven gelden als je liever per
onderwerp test.

| Pakket | Branch (PR) | Rijen | Wat |
|---|---|---|---|
| 1 | `claude/project-thread-krh9f8-pakket-1` (op #37) | 7–30 | speler, updates met sha256, muziek, Android TV, desktop autostart |
| 2 | `claude/project-thread-krh9f8-pakket-2` | 31–45 (zonder 37) | hoofdstukken, seizoen, live tv, SSO in de app, wachtrij, delen |
| 3 | `claude/project-thread-krh9f8-pakket-3` | 46–56 (zonder 52) | muziek zoeken en offline, bestanden, foto's, webOS-update |
| 4 | `claude/project-thread-krh9f8-pakket-4` | 57–66 | grote mappen, pdf/tekst, uploads, Android Auto, widget, slot, meer mappen |
| 5 | `claude/project-thread-krh9f8-pakket-5` | 67–85 (zonder 75) | link delen, sorteren, uploaddienst, gedeeld, prullenbak, zoeken, logboek |
| 6 | `claude/project-thread-krh9f8-pakket-6` | 86–93 | verplaatsen, openen met, miniaturen, versies, bewerken in de browser |
| SSO | `claude/project-thread-krh9f8-sso-pakket` (op #46) | 37, 52, 75 | app-code op de server, werkt op elke node, limiet |

Per pakket hoef je alleen de apps te installeren die erin veranderden (welke versie, staat in
`apps/CHANGELOG.md`). Rijen met "Alleen tekst" of "Alleen een test" sla je over.

## Testen

**1. #19 Android 0.2 en desktop-update.** (1) Film openen, knop rechtsboven: ander audiospoor en
ondertitel kiezen. (2) Muziek-tab: album afspelen, app naar de achtergrond, muziek speelt door
met melding. (3) Lang drukken op een film: offline downloaden; Offline-pagina: afspelen zonder
netwerk. (4) Cast-knop: film op de Chromecast. (5) Desktop: systeemvak → Op updates controleren.

**2. #24 offline voortgang.** (1) Film offline downloaden. (2) Vliegtuigmodus, 5 min kijken.
(3) Netwerk aan, app openen. (4) Op het platform (web): de film staat in "Verder kijken" op de
plek van stap 2.

**3–4. #25, #27.** Niets in de app; CI-job "JVM-tests" groen, `docs/runbooks/client-apps.md`
lezen.

**5. #33 ondertitels op de Chromecast.** (1) Film casten. (2) Knop rechtsboven: een losse
ondertitel kiezen. (3) De ondertitel verschijnt op de tv zonder dat de film herbegint. (4) Uit
zetten: weg op de tv.

**6. #37 wifi en ruimte.** (1) Offline-pagina: schakelaar "Alleen via wifi" (standaard aan) en
de vrije ruimte bovenaan. (2) Wifi uit, mobiele data aan, film downloaden: wacht tot er wifi is.
(3) Schakelaar uit: download start over mobiele data.

**7. pip.** (1) Film spelen, op "home" drukken: klein venster, film speelt door, geen knoppen.
(2) Venster terug groot maken: knoppen terug. (3) Venster wegvegen: film pauzeert. (4) Idem
voor een offline film en live tv.

**8. sha.** (1) Server bijwerken, `GET /api/v1/apps/sha256` geeft per app een som (zonder login).
(2) Android: oudere versie installeren, update laten downloaden: installeert. (3) Desktop: Op
updates controleren, installeert. (Een kapotte download geeft de melding "beschadigd".)

**9. zoeken.** (1) Server bijwerken. (2) Bibliotheek openen, zoekveld bovenaan: een deel van
een titel typen. (3) Na een halve seconde alleen de treffers; % en _ werken als gewone tekens.
(4) Kruisje: weer alles.

**10. http.** (1) Uitloggen. (2) Adres `http://media.jbogaert.be` (publiek, zonder s): het
inlogscherm waarschuwt. (3) `http://192.168.10.146`: geen waarschuwing. (4) `https://…`: geen.

**11–13. docs, sso-ontwerp, tests2.** Alleen documentatie en JVM-tests: lezen, CI groen.

**14. muziek.** (1) Album afspelen. (2) Tik op de muziekbalk: de wachtrij. (3) Vorige/volgende,
herhalen (uit → alles → één), willekeurig. (4) Tik op een nummer: speelt dat.

**15. ondertitelstijl.** (1) Film met ondertitel. (2) Knop rechtsboven → Stijl: "Groot" en
"Op een donker vlak". (3) Ondertitel groter, op een donker vlak. (4) App sluiten, offline film:
zelfde stijl.

**16. tv.** (1) APK op een Android TV / Google TV installeren (Downloader of `adb install`).
(2) Platform staat in de launcher met banner. (3) Pijltjes: posters krijgen een rand, OK opent.
(4) In de speler: OK of pijltjes tonen de knoppen.

**17. posters.** (1) Bibliotheek doorbladeren. (2) App sluiten, vliegtuigmodus, app openen:
de posters die je zag staan er nog. (3) Instellingen → Apps → Platform → Opslag: cache groeit
tot hooguit ~250 MB.

**18. backup.** (1) Normaal starten en inloggen: werkt zoals voorheen. (Herstellen op een nieuw
toestel: de app vraagt opnieuw in te loggen, crasht niet. Moeilijk te testen; optioneel.)

**19. herstel.** (1) Film spelen. (2) In het cluster een failover doen (of de wifi 10 s uit).
(3) "Opnieuw verbinden…" en de film speelt verder op dezelfde plek. (4) Netwerk lang weg: na 3
pogingen een melding met **Opnieuw**; die gaat verder.

**20. spoelen.** (1) Film spelen. (2) Dubbeltik links: 10 s terug; rechts: 10 s vooruit.
(3) Eén tik: knoppen tonen/verbergen zoals altijd. (4) Tandwiel → Afspeelsnelheid (bestond al).

**21. volgende.** (1) Aflevering spelen, naar de laatste seconden spoelen. (2) Aan het einde:
"Volgende aflevering: … over 10 s". (3) Na 10 s de volgende; of "Nu afspelen". (4) "Annuleren":
terug naar de serie. (5) Laatste aflevering: gewoon terug.

**22. slaaptimer.** (1) Album afspelen, wachtrij openen. (2) Slaaptimer "15 min": de tekst zegt
"Nog 15 minuten". (3) "Einde nummer": pauzeert als het nummer uit is. (4) "Uit": niets meer.

**23. snelkoppelingen.** (1) Lang drukken op het icoon: Muziek, Offline, Live tv. (2) Elk opent
meteen die pagina.

**24. autostart (desktop 0.2.2).** (1) Systeemvak → vinkje "Starten bij aanmelden". (2) Af- en
aanmelden: de app start zonder venster, alleen in het systeemvak. (3) Vinkje uit, af- en
aanmelden: start niet.

**25. contract.** CI: job "API" (pytest `test_app_contract.py`) en Android "JVM-tests"
(`ContractTest`) groen. Niets in de app.

**26. runbook2.** `docs/runbooks/client-apps.md` → Problemen: Android TV, ondertitels, posters,
back-up, volgende aflevering, autostart.

**27. uitloggen.** (1) Muziek afspelen. (2) Media → Uitloggen. (3) De muziek stopt en de
melding verdwijnt. (4) Inloggen met een ander account: geen posters van het vorige.

**28. testlijst.** Dit bestand.

**29. kwaliteit.** (1) Film openen (een die getranscodeerd kan worden), knop rechtsboven:
Kwaliteit met Automatisch, Origineel en lager. (2) 480p kiezen: de film gaat verder op dezelfde
plek, scherpte lager. (3) Wifi uit, mobiele data: een nieuwe film start in 720p. (4) Vinkje
"Op mobiele data hooguit 720p" uit: weer automatisch.

**30. aftiteling.** (1) Aflevering met gedetecteerde aftiteling, naar vlak voor de aftiteling
spoelen. (2) Bij het begin van de aftiteling: "Volgende aflevering … over 10 s". (3) Annuleren:
de aftiteling speelt verder, geen nieuw aftellen tot het einde. (4) Niets doen: de volgende start.

**31. hoofdstukken.** (1) Film met hoofdstukken (bv. een Blu-ray-rip). (2) Lijst-knop rechtsboven:
de hoofdstukken met hun begintijd, het huidige in kleur. (3) Tik: de film springt erheen. (4) Film
zonder hoofdstukken: geen knop.

**32. seizoen.** (1) Serie openen. (2) Naast een seizoen: "Seizoen downloaden". (3) Melding
"n afleveringen in de wachtrij": alleen de niet-geziene. (4) Offline-pagina: ze verschijnen als ze
klaar zijn.

**33. toegankelijk.** (1) TalkBack aan (Instellingen → Toegankelijkheid). (2) Op een half gekeken
poster: "titel, 40% gekeken". (3) Acties (veeg omhoog-rechts): "Downloaden voor offline".
(4) Muziekbalk: de knop heet "Afspelen"/"Pauzeren".

**34. tooltip (desktop 0.2.3).** (1) Systeemvak → Nu synchroniseren. (2) Muis op het icoon:
"bezig…", daarna "gesynchroniseerd (n naar het platform, …)". (3) Platform onbereikbaar: de
tooltip toont de fout.

**35. desktoptests.** Niets in de app: `cargo test` (desktop) en pytest `test_app_contract.py` groen.

**36. tvgids.** (1) Live tv openen. (2) Onder elke zender met gids: het huidige programma en
een tweede regel "21:30 · volgende titel" (uur in de tijd van de telefoon).

**37–38. SSO in de apps.** Eerst #46 en `…-sso-server` mergen en SSO instellen in /beheer →
Beveiliging. (1) Android: uitloggen; op het inlogscherm "Inloggen met Authentik". (2) De browser
opent Authentik; inloggen (2FA/passkey). (3) De browser gaat terug naar de app: ingelogd.
(4) Desktop: Instellingen → uitloggen → "Inloggen met Authentik": browser, inloggen, pagina
"Je kunt dit venster sluiten", de app is ingelogd. (5) Toestellen op de website: het nieuwe
toestel staat er met "(Authentik)".

**39. ondertitelsync.** (1) Film met een losse ondertitel, die kiezen. (2) Knop rechtsboven:
"Vertraging van de ondertitel", +0,25 s een paar keer: de ondertitel komt later. (3) Film sluiten
en opnieuw openen: de vertraging is er nog (ook op de website). (4) "Terug op 0".

**40. wachtrij.** (1) Album A afspelen. (2) Album B: "Hierna afspelen": in de wachtrij staat B na
het huidige nummer. (3) Album C: "Achteraan toevoegen": C staat helemaal achteraan. (4) Lege
wachtrij: "Hierna afspelen" begint meteen.

**41. sorteren.** (1) Bibliotheek openen: knoppen Titel, Nieuw, Jaar onder het zoekveld.
(2) "Nieuw": het laatst toegevoegde eerst. (3) "Jaar": op jaar. (4) Terug en opnieuw openen: de
keuze blijft. (5) Zoeken werkt samen met de volgorde.

**42. pauze (desktop 0.2.5).** (1) Systeemvak → vinkje "Synchronisatie pauzeren". (2) Een bestand
in de map zetten: het gaat niet naar het platform; tooltip "gepauzeerd". (3) Vinkje uit: meteen een
ronde, het bestand staat op het platform.

**43. foutmeldingen.** (1) Film spelen, wifi en data uit tot de 3 pogingen op zijn: "Geen verbinding
met het platform. (ERROR_CODE_IO_…)". (2) Een bestand dat het toestel niet kan afspelen: de tekst
zegt een lagere kwaliteit te kiezen.

**44. opslag.** (1) Offline-pagina met minstens 2 films: "In gebruik: … (2 films)". (2) "Alles
wissen": vraag met het aantal en de grootte. (3) Annuleren: niets weg. (4) Wissen: de lijst is leeg.

**45. delen.** (1) In Galerij een foto → Delen → "Naar het platform": melding "1 bestand gaat naar
het platform…", daarna "staat op het platform". (2) Op de website: map "Gedeeld vanaf Android" met
de foto. (3) Drie foto's tegelijk delen: alle drie komen erbij. (4) Uitgelogd delen: "Log eerst in".

**46. contract2.** Alleen tests: in Actions zijn "Android-app" (ContractTest) en de API-tests
(`test_app_contract.py`) groen. Niets op het toestel.

**47. muziekzoeken.** (Platform op deze branch.) (1) Muziek → typ een deel van een albumtitel: alleen
die albums. (2) Typ een artiest: zijn albums. (3) Iets dat niet bestaat: "Niets gevonden". (4) Kruisje:
alles terug.

**48. bestanden.** (1) Bestanden → map-icoon naast het pad → "Test": de map staat er. (2) Lang drukken
op de map → Hernoemen → "Test 2". (3) Nog eens "Test 2" als naam bij een andere map: "Er bestaat al
iets met deze naam". (4) Lang drukken → Naar de prullenbak → bevestigen: weg, en op de website in de
prullenbak.

**49. fotos.** (1) Bestanden → een map met foto's → tik op een foto: ze opent zwart op het hele
scherm. (2) Veeg links: de volgende, bovenaan "2/…". (3) Knijp of dubbeltik: inzoomen, met één vinger
schuiven; dubbeltik terug. (4) Pijltje rechtsboven: de foto staat in Downloads.

**50. muziekoffline.** (1) Muziek → een album → "Offline": "Offline: 0 van …" telt op tot alles er is.
(2) Vliegtuigmodus → Offline-pagina → onder "Muziek" het album → tik → Afspelen: het speelt. (3) "Van
het toestel": weg uit de offline-pagina; met verbinding speelt het album weer van het platform.

**51. zoekalles.** (Platform met de branches zoeken en muziekzoeken.) (1) Start → vergrootglas: het
toetsenbord komt meteen. (2) Typ een deel van een filmtitel: een rij onder de naam van de bibliotheek.
(3) Typ een artiest: zijn albums onder de muziekbibliotheek; tik opent het album. (4) Onzin: "Niets
gevonden".

**52. sso-cluster.** (Platform met sso-server en sso-cluster.) (1) Android: Inloggen met Authentik
werkt zoals in rij sso-app. (2) In het cluster: log in, en zet tijdens het inloggen in de browser de
actieve node uit (failover); na de terugkeer naar de app lukt het inwisselen toch.

**53. meldingen.** (Desktop 0.2.6.) (1) Verander een gesynchroniseerd tekstbestand hier én op de
website, voor de volgende ronde. (2) Na de ronde: een melding "Platform: conflict" met de naam. (3) Op
het platform staat de kopie "(conflict …)".

**54. contract3.** Alleen tests: in Actions zijn "Android-app" (ContractTest) en de API-tests groen.

**55. webosupdate.** (1) Installeer de huidige tv-app (1.0.0) en zet het platform op deze branch
(appinfo 1.0.1). (2) Open de app op de tv: scherm "Nieuwe versie van de tv-app" met 1.0.1; OK →
de tv-stand. (3) Opnieuw openen: geen melding meer. (4) Installeer het nieuwe .ipk van /apps: geen
melding.

**56. appscluster.** (Cluster.) (1) `/apps` → **Nu ophalen** en tijdens het ophalen een failover: op de
nieuwe node toont `/apps` wat al binnen was. (2) Nog eens **Nu ophalen**: de rest komt erbij.

**57. paginas.** (1) Bestanden → een map met meer dan 200 bestanden (bv. Camera-uploads): ze opent
meteen. (2) Naar beneden scrollen: de lijst loopt door tot het laatste bestand, zonder dubbele.

**58. bekijken.** (1) Bestanden → tik op een pdf: de pagina's onder elkaar, scrollen gaat vlot. (2)
Tik op een .txt of .md: de tekst, te selecteren. (3) Een .docx: wordt gedownload zoals vroeger.

**59. uploads.** (1) Bestanden → Uploaden → een grote video: bovenaan de naam, procent en een balk.
(2) Kruisje: de upload stopt ("Gestopt"), het bestand staat niet op het platform. (3) Een foto delen
vanuit Galerij en meteen Bestanden openen: ook die staat in de lijst tot hij klaar is.

**60. auto.** (1) Telefoon aan de auto (of de app "Android Auto" met de Desktop Head Unit). Een app
die niet uit de Play Store komt, moet eerst toegestaan worden: Android Auto → Instellingen → versie
10× tikken → ontwikkelaar → "Onbekende bronnen". (2) Muziek-icoon "Platform": bibliotheken → album →
nummer speelt. (3) Zonder verbinding: alleen "Offline" met de offline albums.

**62. bandbreedte.** (Desktop 0.2.7.) (1) Venster → "Hooguit zoveel KB/s" op 500. (2) Een bestand
van 50 MB in de map zetten: de upload duurt ongeveer 100 s (taakbeheer: ~0,5 MB/s). (3) Terug op 0:
weer op volle snelheid.

**63. widget.** (1) Lang drukken op het beginscherm → Widgets → Platform → "Verder kijken". (2) De
widget toont tot drie films of afleveringen met procent. (3) Tik op een regel: de film speelt verder.
(4) Uitgelogd: "Log in in de Platform-app".

**64. vergrendeling.** (1) Synchroniseren → Beveiliging → "App vergrendelen" aan. (2) App sluiten en
openen: vingerafdruk of pincode gevraagd. (3) "Recente apps": de app is een leeg vlak. (4) Muziek
spelen, 30 s naar een andere app en terug: geen vraag; na 2 minuten wel, de muziek speelt door.

**65. beheerapps.** (Platform op deze branch, als beheerder.) (1) `/apps`: onder de knop "Laatste
ronde van het ophalen: …". (2) Bij elke app: "op het platform sinds …". (3) Als gewone gebruiker:
geen van beide.

**66. mappen.** (Desktop 0.2.8.) (1) Venster → "Nog een map" → bv. Afbeeldingen: hij staat in de
lijst, op het platform komt een map "Afbeeldingen". (2) Een bestand erin: na de ronde op het platform.
(3) Een map binnen de hoofdmap kiezen: melding "synchroniseert al". (4) "Niet meer": de bestanden
blijven aan beide kanten staan.

**67. handleiding2.** Alleen tekst: `docs/handleiding-apps.md` lezen (app-slot, widget, meer mappen,
bandbreedte). Niets te testen.

**68. deellink.** (1) Bestanden → lang drukken op een eigen bestand → "Link delen": het deelvenster
opent met een adres `…/s/…`. (2) Het adres in een privévenster openen: het bestand is te zien. (3)
Nog eens "Link delen": hetzelfde adres (op de website onder Delen staat één link). (4) In een map die
met jou gedeeld is: geen "Link delen".

**69. bewaren.** (1) Bestanden → lang drukken op een pdf → "Opslaan op telefoon": melding van de
download, daarna staat hij in Downloads. (2) Lang drukken op een map: geen "Opslaan op telefoon".

**70. mapopenen.** (Desktop 0.2.9.) (1) Systeemvak → "Map openen": de gesynchroniseerde map opent
in Verkenner (of Bestanden/Finder). (2) Venster → knop "Map openen": idem. (3) Zonder gekozen map:
"Map openen" in het systeemvak opent het venster.

**71. overslaan.** (Desktop 0.2.10.) (1) In de gesynchroniseerde map een tekstbestand
`.platformignore` met de regel `*.tmp`. (2) `test.tmp` en `test.txt` in de map zetten → Nu
synchroniseren: alleen `test.txt` komt op het platform. (3) Op het platform een `x.tmp` uploaden: hij
komt niet naar de computer. (4) De regel weghalen: beide `.tmp`-bestanden gaan weer mee.

**72. conflicten.** (Desktop 0.2.11.) (1) Synchronisatie pauzeren; `plan.txt` op de computer én op
het platform anders aanpassen. (2) Pauze uit: melding "conflict", in het venster staat `plan.txt`
onder "Conflicten". (3) "Map openen": de map met `plan.txt` (na de volgende ronde ook de kopie met
"conflict"). (4) "Lijst wissen": de lijst is weg.

**73. bestandensorteren.** (1) Bestanden → een map: bovenaan Naam / Datum / Grootte. (2) Datum: het
nieuwste bestand bovenaan, mappen eerst. (3) Grootte: het grootste bestand bovenaan. (4) App sluiten en
openen: de keuze is bewaard. (5) Een map met meer dan 200 bestanden op Grootte: kort "Alles ophalen
om te sorteren…", daarna de juiste volgorde.

**74. recent.** (1) Start → vergrootglas → "nemo" → een film openen. (2) Terug, zoekveld leeg maken:
onder "Recent gezocht" staat "nemo". (3) Tik erop: hij zoekt opnieuw. (4) "Wissen": de lijst is
weg. (5) Iets zoeken, uitloggen en weer inloggen: de lijst is leeg.

**75. appcodelimiet.** Alleen een test (`api/tests/test_auth_oidc.py`); de limiet zelf zat er al.
Niets te testen op een toestel.

**76. uploaddienst.** (1) Bestanden → Uploaden → een grote video: melding "Uploaden naar het
platform", bovenaan Bestanden de voortgang. (2) Meteen naar Muziek gaan en de app wegvegen: de
upload loopt door, daarna een melding "1 bestand staat op het platform". (3) Vanuit Galerij drie foto's
delen → Platform: het venster sluit meteen, de melding zegt "3 bestanden staan op het platform in
„Gedeeld vanaf Android”". (4) Een upload stoppen met het kruisje: geen foutmelding.

**77. meldingtoestaan.** (Android 13 of nieuwer.) (1) Instellingen → Apps → Platform → Meldingen uit.
(2) Bestanden → Uploaden: eerst de vraag "Meldingen toestaan?", daarna de bestandskiezer. (3) Nog eens
Uploaden: geen vraag meer, ook niet als je Nee zei.

**78. gedeeld.** (1) Op de website een map met jouw account delen vanaf een ander account (lezen).
(2) App → Bestanden → "Gedeeld met mij": de map staat er, "van <naam>, alleen lezen". (3) Openen: de
inhoud, zonder Uploaden-knop. (4) Delen met schrijven: wel Uploaden.

**79. prullenbak.** (1) Bestanden → lang drukken op een bestand → Naar de prullenbak. (2) Terug naar de
hoofdmap → "Prullenbak": het bestand staat er met datum en uur. (3) "Terugzetten": melding, het
bestand staat weer in zijn map. (4) Lege prullenbak: "De prullenbak is leeg."

**80. links.** (1) Lang drukken op een eigen bestand → "Link delen": een venster met "Nieuwe link" en
Zonder einde / 1 dag / 7 dagen. (2) "1 dag" → "Link delen": het deelvenster; op de website staat de
link met een vervaldatum van morgen. (3) Opnieuw "Link delen": de link staat bij "Links die er al
zijn", "Tot …". (4) "Intrekken": de link is weg, het adres geeft in een privévenster een fout.

**81. bestandenzoeken.** (1) Bestanden (hoofdmap) → vergrootglas → een woord uit een pdf: de pdf staat
in de lijst met de map en een stukje tekst. (2) Tikken: de pdf opent in de app. (3) In een map het
vergrootglas: "Zoeken in deze map", alleen resultaten daaruit. (4) Veel resultaten: "Meer laden"
onderaan.

**82. logboek.** (Desktop 0.2.12.) (1) Venster → "Logboek openen": een map met een bestand van vandaag
(`JJJJ-MM-DD.log`) met "start, versie 0.2.12". (2) Een bestand in de gesynchroniseerde map zetten →
Nu synchroniseren: een regel "gesynchroniseerd (1 naar het platform)". (3) Netwerk uit → Nu
synchroniseren: een regel "synchroniseren mislukte: …". Geen wachtwoord of token in het bestand.

**83. voortgang.** (Desktop 0.2.13.) (1) Een bestand van 1 GB in de gesynchroniseerde map zetten en het
venster open laten. (2) Onder de knoppen: "Bezig: <naam> (…% van 1.0 GB)", het procent loopt op. (3)
Na de ronde: weer "Laatst: …".

**84. runbook3.** Alleen tekst: `docs/runbooks/client-apps.md`, sectie "Bestanden in de apps". Niets te
testen.

**85. uploadtest.** Alleen een JVM-test (PureTest `meldingNaEenUpload`); Actions → Android-app moet groen
zijn. Niets te testen op een toestel.

**86. verplaatsen.** (1) Lang drukken op een bestand → "Verplaatsen": een venster met de mappen van de
hoofdmap. (2) Een map openen → "Hierheen": het bestand staat daar, niet meer hier. (3) "Kopiëren
naar" → een map → "Hierheen": het bestand staat op beide plaatsen. (4) Een map in zichzelf: die
map staat niet in de lijst.

**87. openenmet.** (1) Bestanden → tik op een `.docx`: het keuzevenster "Openen met" met bv. Word of
Docs. (2) Kiezen: het document opent. (3) Een bestandstype waar geen app voor is (bv. `.xyz`): melding
"Geen app …", het staat in Downloads.

**88. miniaturen.** (1) Bestanden → een map met foto's: links van elke foto een kleine afbeelding. (2)
Een map met meer dan 200 foto's: ook bij het scrollen komen de miniaturen. (3) Een net geüploade foto
toont eerst een icoon (de preview wordt nog gemaakt) en na opnieuw openen de miniatuur.

**89. versies.** (1) Een tekstbestand twee keer aanpassen (op de website of via synchroniseren). (2) App →
lang drukken op het bestand → "Versies": twee regels met datum, grootte en wie. (3) "Terugzetten" op
de oudste: melding, het bestand heeft weer de oude inhoud, de vorige inhoud staat bij de versies.

**90. bewerken.** (Office aan op het platform.) (1) Lang drukken op een `.docx` → "Bewerken in de
browser": de browser opent de editor (eerst inloggen als de browser dat nog niet is). (2) Bij een
`.pdf` of een map: geen "Bewerken in de browser". (3) Office uit in /beheer: de knop is weg.

**91. foutmelding.** (Desktop 0.2.14.) (1) Netwerk uit → Nu synchroniseren: een systeemmelding
"synchroniseren mislukt". (2) Nog eens Nu synchroniseren: geen nieuwe melding. (3) Netwerk aan, een
goede ronde, dan weer uit: opnieuw één melding.

**92. docs9.** Alleen tekst: handleiding (Bestanden, desktop "Hoe ver is het?") en runbook (verplaatsen,
openen met, bewerken in de browser, miniaturen). Niets te testen.

**93. pakketten.** Alleen tekst: "Testen per pakket" bovenaan dit bestand. Niets te testen.
