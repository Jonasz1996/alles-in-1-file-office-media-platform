# Virusscan (plugin `virusscan`)

Kijkt nieuwe bestanden op de achtergrond na met ClamAV. Standaard **uit**.

## Hoe het werkt

- Een lus (`app/virusscan.py`, alleen als de plugin aan staat, één node tegelijk via
  `app.singleton`) neemt elke 30 s de volgende blobs op volgorde van `created_at` en stuurt de
  inhoud via het INSTREAM-protocol naar clamd. Niets zit in het uploadpad.
- Dezelfde inhoud (blob) wordt maar één keer gescand. De cursor en tellingen staan in de setting
  `virusscan`; geen migratie.
- Gevonden: elk bestand met die inhoud gaat naar de prullenbak van de eigenaar (optie
  "Besmet naar de prullenbak", standaard aan) en de eigenaar en alle beheerders krijgen een
  melding (soort `virus`). Terugzetten kan vanuit de prullenbak.
- clamd onbereikbaar: de cursor blijft staan, niets wordt overgeslagen. Weigert clamd één
  bestand (bv. te groot voor zijn StreamMaxLength), dan wordt dat geteld en overgeslagen.
- Groter dan "Grootste bestand (MB)" (standaard 100): niet gescand, geteld als `too_big`.
- Eerste keer aan: alleen nieuwe bestanden, tenzij "Ook bestaande bestanden" aan staat.
- Stand voor beheerders: `GET /api/v1/admin/virusscan`.

## ClamAV

- Single node: `VIRUSSCAN=aan` in `/opt/platform/.env`, dan het update-commando. install.sh
  neemt `infra/single/compose.virusscan.yaml` mee (image `clamav/clamav-debian:1.4`, amd64 en arm64, 1,5 GB
  geheugengrens, definities in volume `clamav-db`, poort 3310 alleen intern). Daarna de plugin
  aanzetten in Beheer → Plugins.
- Cluster (ClusterForge): clamav-daemon 1.4 per node via apt, met `MemoryMax=1536M` in de
  systemd-unit, luisterend op een TCP-poort die de app bereikt; zet dan de optie "ClamAV-adres"
  op dat adres (bv. `127.0.0.1` of het node-IP). Dat regelt de thread "Clustertemplate stabiel
  maken".
- clamd gebruikt ±1 GB geheugen voor de definities.
