# Opslag per bestand (plugin `blobinfo`)

Jonas 7-12: "aparte blobs duidelijk weergeven en onderscheiden, hoe groot ze zijn en hoeveel
kopieën, bij Bestanden zelf".

- Rechtsklik op een bestand of map in Bestanden → **Opslag (blobs)…**.
- Bestand: de blob van nu en die van elke eerdere versie. Map: de blobs van alle bestanden
  eronder (elke inhoud één keer, de 200 grootste), met hoeveel bestanden ernaar wijzen.
- Per blob: een eigen kleur uit de hash (dezelfde inhoud = dezelfde kleur), het begin van de
  SHA-256, de grootte, het aantal kopieën en de map op de schijf (`blobs`, `blobs-r1`..`r3`,
  `blobs-media`). Een pijl (2× → 3×) = blobsplit verhuist hem bij de volgende ronde.
- Bovenaan: samen (logisch), op de schijf (elke inhoud één keer) en met kopieën.
- Het aantal kopieën kent het platform alleen met `PLATFORM_BLOB_SPLIT=true`
  (docs/runbooks/replicatie.md): `blobs/` = `PLATFORM_BLOB_DEFAULT_COPIES`. Zonder split staat er
  "onbekend". Een blob van een NAS-map (symlink) is 1× (op de NAS).
- Verwijzingen over het hele platform (ref_count) ziet alleen een beheerder: anders verraadt het
  dat iemand anders dezelfde inhoud heeft.

API: `GET /api/v1/blobinfo/{node_id}` (leesrecht nodig). Code: `api/app/blobinfo.py`,
`api/app/routers/blobinfo.py`, `web/src/blobinfo/`. Uit = geen route en geen menu-item.
