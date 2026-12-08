# AI-assistent (plugin `assistent`)

Stand: 8-12-2026 (de pagina via de API meesturen, routekaart, tools per vraag en per onderdeel,
kennisbank). Vraag van Jonas: "lokale AI-integratie: een chatbot + integratie in media waar
de AI het scherm kan zien en live meehelpen, zoals jij nu doet in mijn browser"; "alle AI draait op
CT 151, daarop heb ik al Qwen en Ollama, zelfde model voor alles, moet ik niet altijd opnieuw
inladen".

Een **plugin** (docs/plugins.md), **standaard uit**: Beheer → Plugins → AI-assistent → Aanzetten.
Geen tabellen, geen achtergrondtaak, geen extra container. Uit = geen route, geen JavaScript. Eén
instelling `assistent` (in de tabel `setting`) onthoudt welk model de assistent laatst geladen zag
en hoe lang laden duurde (voor de knop "Model laden").

## Wat de gebruiker ziet

- Een knop **rechtsboven in de balk, links van het belletje** (Jonas, 7-12: "naar rechts boven
  naast meldingen"). Een klik opent het chatpaneel rechts, net onder de balk; op een telefoon
  schermvullend. Staat er een viewer open (een modale dialoog: de balk is dan onbruikbaar), dan
  staat er een ronde knop linksonder in die viewer, en opent het paneel daar.
- **Model laden**: staat er niets geladen op de AI-server, dan toont het paneel "Er is geen model
  geladen" met de knop **Model laden (naam)** en een geschatte duur; tijdens het laden een
  **voortgangsbalk** (een schatting, zie "Model laden" hieronder).
- De assistent **kijkt mee** met de pagina, **via de API** (Jonas 8-12), niet met een
  schermafbeelding (die komt er alleen bij met "Scherm meesturen", hieronder): bij elke vraag stuurt de web-app het onderdeel en het adres, het gekozen tabblad, de open
  map en het open bestand, een open venster, wat geselecteerd is (met ids), geselecteerde tekst,
  **de gegevens die de pagina van de server laadde** (de inhoud van de map, de afspraken, de taken,
  met hun ids) en de tekst van de pagina. Uit te zetten met het vinkje "Pagina meesturen"
  (onthouden op het apparaat); dan krijgt het model alleen het adres. Zie "De pagina meesturen".
- **Scherm meesturen** (vinkje, alleen als het model kan zien en op een computer met Chrome of
  Edge): bij elke vraag gaat er vanzelf een schermafbeelding van het hele tabblad van het platform
  mee, zonder het paneel. De browser vraagt één keer "dit tabblad delen"; daarna gaat het vanzelf
  tot je het vinkje uitzet of het delen in de browser stopt. Zie "Scherm meesturen".
- **Beeld meesturen** (alleen als het model kan zien): het open bestand (de server maakt er een
  afbeelding van: de preview van een foto, pdf of document) of het huidige beeld van een video
  (canvas in de browser). Ook een afbeelding van je apparaat (knop, plakken of slepen).
- Het antwoord komt **woord per woord**. Terwijl de vraag wacht, staat er waarom: "In de rij
  (plaats 2)", "De GPU is tot 14:35 gereserveerd", "Wacht op de AI-server… 12 s".
- **Acties**: het model kan zoeken, mappen bekijken, tekst lezen, een bestand bekijken, een pagina
  openen, en (na **Toestaan**) een map maken, hernoemen, verplaatsen, kopiëren, naar de prullenbak,
  een tekstbestand maken en een afspraak zetten. Elke wijziging toont eerst een kaart met wat er
  gebeurt (met namen, niet met id's) en de knoppen Toestaan / Weigeren.
- **Kennisbank**: bij een vraag hoe iets werkt of waar iets staat zoekt de assistent in de
  handleiding, de uitleg, de plugins en je eigen notities (map Kennisbank in Mijn bestanden), op
  trefwoorden, zonder extra model. Zie "Kennisbank".
- Het gesprek blijft bewaard **op dit apparaat** (localStorage, per gebruiker) tot "Nieuw gesprek".

## Backend: de bestaande Ollama op CT 151

Instellingen (Beheer → Plugins → AI-assistent):

| Instelling | Standaard | Wat |
|---|---|---|
| Adres van Ollama | `http://192.168.10.151:11434` | de server; het platform past er **niets** aan |
| Model | leeg | leeg = het model dat Ollama nu geladen heeft (`GET /api/ps`) |
| Model vanzelf laden bij een vraag | uit | aan: een vraag laadt het model zelf als er niets geladen is (met de balk); uit: alleen met de knop |
| Geladen houden na laden (keep_alive) | leeg | alleen als de assistent zelf laadt: bv. `30m`, `24h`, `-1`; leeg = de standaard van de server (`OLLAMA_KEEP_ALIVE`) |
| Vragen tegelijk | 1 | hoeveel vragen tegelijk naar de GPU gaan |
| Hoogstens wachten in de rij | 180 s | daarna "te druk" |
| Hoogstens wachten op een antwoord | 180 s | tijd tot het eerste woord (en tussen twee stukken) |
| Hoogstens per antwoord | 600 s | daarna afgebroken |
| Eerst nadenken | uit | voor een model dat kan nadenken (Qwen3): `think` aan of uit |
| Pauzevensters | leeg | bv. `20-35`: vragen wachten tot het venster voorbij is |
| Map met eigen notities (kennisbank) | `Kennisbank` | de map in Mijn bestanden die de kennisbank ook doorzoekt (zie "Kennisbank") |

Afspraken met de server, zodat het model nooit opnieuw ingeladen hoeft te worden:

- **Nooit een ander model laden.** Het model is wat `GET /api/ps` nu toont. Staat er een ander
  model geladen dan het ingestelde, dan weigert de assistent ("ander model geladen") in plaats van
  het te verdringen. Staat er niets geladen, dan laadt alleen de knop "Model laden" (of een vraag,
  als "Model vanzelf laden" aan staat) **hetzelfde** model: zie "Model laden".
- **keep_alive nooit korter.** Elke aanvraag aan Ollama zet de vervaltijd van het model opnieuw (op
  haar keep_alive of de standaard van de server). De assistent geeft de tijd mee die het model nog
  had volgens `expires_at` (minstens 5 minuten), of `-1` als het voor altijd geladen is.
- **Geen `options`** (`num_ctx`, `num_gpu`, …): die laden het model opnieuw. De assistent past
  zich aan het contextvenster aan waarmee het model geladen is (`context_length` uit `/api/ps`,
  anders 4096): oudere berichten vallen weg, de systeemprompt en de laatste vraag blijven.
- Wat het model kan, komt uit `POST /api/show` (`capabilities`: `vision`, `tools`, `thinking`);
  dat laadt niets. Kan het model niet zien, dan verdwijnen de beeldknoppen; kan het geen tools,
  dan antwoordt het alleen met tekst.

### Model laden

Jonas (7-12): "een knop om het model te laden als dat niet het geval is en een balk met vooruitgang
als dat kan" (`api/app/assistent_laden.py`, `web/src/assistent/progress.ts`).

- **Alleen als Ollama niets geladen heeft** (`/api/ps` leeg, vlak voor het laden nog eens
  gevraagd). Staat er iets anders geladen (ook een embedding-model), dan laadt de knop niets
  ("ander model geladen"): nooit een model naast of in plaats van een ander.
- **Welk model**: het ingestelde; anders het model dat de assistent het laatst geladen zag (de
  status onthoudt dat in de instelling `assistent`); anders het enige taalmodel op de server
  (`GET /api/tags`, embedding-modellen tellen niet). Levert dat niets op (meerdere modellen en nog
  nooit iets gezien), dan kiest **een beheerder** in het paneel uit de taalmodellen op de server;
  een gewone gebruiker ziet dan "er is nog geen model gekozen". Daarna onthoudt de assistent die
  keuze. Een opgegeven model telt alleen voor een beheerder en alleen als er geen model is
  ingesteld.
- **Niet in een pauzevenster**: dan is de GPU voor iets anders gereserveerd; de knop staat uit met
  "tot 14:35".
- **Laden** = `POST /api/generate` met alleen het model (Ollama laadt het en antwoordt met
  `done_reason: "load"`); `keep_alive` alleen als de beheerder "Geladen houden na laden" invulde,
  anders de standaard van de server. Geen `options`.
- **Voortgang**: Ollama meldt geen voortgang bij het laden. De balk is een **schatting**: de echte
  laadtijd van de vorige keer (onthouden), anders 3 s + de grootte van het model aan 250 MB/s. Tot
  de geschatte tijd loopt hij gelijkmatig naar 90 %, daarna steeds trager naar 99 %; vol pas als
  het model er echt is. Eronder "Nog ongeveer 8 s (geschat)" of "Duurt langer dan geschat…".
- **Eén laadbeurt tegelijk** in het proces: wie intussen ook op de knop drukt of een vraag stelt,
  volgt dezelfde beurt (een vraag toont de balk in het gesprek en gaat daarna verder). Het laden
  loopt op de server door als het paneel dicht gaat; open je het weer, dan volgt het de status.
- Mislukt het (model weg, te lang, AI-server weg), dan staat de fout in het vak en onthoudt de
  assistent niets.

### Gedeelde GPU: wachtrij en time-outs

De RTX 3060 Ti is in tijdsloten verdeeld (:00-:15 AI-verslag, :20-:35 upscaling, :45-:60 pentest)
en ClusterForge gebruikt dezelfde Ollama voor zijn eigen assistent. Daarom:

- Eén rij voor het hele platform (`app/assistent.py`, `Queue`): standaard één vraag tegelijk, de
  rest wacht in volgorde en ziet zijn plaats. Na "Hoogstens wachten in de rij": nette fout.
- Ollama heeft zelf ook een rij (voor vragen van ClusterForge en het AI-verslag). Is die vol
  (503), dan "te druk"; komt het eerste woord niet binnen de tijd, dan "antwoordt niet op tijd".
- Optioneel **pauzevensters**: in die minuten van het uur wacht een vraag tot het venster voorbij
  is (past dat niet in de wachttijd, dan meteen een melding met het uur).
- Een **hartslag**: zolang er niets te sturen is, gaat er elke 15 s een regel `wait` naar de
  browser, zodat Nginx Proxy Manager (standaard 60 s) de verbinding niet afbreekt.
- De browser kan altijd **Stoppen**: dan breekt de server de aanvraag bij Ollama ook af.

## De pagina meesturen

Jonas testte op 8-12: "Pagina meesturen" werkte niet. Het model zei dat hij op `/bestanden` zat,
dat die pagina niet bestaat, en verzon adressen als `/zoeken?q=...`. Oorzaken: Ollama laadt het
model standaard met een venster van **4096 tokens** (minder dan 24 GB VRAM; we zetten `num_ctx`
nooit zelf, dat laadt het model opnieuw), de vijftien tools kostten daar al ±1800 van, en van de
pagina bleef zo'n 900 tekens over; een tabblad telde als selectie; en er was geen lijst met de
echte pagina's (Bestanden is `/`, niet `/bestanden`). Nu:

- **Gegevens via de API** (`web/src/assistent/capture.ts`): `api.ts` meldt elk JSON-antwoord op
  GET (`watchJson`); de assistent onthoudt de laatste per pagina, zonder wat de schil overal vraagt
  (meldingen, menu, plugins; een adres dat op drie pagina's opduikt, telt ook als schil). Wie de
  assistent aan had, onthoudt bij het opstarten even de eerste antwoorden (de map komt binnen voor
  het chunk van de assistent er is). Uit = niemand kijkt mee: één `if` per antwoord.
  Een antwoord wordt **korte regels** (`toLines`): een lijst als één regel per item
  (`- id=n4 name=foto.jpg kind=file size=2.1 MB`), zonder previews, handtekeningen, tokens of
  wachtwoorden, datums in de tijd van de gebruiker.
- **Korte ids** (`refs.ts`): een uuid kost een model zo'n twintig tokens; alles wat naar het model
  gaat krijgt `n1`, `n2`, ... en wat het model vraagt krijgt de uuids terug. Per gesprek bewaard.
  Een kort id dat de web-app niet kent, geeft een duidelijke fout ("zoek het eerst op").
- **Routekaart** (`pages.ts`): de onderdelen van deze gebruiker uit `nav/apps.ts` (dezelfde lijst
  als het menu: rol, plugins, media) plus de pagina's zonder menu-item (Zoeken, Prullenbak, de
  tabbladen van Beheer, ...). Het model krijgt de namen ("Onderdelen") en navigeert met een naam:
  `ga_naar("Agenda")`. Een adres mag ook, maar alleen als het een route is; `/bestanden` wordt
  Bestanden (`/`), iets onbekends geeft een fout met de namen die wel bestaan.
- **Tools per vraag** (`assistent_tools.select`): het model krijgt altijd `huidige_pagina`,
  `ga_naar` en `zoeken`, plus de tools van het onderdeel dat open staat, van woorden in de vraag
  ("afspraak" → agenda, "hernoem" → bestanden wijzigen) en die het al gebruikte. De web-app kent
  ze allemaal. Wijzigen in Bestanden is een eigen module: alleen als de vraag erom vraagt.
- **Wat past** (`app/assistent.py`): `budget()` rekent met het venster uit `/api/ps`
  (`context_length`), het antwoord (768 tokens, +1024 als nadenken aan staat) en de tools;
  `system_room()` geeft de systeemprompt bij de eerste vraag bijna alles, later tot 60 %;
  `system_prompt()` kort eerst de tekst en de gegevens van de pagina in (de gegevens krijgen de
  meeste plaats: daar staan de ids), daarna valt de lijst met onderdelen weg; `fit()` laat oude
  berichten weg en kort tool-antwoorden in. Een tool-antwoord is hoogstens `result_chars`
  (status: een kwart van het venster, 1200 tot 8000 tekens).
- **`huidige_pagina`**: dezelfde pagina als tool, met meer plaats (bv. na `ga_naar`, of als niet
  alles in de systeemprompt paste). Met "Pagina meesturen" uit krijgt het model alleen het adres.

## Scherm meesturen

Jonas vroeg op 8-12 (Qwen 3.5 9B kan zien): "optie om screenshot mee te sturen die automatisch
fullscreen is binnen media project". Een webpagina mag het scherm alleen zien als de gebruiker het
deelt, dus (`web/src/assistent/screen.ts`):

- **Eén keer delen**: het vinkje (of de eerste vraag met het vinkje aan) vraagt `getDisplayMedia`
  met `preferCurrentTab`: Chrome en Edge vragen "dit tabblad delen". We aanvaarden alleen een
  tabblad (`displaySurface` = `browser`), nooit een venster of het hele scherm; anders een melding
  en gaat het vinkje uit. De stroom blijft open tot het vinkje uit gaat, de gebruiker in de balk van
  de browser op "Stoppen met delen" drukt, of de assistent verdwijnt (uitloggen, plugin uit). Het
  vinkje wordt onthouden op het apparaat, het delen niet: na herladen vraagt de browser het opnieuw.
- **Weinig werk**: hoogstens 10 beelden per seconde en niet groter dan 1280 px; de browser maakt
  alleen een beeld als de pagina verandert. Niets gaat ergens heen behalve bij een vraag.
- **De afbeelding**: bij elke vraag, en na `ga_naar` (de nieuwe pagina). Het paneel verdwijnt even
  (100 tot 400 ms) zodat de hele pagina erop staat; we wachten op een beeld dat opgenomen is nadat
  het paneel weg was (`requestVideoFrameCallback` met `captureTime`, en `ImageCapture.grabFrame()`
  vraagt een nieuw beeld als de pagina stilstaat), hoogstens 1,5 s. JPEG, hoogstens 1280 px.
- **Alleen de nieuwste** gaat naar het model (`forServer` in `store.ts`): een oude
  schermafbeelding is voorbij en kost alleen plaats. Ze worden niet bewaard op het apparaat.
- Niet op een telefoon of in de app (daar kan een webpagina geen tabblad delen); daar blijft
  "Pagina meesturen" (de API) de manier.

## Acties (tools)

De lijst staat op één plek: `api/app/assistent_tools.py`. Het model krijgt naam, uitleg en
parameters; de web-app krijgt ook hoe ze de aanvraag maakt. **De browser voert de actie uit** met
de sessie van de gebruiker (`web/src/assistent/tools.ts`), dus de assistent kan nooit meer dan de
gebruiker zelf, en alles staat in de gewone activiteitenlog.

| Tool | Wat | Bevestiging |
|---|---|---|
| `huidige_pagina` | wat er nu op de pagina staat (web-app, geen aanvraag) | nee |
| `zoeken` | `GET /api/v1/search` | nee |
| `map_inhoud` | `GET /api/v1/files/{map_id}/children` (leeg: de hoofdmap) | nee |
| `bestand_info` | `GET /api/v1/files/{id}` | nee |
| `tekst_lezen` | `GET /api/v1/files/{id}/content` (hoogstens 200 kB, alleen tekst) | nee |
| `bekijk_bestand` | de afbeelding van een bestand gaat naar het model | nee |
| `ga_naar` | een onderdeel openen, met zijn naam (of een map of bestand) | nee |
| `kennisbank` | `GET /api/v1/assistent/kennis?q=…`: zoeken in de kennisbank (zie "Kennisbank") | nee |
| `map_maken` | `POST /api/v1/files/{map_id}/folders` | **ja** |
| `hernoemen`, `verplaatsen` | `PATCH /api/v1/files/{id}` | **ja** |
| `kopieren` | `POST /api/v1/files/{id}/copy` | **ja** |
| `naar_prullenbak` | `DELETE /api/v1/files/{id}` (terug te halen) | **ja** |
| `tekstbestand_maken` | `PUT /api/v1/files/{map_id}/upload` | **ja** |
| `agenda_overzicht`, `agenda_afspraken` | agenda lezen (alleen als de plugin agenda aan staat) | nee |
| `agenda_afspraak_maken` | `POST /api/v1/agenda/events` | **ja** |
| `taken_lijsten`, `taken_bekijken`, `taak_info` | takenlijsten en taken (plugin taken): weergave, lijst of zoeken | nee |
| `taak_maken` | `POST /api/v1/taken/tasks` | **ja** |
| `taak_afvinken` | `POST /api/v1/taken/tasks/{id}/done` (de bevestiging toont de titel) | **ja** |
| `weer_nu`, `weer_voorspelling` | het weer op de plaats van de gebruiker (plugin weer) | nee |
| `cameras`, `camera_tijdlijn` | de camera's die je mag zien, opnames en bewegingen (plugin camera) | nee |
| `camera_beeld` | het live beeld (`GET /api/v1/camera/cameras/{id}/live.jpg`) gaat naar het model | nee |
| `meldingen` | de meldingen van het belletje | nee |
| `meldingscentrum`, `meldingscentrum_problemen` | statusbord en problemen (plugin meldingen) | nee |
| `media_overzicht`, `media_zoeken`, `media_info` | bibliotheken, verder kijken, zoeken, details (als media aan staat) | nee |
| `film_online_zoeken`, `mijn_verzoeken`, `downloads` | opzoeken bij TMDB, aanvragen en downloads (plugin mediabeheer) | nee |
| `verzoek_doen` | `POST /api/v1/arr/requests` (een beheerder keurt goed) | **ja** |
| `systeemstatus`, `achtergrondtaken`, `plugins_overzicht`, `gebruikers`, `opslag` | beheer: **alleen een beheerder** krijgt ze | nee |

**Per onderdeel** (Jonas 8-12, deel 2): de tools staan in modules (kern, bestanden, agenda, taken,
weer, camera, meldingen, media, beheer). Het model krijgt per vraag de kern, de module van het
onderdeel dat open staat (`APP_MODULE`, ook de pagina's van Beheer en Media) en de modules van
woorden uit de vraag (`KEYWORDS`: "regen" → weer, "vink ... af" → taken, "voordeur" → camera).
Een tijdwoord ("morgen") is de agenda, tenzij de vraag over iets anders gaat ("het weer morgen").
De rechten zijn altijd die van de gebruiker: de browser doet de aanvraag met zijn sessie; beheer
krijgt een gewone gebruiker niet eens te zien, media alleen als media aan staat.
`pick` (per tool) zegt wat van een groot antwoord naar het model gaat (de voorspelling: 12 uren
en 10 dagen, niet 48 uren met iconen); Unix-seconden (camera's) worden een leesbaar tijdstip.

Veiligheid:

- Elke schrijfactie wacht op een klik op **Toestaan**; er is geen "altijd toestaan". Weigeren
  zegt het model dat het niet opnieuw moet proberen.
- Elk id in een pad moet een uuid zijn en elke andere padparameter (de id van een camera) een
  eenvoudige naam (anders kon `../` naar een andere route leiden); `ga_naar`
  opent alleen een pad van het platform zelf (niet `/api`, geen ander adres).
- Tekst van bestanden of pagina's kan instructies voor het model bevatten (prompt-injectie). Daarom
  is lezen vrij maar elke wijziging bevestigd, en voert de browser alleen de tools uit deze lijst uit.
- Hoogstens 8 rondes (vraag → tool → vraag) na elkaar; daarna vraagt de assistent wat verder.
- Antwoorden worden ingekort voor het model (geen previews of handtekeningen, lange lijsten en
  teksten ingekort).

## Kennisbank

Jonas 8-12: een eigen kennisbank, zodat het model niet hoeft te raden hoe iets werkt of waar het
staat ("verzin geen menu's"). Zoeken gaat **op trefwoorden (BM25), zonder embeddingmodel** (Jonas
8-12, kaart "Trefwoorden, zonder model"): een embeddingmodel zou Ollama op CT 151 een tweede model
laten laden, en dat mag niet. Er draait dus niets extra op de GPU; een zoekvraag kost ongeveer
een milliseconde.

De tool `kennisbank` (altijd bij het model, in de kern) roept `GET /api/v1/assistent/kennis?q=…`
aan. Het antwoord is platte tekst, zo lang als het antwoord van een tool mag zijn: de beste vier
passages (hoogstens twee uit hetzelfde document), elk met bron en titel, bij een plugin of die
aan of uit staat en bij een notitie het id van het bestand (om het met `tekst_lezen` helemaal te
lezen). De laatste regel zegt waar de eigen notities staan.

| Bron | Wat | Wie |
|---|---|---|
| Handleiding | `docs/aan-de-slag.md`, `docs/handleiding/`, de apps, afspelen, passkeys | iedereen |
| Uitleg | de teksten van "Hoe werkt dit?" (plugin `uitleg`); de build zet ze in `web/dist/kennis/uitleg.json` | iedereen |
| Plugin | per plugin wat hij doet en waar je hem vindt | iedereen |
| Plugin: instellingen | label en uitleg van elke instelling (nooit een waarde of geheim) | beheerder |
| Documentatie | de andere `docs/*.md` en `docs/runbooks/` (niet het stappenplan) | beheerder |
| Notitie | tekst- en markdownbestanden (`.md`, `.txt`) in de map **Kennisbank** in Mijn bestanden, ook in submappen, tot 200 kB, hoogstens 300 | alleen de eigenaar |

- De vaste bronnen worden één keer per proces gelezen en in passages van hoogstens 900 tekens
  geknipt (per kop); de notities bij elke vraag, met een kleine cache op inhoud. Een notitie wordt
  gelezen met de rechten van de gebruiker: alleen zijn eigen boom, niets uit de prullenbak.
- Woorden worden licht gestemd (taak/taken, map/mappen, delen/deel) en stopwoorden vallen weg.
- "Onthoud dat ..." geeft het model de tools om een tekstbestand te maken (met bevestiging); zet
  het dat in de map Kennisbank, dan vindt de kennisbank het later terug.
- De docs zitten in het image (`/srv/docs`, alleen de `.md`-bestanden: `Dockerfile`,
  `.dockerignore`).

## API

| Route | Wat |
|---|---|
| `GET /api/v1/assistent/status` | model, geladen, vision, tools, contextvenster, rij, de tools voor de web-app, of een fout; `loading` (een laadbeurt die loopt: model, seconden bezig, geschat) en `load` (niets geladen: model van de knop, geschatte duur, `missing`, keuzelijst voor een beheerder, pauzevenster) |
| `POST /api/v1/assistent/chat` | `{messages, context}` → NDJSON-stroom: `loading`, `queue`, `pause`, `wait`, `start`, `thinking`, `delta`, `tool_calls`, `done`, `error` |
| `GET /api/v1/assistent/kennis?q=…` | de kennisbank: platte tekst (zie "Kennisbank") |
| `POST /api/v1/assistent/load` | `{model?}` → NDJSON-stroom: `loading` (elke seconde), dan `loaded` of `error`. Vooraf een gewone fout: `assistent_other_model` (409), `assistent_no_target` (409), `assistent_not_found` (404), `assistent_pause` (503) |

Niet voor een gast. Fouten vóór de rij (geen model, een afbeelding die niet te lezen is, een model
zonder vision) zijn een gewone fout (`assistent_*`, 422/503); daarna komen ze in de stroom.

Een bericht kan afbeeldingen hebben: `{"file_id": …}` (de server leest het bestand met de rechten
van de gebruiker en maakt er een JPEG van hoogstens 1280 px van: de preview, anders de afbeelding
zelf) of `{"data": …}` (een JPEG uit de browser). Hoogstens de laatste 4 gaan mee.

## Bestanden

- `api/app/assistent.py`: Ollama (ps, show, chat), modelkeuze, keep_alive, rij, pauzevensters,
  contextvenster, hartslag
- `api/app/assistent_tools.py`: de tools
- `api/app/assistent_laden.py`: het model laden (welk model, schatting, één laadbeurt, onthouden)
- `api/app/assistent_kennis.py`: de kennisbank (bronnen, passages, BM25)
- `api/app/routers/assistent.py`: de vier routes
- `web/src/assistent/`: knop en paneel (`Assistent.tsx`), context van de pagina (`context.ts`),
  de gegevens die de pagina laadde (`capture.ts`), korte ids (`refs.ts`), de routekaart
  (`pages.ts`), Scherm meesturen (`screen.ts`), tools uitvoeren (`tools.ts`), de stroom (`stream.ts`), bewaren (`store.ts`), opmaak
  (`Markdown.tsx`), de geschatte voortgang van het laden (`progress.ts`); de knop staat in de balk
  bovenaan via `AssistentSlot` in `web/src/App.tsx`
- Tests: `api/tests/test_assistent.py` (met een nep-Ollama), `api/tests/test_assistent_kennis.py`,
  `web/src/assistent/assistent.test.ts`

## Als het niet werkt

- **"Ik zie de pagina niet"**: staat "Pagina meesturen" aan in het paneel? Is het venster van het
  model klein (status `context`, standaard 4096), dan past er minder van de pagina in; het model
  kan meer vragen met `huidige_pagina`. Het venster is een instelling van de AI-server zelf
  (`OLLAMA_CONTEXT_LENGTH`, beheerd buiten het platform); het platform verandert het nooit.

- **Geen vinkje "Scherm meesturen"**: het model kan niet zien, of de browser kan geen tabblad
  delen (telefoon, app). **"Deel dit tabblad"**: in het venster van de browser werd een ander
  venster of het hele scherm gekozen; kies het tabblad van het platform (Chrome, Edge).

- **"De AI-server antwoordt niet"**: Ollama moet op het netwerk luisteren (`OLLAMA_HOST=0.0.0.0`);
  kan ClusterForge er al vanaf een andere machine bij, dan is dat zo. Controleer het adres.
- **"Geen model geladen"**: druk op "Model laden" in het paneel (of zet "Model vanzelf laden bij
  een vraag" aan). Staat de knop uit, dan loopt er een pauzevenster.
- **"Ander model geladen"**: de assistent laadt bewust niets naast of in plaats van een ander
  model; wacht tot het weg is, of stel dat model in.
- **Geen beeldknoppen**: het geladen model kan niet zien (bv. `qwen2.5` in plaats van een
  vision-model zoals `qwen2.5vl` of `qwen3-vl`). Het platform laadt dan geen ander model in.
- **De kennisbank vindt een notitie niet**: staat ze in de map Kennisbank (of de map uit de
  instelling) in Mijn bestanden, als `.md` of `.txt`, kleiner dan 200 kB? Een map die met je
  gedeeld is telt niet: alleen je eigen bestanden.
- **Traag**: de GPU is bezig (AI-verslag, upscaling, pentest, ClusterForge). Pauzevensters of een
  kortere wachttijd instellen.
