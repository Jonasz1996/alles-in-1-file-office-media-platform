# Plugins

Stand: 1-12-2026, thread "Pluginsysteem bouwen". Vraag van Jonas: eigen features en integraties als
plugin kunnen installeren, zodat het systeem lichter wordt; de editors (Video monteren, Tekenen, …)
als plugins; later de bestaande integraties ook. Op dit moment gebruikt Jonas alles, dus bij de
overgang staat alles wat er nu is standaard geïnstalleerd en aan.

**Snelheid is prioriteit 1.** De richtlijnen van Jonas (1-12) en waar ze in dit ontwerp zitten:

| # | Richtlijn | Hoe |
|---|---|---|
| 1 | Kern klein; uit = nul kost | uit = module niet geïmporteerd, geen route, geen taak, geen JS geladen (zie "Wat uit betekent") |
| 2 | Lazy loading | backend: import pas bij aanzetten (`runtime.py`); web: elke plugin een eigen chunk achter `pluginOn()` |
| 3 | Vaste extensiepunten | manifest: `routers`, `tasks`, `hooks` (vaste haakpunten, bv. `torrent_search`); web: Tools-register, rechtsklik-acties, menu, beheerblokken met een `plugin`-veld. Geen monkeypatching |
| 4 | Zware dingen buiten het basisimage | editors als download naar `data_dir/plugins/`; GPU-werk blijft in de aparte workers (upscaler, ondertitelaar) |
| 5 | Niet in het kritieke pad | geen plugin-check op bladeren/afspelen/zoeken; achtergrondwerk via de taakwachtrij met haar limieten (GPU-venster :20-:35) |
| 6 | Manifest, aan/uit zonder herstart | `catalog.Plugin`: versie, rechten, afhankelijkheden, migraties, routers, taken |
| 7 | Perf-budget in CI | vast: `api/tests/test_plugins_kosten.py` (een plugin die uit staat, wordt niet geïmporteerd) en `npm run budget` (geen plugin-code in de eerste lading of Bestanden); gemeten: `e2e/perf/plugins_budget.py` (opstarttijd, geheugen, eerste pagina met `PLATFORM_PLUGINS_FORCE=uit` tegenover `=aan`) in de job Prestaties |
| 8 | Een plugin-fout laat de kern niet vallen | fout bij koppelen of in een taak: alleen die plugin, zichtbaar in /beheer; taken herstarten na 60 s |
| 9 | Nextcloud alleen via een adapter | onderzoek in `docs/plugins-nextcloud.md`, nooit in de kern |

## Wat een plugin is

Een plugin is een **eigen** stuk van het platform dat je in **/beheer → Plugins** installeert,
aan- en uitzet en verwijdert. Geen code van derden die we niet kennen: de lijst van plugins staat in
de code (`api/app/plugins/catalog.py`). Zo blijft alles nagekeken, getest en in één image, en kan
een plugin niets wat de rest van het platform niet mag.

Er zijn twee soorten:

| Soort | Waar de code staat | Installeren | Verwijderen |
|---|---|---|---|
| **ingebouwd** (bv. Sport, Live tv, Torrents) | in het image | zet hem alleen "geïnstalleerd" | zet hem uit en verbergt hem; je gegevens blijven bewaard |
| **met download** (bv. de editors) | zware bestanden buiten het image | de server haalt de bestanden op (vaste versie, sha256 gecontroleerd) naar `data_dir/plugins/<id>/` | de bestanden gaan weg; je eigen bestanden in Bestanden blijven |

Een plugin met download maakt het **image** lichter: Tekenen (±200 MB wasm) en Video monteren
(±70 MB) zitten er niet meer in. Wie ze niet gebruikt, haalt ze nooit binnen.

## Manifest

