# NAS-sync in twee richtingen

Je gewone bestanden staan ook als gewone bestanden op de NAS (TrueNAS), per gebruiker in een
eigen map. Wat je op de NAS verandert (via SMB of NFS), komt binnen een paar minuten in het
platform, en omgekeerd. Beslist door Jonas op 1-12-2026 (voorstel "NAS-sync per bestand"). De
code staat in `api/app/nassync.py`, de pagina op /beheer → Opslag.

Films, series en muziek horen hier niet bij: die krijgen een eigen NAS-map (route B, apart).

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

## Veiligheidsstop

De sync doet niets en meldt op /beheer "Staat stil" als:

- de map op de NAS weg of leeg is terwijl er al gesynct werd (de share is niet gemount);
- in één ronde meer dan een kwart van de bestanden (en minstens 50) zou verdwijnen.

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
