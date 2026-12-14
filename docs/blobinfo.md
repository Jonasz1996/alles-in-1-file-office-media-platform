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

## Per bibliotheek (bugfixronde 1 van 8/12, punt 4)

Jonas 8-12: "bij bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel
kopieën". Code: `api/app/libstorage.py` (kern, gedeeld door beide plekken).

- **Mijn bestanden per bibliotheek** (deze plugin). Eerst stond er bovenaan een totaalregel en
  een blok per bibliotheek met haar mappen (#381), met de gewone lijst eronder. Jonas 8-12
  daarna: "iedere bibliotheek apart zoals onderaan mijn bestanden maar met grote hoeveelheid
  files enzo bij, die ik bibliotheek per bibliotheek kan open en dichtvouwen en
  herrangschikken. lijsten moeten blijven zoals ze vroeger waren allemaal onder elkaar". Nu:
  - geen blokken bovenaan. Onder de werkbalk staat een **sectie** per bibliotheek van jezelf en
    de sectie **Bestanden** (je hoofdmap zonder de hoofdmappen van je bibliotheken): elk de
    gewone lijst van Bestanden (`web/src/Files.tsx`, FolderView met `section`), met alles erop
    en eraan (openen, selecteren, rechtsklik, slepen, de viewer), onder één kopregel met
    grootte, aantal bestanden en kopieën. Een bibliotheek toont de inhoud van haar hoofdmap;
    Openen opent die hoofdmap als gewone pagina. Weergave (lijst/raster), sortering en filter
    gelden voor alle secties; selecteren in de ene sectie maakt de andere leeg, en de
    sneltoetsen werken in de lijst waar de focus staat;
  - elke sectie klapt in en uit (de pijl in de kopregel) en verschuift met het handvat (slepen)
    of met omhoog en omlaag. Volgorde en dichtgeklapte secties bewaart de server per gebruiker
    (tabel setting, `blobinfo_layout:<id>`, weg met de gebruiker), dus op elk apparaat
    hetzelfde. Een sectie is een bibliotheek-id of `outside` (Bestanden);
  - onderaan één regel met het totaal: hoeveel je opslaat, hoeveel bestanden en wat er nog vrij
    is (je quotum min wat je gebruikt als de beheerder een quotum zette, hoogstens wat de opslag
    vrij heeft);
  - `GET /api/v1/blobinfo/sections` (snel, zonder tellen: je bibliotheken met hun hoofdmap en je
    volgorde; de lijst wacht daar hooguit 1,5 s op, zodat de hoofdmappen van je bibliotheken
    niet eerst in Bestanden staan), `GET /api/v1/blobinfo/libraries` (de cijfers; telt met een
    cache van 5 minuten, de lijsten wachten er niet op) en `PUT /api/v1/blobinfo/layout {order,
    closed}`. De velden folders, more_folders en loose_files van /libraries gebruikt de web-app
    niet meer.
- **Overal in Bestanden** (kern, Jonas 8-12): sorteren op naam gaat zoals een mens leest, zonder
  hoofdletters en met getallen ("mfa codes" vóór "Nieuwe map", "foto 2" vóór "foto 10") zodra de
  hele map binnen is; één klik op de naamkolom (naam, icoon of de ruimte ernaast) opent een map
  of bestand, grootte en datum selecteren; de tweede klik van een dubbelklik doet niets meer in
  de map die net openging (`web/src/browser/rowEvents.ts`).
- **/beheer → Opslag** (kern): de tabel **Bestanden per bibliotheek** met alle bibliotheken en
  hun eigenaar, en de rij Buiten de bibliotheken. `GET /api/v1/admin/storage/libraries?fresh=`.
- Kopieën per bibliotheek: op de NAS (NAS-map aan) = 1, op de NAS; met `PLATFORM_BLOB_SPLIT` de
  eigen keuze (Media → Bibliotheken) of de standaard van het cluster; één server = 1; een cluster
  zonder split: "zoals de opslag van het cluster" (het platform weet het aantal niet).
- Zonder de prullenbak. De telling (twee query's per bibliotheek over de boom) blijft vijf
  minuten in het geheugen; Opnieuw tellen telt meteen.