Elke plugin is één `catalog.Plugin` in `api/app/plugins/catalog.py`: `id`, `category` (editor,
integratie, functie), `menu` (verplicht: de categorie van het hoofdmenu, `start`, `bestanden`,
`communicatie`, `media`, `camera`, `thuis`, `studio`, `tools` of `browser`, of `systeem` zonder eigen plek in
het menu of in Beheer; Jonas 8-12: Werkplaats werd Studio en Tools) met eventueel `subgroup` (een
kop binnen die categorie, `catalog.SUBGROUPS`; zonder kop staat een pagina bovenaan; Beheer →
Plugins groepeert erop, testronde 8/12; een eigen pagina staat als één regel in `web/src/nav/apps.ts` in dezelfde
categorie en onder dezelfde kop, voor het mega-menu, de launcher en de favorieten, en
`api/tests/test_plugins.py` controleert dat), naam en beschrijving (nl en en), `version`, `asset` (download: adres, sha256,
grootte), `requires` (andere plugins), `routers` en `tasks` (als `"module:naam"`), `permissions`
(ter info in /beheer), `migrations`, `hooks`, `options` en `off_by_default` (ingebouwd, maar
standaard uit: bv. een plugin die een poort opent).

- `hooks`: (punt, `"module:naam"`) voor een vast haakpunt in de kern. De kern vraagt
  `plugins.hooks(stand, punt)` en krijgt alleen de haken van plugins die aan staan, pas dan
  geïmporteerd; een haak die niet laadt of faalt, laat de rest werken. Punten nu:
  `torrent_search` (een extra zoekbron bij Media → Torrents, zie `app/arr/torrents.py`, `Extra`)
  en `app_password_created` (na het maken van een app-wachtwoord, met het wachtwoord zelf; SMB
  bewaart er de NT-hash van, zie `docs/nas-protocollen.md`), `own_host` (zie hieronder) en
  `smb_printer` (print-shares in de eigen SMB-server: de plugin `printserver` zegt welke share
  een printer is en neemt de opdracht aan, zie `docs/printserver.md`).
- `own_host_option`: de naam van de optie met het **eigen adres** van de plugin (bv.
  `https://browser.jbogaert.be`). Staat de plugin aan en is dat adres ingevuld, dan gaat elk
  verzoek voor die hostnaam naar de haak `own_host` van de plugin (middleware `OwnHosts` in
  `app/main.py`; WebSockets via de tunnel, `app/office/tunnel.py`), en nooit naar de API of de
  pagina's van het platform. De haak is een ASGI-app met `upgrade`, `admit`, `still`,
  `forget_login`, `forget_user` en `idle_seconds` voor de tunnel. Bedoeld voor inhoud die niet
  onder de origin van het platform mag staan; zie `docs/browser.md`. Het eigen adres kan nooit
  het adres van het platform zijn (Beheer → Plugins weigert dat: `own_host_is_platform`).
- `frame_option`: de naam van de optie met een **adres dat de web-app inbedt** (iframe; plugins
  `home-assistant` en `homepage`, bugfixronde 8/12 punt 18; `gaming`, `docs/gaming.md`). Staat de plugin aan en is dat een
  geldig http(s)-adres, dan komt alleen de origin ervan bij `frame-src` in de CSP van de web-app
  (`plugins.frame_sources`, `main.web_csp`; de HTML krijgt dan een andere ETag). Zonder zo'n plugin
  is de CSP precies die van `web/nginx.conf`. Zie `docs/inbedden.md`.
- `options`: instellingen (`catalog.Option`: tekst, url, getal, aan/uit of geheim) die
  Beheer → Plugins toont onder **Instellingen**. Ze staan in de stand van de plugin; een geheim gaat
  nooit terug naar de browser. In code: `plugins.options_of(stand, id)`.

Migraties van een plugin staan in de gewone Alembic-keten (één head). Hun tabellen blijven bestaan
als de plugin uit staat of verwijderd is: zo gaat er nooit data verloren, en aanzetten hoeft
niets te migreren. Een lege tabel kost niets.

