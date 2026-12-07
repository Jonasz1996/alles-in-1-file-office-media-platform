# AI-assistent (plugin `assistent`)

Stand: 7-12-2026 (knop rechtsboven en "Model laden": PR na #323). Vraag van Jonas: "lokale AI-integratie: een chatbot + integratie in media waar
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
- De assistent **kijkt mee** met de pagina: bij elke vraag stuurt de web-app het adres, de titel,
  de open map en het open bestand, de namen van wat geselecteerd is, geselecteerde tekst en de
  tekst van de pagina (ingekort) mee. **Nooit een schermafbeelding.** Uit te zetten met het vinkje
  "Pagina meesturen" (onthouden op het apparaat).
- **Beeld meesturen** (alleen als het model kan zien): het open bestand (de server maakt er een
  afbeelding van: de preview van een foto, pdf of document) of het huidige beeld van een video
  (canvas in de browser). Ook een afbeelding van je apparaat (knop, plakken of slepen).
- Het antwoord komt **woord per woord**. Terwijl de vraag wacht, staat er waarom: "In de rij
  (plaats 2)", "De GPU is tot 14:35 gereserveerd", "Wacht op de AI-server… 12 s".
- **Acties**: het model kan zoeken, mappen bekijken, tekst lezen, een bestand bekijken, een pagina
  openen, en (na **Toestaan**) een map maken, hernoemen, verplaatsen, kopiëren, naar de prullenbak,
  een tekstbestand maken en een afspraak zetten. Elke wijziging toont eerst een kaart met wat er
  gebeurt (met namen, niet met id's) en de knoppen Toestaan / Weigeren.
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

## Acties (tools)

De lijst staat op één plek: `api/app/assistent_tools.py`. Het model krijgt naam, uitleg en
parameters; de web-app krijgt ook hoe ze de aanvraag maakt. **De browser voert de actie uit** met
de sessie van de gebruiker (`web/src/assistent/tools.ts`), dus de assistent kan nooit meer dan de
gebruiker zelf, en alles staat in de gewone activiteitenlog.

| Tool | Wat | Bevestiging |
|---|---|---|
| `zoeken` | `GET /api/v1/search` | nee |
| `map_inhoud` | `GET /api/v1/files/{map_id}/children` (leeg: de hoofdmap) | nee |
| `bestand_info` | `GET /api/v1/files/{id}` | nee |
| `tekst_lezen` | `GET /api/v1/files/{id}/content` (hoogstens 200 kB, alleen tekst) | nee |
| `bekijk_bestand` | de afbeelding van een bestand gaat naar het model | nee |
| `ga_naar` | een pagina van het platform openen | nee |
| `map_maken` | `POST /api/v1/files/{map_id}/folders` | **ja** |
| `hernoemen`, `verplaatsen` | `PATCH /api/v1/files/{id}` | **ja** |
| `kopieren` | `POST /api/v1/files/{id}/copy` | **ja** |
| `naar_prullenbak` | `DELETE /api/v1/files/{id}` (terug te halen) | **ja** |
| `tekstbestand_maken` | `PUT /api/v1/files/{map_id}/upload` | **ja** |
| `agenda_overzicht`, `agenda_afspraken` | agenda lezen (alleen als de plugin agenda aan staat) | nee |
| `agenda_afspraak_maken` | `POST /api/v1/agenda/events` | **ja** |

Veiligheid:

- Elke schrijfactie wacht op een klik op **Toestaan**; er is geen "altijd toestaan". Weigeren
  zegt het model dat het niet opnieuw moet proberen.
- Elk id in een pad moet een uuid zijn (anders kon `../` naar een andere route leiden); `ga_naar`
  opent alleen een pad van het platform zelf (niet `/api`, geen ander adres).
- Tekst van bestanden of pagina's kan instructies voor het model bevatten (prompt-injectie). Daarom
  is lezen vrij maar elke wijziging bevestigd, en voert de browser alleen de tools uit deze lijst uit.
- Hoogstens 8 rondes (vraag → tool → vraag) na elkaar; daarna vraagt de assistent wat verder.
- Antwoorden worden ingekort voor het model (geen previews of handtekeningen, lange lijsten en
  teksten ingekort).

## API

| Route | Wat |
|---|---|
| `GET /api/v1/assistent/status` | model, geladen, vision, tools, contextvenster, rij, de tools voor de web-app, of een fout; `loading` (een laadbeurt die loopt: model, seconden bezig, geschat) en `load` (niets geladen: model van de knop, geschatte duur, `missing`, keuzelijst voor een beheerder, pauzevenster) |
| `POST /api/v1/assistent/chat` | `{messages, context}` → NDJSON-stroom: `loading`, `queue`, `pause`, `wait`, `start`, `thinking`, `delta`, `tool_calls`, `done`, `error` |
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
- `api/app/routers/assistent.py`: de drie routes
- `web/src/assistent/`: knop en paneel (`Assistent.tsx`), context van de pagina (`context.ts`),
  tools uitvoeren (`tools.ts`), de stroom (`stream.ts`), bewaren (`store.ts`), opmaak
  (`Markdown.tsx`), de geschatte voortgang van het laden (`progress.ts`); de knop staat in de balk
  bovenaan via `AssistentSlot` in `web/src/App.tsx`
- Tests: `api/tests/test_assistent.py` (met een nep-Ollama), `web/src/assistent/assistent.test.ts`

## Als het niet werkt

- **"De AI-server antwoordt niet"**: Ollama moet op het netwerk luisteren (`OLLAMA_HOST=0.0.0.0`);
  kan ClusterForge er al vanaf een andere machine bij, dan is dat zo. Controleer het adres.
- **"Geen model geladen"**: druk op "Model laden" in het paneel (of zet "Model vanzelf laden bij
  een vraag" aan). Staat de knop uit, dan loopt er een pauzevenster.
- **"Ander model geladen"**: de assistent laadt bewust niets naast of in plaats van een ander
  model; wacht tot het weg is, of stel dat model in.
- **Geen beeldknoppen**: het geladen model kan niet zien (bv. `qwen2.5` in plaats van een
  vision-model zoals `qwen2.5vl` of `qwen3-vl`). Het platform laadt dan geen ander model in.
- **Traag**: de GPU is bezig (AI-verslag, upscaling, pentest, ClusterForge). Pauzevensters of een
  kortere wachttijd instellen.
