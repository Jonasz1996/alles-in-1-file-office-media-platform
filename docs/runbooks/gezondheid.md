# Gezondheid en metrics (ClusterForge, Zabbix)

`/health` zegt alleen dat het proces draait. Voor een echte check zijn er twee routes, allebei
alleen met een token:

| Route | Antwoord |
|-------|----------|
| `GET /health/details` | JSON met `status` (`ok`, `degraded`, `down`), versie, node, modus en per onderdeel de stand. **200** bij ok en degraded, **503** bij down. |
| `GET /metrics` | Prometheus-tekst: `platform_up`, `platform_degraded`, `platform_database_up`, `platform_database_latency_seconds`, `platform_database_migration_current`, `platform_storage_writable`, `platform_storage_free_bytes`, `platform_storage_total_bytes`, `platform_media_worker_up`, `platform_users`, `platform_files`, `platform_blob_bytes`, `platform_info{version,node,mode}`, en de zware tools: `platform_tools_running` (naast de grenzen `platform_tools_slots_total` en `platform_tools_slots_per_user`; bijv. een melding als running een kwartier gelijk is aan slots_total), `platform_tools_runs_total{kind}` (pdf, convert, info, favicon, collage, animate, extract, pack, ocr), `platform_tools_seconds{kind}` (histogram van de duur; bijv. p95 met `histogram_quantile(0.95, rate(platform_tools_seconds_bucket[1h]))`), `platform_tools_refused_total`, `platform_tools_refused_by_kind_total{kind}` (429 "te druk") en `platform_tools_pdf_op_seconds{op}` (som en aantal per PDF-bewerking: gemiddelde met `rate(..._sum[1h]) / rate(..._count[1h])`), `platform_tools_errors_total{kind,code}` (mislukt: de foutcode van de werker, zoals `pdf_unreadable`, of `crash` en `timeout`; een stijgende `crash` is een melding waard), en vertalen: `platform_tools_translate_total{kind}` en `platform_tools_translate_chars_total{kind}` (text of file) en `platform_tools_translate_errors_total{kind,code}` (bijv. `translate_unreachable`: LibreTranslate is weg), en `platform_tools_convert_total{format}` (omgezette afbeeldingen per doelformaat). Tellers sinds de start van het proces, per node. |

## Aanzetten

1. Zet in `/opt/platform/.env` een lang willekeurig token, bijvoorbeeld de uitvoer van
   `openssl rand -hex 32`:
   ```
   HEALTH_TOKEN=<token>
   ```
2. Start de app opnieuw (`docker compose up -d` in `/opt/platform`, of via ClusterForge).
3. Testen: `curl -H "Authorization: Bearer <token>" http://<node>/health/details`.

Zonder `HEALTH_TOKEN` geven de routes 404, zodat niemand kan aftasten wat er draait.

## Wat de onderdelen betekenen

- **database**: `SELECT 1` lukt (met de tijd erbij), en de migratie in de database is die van de
  code (`revision` = `head`). Een oude migratie (bijv. halverwege een update) is `degraded`; geen
  database is `down`.
- **storage**: in de blobmap kan een bestand worden gemaakt en weggehaald, en er is meer dan 5 %
  vrij. Een mount die hangt of alleen-lezen is, is `down` (na 10 s); bijna vol is `degraded`.
- **media_worker**: antwoordt de mediaworker binnen 3 s (`off` als media uit staat). Zonder
  worker werkt Bestanden gewoon, dus dit maakt het geheel hooguit `degraded`.

## ClusterForge en Zabbix

- **ClusterForge-check:** HTTP-check op `/health/details` met de kop `Authorization: Bearer
  <token>`; gezond = status 200. Zo ziet ClusterForge het verschil tussen "poort open" en "app
  werkt" (bijv. de SeaweedFS-mount hangt: 503).
- **Zabbix:** een HTTP-agent-item op `/health/details` (JSON, preprocessing JSONPath
  `$.status`), met een trigger op `<> "ok"`. Of `/metrics` met de Prometheus-preprocessing van
  Zabbix (bijv. `platform_storage_free_bytes`).
