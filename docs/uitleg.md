# Technische uitleg (plugin `uitleg`)

Vraag van Jonas (6-12): meer technische uitleg bij de features, bv. bij Verzoeken dat Prowlarr de
torrents zoekt en qBittorrent ze downloadt, handig bij het zoeken naar fouten.

## Wat het doet

Staat de plugin aan, dan heeft elke paginakop een knop **Hoe werkt dit?** (icoon *info*). De
dialoog toont voor die pagina:

- wat de functie is en welke onderdelen meedoen;
- hoe het verloopt, stap voor stap;
- waar je het instelt en nakijkt (welk blok in /beheer, ClusterForge);
- wat je doet als het niet werkt;
- welke plugins erbij horen en of ze aan of uit staan.

Met de keuzelijst lees je elk ander onderwerp (ook die zonder eigen pagina, zoals AI-upscaling,
Whisper en NAS-toegang).

## Code

| Waar | Wat |
|------|-----|
| `web/src/uitleg/topics.ts` | onderwerpen, welke paden erbij horen en welke plugins |
| `web/src/i18n/areas/uitleg.nl.ts` / `.en.ts` | de teksten (elke regel van `how` en `trouble` is een punt) |
| `web/src/uitleg/ExplainDialog.tsx` | de dialoog (eigen chunk, pas geladen bij een klik) |
| `web/src/ui/PageTitle.tsx` | de knop, alleen als de plugin aan staat |
| `api/app/plugins/catalog.py` | plugin `uitleg`: geen routes, taken of migraties |

Een nieuw onderwerp: id in `TOPIC_IDS`, een regel in `TOPICS` en de teksten in beide talen. De
test `topics.test.ts` controleert dat elk onderwerp een tekst heeft.

Kost: de knop in de schil (±0,2 KB in de eerste lading); de teksten zitten in een eigen chunk.
