# Back-up

Alle data staat in **één map**: `DATA_ROOT` (`/tank/platform`, of `/opt/platform/data/platform`
zonder `/tank`; bij de snelle start het Docker-volume `platform-data`). Daarin staan de database
(`platform.db`), je bestanden en de instellingen die het platform zelf bijhoudt.

## Wat je bewaart

| Wat | Waar | Hoe |
|---|---|---|
| Data en database | `DATA_ROOT` | een snapshot (ZFS/LVM/Proxmox) of een kopie, bv. met rsync of restic |
| Serverinstellingen | `/opt/platform/.env` | mee kopiëren; er staan sleutels en wachtwoorden in |
| Sleutels van gezichten (optioneel) | `/opt/platform/sleutels/gezichten` | alleen als je gezichten gebruikt; bewust buiten `DATA_ROOT` |

Een snapshot van `DATA_ROOT` is een geldige back-up: de database overleeft een snapshot zoals een
stroomstoring. Bewaar minstens één kopie op **een andere machine** (regel 3-2-1).

## Automatische vangnetten

- Vóór elke update kopieert het installatiescript de database naar `DATA_ROOT/backup`.
- De zelfupdate met één klik kopieert ook `platform.db`, `.env` en de huidige versie naar
  `DATA_ROOT/backup/zelfupdate-<tijd>/` (de laatste 3 blijven) en zet ze zelf terug als de update
  mislukt.

Dat is een vangnet voor updates, **geen** back-up: het staat op dezelfde schijf.

## Terugzetten

1. Stop het platform: `cd /opt/platform/src/infra/single && docker compose --env-file /opt/platform/.env stop platform`.
2. Zet `DATA_ROOT` (en `.env`) terug uit je back-up.
3. Draai het installatiescript opnieuw; het start de versie die in `/opt/platform/src` staat.

In een cluster maakt ClusterForge dumps van de database (*Databases → platform → Dumps*) en zet
ze terug.
