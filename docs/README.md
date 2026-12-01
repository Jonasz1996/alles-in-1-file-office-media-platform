# Documentatie

Alles wat er over het platform geschreven is, per onderwerp. Het plan zelf staat in
[stappenplan.md](stappenplan.md), de werklijst in [../BACKLOG.md](../BACKLOG.md).

## Installeren en bijwerken

| Waar | Wat |
|------|-----|
| [infra/single/README.md](../infra/single/README.md) | Eén Proxmox-LXC, vanuit de console (`install.sh`), bijwerken en terugzetten |
| [runbooks/cluster.md](runbooks/cluster.md) | Het platform in het ClusterForge-cluster bijwerken en terugzetten |
| [fase-11/clusterforge.md](fase-11/clusterforge.md) | Fase 11 (mediabeheer, apps) in het cluster |
| [runbooks/replicatie.md](runbooks/replicatie.md) | Kopieën per bibliotheek in SeaweedFS |
| [runbooks/failover-test.md](runbooks/failover-test.md) | Failover-test van het cluster |
| [fase-0/hardware-en-capaciteit.md](fase-0/hardware-en-capaciteit.md) | Nodes, opslag en netwerk |
| [fase-0/beslissingen.md](fase-0/beslissingen.md) | De keuzes van het begin (LXC, geen VPN, ...) |

## Wat het platform doet (handleidingen)

| Onderwerp | Document |
|-----------|----------|
| **Aan de slag** (voor gezinsleden: inloggen, apps, foto's, delen, agenda) | [aan-de-slag.md](aan-de-slag.md) |
| **Handleiding voor de beheerder** (accounts, inlogproblemen, opslag, beveiliging, back-up) | [beheer.md](beheer.md) |
| Foto's indexeren, thumbnails, direct laden | [fotos-indexeren.md](fotos-indexeren.md) |
| Live tv (IPTV) | [iptv.md](iptv.md) |
| Sport (vervangt Endurain) | [sport.md](sport.md) |
| Nextcloud-apps, WebDAV en TrueNAS | [fase-7/nextcloud-en-truenas.md](fase-7/nextcloud-en-truenas.md) |
| AI-upscaling op de RTX 3060 Ti | [fase-11/ai-upscaling.md](fase-11/ai-upscaling.md), [infra/upscaler](../infra/upscaler/README.md) |
| Automatische ondertitels (Whisper) | [whisper.md](whisper.md), [infra/ondertitelaar](../infra/ondertitelaar/README.md) |
| Agenda en contacten (CalDAV/CardDAV) | [agenda-contacten.md](agenda-contacten.md) |
| Passkeys (inloggen zonder wachtwoord) | [passkeys.md](passkeys.md) |
| Client-apps (Android, desktop, webOS) | [apps/](../apps/) |
| **De API voor scripts** (inloggen met een token, curl-voorbeelden, WebDAV) | [api.md](api.md) |

## Runbooks (als er iets misgaat)

| Onderdeel | Runbook |
|-----------|---------|
| Media en streaming | [runbooks/media.md](runbooks/media.md) |
| Office (OnlyOffice/Collabora) | [runbooks/office.md](runbooks/office.md) |
| Zoeken en foto's | [runbooks/zoeken.md](runbooks/zoeken.md) |
| Gezichten | [runbooks/gezichten.md](runbooks/gezichten.md) |
| De container analyse (gezichten, zoeken op beeld) | [runbooks/analyse.md](runbooks/analyse.md) |
| Cluster bijwerken en terugzetten | [runbooks/cluster.md](runbooks/cluster.md) |
| Replicatie | [runbooks/replicatie.md](runbooks/replicatie.md) |

## Ontwerp per fase

| Fase | Inhoud |
|------|--------|
| [fase 0](fase-0/beslissingen.md) | Beslissingen, hardware |
| [fase 2](fase-2/README.md) | Kern-API: accounts, bestanden, delen, versies |
| [fase 3](fase-3/README.md) | Web-app (bouwontwerp, prestaties, toetsenbord) |
| [fase 4](fase-4/README.md) | Office |
| [fase 5](fase-5/README.md) | Media en streaming |
| [fase 6](fase-6/README.md) | Zoeken, foto's, gezichten, zoeken op beeld |
| [fase 7](fase-7/nextcloud-en-truenas.md) | Nextcloud-clients en WebDAV |
| [fase 11](fase-11/clusterforge.md) | Mediabeheer zoals Plex/*arr, AI-upscaling, apps |

Documenten die nog in een open PR zitten (Tools-tab, Torrents, belastingstest, ...), komen hier
bij zodra die PR gemerged is.
