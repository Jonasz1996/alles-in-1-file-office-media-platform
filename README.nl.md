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

Gemeten op verse installaties (Debian 13 LXC, december 2026): in rust gebruikt het platform zonder
optionele onderdelen ongeveer **400 MB RAM** en **2,5 GB schijf**, plus je bestanden.

| | Zonder optionele onderdelen | | Met alles | |
|---|---|---|---|---|
| | **Minimum** | **Aanbevolen** | **Minimum** | **Aanbevolen** |
| CPU (amd64) | 2 cores | 4 cores | 2 cores | 4 cores |
| RAM | 1 GB | 4 GB | 4 GB | 8 GB |
| Schijf | 10 GB + je bestanden | 20 GB + je bestanden | 30 GB + je bestanden | 50 GB + je bestanden |

- *Zonder optionele onderdelen*: bestanden, foto's, agenda, media met direct afspelen, de plugins.
  Dat start de installatie met één regel.
- *Met alles*: ook office (OnlyOffice Docs), de mediaworker (omzetten) en gezichten / zoeken op
  beeld (de volledige installatie, zie [installatie](docs/install.nl.md)).
- De volledige installatie bouwt het platform uit de broncode: houd bij de eerste keer **2 GB RAM
  vrij**.
- Cluster (3 nodes): per node ongeveer hetzelfde, plus 150-250 MB voor PostgreSQL/Patroni.
- Lokale AI (assistent): het model bepaalt het, bv. qwen3:0.6b ≈ 0,5 GB, 8B-modellen ≈ 5-6 GB RAM/VRAM.

| Software | |
|---|---|
| Linux | Docker 24+ met Compose v2 (het installatiescript biedt aan het te installeren); Debian 12/13 of Ubuntu 22.04+ aanbevolen |
| Windows | Windows 10/11 met Docker Desktop (WSL 2); Windows zelf heeft ook RAM nodig: minimum 4 GB, aanbevolen 8 GB |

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
