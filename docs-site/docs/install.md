# Installation

There are two ways. Both start the platform on port 80; on the first visit you create the admin
account and turn on two-factor authentication (required: keep an authenticator app such as Aegis
or Google Authenticator at hand). Do that **before** you open the port in your router.

## Requirements

- Debian 12/13 or Ubuntu 22.04+ (a VM, a bare-metal server, or an unprivileged Proxmox LXC with
  *nesting* and *keyctl* enabled)
- 4 CPU cores and 8–16 GB RAM recommended (office and media use the most)
- Disk space for your files; the data lives in `/tank/platform` if `/tank` is mounted,
  otherwise in `/opt/platform/data/platform`

## Full install (recommended)

As root, in the console of the machine:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/infra/single/install.sh | bash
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

## Quick start (Docker Compose, prebuilt image)

To try it out, or if you just want the core (files, plugins) from a prebuilt image on GHCR:

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/quickstart.sh | bash
```

Or by hand, with [`deploy/compose.yaml`](https://github.com/Jonasz1996/alles-in-1-file-office-media-platform/blob/main/deploy/compose.yaml):

```bash
mkdir platform && cd platform
curl -fsSLO https://raw.githubusercontent.com/Jonasz1996/alles-in-1-file-office-media-platform/main/deploy/compose.yaml
docker compose up -d
```

Pin a version with `PLATFORM_IMAGE=ghcr.io/<owner>/<repo>:v1.2.3` in `.env`. Update with
`docker compose pull && docker compose up -d`.

## Cluster

Three nodes with PostgreSQL (Patroni), SeaweedFS and a floating IP are managed by
[ClusterForge](https://github.com/Jonasz1996/ClusterForge) (template *media-platform*). There you
update through ClusterForge, not from the platform: see [Updating](updating.md#with-clusterforge).
