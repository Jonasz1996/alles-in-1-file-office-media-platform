<div align="center">

# All-in-one Platform

Self-hosted files, office and media in one platform, with photos, calendar, tools and more as plugins.

**[Documentation](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/)** · [💬 Questions & ideas](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Buy me a coffee](BMC_LINK)

</div>

## Install

Linux (as root, or a user with sudo):

```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex
```

Run the same command again to update. Then open the address it shows, create the admin account
with the one-time setup code the installer prints (also in `docker compose logs platform`) and
turn on two-factor authentication. Other ways (full install with office and the media
worker, cluster): [installation](docs/install.md).

## Requirements

| | Minimum | Recommended |
|---|---|---|
| CPU | 2 cores, amd64 (x86-64) | 4 cores |
| RAM | 4 GB | 8 GB (16 GB with office and media) |
| Disk | 20 GB free | 100 GB or more, for your files |
| Software (Linux) | Docker 24+ with Compose v2 (the installer offers to install it) | Debian 12/13 or Ubuntu 22.04+ |
| Software (Windows) | Windows 10/11 with Docker Desktop (WSL 2) | Windows 11 |

![A short tour with demo data](docs/assets/demo.gif)

## Features

- **Files** — folders, sharing with people and links, versions, trash, tags, full-text search
  (also OCR), WebDAV and the Nextcloud apps.
- **Office** — documents, spreadsheets and presentations in the browser (OnlyOffice).
- **Photos** — timeline, albums, map, memories, faces and search by image, all on your own server.
- **Media** — films, series, music and live TV with profiles, parental lock, subtitles and AI upscaling.
- **Plugins** — everything beyond the core can be switched on or off in *Admin → Plugins*; off
  means no code loaded and no background work.
- **Apps** — Android, Windows, Linux, macOS and LG webOS; iPhone as a PWA.
- **One-click updates** with automatic backup and rollback (*Admin → About & updates*).
- **Single server or cluster** — one machine with Docker, or three nodes with PostgreSQL,
  SeaweedFS and a floating IP under [ClusterForge](https://github.com/Jonasz1996/ClusterForge).
- **English and Dutch**, per user, with a default per installation.
- **Private by design** — no telemetry, no account with us ([Privacy](docs/privacy.md)).

| | |
|---|---|
| ![Plugins](docs/assets/screenshots/plugins-en.png) | ![About & updates](docs/assets/screenshots/updates-en.png) |
| ![Photos](docs/assets/screenshots/photos-en.png) | ![Admin](docs/assets/screenshots/admin-en.png) |

More: [installation](docs/install.md), [configuration](docs/configuration.md),
[backup](docs/backup.md), [updating](docs/updating.md), [security](docs/security.md),
[FAQ](docs/faq.md) · [Changelog](CHANGELOG.md) · [Nederlands](README.nl.md)

## Project layout

| Folder | Contents |
|---|---|
| `api/` | Core API (Python 3.12, FastAPI) |
| `web/` | Web app (React, TypeScript, Vite) |
| `apps/` | Android, desktop (Windows/Linux/macOS) and LG webOS apps |
| `infra/` | Single-server installer, cluster scripts, helper containers |
| `deploy/` | Docker Compose quick start |
| `docs/` | Documentation site (`<page>.md` English, `<page>.nl.md` Dutch, built with `mkdocs.yml`) and the internal design notes and runbooks (Dutch, not part of the site) |

## Contributing

Bug reports and ideas are welcome through the issue templates; see [CONTRIBUTING.md](CONTRIBUTING.md).
Security problems: please report them privately, see [SECURITY.md](SECURITY.md).

## Licence

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may use, change and
share the platform freely. If you offer a changed version to others over a network, you must
also offer them its source code.

## About this project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
