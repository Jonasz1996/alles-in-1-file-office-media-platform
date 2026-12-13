<div align="center">

# All-in-one Platform

**Self-hosted files, office and media in one platform** — the role of Nextcloud, OnlyOffice and
Plex together, with photos, calendar, tools and more as plugins.

[Documentation](docs-site/docs/index.md) · [Install](docs-site/docs/install.md) ·
[Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Nederlands](README.nl.md)

![A short tour with demo data](docs-site/docs/assets/demo.gif)

</div>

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
- **Private by design** — no telemetry, no account with us ([Privacy](docs-site/docs/privacy.md)).

| | |
|---|---|
| ![Plugins](docs-site/docs/assets/screenshots/plugins-en.png) | ![About & updates](docs-site/docs/assets/screenshots/updates-en.png) |
| ![Photos](docs-site/docs/assets/screenshots/photos-en.png) | ![Admin](docs-site/docs/assets/screenshots/admin-en.png) |

## Quick start

On Debian or Ubuntu, as root:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
```

Open `http://<server-ip>`, create the admin account and turn on two-factor authentication.
Just want to try the core from a prebuilt image? Use [`deploy/compose.yaml`](deploy/compose.yaml):

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/quickstart.sh | bash
```

More: [installation](docs-site/docs/install.md), [configuration](docs-site/docs/configuration.md),
[backup](docs-site/docs/backup.md), [updating](docs-site/docs/updating.md), [FAQ](docs-site/docs/faq.md).

## Project layout

| Folder | Contents |
|---|---|
| `api/` | Core API (Python 3.12, FastAPI) |
| `web/` | Web app (React, TypeScript, Vite) |
| `apps/` | Android, desktop (Windows/Linux/macOS) and LG webOS apps |
| `infra/` | Single-server installer, cluster scripts, helper containers |
| `deploy/` | Docker Compose quick start |
| `docs-site/` | Documentation site (English and Dutch) |
| `docs/` | Design notes and runbooks (Dutch) |

## Contributing

Bug reports and ideas are welcome through the issue templates; see [CONTRIBUTING.md](CONTRIBUTING.md).
Security problems: please report them privately, see [SECURITY.md](SECURITY.md).

## Licence

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may use, change and
share the platform freely. If you offer a changed version to others over a network, you must
also offer them its source code.
