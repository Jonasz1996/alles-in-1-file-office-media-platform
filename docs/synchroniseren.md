# Synchroniseren (plugin `sync`)

Stand: 7-12-2026. Wens van Jonas: een tabblad *Synchroniseren* in Bestanden dat Syncthing
vervangt, met alle functies die Syncthing nu heeft en wat nog handig is voor onze cloud. Keuze:
**compatibel met Syncthing**. Het platform is voor Syncthing een gewoon apparaat, dus de
Syncthing op je pc, de Syncthing-app op je telefoon of een NAS met Syncthing koppel je er zonder
iets nieuws te installeren aan. De eigen desktop-client blijft WebDAV.

## Wat het kan

Zoals Syncthing:

- **Apparaat-ID** van het platform, met **QR-code** voor de telefoon-app. Een beheerder kan het
  ID van een **bestaande Syncthing overnemen** (cert.pem en key.pem): dan verbinden de apparaten
  die al met die Syncthing gekoppeld waren voortaan met het platform, zonder dat je iets op die
  apparaten verandert.
- **Apparaten**: toevoegen met hun ID (met naam en adressen: `dynamic` of `tcp://adres:poort`),
  pauzeren, **mappen vanzelf aannemen**, verwijderen. Een onbekend apparaat dat verbindt, komt in
  de lijst **wachtend** (toevoegen of negeren). Ook apparaten die de **lokale ontdekking** in het
  netwerk vindt, staan erbij.
- **Mappen**: elke map uit Bestanden, of een nieuwe in `Synchroniseren/<naam>`. Soort
  **verzenden en ontvangen**, **alleen verzenden** (met *Wijzigingen overschrijven*) of **alleen
  ontvangen** (met *Lokale wijzigingen terugdraaien*). Delen met meerdere apparaten, map-ID,
  **negeerpatronen** in de vorm van `.stignore` (`*`, `**`, `?`, `[a-z]`, `{a,b}`, `/` vooraan,
  `!`, `(?i)`, `(?d)`, `//`), extra scan met een interval, **volgorde van ophalen** (willekeurig,
  alfabetisch, kleinste, grootste, oudste of nieuwste eerst), **verwijderen negeren**, hoeveel
  **conflictkopieën**, pauzeren. Een map die een apparaat aanbiedt, verschijnt bovenaan:
  aannemen (nieuw of bij een bestaande map met hetzelfde ID) of negeren.
- **Blokken**: alleen wat veranderd is, gaat over de lijn (blokken van 128 KiB tot 16 MiB, met
  SHA-256 gecontroleerd). Hernoemen en verplaatsen sturen niets opnieuw. LZ4-compressie van de
  andere kant wordt gelezen.
- **Conflicten** zoals Syncthing: de nieuwste wijziging wint, de andere blijft als
  `naam.sync-conflict-JJJJMMDD-UUMMSS-<apparaat>.ext`. Het tabblad toont alle conflictkopieën
  (openen of weggooien).
- **Stand**: per map bijgewerkt, scannen, synchroniseren (met procent), niet bijgewerkt of fout;
  overal en op het platform (bestanden, mappen, grootte), wat nog op te halen is, fouten per
  bestand, laatste scan en ophaalmoment, **recente wijzigingen** (wie, wat, wanneer). Per apparaat:
  verbonden of niet, adres, programma en versie, sinds wanneer, snelheid, totaal ontvangen en
  verstuurd, hoe ver elke map is.

Extra voor onze cloud:

- De bestanden staan gewoon in **Bestanden**: zoeken, previews, delen, OnlyOffice, foto's en
  muziek werken er meteen op.
- **Versiebeheer** zonder `.stversions`: een overschreven of verwijderd bestand staat bij de
  **versies** en in de **prullenbak** van Bestanden.
- Een wijziging in Bestanden (web, WebDAV, apps) gaat **meteen** naar de apparaten: het platform
  hoort het zelf, zonder bestandswachter of wachttijd. De scan met interval is alleen een extra
  controle.
- Per **gebruiker**: elke gebruiker koppelt eigen apparaten en mappen; het **quotum** geldt ook
  voor wat binnenkomt. Geen grens op de grootte van een bestand. Gasten hebben het tabblad niet.
- Werkt in het **cluster**: één motor (eigen advisory lock in PostgreSQL); de andere nodes sturen
  verbindingen op de poort door naar die node, dus de VIP werkt altijd.

## Instellen

1. **Beheer → Plugins → Synchroniseren**: aanzetten. Instellingen: *Poort* (22000), *Naam van
   het apparaat* (Platform), *Adres voor je apparaten* en *Lokale ontdekking*. Het adres toont
   het tabblad aan de gebruikers. Leeg = automatisch `tcp://<VIP>:<poort>` (grijs in het veld),
   met als VIP het eerste dat bekend is: `PLATFORM_LAN_ADDRESS` (ClusterForge zet het op het
   VIP van het platform), het *Extern adres* van NAS-NFS of NAS-FTP, of het IP in de adresbalk
   als je het platform via zijn IP opent (een domeinnaam niet: die gaat via Nginx Proxy
   Manager, dat poort 22000 niet doorgeeft). Wil je iets anders, vul het dan zelf in, bv.
   `tcp://192.168.10.145:22000` (meer adressen met een komma).
