# Runbook: de pagina Torrents en de torrentsites

De pagina **Media → Torrents** (`/media/torrents`) zoekt over alle torrentsites van Prowlarr
tegelijk, geeft een gekozen release aan qBittorrent en importeert hem daarna vanzelf in een
bibliotheek. De torrentsites zelf beheer je op **/beheer → Film/serie downloaden → Torrentsites (Prowlarr)**, via de API
van Prowlarr; de eigen pagina van Prowlarr op poort 9696 is niet meer nodig. De code staat in
`api/app/arr/torrents.py` en `api/app/arr/indexers.py`.

## Wie mag wat

| Wie | Wat |
| --- | --- |
| Beheerder | vrij zoeken, een release kiezen, downloads stoppen, verzoeken weigeren, torrentsites beheren |
| Gezinslid | een verzoek doen in eigen woorden, zijn eigen verzoeken en de downloads ervan zien, een wachtend verzoek intrekken |
| Gast | niets (403) |

Een verzoek krijgt live meldingen: gestart, klaar of geweigerd. De beheerders krijgen een melding
bij elk nieuw verzoek.

## Vooraf

1. Prowlarr en qBittorrent zijn gekoppeld op /beheer → Film/serie downloaden (adres en API-sleutel van
   Prowlarr, adres en login van qBittorrent). Zonder die twee zegt de pagina "Stel eerst Prowlarr
   en qBittorrent in" (fout `arr_torrents_off`).
2. Er staat minstens één torrentsite in Prowlarr (zie hieronder).
3. Er is een bibliotheek per soort: films, series, muziek of video's.

## Een torrentsite toevoegen

1. /beheer → Film/serie downloaden → Torrentsites → **Een torrentsite toevoegen**, zoek de site
   op naam.
2. Vul de velden in. Een geheim veld (wachtwoord, API-sleutel, cookie) komt nooit terug naar de
   browser: je ziet alleen of het ingevuld is. Leeg laten bij bewaren houdt de oude waarde.
3. Bewaren. Prowlarr test de site meteen. Lukt dat niet, dan wordt er niets bewaard en zie je de
   reden van Prowlarr (fout `arr_indexer_invalid`), bv. "Inloggen bij de site mislukt".
4. **Alle sites testen** test elke site die aan staat. Een site die Prowlarr tijdelijk uitzette na
   fouten, staat in de lijst als "tijdelijk uitgezet door Prowlarr na fouten".

De lijst van alle sites die Prowlarr kent, is groot (±10 MB). De app bewaart hem een uur in het
geheugen. Een site die net in een update van Prowlarr kwam, kan dus tot een uur op zich laten
wachten; een herstart van de API leegt de lijst meteen.

## Wat er met een download gebeurt

1. De beheerder kiest een release. qBittorrent krijgt hem in de categorie van het platform met de
   tag `hand-<id>` (de gevolgde titels van Film/serie downloaden gebruiken `platform-<id>`).
2. Elke minuut kijkt de app naar de stand in qBittorrent. De pagina ververst zolang er iets loopt
   elke 5 seconden en toont voortgang, snelheid, resterende tijd en seeders.
3. Is de download twee minuten klaar, dan zet de app hem klaar in `import/arr/<id>/`: films als
   `Titel (Jaar)/`, series als `Serie/Season 01/`, muziek en video's met de mappen van de torrent.
   Dat gaat met een harde link, of met een kopie als dat niet kan (zoals in het cluster).
4. De torrent gaat weg uit qBittorrent, de download uit de downloadmap (er wordt niet geseed), en
   de import van fase 5 verplaatst alles naar de gekozen bibliotheek.
5. Het verzoek (als die er is) staat op "klaar".

## Meldingen en wat je doet

| Op de pagina | Wat er is | Wat je doet |
| --- | --- | --- |
| "Dit zoekresultaat was verlopen en is opnieuw opgehaald" | Een zoekresultaat leeft 30 minuten, alleen in het geheugen van de API; na een herstart of failover is het weg (`arr_torrent_expired`). | De pagina zocht al opnieuw: kies de release nog eens. |
| Mislukt · niet meer in qBittorrent | De torrent is langer dan 10 minuten weg uit qBittorrent (met de hand gewist, of qBittorrent kwijt na failover). | Kies opnieuw. Een verzoek staat weer op wachten. |
| Mislukt · qBittorrent meldt een fout | qBittorrent kan niet verder (bv. de downloadmap). De torrent en zijn bestanden zijn weg. | Kijk in qBittorrent naar de downloadmap en kies opnieuw. |
| Mislukt · niets bruikbaars in de download | Bij films en series: geen video (alleen een sample, of een archief). | Kies een andere release. |
| Downloaden · klaarzetten mislukt: … | Klaarzetten lukte niet, meestal een volle schijf. De download blijft staan en de app probeert het elke minuut opnieuw. | Maak plaats; daarna gaat hij vanzelf verder. Of stop hem. |
| Mislukt · import: … | De import van fase 5 weigerde (bv. de bibliotheek heeft geen map meer). | Kijk bij /beheer → Media → Importeren naar de reden. |
| Downloaden zonder voortgang | Geen seeders. De app stopt hem niet zelf (een mens koos hem). | Stop hem en kies een release met meer seeders. |

Laat de import iets in de staging staan (bv. een bestand "in gebruik"), dan probeert de app het
elk uur opnieuw, een dag lang. Wat daarna nog in `import/arr/<id>/` staat, kun je met de hand
importeren via /beheer → Media → Importeren.

## Stoppen en opruimen

- **Stoppen** (een download die loopt): de torrent en wat hij al binnenhaalde, gaan weg uit
  qBittorrent. Een verzoek staat weer op wachten.
- **Uit de lijst** (een klare, mislukte of gestopte download): alleen de regel gaat weg. Wat al in
  een bibliotheek staat, blijft.
- De lijst toont de downloads van de laatste 30 dagen en alles wat nog loopt.

## In het cluster

- De downloadmap van qBittorrent is een lokale map van de node (`docs/fase-11/clusterforge.md`,
  stap 4). Bij failover is een lopende download op de oude node weg: hij wordt na 10 minuten
  "niet meer in qBittorrent". Kies hem dan opnieuw.
- Zoekresultaten zijn na failover ook weg; de pagina zoekt dan vanzelf opnieuw.
- Wat al geïmporteerd is, staat veilig in SeaweedFS.

## Logs

In de logs van de app (`dc logs --tail 200 platform`, met `dc` uit `infra/single/README.md`; in het cluster op de node met het VIP) staat elke stap
onder `platform.arr.torrents`: "gekozen voor", "mislukt:", "klaarzetten mislukt:",
"geïmporteerd in". Een sleutel of wachtwoord staat er nooit in.

## Terug naar een versie zonder Torrents

De tabellen komen met migratie 0024. Terug naar 0023 gaat met `db-downgrade 0023` zoals in
[zoeken.md](zoeken.md). De pagina gaat dan leeg: de verzoeken in eigen woorden en de lijst van
zelf gekozen downloads. Wat al in een bibliotheek staat, blijft. De torrentsites staan in Prowlarr
zelf en blijven ook.
