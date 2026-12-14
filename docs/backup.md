# Backup

All data is in **one folder**: `DATA_ROOT` (`/tank/platform`, or `/opt/platform/data/platform`
without `/tank`; in the quick start the Docker volume `platform-data`). It holds the database
(`platform.db`), your files and the settings the platform keeps itself.

## What to back up

| What | Where | How |
|---|---|---|
| Data and database | `DATA_ROOT` | a filesystem snapshot (ZFS/LVM/Proxmox) or a copy, e.g. with rsync or restic |
| Server settings | `/opt/platform/.env` | copy it along; it holds keys and passwords |
| Face keys (optional) | `/opt/platform/sleutels/gezichten` | only if you use faces; deliberately outside `DATA_ROOT` |

A snapshot of `DATA_ROOT` is a valid backup: the database survives a snapshot like a power cut.
Keep at least one copy on **another machine** (3-2-1 rule).

## Automatic safety copies

- Before every update the install script copies the database to `DATA_ROOT/backup`.
- One-click self-update also copies `platform.db`, `.env` and the current version to
  `DATA_ROOT/backup/zelfupdate-<time>/` (the last 3 are kept) and restores them itself when the
  update fails.

These are a safety net for updates, **not** a backup: they are on the same disk.

## Restore

1. Stop the platform: `cd /opt/platform/src/infra/single && docker compose --env-file /opt/platform/.env stop platform`.
2. Put `DATA_ROOT` (and `.env`) back from your backup.
3. Run the install script again; it starts the version that is in `/opt/platform/src`.

In a cluster, ClusterForge makes database dumps (*Databases → platform → Dumps*) and restores them.
