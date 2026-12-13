<div align="center">

# Alles-in-één platform

**Self-hosted bestanden, office en media in één platform**: de rol van Nextcloud, OnlyOffice en
Plex samen, met foto's, agenda, tools en meer als plugins.

[Documentatie](docs-site/docs/index.nl.md) · [Installeren](docs-site/docs/install.nl.md) ·
[Wijzigingen](CHANGELOG.md) · [Beveiliging](SECURITY.md) · [English](README.md)

![Een korte rondleiding met demogegevens](docs-site/docs/assets/demo.gif)

</div>

## Wat het kan

- **Bestanden**: mappen, delen met mensen en links, versies, prullenbak, tags, zoeken in tekst
  (ook OCR), WebDAV en de Nextcloud-apps.
- **Office**: documenten, rekenbladen en presentaties in de browser (OnlyOffice).
- **Foto's**: tijdlijn, albums, kaart, herinneringen, gezichten en zoeken op beeld, op je eigen server.
- **Media**: films, series, muziek en live tv met profielen, kinderslot, ondertitels en AI-upscaling.
- **Plugins**: alles buiten de kern zet je aan of uit in *Beheer → Plugins*; uit = geen code
  geladen en geen achtergrondwerk.
- **Apps**: Android, Windows, Linux, macOS en LG webOS; iPhone als PWA.
- **Bijwerken met één klik**, met automatische back-up en terugrollen (*Beheer → Over & updates*).
- **Eén server of cluster**: één machine met Docker, of drie nodes met PostgreSQL, SeaweedFS en
  een zwevend IP onder [ClusterForge](https://github.com/Jonasz1996/ClusterForge).
- **Nederlands en Engels**, per gebruiker, met een standaard per installatie.
- **Privé**: geen telemetrie, geen account bij ons ([Privacy](docs-site/docs/privacy.nl.md)).

| | |
|---|---|
| ![Plugins](docs-site/docs/assets/screenshots/plugins-nl.png) | ![Over & updates](docs-site/docs/assets/screenshots/updates-nl.png) |
| ![Foto's](docs-site/docs/assets/screenshots/photos-nl.png) | ![Beheer](docs-site/docs/assets/screenshots/admin-nl.png) |

## Snelle start

Op Debian of Ubuntu, als root:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
```

Open `http://<ip-van-de-server>`, maak het beheerdersaccount aan en zet tweestapsverificatie aan.
Alleen de kern proberen uit een kant-en-klaar image? Gebruik [`deploy/compose.yaml`](deploy/compose.yaml):

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/quickstart.sh | bash
```

Meer: [installatie](docs-site/docs/install.nl.md), [configuratie](docs-site/docs/configuration.nl.md),
[back-up](docs-site/docs/backup.nl.md), [bijwerken](docs-site/docs/updating.nl.md),
[veelgestelde vragen](docs-site/docs/faq.nl.md). De oude README met de update-instructies tot 0.8
staat in [docs/archief](docs/archief/README-tot-0.8.md).

## Licentie

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). Je mag het platform vrij
gebruiken, aanpassen en delen. Bied je een aangepaste versie via een netwerk aan anderen aan,
dan moet je hen ook de broncode daarvan aanbieden.
