# infra

English · [Nederlands](README.nl.md)

Phase 1: three unprivileged LXC containers on Proxmox, each with Docker Compose, rolled out with
Ansible. Everything is reachable from outside via the web interface over HTTPS; there is no VPN.

This is the design for later. For now the platform first runs standalone on one node, without
Traefik, PostgreSQL and SeaweedFS: see [single/README.md](single/README.md). When moving to the
cluster, the role `platform` will also use the single platform image.

## What runs on each node

Every node runs the same (`ansible/roles/platform/templates/compose.yaml.j2`):

| Service | Role | Failover |
|--------|-----|----------|
| etcd | decides who the database primary is | majority of 3 |
| PostgreSQL 17 + Patroni | 1 primary, 2 standbys, synchronous | automatic, 0 lost commits |
| SeaweedFS master, volume, filer + S3 | files, 2 copies on different nodes | keeps working with 2 of 3 nodes |
| Traefik | HTTPS, Let's Encrypt, HTTP/3, security headers, rate limiting | on every node |
| keepalived (on the container itself) | holds the VIP | the VIP moves within seconds |
| platform-api and platform-web | the platform itself, with admin at `/beheer` | Traefik skips failed nodes |

We only reuse what we cannot do better ourselves; admin and monitoring are in the platform's own
web app (see `docs/fase-0/beslissingen.md`, B14, development repo).

## 1. Proxmox (via the web interface)

One container per Proxmox host, **Create CT**:

- Template: Debian 13 (or 12) or Ubuntu 24.04, **Unprivileged container checked**
- Cores 4, Memory 16384 MB, **Swap 0**
- Root disk 64 GB on your ZFS storage
- Network: fixed IP, all three in the same subnet; keep one extra free IP aside for the VIP
- After creating it:
  - **Options → Features:** `nesting` and `keyctl` on (needed for Docker)
  - **Resources → Add → Mount Point:** 700 GB on your ZFS storage, path `/tank`, *Backup* off,
    *Skip replication* on (the platform replicates itself)
  - **Options → Start at boot:** on
- In the container (Console, as root): `apt update && apt install -y sudo openssh-server python3`, then `adduser beheer`, `usermod -aG sudo beheer` and put your public SSH key in `/home/beheer/.ssh/authorized_keys`.

Proxmox 8.1 or newer is needed, so Docker can use its fast storage driver (overlay2) on ZFS.

**Firewall** (Datacenter → Firewall on, and per container → Firewall):

| Direction | Source | Port | Why |
|----------|------|-------|--------|
| IN accept | anywhere | TCP 80, TCP 443, UDP 443 | the platform |
| IN accept | subnet of the nodes | all | replication between them |
| IN accept | your admin PC or LAN | TCP 22 | Ansible |
| IN accept | subnet of the nodes | VRRP (protocol 112) | keepalived |
| Input policy | | DROP | |

**Router:** forward only TCP 80, TCP 443 and UDP 443 to the VIP. **DNS:** an A record
`app.<domain>` pointing to your public IP.

**Snapshots** (every hour, keep 24 hours, 7 days, 4 weeks): in the shell of every Proxmox host,
with the dataset of the mount point (`zfs list | grep subvol-<CT-ID>`):

```bash
apt install sanoid
cat >> /etc/sanoid/sanoid.conf <<'SAN'
[rpool/data/subvol-101-disk-1]
    use_template = platform

[template_platform]
    hourly = 24
    daily = 7
    weekly = 4
    monthly = 0
    autosnap = yes
    autoprune = yes
SAN
systemctl enable --now sanoid.timer
```

## 2. Settings

```bash
cd infra/ansible
cp inventory/hosts.example.yml inventory/hosts.yml   # IPs of the 3 containers
$EDITOR group_vars/all.yml                            # VIP, subnet, domain, email

# generate and encrypt the secrets
for k in postgres_superuser_password postgres_replication_password postgres_rewind_password \
         seaweedfs_s3_access_key seaweedfs_s3_secret_key keepalived_auth_pass platform_admin_token; do
  echo "$k: $(openssl rand -hex 24)"
done > group_vars/all.local.yml
ansible-vault encrypt group_vars/all.local.yml
```

## 3. Rolling out

```bash
pip install ansible
ansible-galaxy collection install -r requirements.yml
ansible-playbook site.yml -e @group_vars/all.local.yml --ask-vault-pass
```

The first time every node builds the images; after that everything runs. Open
`https://app.<domain>/beheer` and sign in with `platform_admin_token`
(`ansible-vault view group_vars/all.local.yml`). As long as `acme_staging: true` is set, the
browser warns about the certificate; set it to `false` and run the playbook again once everything
works.

## The platform in a ClusterForge cluster

When the platform runs in a ClusterForge cluster (template media-platform), updating and rolling
back use two commands of their own in ClusterForge:
[cluster/platform-bijwerken.sh](cluster/platform-bijwerken.sh) (update) and
[cluster/platform-terug.sh](cluster/platform-terug.sh) (roll back). How to set them up and use
them, and what you never do: `docs/runbooks/cluster.md` (development repo). Never run
`install.sh` on a cluster node. The test with simulated nodes:
`bash infra/cluster/tests/test_cluster_scripts.sh`.

## Checking locally

```bash
yamllint -s .
cd infra/ansible && ansible-lint site.yml
ansible-playbook -i inventory/hosts.example.yml tests/render.yml -e render_dir=/tmp/render
docker compose -f /tmp/render/node1/compose.yaml config -q
```

Redis and a separate search engine are not needed (decision B17). Search runs on PostgreSQL with
its own index (`fts_node`, migration 0014, since 0.8.2). Live updates (SSE) and the WebDAV folder
ETags reach every node through PostgreSQL `LISTEN/NOTIFY` (`api/app/livebridge.py`, on by
default with PostgreSQL, `PLATFORM_LIVE_CLUSTER=false` turns it off): an upload on node 1 shows
up live for someone connected through node 2.

Not yet in this step (phase 1 part 2): offsite backups (pgBackRest and restic), alerts by email or
push, and the failover test itself.
