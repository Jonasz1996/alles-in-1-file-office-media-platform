# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/). The release workflow takes the notes of a version
from this file (`tools/release/notes.py`), so every tag `vX.Y.Z` needs a `## [X.Y.Z]` section.

## [Unreleased]

### Added
- **About & updates** (plugin `updates`): version, commit and build date; new releases from a
  configurable GitHub source with their notes; one-click self-update with backup, health check
  and automatic rollback for installations without ClusterForge; exact ClusterForge steps when
  managed by ClusterForge; documentation link and an optional, modest "Buy me a coffee" link.
- Default language per installation (*Admin → Overview → Branding* or `PLATFORM_DEFAULT_LOCALE`);
  English when no language is known.
- Quick start with Docker Compose and a prebuilt image on GHCR (`deploy/`), release workflow,
  documentation site in English and Dutch (`docs-site/`), `SECURITY.md`, issue templates.
- Plugin system: almost every feature beyond files and office is a plugin that can be switched
  off (calendar, sport, live TV, YouTube, downloads, upscaling, subtitles, NAS protocols, insights,
  notifications, weather, navigation, assistant, cameras, chat and calls, and more).

### Changed
- No defaults from the developer's own network: the Ollama address, the ntfy address and the
  default weather location are empty until set under *Admin → Plugins* (weather falls back to
  Brussels).

Versions before 0.9 are summarised; the full history is in the git log and in `docs/`.

## [0.8.3] - 2026-11-24

### Added
- Account recovery with a reset code and `app.cli reset-account`, and fixes.

## [0.8.2] - 2026-11-24

### Added
- Cluster on PostgreSQL (Patroni) and SeaweedFS with faces and search by image; trusted reverse
  proxies (`PLATFORM_TRUSTED_PROXIES`).

## [0.8.1] - 2026-11-23

### Added
- Faces and search by image (the `analyse` container), on by default; models downloaded once.

## [0.8.0] - 2026-11-16

### Added
- Full-text search with OCR, EXIF/GPS, map with place names, duplicates; database safety copy
  before every update.

## [0.7.1] - 2026-11-03

### Added
- Sharing improvements, photos and media fixes.

## [0.7.0] - 2026-11-03

### Added
- Media: films, series and music with streaming, previews and the sandboxed media worker.

## [0.6.0] - 2026-11-02

### Added
- Office: editing documents in the browser with OnlyOffice Docs.

## [0.5.0] - 2026-10-28

### Added
- Files: folders, upload, sharing with people and links, versions, trash, WebDAV.

[Unreleased]: https://github.com/Jonasz1996/alles-in-1-file-office-media-platform/compare/v0.8.3...HEAD
