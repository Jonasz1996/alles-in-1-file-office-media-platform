# Beschadigde bestanden in media (zelfherstel)

Bugfixronde 1 van 8/12. Aanleiding: na de opslagstoring van 2-3/12 misten 32 bestanden stukken
(chunks) op alle drie de kopieën in SeaweedFS. Lezen gaf `EIO`; de analyse probeerde ze bij elke
scan opnieuw (zo'n 700 mislukte taken) en niemand kreeg een melding.

## Wat de app nu doet

1. **Herkennen.** Een leesfout `EIO` in de mediaworker (ook in de regels van ffmpeg/ffprobe:
   "Input/output error") is de foutcode `damaged`. De probe van die inhoud staat dan blijvend op
   *failed / damaged*: de scanner zet geen nieuwe analyse meer klaar. Een andere leesfout (de
   mount is even weg, `ENOTCONN`) is geen schade: die taak probeert het later opnieuw.
2. **Teruglezen na een import.** Een uur na elke import van een video of muziekbestand (ook wat
   Film/serie downloaden binnenhaalt) leest de taak `media.controle` het hele bestand opnieuw en
   kijkt de sha256 na (een blob heet naar zijn inhoud). Na een uur zit het niet meer in de cache
   van de mount, dus komt het echt van de opslag.
3. **Controleren** (Beheer → Media → Bibliotheken → Controleren) leest zo een hele bibliotheek.
   Dat duurt bij een grote bibliotheek uren; een import gaat altijd voor (zelfde rij, lagere
   rang). Wat weer leesbaar is, verliest zijn markering.
4. **Melden.** Elke 5 minuten bundelt één ronde (in het cluster op één node) wat nieuw is in één
   melding voor de beheerders: het belletje (met de namen) en de centrale ntfy (plugin
   `ntfy-media`, probleem-ID `media-beschadigd`, prioriteit 4, zonder namen). Is er niets meer
   beschadigd, dan "opgelost".
5. **Herstellen.** Eerst opnieuw lezen: lukt dat, dan alleen de markering weg (de analyse begint
   opnieuw). Anders, voor een film of aflevering met een TMDB-id in een bibliotheek films of
   series: Film/serie downloaden volgt de titel (met dat seizoen), wat het bestand bracht telt
   niet meer (de grab gaat op *failed* met de reden "Bestand beschadigd in de opslag; opnieuw
   gezocht", wat de release **niet** op de zwarte lijst zet), het oude bestand gaat naar de
   prullenbak van de eigenaar en de volgende ronde van mediabeheer (binnen een minuut) zoekt een
   nieuwe kopie. Zonder TMDB-id, muziek, of met Film/serie downloaden uit: "met de hand", met de
   reden in de lijst.
6. **Automatisch** (standaard aan): na 10 minuten (een hapering gaat zo vanzelf over). Niet als er
   meer dan 50 tegelijk beschadigd zijn of er vandaag al 100 hersteld zijn: zoveel tegelijk wijst
   op de opslag zelf (een volume weg). Dan staat automatisch herstel op pauze, zegt de melding
   dat, en doet **Alles herstellen** het met de hand (dat haalt de pauze weg).

## Waar

- Beheer → Media → **Beschadigde bestanden**: de lijst, Herstellen per bestand, Alles herstellen,
  het vinkje Automatisch herstellen en wat er laatst hersteld is.
- API: `GET /api/v1/admin/media/damaged`, `POST /api/v1/admin/media/damaged/repair`
  (`{"shas": [...]}` of `{}` voor alles), `PUT /api/v1/admin/media/damaged/auto`,
  `POST /api/v1/admin/media/libraries/{id}/check`.
- Code: `api/app/media/integrity.py` (de kop legt het hele verloop uit),
  `web/src/admin/DamagedBlock.tsx`.

## Wat ClusterForge doet

De opslag zelf (wekelijkse `volume.fsck`, alarm bij ontbrekende chunks) hoort bij ClusterForge.
Mist een volume, kijk dan eerst daar; de pauze van het automatisch herstel is er precies voor.
