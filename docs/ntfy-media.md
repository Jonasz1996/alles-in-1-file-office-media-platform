# Meldingen naar de centrale ntfy (plugin `ntfy-media`)

Volgens de handleiding "ntfy-integratie voor alle projecten" (8/12/2026). De ntfy-server draait
centraal op het Mailrelay-cluster van ClusterForge (VIP `http://192.168.109.10`, voor de gsm
`https://ntfy.jbogaert.be`). Het platform stuurt naar topic **`media`** met een eigen token
(gebruiker `app-media`) dat alleen mag schrijven.

## Instellen

- **ClusterForge** zet `NTFY_URL`, `NTFY_TOKEN` en `NTFY_TOPIC` in de omgeving van het platform
  (single: in `/opt/platform/.env`, `infra/single/compose.yaml` geeft ze door). Leeg = uit.
- Of in **Beheer → Plugins → Meldingen naar ntfy (beheer) → Instellingen**: server, token
  (verborgen), topic, minimale prioriteit, adres van het platform. Wat daar staat, gaat voor de
  omgeving. Het token nooit in chat, git of logs.
- Blok **Testmelding en stand**: waar het naartoe gaat, of er een token is (nooit het token zelf),
  en de knop **Testmelding sturen**.
- Netwerk: uitgaand TCP 80 naar 192.168.109.10 (ntfy).

## Wat er gemeld wordt

| Melding | Prioriteit | Opgelost |
|---|---|---|
| Datadisk bijna vol (per node) | high (4) | |
| Reservekopie mislukt | high (4) | "weer gelukt" (3), alleen na een mislukte |
| Drempel van Inzichten (o.a. SeaweedFS, schijf, CPU) | high (4) | "weer normaal" (3), alleen als hij eerder afging |
| Virus gevonden (zonder bestandsnaam) | high (4) | |
| Beschadigde bestanden in media (zonder namen; `docs/media-beschadigd.md`) | high (4) | "geen meer" (3), alleen na een melding |
| Platform bijgewerkt (nieuwe commit) | default (3) | |

- Nooit persoonlijke meldingen (delen, opmerkingen, gesprekken, nieuwe aanmelding, opslag van
  een gebruiker): die blijven in het belletje en de plugin "Meldingen op je telefoon".
- Ontdubbelen: hetzelfde probleem hoogstens één keer per uur. De stand "afgegaan" staat in de
  database (setting `ntfy_media`), zodat ook een commando (reservekopie) het "opgelost" weet.
- Elke melding heeft een Click-link naar de juiste pagina (met het adres van het platform).
- ntfy plat of geen token: het platform werkt gewoon verder (timeout 5 s). Wat niet aankwam,
  wacht in een kleine wachtrij (20) en gaat elke minuut opnieuw.

Code: `api/app/ntfy_media.py`, `api/app/routers/ntfy_media.py`,
`web/src/admin/NtfyMediaPanel.tsx`. De haak is `notification_added` (app/notify.py).
