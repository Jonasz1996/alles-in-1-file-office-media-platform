# NAS-sync in twee richtingen

Je gewone bestanden staan ook als gewone bestanden op de NAS (TrueNAS), per gebruiker in een
eigen map. Wat je op de NAS verandert (via SMB of NFS), komt binnen een paar minuten in het
platform, en omgekeerd. Beslist door Jonas op 1-12-2026 (voorstel "NAS-sync per bestand"). De
code staat in `api/app/nassync.py`, de pagina op /beheer → Opslag.

Bibliotheken (films, series, muziek, video's) doen hier niet mee, ook niet als ze in iemands
hoofdmap staan. Per bibliotheek kies je apart: gewone opslag (blob) of een **NAS-map** (één
kopie, zie hieronder). Beide kunnen naast elkaar.

## Hoe het werkt

- Elke ronde (standaard elke 5 minuten, op één node) vergelijkt per pad het platform, de NAS en
  hoe het na de vorige ronde was. Wie iets veranderde, wint.
- **Nieuw of gewijzigd** aan één kant: naar de andere kant. In het platform wordt de oude inhoud
  een versie.
- **Aan beide kanten gewijzigd**: beide blijven. Het bestand van de NAS komt erbij als
  `naam (conflict NAS 2026-12-01 1405).ext`.
- **Verwijderd** aan één kant: aan de andere kant naar de prullenbak (platform) of naar
  `<map>/.verwijderd/<datum>/` (NAS). Na 30 dagen gaat het daar definitief weg. Was het aan de
  andere kant intussen gewijzigd, dan komt het terug.
- **Hernoemd of verplaatst**: wordt herkend aan de inhoud, en aan de andere kant ook verplaatst
  (niet opnieuw gekopieerd). In het platform blijft het dezelfde node, met versies en delingen.
- Niet gesynct: de prullenbak, oude versies, albums, wat anderen met je deelden.

## NAS-map: een bibliotheek op de NAS (één kopie)

Per bibliotheek op /beheer → Opslag → "Bibliotheken op de NAS": het vinkje **Op de NAS** en een
map (standaard `media/<naam>`, bijv. `media/films`, onder dezelfde share). Zonder vinkje blijft
de bibliotheek in de gewone opslag. Migratie 0040.

- De inhoud staat maar één keer: op de NAS. In de blob-opslag staat alleen een symlink naar het
  bestand op de NAS. Wat je via de share in de map zet (een film, een seizoen), komt na een ronde
  in de bibliotheek, zonder kopie in het platform.
- Staat er al iets in de bibliotheek als je ze op de NAS zet, dan gaat dat bij de eerste ronde
  naar de NAS. Pas als het daar staat en de inhoud nagekeken is (sha256), wordt de blob een
  symlink. Past het niet op de NAS, dan staat de sync stil ("te weinig plaats op de NAS").
- Uitzetten verhuist niets terug: de bestanden worden verder van de NAS gelezen, alleen de sync
  stopt. De map kan niet meer veranderen zodra er iets gesynct is.
- Geen versies: wordt een bestand op de NAS overschreven, dan is de oude inhoud weg.
- Gewist op de NAS (via de share) is echt weg (behalve in de snapshots of de prullenbak van
  TrueNAS); in het platform gaat het naar de prullenbak, maar zonder inhoud. Gewist in het
  platform gaat op de NAS naar `.verwijderd/` (30 dagen) en blijft zo terug te halen.
- Komt dezelfde inhoud ook ergens anders in het platform binnen (iemand uploadt dezelfde film),
  dan wordt de blob weer een gewoon bestand, zodat dat bestand heel blijft als de NAS verandert.
- Replicatie per bibliotheek (blobsplit) slaat de symlinks over: de NAS regelt zelf zijn kopieën.
- De app (en elke node met de app) moet de share zien op `/nas`, anders kan ze die bestanden niet
  openen. De mediaworker krijgt de bestanden van de app en heeft zelf geen mount nodig.

## Veiligheidsstop

De sync doet niets en meldt op /beheer "Staat stil" als:

- de map op de NAS weg of leeg is terwijl er al gesynct werd (de share is niet gemount);
- in één ronde meer dan een kwart van de bestanden (en minstens 50) zou verdwijnen;
- wat de ronde naar de NAS zou schrijven, niet op de NAS past.

Klopt het toch (je ruimde echt veel op), druk dan **Toch doorvoeren**: de volgende ronde voert
het één keer door.

## Instellen (single)

1. Op TrueNAS: een dataset (bijv. `tank/platform`) met een NFS-export naar de LXC, met
   **Mapall User/Group** op uid/gid 10001 (de gebruiker van het platform). Snapshots op die
   dataset zijn een goed idee.
2. In de LXC (of op de Proxmox-host, en dan doorgeven aan de LXC):
   ```bash
   mkdir -p /mnt/nas/platform
   echo '<ip-van-truenas>:/mnt/tank/platform /mnt/nas/platform nfs soft,timeo=150,retrans=3,_netdev 0 0' >> /etc/fstab
   mount /mnt/nas/platform && touch /mnt/nas/platform/.test && rm /mnt/nas/platform/.test
   ```
3. In `/opt/platform/.env`: `NAS_DIR=/mnt/nas/platform`, dan de gewone update. install.sh neemt
   `compose.nas.yaml` mee; de app ziet de share als `/nas`.
4. /beheer → Opslag → NAS-sync: **Aan**, en per gebruiker het vinkje (de map heet standaard
   zoals het deel van het e-mailadres voor de @).

## In het cluster

Elke node met de app mount dezelfde share op hetzelfde pad, en de app krijgt
`PLATFORM_NAS_DIR=/nas` met die mount erop (ClusterForge, zoals de mount van SeaweedFS). Maar
één node draait de ronde tegelijk (het slot `nas-sync`; zie /beheer → Overzicht →
Achtergrondwerk).

## Overstappen van de blob-kopie (rsync)

Volgorde, zodat er niets verloren gaat en de NAS niet volloopt:

1. NAS-sync aanzetten voor iedereen en wachten tot de eerste ronde klaar is (op /beheer staat
   per gebruiker het aantal bestanden; vergelijk met Opslag).
2. Pas dan, en alleen met het akkoord van Jonas: de rsync-taak van de blobs in TrueNAS uitzetten
   en de oude blob-kopie weghalen. Dat gebeurt niet vanzelf en niet door de app.

## Problemen

- "Staat stil: de map op de NAS is weg": `mount | grep nas` op de node; opnieuw mounten.
- Fouten per bestand staan bij de gebruiker op /beheer (hooguit 20), en in de log van de app
  (`nas-sync`).
- Een bestand op de NAS dat nog geschreven wordt (jonger dan een minuut), wacht tot de volgende
  ronde.