**Stabiel of experimenteel** (Jonas 14/12): `catalog.STABLE` is de lijst van stabiele plugins
(al een tijd in dagelijks gebruik en uitgerold). Elke andere plugin, dus ook elke nieuwe, krijgt
in Beheer → Plugins het label *Experimental* (`experimental` in `GET /api/v1/admin/plugins`).
Een plugin gaat pas naar `STABLE` als hij een tijd zonder grote wijzigingen draait.

## Wat "uit" betekent

Een plugin die uit staat (of niet geïnstalleerd is):

- **API**: zijn routers worden niet geïmporteerd en niet gekoppeld (`app/plugins/runtime.py`).
  Een verzoek valt door naar de rest en geeft 404. Aanzetten importeert de module en zet de routes
  vóór de catch-all van de web-app, zonder herstart; uitzetten haalt ze weg.
- **Achtergrond**: zijn `tasks` lopen niet. Aanzetten start ze, uitzetten annuleert ze. Een taak
  die faalt, raakt alleen die plugin (in /beheer zichtbaar) en start na 60 s opnieuw.
- **Kosten van de kern**: één opzoeking op de primaire sleutel van setting "plugins" per 5 s per
  proces (om andere nodes te volgen), los van het aantal verzoeken. Niets op het pad van bladeren,
  afspelen of zoeken.
- Een route in een router van de kern die bij een plugin hoort (bv. een actie in files.py) krijgt
  `Depends(plugins.require("<id>"))`: uit = `404 plugin_off`.
- **Web-app**: menu-items, Tools-kaarten, rechtsklik-acties en beheerblokken van de plugin zijn
  weg. Hun code staat in een eigen chunk die de browser dan nooit laadt (`usePlugins()` /
  `pluginOn("<id>")` in `web/src/plugins/`).
- **Statische bestanden** (editors): `/editors/<soort>/` geeft 404 `editor_missing`.

Gegevens worden bij uitzetten of verwijderen **nooit** gewist. Opnieuw installeren of aanzetten
brengt alles terug zoals het was.

## Waar de stand staat

In de tabel `setting`, sleutel `plugins` (geen migratie nodig):

```json
{"video-edit": {"installed": true, "enabled": true, "version": "0.21.0", "installed_at": "…"},
 "sport": {"installed": true, "enabled": false}}
```

Een plugin zonder rij krijgt de standaard uit de catalogus: **ingebouwde plugins standaard
geïnstalleerd en aan** (zo verandert er niets bij het bijwerken), plugins met download standaard
niet geïnstalleerd.

Elk proces houdt de stand in het geheugen en leest hem elke `CACHE_S` (5 s) opnieuw; wie iets
wijzigt, koppelt in zijn eigen proces meteen. Op een andere node van het cluster duurt het hoogstens
5 s. De bestanden van een plugin met download staan in `data_dir`, in het cluster dus op
SeaweedFS, en zijn op elke node dezelfde.

## Installeren met download

`POST /api/v1/admin/plugins/{id}/install`:

1. De server haalt het zip-bestand op van het vaste adres uit de catalogus (GitHub-release, vaste
   versie), naar een tijdelijk bestand in `data_dir/plugins/.tmp/`.
2. Controle van de sha256. Klopt die niet: stoppen, niets geïnstalleerd, foutmelding in /beheer.
3. Uitpakken (veilig: geen paden buiten de map), wat de catalogus zegt weglaten (`.htaccess`), de
   grote bestanden ook gzippen (zoals de Dockerfile het eerst deed), controleren dat de verwachte
   bestanden er zijn.
4. Pas dan de map op zijn plaats zetten (`data_dir/plugins/<id>/<versie>/`) en de stand schrijven.

Het loopt op de achtergrond; /beheer toont de voortgang. Geen internet op de server? Dan kan de
beheerder hetzelfde zip-bestand zelf uploaden (`POST …/{id}/upload`): dezelfde controle op sha256.

Een nieuwe versie van een editor is een wijziging in de catalogus (versie + sha256). Na het
bijwerken toont /beheer "Bijwerken naar x.y.z"; de oude versie blijft werken tot je bijwerkt.

## API

