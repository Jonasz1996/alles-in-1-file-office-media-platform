<p align="center">
  <img src="docs/assets/logo.svg" alt="Media platform" width="96">
</p>

<h1 align="center">Media platform</h1>

<p align="center">
  <b>Een snelle self-hosted cloud voor je bestanden, foto's, films en muziek, met plugins voor je huis, studio en meer.</b><br>
  <a href="README.md">English</a> · Nederlands
</p>

<p align="center">
  <a href="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/releases"><img src="https://img.shields.io/github/v/release/jbogaert-labs/alles-in-1-file-office-media-platform?include_prereleases" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/jbogaert-labs/alles-in-1-file-office-media-platform" alt="License"></a>
  <!-- Aan na de securitytestronde:
  <a href="https://scorecard.dev/viewer/?uri=github.com/jbogaert-labs/alles-in-1-file-office-media-platform"><img src="https://api.scorecard.dev/projects/github.com/jbogaert-labs/alles-in-1-file-office-media-platform/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/actions/workflows/codeql.yml"><img src="https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://www.bestpractices.dev/projects/PROJECT_ID"><img src="https://www.bestpractices.dev/projects/PROJECT_ID/badge" alt="OpenSSF Best Practices"></a>
  -->
</p>

<p align="center">
  <a href="https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/"><b>📖 Documentatie</b></a> ·
  <a href="https://github.com/orgs/jbogaert-labs/discussions">💬 Vragen &amp; ideeën</a> ·
  <a href="https://github.com/sponsors/Jonasz1996">💖 Sponsor</a> ·
  <a href="https://buymeacoffee.com/jbogaertlabs">☕ Buy me a coffee</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" alt="Dashboard van Media platform" width="900">
</p>

<details>
<summary>Meer screenshots</summary>

| | |
|---|---|
| ![Bestanden](docs/assets/screenshots/files.png) | ![Foto's](docs/assets/screenshots/photos.png) |
| ![Films](docs/assets/screenshots/films.png) | ![Thuis](docs/assets/screenshots/home.png) |

</details>

> [!WARNING]
> **Vroege fase.** De kern (bestanden, foto's, media) draait elke dag bij mij thuis. Veel plugins zijn nog **experimenteel**: de app toont dat met het label *Experimental*, en ze kunnen nog veranderen of verdwijnen. Houd een back-up van je bestanden en verwacht wijzigingen die iets breken vóór v1.0.

## Belangrijkste functies

- **Bestanden** met delen, versies, zoeken in tekst, WebDAV en de Nextcloud-apps, en opslag per bibliotheek (ingebouwde opslag of een NAS-map).
- **Foto's, films en muziek** met snel bladeren, streamen en optioneel upscalen met de GPU.
- **Gemaakt voor snelheid**: het vervangt een trage Nextcloud-installatie, en snelheid blijft de eerste prioriteit.
- **Plugins** voor *Thuis* (voertuigen, planten, inventaris, onderhoud), *Studio*, weer, agenda en meer, elk optioneel.
- **Meldingscentrum** voor al je self-hosted apps (compatibel met ntfy), met prioriteiten 1-5.
- **Apps** voor Android (telefoon, tv, Android Auto), desktop en webOS, plus een installeerbare web-app.
- **Virusscan** van uploads (ClamAV, optioneel) en lokaal inloggen met MFA, SSO (OIDC) als optionele extra.
- Interface in het Nederlands en Engels, ingebouwd **Over & updates**.

## Snel starten

**Linux** (Debian, Ubuntu, Proxmox LXC, … met of zonder Docker):
```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

**Windows** (PowerShell, Docker Desktop):
```powershell
irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex
```

Het script controleert je systeem, biedt aan Docker te installeren, maakt een `.env` met willekeurige geheimen en start Media platform.
Hetzelfde commando opnieuw draaien werkt het bij; je `.env` wordt nooit overschreven.
Open daarna het adres dat het toont en maak het eerste beheerdersaccount aan met de eenmalige setup-code die het toont.

## Vereisten

| | Zonder optionele onderdelen | | Met alles | |
|---|---|---|---|---|
| | **Minimum** | **Aanbevolen** | **Minimum** | **Aanbevolen** |
| CPU (amd64) | 2 cores | 4 cores | 2 cores | 4 cores |
| RAM | 1 GB | 4 GB | 4 GB | 8 GB |
| Schijf | 10 GB + je bestanden | 20 GB + je bestanden | 30 GB + je bestanden | 50 GB + je bestanden |
| Software | Docker 24+ met Compose v2 | | | |
| GPU | niet nodig | | | optioneel, voor upscalen en omzetten |

*Zonder optionele onderdelen* is wat de installatie met één regel start (bestanden, foto's, agenda, media met direct afspelen, de plugins).
*Met alles* voegt office, de mediaworker (omzetten) en gezichten / zoeken op beeld toe.
Gemeten op verse installaties; details in [Installatie](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/install/).

## Andere manieren om te installeren

- **Docker Compose met de hand**: download [`deploy/compose.yaml`](deploy/compose.yaml), zet `JWT_SECRET` op een willekeurige waarde in een `.env` ernaast, `docker compose up -d`. Zie [Installatie](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/install/).
- **Hoge beschikbaarheid met ClusterForge**: installeer het platform als app op een ClusterForge-cluster met 3 nodes (failover van de database, gedeeld VIP, back-ups vóór elke update). Zie [ClusterForge](https://github.com/jbogaert-labs/clusterforge).

## Documentatie

[Installatie](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/install/) ·
[Configuratie](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/configuration/) ·
[Back-up](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/backup/) ·
[Bijwerken](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/updating/) ·
[Beveiliging](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/security/) ·
[FAQ](https://docs.jbogaert.be/alles-in-1-file-office-media-platform/nl/faq/)

## Beveiliging

Een kwetsbaarheid gevonden? Open **geen** publiek issue. Meld het privé zoals beschreven in [SECURITY.md](SECURITY.md).

## Het project steunen

Media platform is gratis. Heb je er iets aan, dan kun je me [💖 sponsoren op GitHub](https://github.com/sponsors/Jonasz1996) of [☕ een koffie kopen](https://buymeacoffee.com/jbogaertlabs). Zo blijven de updates komen.

## Over dit project

Built by a sysadmin as a homelab hobby, developed with the help of AI (Claude) and tested daily on a multi-node Proxmox cluster.
The code is largely "vibe-coded" with Claude: I design, test and run it, the AI writes most of the code. Review it like you would any young project before trusting it with important data.

*Gebouwd door een sysadmin als homelabhobby, ontwikkeld met hulp van AI (Claude) en dagelijks getest op een Proxmox-cluster met meerdere nodes. De code is grotendeels met Claude "gevibecodet": ik ontwerp, test en draai het, de AI schrijft de meeste code. Bekijk het zoals elk jong project voor je er belangrijke gegevens aan toevertrouwt.*

## Licentie

[GNU AGPL-3.0](LICENSE). Je mag het gebruiken, aanpassen en delen; bied je een aangepaste versie aan als dienst, dan deel je je wijzigingen ook.
