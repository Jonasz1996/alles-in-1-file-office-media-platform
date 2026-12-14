# Installatie

Er zijn twee manieren. Beide starten het platform op poort 80; bij het eerste bezoek maak je het
beheerdersaccount aan en zet je tweestapsverificatie aan (verplicht: houd een authenticator-app
zoals Aegis of Google Authenticator bij de hand). Doe dat **voordat** je de poort in je router
openzet.

## Wat je nodig hebt

- Debian 12/13 of Ubuntu 22.04+ (een VM, een server, of een unprivileged Proxmox-LXC met
  *nesting* en *keyctl* aan)
- Aanbevolen 4 cores en 8–16 GB RAM (office en media gebruiken het meest)
- Schijfruimte voor je bestanden; de data staat in `/tank/platform` als `/tank` gekoppeld is,
  anders in `/opt/platform/data/platform`

## Volledige installatie (aanbevolen)

Als root, in de console van de machine:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
```

Het script installeert Docker, bouwt het platform uit de broncode en start het, met OnlyOffice
(office) en de mediaworker (ffmpeg) ernaast. Het zet ook de **zelfupdate** klaar (zie
[Bijwerken](updating.md)). Instellingen staan in `/opt/platform/.env`; het script opnieuw
draaien werkt het platform bij en houdt instellingen en data.

Opties, vóór `bash` (bv. `curl … | PORT=8080 bash`):

| Variabele | Betekenis |
|---|---|
| `PORT`, `HTTPS_PORT` | poorten op de host (standaard 80 en 443) |
| `OFFICE=uit` | geen OnlyOffice |
| `ANALYSE=uit`, `BEELD=uit` | geen gezichten / geen zoeken op beeld (geen model ophalen) |
| `PLAATSEN=uit` | geen plaatsnamen bij foto's |
| `ZELFUPDATE=uit` | geen zelfupdate met één klik |

## Snelle start (Docker Compose, kant-en-klaar image)

Om te proberen, of als je alleen de kern (bestanden, plugins) wil uit een image op GHCR:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/quickstart.sh | bash
```

Of met de hand, met [`deploy/compose.yaml`](https://github.com/Jonasz1996/alles-in-1-file-office-media-platform/blob/main/deploy/compose.yaml):

```bash
mkdir platform && cd platform
curl -fsSLO https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/compose.yaml
docker compose up -d
```

Een vaste versie: `PLATFORM_IMAGE=ghcr.io/<owner>/<repo>:v1.2.3` in `.env`. Bijwerken:
`docker compose pull && docker compose up -d`.

## Cluster

Drie nodes met PostgreSQL (Patroni), SeaweedFS en een zwevend IP beheert
[ClusterForge](https://github.com/Jonasz1996/ClusterForge) (template *media-platform*). Daar werk
je bij via ClusterForge, niet vanuit het platform: zie [Bijwerken](updating.md#met-clusterforge).