| Route | Wie | Wat |
|---|---|---|
| `GET /api/v1/plugins` | iedereen die ingelogd is | `{"on": ["sport", …]}`: welke plugins aan staan (de web-app, `web/src/plugins/`) |
| `GET /api/v1/admin/plugins` | beheerder | alle plugins met stand, versie, grootte, voortgang |
| `POST /api/v1/admin/plugins/{id}/install` | beheerder | installeren (met download: 202, op de achtergrond) |
| `POST /api/v1/admin/plugins/{id}/upload` | beheerder | installeren uit een zelf geüpload zip-bestand |
| `POST /api/v1/admin/plugins/{id}/enable` / `disable` | beheerder | aan- of uitzetten |
| `PUT /api/v1/admin/plugins/{id}/options` | beheerder | `{"values": {…}}`: instellingen bewaren (leeg geheim = oude waarde) |
| `DELETE /api/v1/admin/plugins/{id}` | beheerder | verwijderen (zie boven: gegevens blijven) |

## Volgorde van het werk

Elk stuk is een eigen PR naar `claude/stappenplan-uitwerken-lu4uv3`:

1. **Kern**: manifest, stand, koppelen zonder herstart, API, /beheer → Plugins, `pluginOn()` in de
   web-app. (De eerste PR.)
