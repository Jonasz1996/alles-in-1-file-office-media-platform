# Installation

There are three ways: the one-line install, the full install and by hand. They start the platform
on port 80 (Windows: 8080); on the first visit you create the admin
account with the one-time **setup code** the installer prints at the end (it is also in the app
log: `docker compose logs platform`; `python -m app.cli setup-code` in the container shows it
again), and turn on two-factor authentication (required: keep an authenticator app such as Aegis
or Google Authenticator at hand). Do that **before** you open the port in your router.

## Requirements

| | Minimum | Recommended |
|---|---|---|
| CPU | 2 cores, amd64 (x86-64) | 4 cores |
| RAM | 4 GB | 8 GB (16 GB with office and media) |
| Disk | 20 GB free | 100 GB or more, for your files |
| Software (Linux) | Docker 24+ with Compose v2 (the installer offers to install it) | Debian 12/13 or Ubuntu 22.04+ |
| Software (Windows) | Windows 10/11 with Docker Desktop (WSL 2) | Windows 11 |

## One-line install (Linux and Windows)

Linux (amd64, as root or a user with sudo):

```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

Windows (PowerShell, with Docker Desktop):

```powershell
irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex
```

The script checks the machine against the requirements above, offers to install Docker (Linux:
the official get.docker.com script, `NONINTERACTIVE=1` agrees without asking; Windows: Docker
Desktop with winget), puts `compose.yaml` and a `.env` with random secrets in
`/opt/alles-in-1-file-office-media-platform` (Windows: `%USERPROFILE%\alles-in-1-file-office-media-platform`)
and starts the platform from the prebuilt image. An existing `.env` is never overwritten, so the
same command updates the platform. This gives the core (files, plugins); for office and the
media worker use the full install below.

For a full server, Debian 12/13 or Ubuntu 22.04+ (a VM, a bare-metal server, or an unprivileged
Proxmox LXC with *nesting* and *keyctl* enabled). Data of the full install lives in
`/tank/platform` if `/tank` is mounted, otherwise in `/opt/platform/data/platform`.

## Full install (recommended)

As root, in the console of the machine:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/jbogaert-labs/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
```

The script installs Docker, builds the platform from source and starts it with OnlyOffice (office)
and the media worker (ffmpeg) next to it. It also sets up **self-update** (see
[Updating](updating.md)). Settings are kept in `/opt/platform/.env`; running the script again
updates the platform and keeps settings and data.

Options, put before `bash` (e.g. `curl … | PORT=8080 bash`):

| Variable | Meaning |
|---|---|
| `PORT`, `HTTPS_PORT` | ports on the host (default 80 and 443) |
| `OFFICE=uit` | no OnlyOffice |
| `ANALYSE=uit`, `BEELD=uit` | no faces / no search by image (no model download) |
| `PLAATSEN=uit` | no place names for photos |
| `ZELFUPDATE=uit` | no one-click self-update |

## By hand (Docker Compose, prebuilt image)

With [`deploy/compose.yaml`](https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/blob/main/deploy/compose.yaml):

Or by hand, with [`deploy/compose.yaml`](https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/blob/main/deploy/compose.yaml):

```bash
mkdir platform && cd platform
curl -fsSLO https://raw.githubusercontent.com/jbogaert-labs/alles-in-1-file-office-media-platform/main/deploy/compose.yaml
docker compose up -d
```

Pin a version with `PLATFORM_IMAGE=ghcr.io/<owner>/<repo>:v1.2.3` in `.env`. Update with
`docker compose pull && docker compose up -d`.

## Cluster

Three nodes with PostgreSQL (Patroni), SeaweedFS and a floating IP are managed by
[ClusterForge](https://github.com/Jonasz1996/ClusterForge) (template *media-platform*). There you
update through ClusterForge, not from the platform: see [Updating](updating.md#with-clusterforge).
