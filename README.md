<p align="center">
  <img src="docs/assets/logo.svg" alt="Media platform" width="96">
</p>

<h1 align="center">Media platform</h1>

<p align="center">
  <b>A fast self-hosted cloud for your files, photos, films and music, with plugins for your home, studio and more.</b><br>
  English · <a href="README.nl.md">Nederlands</a>
</p>

<p align="center">
  <a href="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/releases"><img src="https://img.shields.io/github/v/release/jbogaert-labs/alles-in-1-file-office-media-platform?include_prereleases" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jbogaert-labs/alles-in-1-file-office-media-platform" alt="License"></a>
  <!-- Activated after the security test round:
  <a href="https://scorecard.dev/viewer/?uri=github.com/jbogaert-labs/alles-in-1-file-office-media-platform"><img src="https://api.scorecard.dev/projects/github.com/jbogaert-labs/alles-in-1-file-office-media-platform/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/actions/workflows/codeql.yml"><img src="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://www.bestpractices.dev/projects/PROJECT_ID"><img src="https://www.bestpractices.dev/projects/PROJECT_ID/badge" alt="OpenSSF Best Practices"></a>
  -->
</p>

<p align="center">
  <a href="https://docs.jbogaert.be/alles-in-1-file-office-media-platform/"><b>📖 Documentation</b></a> ·
  <a href="https://github.com/orgs/jbogaert-labs/discussions">💬 Questions &amp; ideas</a> ·
  <a href="https://github.com/sponsors/Jonasz1996">💖 Sponsor</a> ·
  <a href="https://buymeacoffee.com/jbogaertlabs">☕ Buy me a coffee</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" alt="Media platform dashboard" width="900">
</p>

<details>
<summary>More screenshots</summary>

| | |
|---|---|
| ![Files](docs/assets/screenshots/files.png) | ![Photos](docs/assets/screenshots/photos.png) |
| ![Films](docs/assets/screenshots/films.png) | ![Home](docs/assets/screenshots/home.png) |

</details>

> [!WARNING]
> **Early stage.** The core (files, photos, media) runs my own household every day. Many plugins are still **experimental**: they are marked as such in the app and may change or disappear. Keep a backup of your files and expect breaking changes before v1.0.

## Key features

- **Files** with sharing, versions, full-text search, WebDAV and the Nextcloud apps, and storage per library (built-in storage or a NAS folder).
- **Photos, films and music** with fast browsing, streaming and optional GPU upscaling.
- **Built for speed**: it was made to replace a slow Nextcloud setup, and performance stays the first priority.
- **Plugins** for *Home* (vehicles, plants, inventory, maintenance), *Studio*, weather, calendar and more, each one optional.
- **Notification centre** for all your self-hosted apps (ntfy-compatible), with priorities 1-5.
- **Apps** for Android (phone, TV, Android Auto), desktop and webOS, plus an installable web app.
- **Virus scan** of uploads (ClamAV, optional) and local login with MFA, SSO (OIDC) as an optional extra.
- English and Dutch interface, built-in **About & updates**.

## Quick start

**Linux** (Debian, Ubuntu, Proxmox LXC, … with or without Docker installed):
```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

**Windows** (PowerShell, Docker Desktop):
```powershell
irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex
```

The script checks your system, offers to install Docker, creates a `.env` with random secrets and starts Media platform.
Running the same command again updates it; your `.env` is never overwritten.
Then open the URL it prints and create the first admin account with the one-time setup code it shows.

## Requirements

| | Without optional parts | | With everything | |
|---|---|---|---|---|
| | **Minimum** | **Recommended** | **Minimum** | **Recommended** |
| CPU (amd64) | 2 cores | 4 cores | 2 cores | 4 cores |
| RAM | 1 GB | 4 GB | 4 GB | 8 GB |
| Disk | 10 GB + your files | 20 GB + your files | 30 GB + your files | 50 GB + your files |
| Software | Docker 24+ with Compose v2 | | | |
| GPU | not needed | | | optional, for upscaling and transcoding |

*Without optional parts* is what the one-line install starts (files, photos, calendar, media with direct play, the plugins).
*With everything* adds office, the media worker (transcoding) and faces / search by image.
Measured on fresh installs; details in [Installation](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install/).

## Other ways to install

- **Docker Compose by hand**: download [`deploy/compose.yaml`](deploy/compose.yaml), set `JWT_SECRET` to a random value in a `.env` next to it, `docker compose up -d`. See [Installation](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install/).
- **High availability with ClusterForge**: install the platform as an app on a 3-node ClusterForge cluster (database failover, shared VIP, backups before every update). See [ClusterForge](https://github.com/jbogaert-labs/clusterforge).

## Documentation

[Installation](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install/) ·
[Configuration](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/configuration/) ·
[Backup](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/backup/) ·
[Updating](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/updating/) ·
[Security](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/security/) ·
[FAQ](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/faq/)

## Security

Found a vulnerability? Please **do not** open a public issue. Report it privately as described in [SECURITY.md](SECURITY.md).

## Support the project

Media platform is free. If it helps you, you can [💖 sponsor me on GitHub](https://github.com/sponsors/Jonasz1996) or [☕ buy me a coffee](https://buymeacoffee.com/jbogaertlabs). It keeps the updates coming.

## About this project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
The code is largely "vibe-coded" with Claude: I design, test and run it, the AI writes most of the code. Review it like you would any young project before trusting it with important data.

## License

[GNU AGPL-3.0](LICENSE). You may use, change and share it; if you offer a modified version as a service, you must share your changes too.
