# AI-assistent (plugin `assistent`)

Stand: 7-12-2026. Vraag van Jonas: "lokale AI-integratie: een chatbot + integratie in media waar
de AI het scherm kan zien en live meehelpen, zoals jij nu doet in mijn browser"; "alle AI draait op
CT 151, daarop heb ik al Qwen en Ollama, zelfde model voor alles, moet ik niet altijd opnieuw
inladen".

Een **plugin** (docs/plugins.md), **standaard uit**: Beheer → Plugins → AI-assistent → Aanzetten.
Geen tabellen, geen achtergrondtaak, geen extra container. Uit = geen route, geen JavaScript.

## Wat de gebruiker ziet

- Een ronde knop **linksonder** (rechtsonder staan al de meldingen, de uploadlade en de
  downloadbalk). Een klik opent het chatpaneel; op een telefoon schermvullend.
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
| Model laden als er geen geladen is | uit | zie hieronder |
| Vragen tegelijk | 1 | hoeveel vragen tegelijk naar de GPU gaan |
| Hoogstens wachten in de rij | 180 s | daarna "te druk" |
| Hoogstens wachten op een antwoord | 180 s | tijd tot het eerste woord (en tussen twee stukken) |
| Hoogstens per antwoord | 600 s | daarna afgebroken |
| Eerst nadenken | uit | voor een model dat kan nadenken (Qwen3): `think` aan of uit |
| Pauzevensters | leeg | bv. `20-35`: vragen wachten tot het venster voorbij is |

Afspraken met de server, zodat het model nooit opnieuw ingeladen hoeft te worden:

- **Nooit een ander model laden.** Het model is wat `GET /api/ps` nu toont. Staat er een ander
  model geladen dan het ingestelde, dan weigert de assistent ("ander model geladen") in plaats van
  het te verdringen. Staat er niets geladen, dan laadt hij alleen als "Model laden als er geen
  geladen is" aan staat én er een model is ingevuld.
- **keep_alive nooit korter.** Elke aanvraag aan Ollama zet de vervaltijd van het model opnieuw (op
  haar keep_alive of de standaard van de server). De assistent geeft de tijd mee die het model nog
  had volgens `expires_at` (minstens 5 minuten), of `-1` als het voor altijd geladen is.
- **Geen `options`** (`num_ctx`, `num_gpu`, …): die laden het model opnieuw. De assistent past
  zich aan het contextvenster aan waarmee het model geladen is (`context_length` uit `/api/ps`,
  anders 4096): oudere berichten vallen weg, de systeemprompt en de laatste vraag blijven.
- Wat het model kan, komt uit `POST /api/show` (`capabilities`: `vision`, `tools`, `thinking`);
  dat laadt niets. Kan het model niet zien, dan verdwijnen de beeldknoppen; kan het geen tools,
  dan antwoordt het alleen met tekst.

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
| `GET /api/v1/assistent/status` | model, geladen, vision, tools, contextvenster, rij, de tools voor de web-app, of een fout |
| `POST /api/v1/assistent/chat` | `{messages, context}` → NDJSON-stroom: `queue`, `pause`, `wait`, `start`, `thinking`, `delta`, `tool_calls`, `done`, `error` |

Niet voor een gast. Fouten vóór de rij (geen model, een afbeelding die niet te lezen is, een model
zonder vision) zijn een gewone fout (`assistent_*`, 422/503); daarna komen ze in de stroom.

Een bericht kan afbeeldingen hebben: `{"file_id": …}` (de server leest het bestand met de rechten
van de gebruiker en maakt er een JPEG van hoogstens 1280 px van: de preview, anders de afbeelding
zelf) of `{"data": …}` (een JPEG uit de browser). Hoogstens de laatste 4 gaan mee.

## Bestanden

- `api/app/assistent.py`: Ollama (ps, show, chat), modelkeuze, keep_alive, rij, pauzevensters,
  contextvenster, hartslag
- `api/app/assistent_tools.py`: de tools
- `api/app/routers/assistent.py`: de twee routes
- `web/src/assistent/`: knop en paneel (`Assistent.tsx`), context van de pagina (`context.ts`),
  tools uitvoeren (`tools.ts`), de stroom (`stream.ts`), bewaren (`store.ts`), opmaak
  (`Markdown.tsx`)
- Tests: `api/tests/test_assistent.py` (met een nep-Ollama), `web/src/assistent/assistent.test.ts`

## Als het niet werkt

- **"De AI-server antwoordt niet"**: Ollama moet op het netwerk luisteren (`OLLAMA_HOST=0.0.0.0`);
  kan ClusterForge er al vanaf een andere machine bij, dan is dat zo. Controleer het adres.
- **"Geen model geladen" / "ander model geladen"**: zie boven; de assistent laadt bewust niets.
- **Geen beeldknoppen**: het geladen model kan niet zien (bv. `qwen2.5` in plaats van een
  vision-model zoals `qwen2.5vl` of `qwen3-vl`). Het platform laadt dan geen ander model in.
- **Traag**: de GPU is bezig (AI-verslag, upscaling, pentest, ClusterForge). Pauzevensters of een
  kortere wachttijd instellen.