2. De poort publiceren: single install `infra/single/compose.yaml` (`SYNC_PORT`, standaard
   22000/tcp); in ClusterForge 22000/tcp op de platform-stack (alleen LAN, of via een
   port-forward als telefoons van buiten moeten kunnen).
3. Bestanden → **Synchroniseren**: het apparaat-ID kopiëren of de QR-code scannen.
4. Op het apparaat in Syncthing: *Apparaat toevoegen* met dat ID en als adres het adres uit stap 1.
5. Op het platform verschijnt het apparaat als wachtend: toevoegen. Daarna een map delen vanaf
   het apparaat (aannemen op het platform) of op het platform een map toevoegen en het apparaat
   aanvinken.

Lokale ontdekking (UDP 21027) werkt alleen als het platform rechtstreeks in het netwerk hangt
(host-netwerk). In Docker met een bridge-netwerk komen de broadcasts niet door: vul dan op het
apparaat het vaste adres in. Het platform hoeft het adres van het apparaat niet te kennen (laat
`dynamic` staan): het apparaat verbindt zelf.

## Overstappen van een bestaande Syncthing

- **Hetzelfde apparaat-ID houden** (aangeraden als er al veel apparaten gekoppeld zijn): zet de
  oude Syncthing uit en neem in het tabblad (onderaan, alleen voor de beheerder) zijn `cert.pem`
  en `key.pem` over. Op de apparaten verander je dan alleen het adres naar dat van het platform
  (stond het op `dynamic`, vul het dan nu in).
- Zet de bestanden eerst in Bestanden (bv. via de NAS-import), voeg dan de map toe met **hetzelfde
  map-ID** en kies die map. Wat al gelijk is, wordt niet opnieuw verstuurd: alleen de index gaat
  over de lijn.
- Of een **nieuw ID**: voeg het platform op elk apparaat toe als nieuw apparaat.

## Hoe

| Onderdeel | Bestand |
|---|---|
| Certificaat, apparaat-ID (SHA-256 van het certificaat, base32 met Luhn-tekens) | `api/app/sync/ident.py` |
| TLS 1.2/1.3 met wederzijdse, zelfondertekende certificaten (pyOpenSSL, ALPN `bep/1.0`) | `api/app/sync/tls.py` |
| BEP v1: Hello, ClusterConfig, Index/IndexUpdate, Request/Response, Ping, Close (eigen protobuf) | `api/app/sync/proto.py`, `conn.py` |
| LZ4-blokken van de andere kant | `api/app/sync/lz4.py` |
| Index per map en apparaat (versievectoren, sequence, blokken) | tabel `sync_file`, `api/app/sync/store.py` |
| Scannen, globale versie, ophalen, conflicten | `api/app/sync/folder.py` |
| Lezen en schrijven in Bestanden (blobs, versies, prullenbak) | `api/app/sync/fs.py` |
| Motor: luisteren, verbinden, ontdekking, stand | `api/app/sync/engine.py` |
| API | `api/app/routers/sync.py` (zie de kop) |
| Tabblad | `web/src/sync/SyncPage.tsx` |

- Tabellen (migratie 0053): `sync_device`, `sync_folder`, `sync_file`, `sync_remote`. De stand
  van de motor staat elke 3 s in de setting `sync:status`; genegeerde apparaten en mappen in
  `sync:ignored`.
- Plugin uit = de motor stopt, geen routes, geen JS. De tabellen en het certificaat
  (`DATA_DIR/sync/`) blijven.
- Tests: `api/tests/test_sync.py` (onderdelen en API) en `api/tests/test_sync_syncthing.py` (tegen
  een **echte Syncthing**: koppelen, map aanbieden, bestanden twee kanten op, groot bestand,
  wijzigen, hernoemen zonder opnieuw versturen, verwijderen, conflict; alleen als `syncthing` er
  is, `SYNCTHING_BIN` kiest een andere). Getest met Syncthing 1.27; 2.x spreekt hetzelfde
  protocol.

## Niet (nog)

- Globale ontdekking (discovery.syncthing.net), relays, NAT-traversal en QUIC: verbinden gaat over
  TCP naar een vast adres of via lokale ontdekking.
- Introducers, onvertrouwde (versleutelde) apparaten, bandbreedtegrenzen.
- Symlinks, eigenaar en rechten van bestanden: die kent Bestanden niet. Een symlink van een
  apparaat wordt niet overgenomen en staat bij de fouten van de map.
