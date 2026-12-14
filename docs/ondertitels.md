# Ondertitels in het Nederlands

Bugfixronde 1 van 8/12, punt 3. Jonas: "ondertitels zouden ook beter moeten, vind er bijna geen
in nl tegenover plex", "media zou moeten scannen of nl ondertitels beschikbaar zijn en die dat
niet zijn door whisper laten doen in zijn blok", "nl subs default aan op iedere serie film".

Waarom er zo weinig waren: alleen OpenSubtitles (20 downloads per dag met een gratis account, 5
zonder), en zonder IMDb- of TMDB-id werd er helemaal niet gezocht (de id's kwamen pas met online
opzoeken, #371). Nu:

1. **Meer bronnen**, met dezelfde rangorde voor allemaal.
2. **Zoeken op titel** als er geen id is, met controle van titel, jaar, seizoen en aflevering.
3. **Aanvullen**: wat de bronnen niet vinden, vertaalt het platform uit een andere ondertitel, of
   Whisper maakt er een in zijn venster en het platform vertaalt die.
4. **Overzicht** op /beheer → Media: hoeveel films en afleveringen er een hebben, en welke niet.
5. **Standaard aan** in de speler, per profiel.

## Bronnen

| Bron | Waar | Wat | Grens |
|------|------|-----|-------|
| OpenSubtitles | kern, `api/app/arr/opensubs.py` | films en series; sleutel + account op /beheer → Media → Ondertitels | 20 downloads per dag (gratis account), 5 zonder account |
| Podnapisi | plugin `ondertitelbronnen`, `api/app/arr/bronnen/podnapisi.py` | films en series, zonder account | geen vaste |
| Addic7ed via Gestdown | idem, `gestdown.py` | alleen series, zonder account (Gestdown is een open API voor Addic7ed) | Gestdown remt zelf |
| SubDL | idem, `subdl.py` | films en series; gratis API-sleutel (account op subdl.com → API) | 2000 verzoeken per dag |

De plugin **Extra ondertitelbronnen** (Beheer → Plugins, categorie Media) is ingebouwd en staat
standaard aan, met Podnapisi en Gestdown aan en SubDL zonder sleutel uit. Uit = alleen
OpenSubtitles en deze code niet geladen. De bronnen hangen aan het haakpunt `subtitle_source`
(`app.arr.bronnen:sources(options)` geeft een lijst `Source`, zie `api/app/arr/subsource.py`).

De SubDL-sleutel is een geheim van de plugin: hij staat nooit in een log, een foutmelding of een
bewaarde verwijzing (de URL van een download wordt zonder query bewaard).

Firewall (uitgaand HTTPS): `api.opensubtitles.com` (zoals vroeger), `www.podnapisi.net`,
`api.gestdown.info`, `api.subdl.com` en `dl.subdl.com`.

## Zoeken en kiezen

`api/app/arr/subs.py`, elke 10 minuten vanuit de ronde van mediabeheer (in het cluster op één
node), hooguit 6 video's per ronde, de nieuwste eerst. De talen komen uit de instelling van
OpenSubtitles (standaard Nederlands en Engels), ook als OpenSubtitles geen sleutel heeft.

- Met een id (IMDb, TMDB, voor series TVDB) zoekt elke bron op id; zonder id op titel (+ jaar
  voor films, + seizoen en aflevering voor series). Een treffer op titel telt alleen als de titel
  overeenkomt (zonder lidwoorden en leestekens) en het jaar hooguit één verschilt.
- Rangorde over alle bronnen samen: zelfde bestand (de hash van OpenSubtitles) > dezelfde release
  (groep, bron zoals BluRay/WEB, resolutie) > niet voor slechthorenden > vertrouwde uploader >
  meest gedownload. Bij gelijke stand gaat OpenSubtitles als laatste (de daggrens is schaars).
- Een bron die "grens bereikt" of "sleutel fout" zegt, pauzeert tot de volgende dag of een uur;
  de andere bronnen zoeken door. Antwoordt geen enkele bron, dan onthoudt de ronde niets en
  probeert ze het later opnieuw. Niets gevonden = een rij `none` in `arr_subtitle`, en later
  opnieuw (met een groeiende wachttijd).
- Een gevonden ondertitel komt als `<naam>.<taal>.srt` naast de video, als de eigenaar van de
  video. Zit er een pakket (zip) achter, dan kiest de ronde het bestand van de juiste aflevering.

## Aanvullen tot elke video een Nederlandse heeft

`api/app/arr/subfill.py` en `api/app/arr/whisper.py`. Nodig: de plugin **Ondertitels met
Whisper** aan, met **Automatisch** aan en doeltaal **Nederlands** (Beheer → Media → Automatische
ondertitels; doeltaal is standaard Nederlands).

Elke 30 minuten kijkt de app welke films en afleveringen nog geen Nederlandse ondertitel hebben
nadat de bronnen zochten en niets vonden. Is het geluid al Nederlands, dan niet.

1. **Eerst vertalen** (Eerst vertalen aan, standaard): is er een ondertitel in een andere taal
   (Engels eerst, een los bestand vóór een ingebed spoor, liefst niet voor slechthorenden), dan
   vertaalt de vertaalmotor van Tools → Vertalen (de eigen lokale motor of LibreTranslate) hem
   naar het Nederlands. Geen grafische kaart nodig. Resultaat: `<naam>.nl.vertaald.srt`. Taak
   `ondertitels.vertalen` (rij media_net), hooguit 20 per ronde.
2. **Anders Whisper**: de video gaat in de rij van de ondertitelaar en wordt in het GPU-venster
   (:20-:35) uitgeschreven in de gesproken taal. Daarna vertaalt het platform die naar het
   Nederlands: `<naam>.nl.whisper.srt`. Hooguit 5 nieuwe per ronde en 20 tegelijk in de rij.
3. Lukt vertalen niet (geen motor, of de motor kent het paar niet), dan gaat de video alsnog naar
   Whisper; met doeltaal Engels laat Whisper zelf vertalen.

Een vertaalde of Whisper-ondertitel telt als Nederlandse: de bronnen zoeken daarna niet meer voor
die video (geen "upgrade" naar een echte, zoals Bazarr dat kan; dat is werk voor later).

## Overzicht op /beheer → Media

Blok **Ondertitels in het Nederlands** (`web/src/admin/SubtitlesBlock.tsx`,
`GET /api/v1/admin/arr/subtitles`): hoeveel films en afleveringen er een hebben (los of ingebed,
niet geforceerd), hoeveel in het Nederlands gesproken zijn, de bronnen met hun stand (vandaag
gevonden, downloads over, gepauzeerd tot), wat er met ontbrekende gebeurt, en de 30 nieuwste
zonder met hun stand. **Nu zoeken** (`POST …/subtitles/search`) doet meteen een ronde (zoeken,
dan vertalen of Whisper); **Opnieuw tellen** rekent de telling opnieuw (anders twee minuten oud).

Voor een eigen dashboard of homepage in het LAN: de plugin **Statusadres in het LAN** geeft de
tellers van OpenSubtitles zonder login op `http://<adres van het platform>/api/v1/status/opensubtitles`
(`docs/statusadres.md`).

## Standaard aan in de speler

Per profiel een voorkeur (setting `media_prefs:<gebruiker>`, `GET/PUT /api/v1/media/prefs` met het
profiel in `X-Media-Profile`): `subtitles` = een taal (standaard `nl`) of `off`. De speler kiest
bij elke film en aflevering de ondertitel in die taal (niet als het geluid al in die taal is, een
geforceerde gaat voor als die er is), en in het menu Ondertitels staat **Altijd Nederlandse
ondertitels** om het voor dat profiel aan of uit te zetten. Wie een andere kiest tijdens het
kijken, verandert de voorkeur niet.

## Tests

`api/tests/arr/test_subs.py`, `test_subsources.py` (nep-antwoorden van elke bron),
`test_subfill.py`; web `src/player/tracks.test.ts`, `src/admin/subtitles.test.ts`;
e2e `e2e/test_ondertitels_nl.py`. De e2e-server vraagt niets aan echte bronnen
(`e2e/media_harness.py` zet Podnapisi en Gestdown uit).
