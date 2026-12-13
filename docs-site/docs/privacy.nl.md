# Privacy

**Geen telemetrie.** Het platform stuurt geen gebruiksstatistieken, crashrapporten of andere
gegevens over jou of je installatie naar de ontwikkelaars of naar wie dan ook. Er is geen account
bij ons, geen licentiecontrole en geen "naar huis bellen". Komt er ooit telemetrie bij, dan alleen
als opt-in: standaard uit, en vermeld in de changelog en op deze pagina.

## Uitgaande verbindingen

Het platform maakt alleen verbinding met internet voor functies die je gebruikt. Elke hoort bij
een plugin of instelling die je kunt uitzetten:

| Functie | Dienst |
|---|---|
| Over & updates (releases nakijken) | GitHub-API (`api.github.com`), als een beheerder de pagina opent |
| HTTPS-certificaten | Let's Encrypt |
| Info over films, series en muziek | TMDB, MusicBrainz, Cover Art Archive, Open Library |
| Ondertitels | OpenSubtitles en andere bronnen die je aanzet |
| Weer | Open-Meteo, RainViewer, MeteoAlarm |
| Kaarten en navigatie | OpenStreetMap-tegels/regio's die je ophaalt |
| Plugins met een download | het vaste downloadadres van die plugin (nagekeken met sha256) |
| Externe opslag, synchroniseren, mail | alleen de servers die je zelf instelt |

Gezichten, zoeken op beeld, OCR en AI-upscaling draaien **op je eigen server**; foto's gaan er
nooit af. De browser van een gebruiker praat alleen met je platform (ook kaarttegels en
lettertypes), behalve ingebedde inhoud die je zelf toevoegt (bv. een YouTube-video).

## Je gegevens

Alles staat in `DATA_ROOT` op je server. Logboeken maskeren tokens en deellinks. Een beheerder ziet
accounts en opslaggebruik, maar niet de inhoud van versleutelde gezichtsgegevens.