2. **Editors**: Video monteren (#201) en Tekenen (#202) worden plugins met download; de stage
   `editors` verdwijnt uit de Dockerfile.
3. **Foto bewerken** (PhotoCraft) als derde editor-plugin. Upstream heeft nog geen host-bridge;
   zie `docs/plugins-editors.md` zodra die PR er is.
4. **Bestaande features**, elk een eigen PR, standaard geïnstalleerd en aan: Sport, Live tv (IPTV),
   YouTube, Torrents/Prowlarr, Film/serie downloaden (arr), Upscaling, Ondertitels (Whisper),
   Agenda, Tools, Office. Per PR: `routers` en `tasks` in het manifest, menu en
   beheerblokken via `pluginOn`, en een test dat "uit" echt 404 geeft en dat de gegevens blijven.
5. **Perf-budget in CI** (richtlijn 7): opstarttijd van de API, tijd tot de eerste pagina en de
   grootte van de eerste lading, met alle plugins uit en alle aan; falen bij een regressie.
6. **The Pirate Bay** (`tpb`, ingebouwd, aan): een extra zoekbron bij Torrents via de JSON-API van
   apibay (`app/arr/tpb.py`), met het adres als instelling (een spiegel als het geblokkeerd is).
   Werkt ook zonder Prowlarr; alleen qBittorrent is nodig om te downloaden.
7. **Het platform als NAS** (`docs/nas-protocollen.md`): `nas` (NAS-toegang: rechten per gebruiker
   en protocol, ingebouwd en aan) en per protocol een plugin die standaard **uit** staat
   (`off_by_default`: hij opent een poort). Eerst `nas-sftp`; daarna FTP, NFS en SMB.
8. **Inzichten** (`inzichten`, ingebouwd, aan): dashboards en monitoring, zie
   `docs/inzichten.md`. Eigen migratie (0041), een meter-taak en eigen grafieken.
9. **Bestaande features omgezet (6-12)**, elk ingebouwd en standaard aan: `iptv` (Live tv),
   `sport`, `youtube`, `lidarr`, `whisper` (ondertitels, zoals upscale), `upscale`, `mediabeheer` (films en series downloaden: volgen, verzoeken, Torrents, torrentsites; `tpb` vraagt hem), `nextcloud` (Nextcloud-apps en WebDAV; app-wachtwoorden blijven kern in `routers/app_passwords.py`, CalDAV heeft een eigen wortel), `apps` (client-apps), `gezichten` (gezichten + zoeken op beeld; personen zelf blijven kern) en `tools` (Tools op de server: PDF, omzetten, archieven, OCR, vertalen; de grenzen staan in `app/toolslots.py` in de kern; `vertalen-lokaal` vraagt hem) (AI-upscaling: de vier routers van
   `arr_upscale.py`; uit = de upscaler krijgt 404 en wacht). Zie per feature de sectie "Als plugin" in docs/iptv.md en
   docs/sport.md; YouTube: router + taak `app.youtube.subs:serve` (alleen met YOUTUBE_URL);
   Lidarr: de beheerroutes in admin_arr.py met `plugins.require("lidarr")` en de ronde in
   `arr/engine.py` alleen als aan.
10. **Camera's** (`camera`, ingebouwd, standaard **uit**, 7-12): motionEye-vervanger. De opnemer
   draait los (`infra/camera`, arm64), met de opnames op zijn eigen schijf; de plugin geeft door
   en meldt bewegingen. Zie `docs/camera.md`.
11. **Websites volgen** (`websites`, ingebouwd, aan, 7-12): vervangt changedetection.io, werkt
   met de Chrome-extensie van changedetection.io. Migratie 0046, taak `app.websites:loop`. Zie
   `docs/websites.md`.
12. **Overdracht** (`overdracht`, ingebouwd, aan, 7-12): de Gokapi-vervanger. Bestanden versturen
   met een downloadlink (maximum aantal downloads, vervaldatum, wachtwoord, log) en
   ontvangstlinks; geen grens op de grootte. Migratie 0048. Zie `docs/overdracht.md`.
13. **Thuis** (`thuis` + `thuis-voertuigen`, `thuis-planten`, `thuis-inventaris`,
   `thuis-onderhoud`, `thuis-kosten`, `thuis-recepten`, `thuis-documenten`, `thuis-verbruik`;
   ingebouwd, aan, 7-12): vervangt LubeLogger, Plant-it, Homebox en Mealie, met herinneringen via
   meldingen/ntfy en de agenda "Thuis". Migratie 0049. Zie `docs/thuis.md`.
14. **Netwerk testen** (`netwerk-snelheid`, `netwerk-sitecheck`; ingebouwd, aan, 7-12): een
   snelheidstest naar de server (zoals OpenSpeedTest) en een site-check vanuit de server (zoals
   Web-Check). Tabel `net_result` uit migratie 0049. Zie `docs/netwerk.md`.
15. **Gesprekken** (`gesprekken`, ingebouwd, aan, 7-12): chatten en bellen (WebRTC) zoals
   WhatsApp of Nextcloud Talk, met de Android-app; eigen TURN-server in `infra/turn`. Migratie
   0050, taak `app.gesprekken:loop`. Zie `docs/gesprekken.md`.
16. **Compatibiliteit met apps van anderen** (bv. Nextcloud): alleen onderzoek, zie
   `docs/plugins-nextcloud.md`.
17. **QR-codes** (`qr-codes`, ingebouwd, aan, 7-12): een QR-code-generator op /qr (link, wifi,
   contact, e-mail, sms, telefoon, locatie, afspraak; kleuren, stijl, logo; SVG/PNG tot 4096 px of
   in Bestanden). Geen migratie. Zie `docs/qr.md`.
18. **Boodschappen** (`boodschappen`, ingebouwd, aan, 7-12): gedeelde boodschappenlijsten per
   afdeling van de winkel (live bij elk lid), met hoeveelheden en suggesties. Neemt via de haak
   `shopping_add` de lijst van Thuis → Recepten over. Migratie 0052. Zie `docs/boodschappen.md`.
19. **Diagrammen** (`diagrammen`, ingebouwd, aan, 7-12): een Visio-alternatief in Studio
   (stroomschema's, organigrammen, netwerkschema's; haakse verbindingen, pagina's, draw.io inlezen,
   SVG/PNG). Alleen in de browser, geen server-code en geen migratie. Zie `docs/diagrammen.md`.
20. **Ondertekenen** (`ondertekenen`, ingebouwd, aan, 7-12): vervangt LibreSign. PDF's ondertekenen
   met de eID (Web eID in de browser, een gekwalificeerde PAdES-handtekening, tijdstempel via de
   optie `tsa_url`) of een getekende handtekening (2400 px, 600 dpi, doorzichtig; Bestanden →
   Handtekeningen) vrij op de pagina's zetten; handtekeningen controleren. Melding met
   downloadlinks als de eID-software of Web eID ontbreekt. Nieuwe dependency pyHanko (alleen in
   het eigen werkproces `app/ondertekenen/work.py`). Geen migratie. Zie `docs/ondertekenen.md`.
21. **OPNsense** (`opnsense`, ingebouwd, aan, 7-12, alleen beheerders): de config van de firewall
   via de API van OPNsense (sleutel en geheim als plugin-opties), geplande versies (optie
   `interval_hours`, standaard 24; `keep`, standaard 60; vastzetten = nooit opruimen),
   vergelijken, inlezen (ook een versleutelde export), downloaden (ook versleuteld zoals OPNsense)
   en terugzetten: via de API (een versie die OPNsense nog heeft) of volledig met gebruikersnaam
   en wachtwoord (zoals Restore in de webinterface). Menu **Netwerk → OPNsense**. Migratie 0055
   (`opnsense_backup`, de XML versleuteld). Zie `docs/opnsense.md`.
22. **Toestel zoeken** (`toestel-zoeken`, ingebouwd, aan, 7-12): find my device met de Android-app
   (0.4.0, tabblad Synchroniseren). De telefoon meldt om de 15, 30 of 60 minuten haar plek; de
   pagina /toestel-zoeken (menu Tools, Netwerk & systemen) toont ze op een kaart (tegels via de server, optie
   `tiles_url`) met de route, laat de telefoon rinkelen (ook op stil, met een bericht), stopt en
   vraagt meteen een nieuwe plek. *Direct bereikbaar*: een open verbinding (SSE) voor opdrachten
   binnen enkele seconden. Eigen sleutel per toestel. Migratie 0057, taak
   `app.toestel.service:loop`. Zie `docs/toestel-zoeken.md`.
23. **Browser** (`chromium`, ingebouwd, standaard **uit**, 7-12, alleen beheerders): één
   Chromium die blijft draaien in een container (`infra/browser`, linuxserver/chromium met
   Selkies), van overal verder in dezelfde sessie, volledig scherm zoals de Proxmox-console. Op
   een **eigen adres** (optie `address`, haak `own_host`): het platform zet alles daar achter zijn
   login (ticket, dan een cookie voor dat adres) en logt op de container in met basic auth.
   Pagina **Meer → Browser**. 8-12: opent in een eigen venster over het hele scherm; een
   bureaublad met Thunar (de NAS over smb://, zip's uitpakken) en eigen extensies uit de map
   Extensies (`infra/browser/init`). Geen migratie. Zie `docs/browser.md`.
14. **AI-assistent** (`assistent`, ingebouwd, standaard **uit**, 7-12): een chatbot (knop
   rechtsboven, naast de meldingen) die meekijkt met de pagina (tekst, selectie, open bestand; geen
   schermafbeeldingen) en meehelpt via de eigen API, met Toestaan bij elke wijziging. Draait op de
   bestaande Ollama op CT 151 met het model dat daar al geladen is (nooit een ander, keep_alive
   nooit korter); staat er niets geladen, dan laadt de knop "Model laden" hetzelfde model met een
   geschatte voortgang. Wachtrij, time-outs en pauzevensters voor de gedeelde GPU. Geen migratie.
   Zie `docs/assistent.md`.
   **Jarvis** (`jarvis`, ingebouwd, standaard **uit**, 13-12; vereist `assistent`): de
   assistent met spraak, handsfree. Eigen hoofdtabblad (menu `jarvis`), microfoonknop in de balk,
   wekwoord, voorlezen, ja/nee bij een bevestiging, NL + EN. Spraak via de eigen spraakdienst
   `infra/spraak` (whisper.cpp + Piper op de processor, geen GPU). Geen migratie, niets bewaard.
   Zie `docs/jarvis.md`.
17. **Budget** (`budget`, ingebouwd, aan, 7-12): vervangt Actual Budget. Envelopbudget per maand,
   rekeningen met transacties (splitsen, overschrijvingen, afstemmen), bankbestanden (CSV, OFX,
   QIF, CAMT.053), regels, vaste transacties (ook uit Thuis → Vaste kosten), rapporten en
   overnemen uit de zip van Actual. Migratie 0051, taak `app.budget.schedules:loop`. Zie
   `docs/budget.md`.
18. **Webscraper** (`webscraper`, ingebouwd, aan, 7-12): vervangt Harvester. Opdrachten die items
   uit pagina's halen (CSS-selector, XPath of JSON-pad per veld, regex), ook de volgende pagina's
   en detailpagina's, om de zoveel tijd; ziet wat nieuw is, veranderde of verdween. Voorstellen
   voor items en velden, export (CSV, JSON), feed (RSS, JSON Feed), webhook, melding. Bovenop de
   selectors van Websites volgen. Migratie 0054, taak `app.scraper:loop`. Zie `docs/webscraper.md`.
19. **Taken** (`taken`, ingebouwd, aan, vereist `agenda`, 7-12): vervangt Microsoft To Do. Mijn
   dag (met suggesties), Belangrijk, Gepland, Aan mij toegewezen, eigen en gedeelde lijsten in
   groepen, stappen, herinneringen (bel, ntfy, mail), vervaldatums, herhalen, categorieën,
   toewijzen, bijlagen (in Bestanden/Taken) en notities. Lijsten zijn agenda's met alleen taken
   (VTODO), dus Tasks.org en Thunderbird synchroniseren mee. Overnemen uit Microsoft To Do
   (aanmelden met een code) of uit JSON, CSV en iCalendar. Geen migratie, taak
   `app.taken.herinneringen:loop`. Zie `docs/taken.md`.
22. **Boeken** (`boeken`, ingebouwd, aan, 7-12): vervangt Readarr. Bibliotheken Boeken (een map
   per schrijver en per boek; kopieën in het cluster per bibliotheek), schrijvers en boeken van
   Open Library volgen, ontbrekende e-books en luisterboeken vanzelf zoeken (Prowlarr, The Pirate
   Bay) en downloaden (qBittorrent), zelf een release kiezen, Gewenst, Activiteit, Kalender,
   bestanden downloaden en overnemen uit Readarr. Migratie 0056, taak `app.boeken.engine:loop`.
   13-12 (migratie 0065, tabel `book_read`): EPUB lezen in de browser, luisteren in de
   muziekspeler (verder waar je was, eigen snelheid), Mijn boeken (status, sterren, data,
   overnemen uit Goodreads of StoryGraph), een OPDS-catalogus voor e-reader-apps
   (app-wachtwoord), naar je e-reader mailen (plugin Mail) en een melding bij een nieuw boek van
   een gevolgde schrijver. Zie `docs/boeken.md`.
24. **Workouts** (`workouts`, ingebouwd, aan, 8-12): vervangt wger. Het tabblad Workouts in Sport
   (naast Activiteiten van de plugin `sport`; elk los aan of uit): oefeningen (56 standaard en
   eigen), schema's per dag, trainingen met sets, herhalingen, gewicht en RIR (vanzelf bewaard,
   met wat je vorige keer deed), voortgang en records per oefening (geschat 1RM), lichaamsgewicht
   en overnemen uit wger (API-sleutel) of een csv. Migratie 0058. 13-12 (migratie 0063): spieren
   en spierkaart, supersets, progressie, sjablonen, gym-modus met rusttimer en schijven,
   kalender, statistieken, trofeeën, lichaamsmaten, voortgangsfoto's, kg/lb, export. Zie
   `docs/workouts.md`.
25. **Weer** (`weer`, ingebouwd, aan, 8-12): vervangt de losse app weer.jbogaert.be. Open-Meteo
   (gratis, zonder sleutel) achter een adapterlaag, radar van RainViewer en waarschuwingen van
   MeteoAlarm, alles server-side uit een cache die de taak `app.weer.dienst:loop` ververst. Pagina
   `/weer` (Thuis), tegel op Start, meldingen met probleem-ID, adviezen voor Thuis. Geen migratie
   (setting `weer:*`). Zie `docs/weer.md`.
26. **Extra ondertitelbronnen** (`ondertitelbronnen`, ingebouwd, aan, 8-12): naast OpenSubtitles
   (kern) ook Podnapisi, Addic7ed via Gestdown (series) en SubDL (gratis API-sleutel) via het
   haakpunt `subtitle_source` (`app/arr/bronnen/`, de keuze in `app/arr/subsource.py`). Geen
   migratie. Zie `docs/ondertitels.md`.
27. **Statusadres in het LAN** (`statusadres`, ingebouwd, aan, 8-12): `GET
   /api/v1/status/opensubtitles` zonder login, alleen vanuit het eigen netwerk, voor de tegel
   "API-sleutels en verbruik" van een eigen homepage: de tellers van OpenSubtitles voor vandaag
   (gecachet, nooit de sleutel of het account). Geen migratie. Zie `docs/statusadres.md`.
28. **Navigatie** (`navigatie`, ingebouwd, standaard UIT, 8-12): een eigen gps. Kaart van
   OpenStreetMap (MapLibre, vectortegels uit de wereldkaart van Protomaps, per regio uitgesneden
   en lokaal geserveerd), routes voor auto, fiets en te voet via een eigen routeserver (Valhalla,
   `infra/valhalla`) en verkeersinfo van het Vlaams Verkeerscentrum (DATEX II, adapterlaag per
   land). Regio's installeer je in Beheer → Plugins → Navigatie. Geen migratie, geen taak. Zie
   `docs/navigatie.md`.
29. **Downloader** (`downloader`, ingebouwd, aan, 13-12): vervangt pyLoad. Links of een linklijst
   plakken; naar een map in Bestanden of naar de eigen pc. http(s) en ftp(s) hervatbaar en in
   stukken, video's via de YouTube-helper (yt-dlp), torrents via Media → Torrents. Vinkjes voor
   ClamAV (plugin virusscan) en uitpakken (plugin tools). Migratie 0062, taak
   `app.downloader.service:loop`, eigen map `downloader`. Zie `docs/downloader.md`.
30. **Printserver** (`printserver`, ingebouwd, standaard **uit**, 13-12): printers delen in het
   netwerk met IPP/IPPS, AirPrint en Mopria (mDNS), LPD, raw 9100-9109 en SMB-printshares (haak
   `smb_printer`), per printer een driver (zonder driver, uit de lijst, eigen PPD, algemeen of
   raw) en wie erop mag printen. CUPS (drivers) draait in een eigen container
   (`infra/printserver`, alleen een Unix-socket); de voordeur is eigen code. Pagina **Tools →
   Printers**, rechtsklik **Afdrukken…** in Bestanden. Geen migratie (setting `printserver`), taak
   `app.printserver.serve:serve`. Zie `docs/printserver.md`.
31. **Voeding** (`voeding`, ingebouwd, aan, 13-12): het voedingsdeel van wger, tabblad Voeding in
   Sport. Dagboek met totalen tegenover doelen, voedingsmiddelen (eigen, Open Food Facts,
   streepjescode), plannen met doelen en vaste maaltijden, overzicht, overnemen uit wger.
   Migratie 0064. Zie `docs/voeding.md`.

## Wat bewust niet

- Geen plugins van derden uploaden met eigen Python- of JavaScript-code: dat zou elke beheerder
  een volledige toegang tot de server geven en de CSP doorbreken. Wie een nieuwe plugin wil,
  bouwt hem in het repo.
- Een module die al geïmporteerd was, blijft na uitzetten in het geheugen van dat proces (Python
  kan een import niet netjes terugdraaien). Na de volgende herstart is ook die weg.
