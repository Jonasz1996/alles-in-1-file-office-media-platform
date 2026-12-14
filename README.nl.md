<div align="center">

# Alles-in-één platform

Self-hosted bestanden, office en media in één platform, met foto's, agenda, tools en meer als plugins.

**[Documentatie](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/)** · [💬 Vragen & ideeën](https://github.com/orgs/jbogaert-labs/discussions) · [☕ Trakteer me op een koffie](BMC_LINK)

</div>

## Installeren

Linux (als root, of een gebruiker met sudo):

```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex
```

Hetzelfde commando opnieuw draaien werkt het platform bij. Open daarna het adres dat het toont,
maak het beheerdersaccount aan met de eenmalige setup-code die de installatie toont (ook in
`docker compose logs platform`) en zet tweestapsverificatie aan. Andere manieren (volledige
installatie met office en de mediaworker, cluster): [installatie](docs/install.nl.md).

## Vereisten

| | Minimum | Aanbevolen |
|---|---|---|
| CPU | 2 cores, amd64 (x86-64) | 4 cores |
| RAM | 4 GB | 8 GB (16 GB met office en media) |
| Schijf | 20 GB vrij | 100 GB of meer, voor je bestanden |
| Software (Linux) | Docker 24+ met Compose v2 (het installatiescript biedt aan het te installeren) | Debian 12/13 of Ubuntu 22.04+ |
| Software (Windows) | Windows 10/11 met Docker Desktop (WSL 2) | Windows 11 |

![Een korte rondleiding met demogegevens](docs/assets/demo.gif)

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
- **Privé**: geen telemetrie, geen account bij ons ([Privacy](docs/privacy.nl.md)).

| | |
|---|---|
| ![Plugins](docs/assets/screenshots/plugins-nl.png) | ![Over & updates](docs/assets/screenshots/updates-nl.png) |
| ![Foto's](docs/assets/screenshots/photos-nl.png) | ![Beheer](docs/assets/screenshots/admin-nl.png) |

Meer: [installatie](docs/install.nl.md), [configuratie](docs/configuration.nl.md),
[back-up](docs/backup.nl.md), [bijwerken](docs/updating.nl.md), [beveiliging](docs/security.nl.md),
[vragen](docs/faq.nl.md) · [Wijzigingen](CHANGELOG.md) · [English](README.md)

## Licentie

[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). Je mag het platform vrij
gebruiken, aanpassen en delen. Bied je een aangepaste versie via een netwerk aan anderen aan,
dan moet je hen ook de broncode daarvan aanbieden.

## Over dit project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
(Gebouwd door een systeembeheerder als homelab-hobby, ontwikkeld met hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes.)
