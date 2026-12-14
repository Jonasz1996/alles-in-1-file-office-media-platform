# Meldingscentrum (plugin `meldingen`)

Het centrale meldingsysteem (plan van 8/12/2026, goedgekeurd door Jonas): één plek in media om te
zien of er ergens brandjes zijn. Code: `api/app/meldingen.py`, `api/app/routers/meldingen.py`,
`web/src/meldingen/`, Android `apps/android` (tab Meldingen). Tabellen `melding_*` (migratie 0059).

## Afspraken voor alle applicaties

Transport: ntfy op het Mailrelay-cluster (VIP `192.168.109.10`), **één kanaal (topic) per
applicatie** (`media`, `clusterforge`, `vaultx`, ...).

1. **Rolverdeling, niets dubbel.** ClusterForge meldt alle infra (dienst up/down, schijf,
   back-ups, certificaten, updates, DB-replica's) op het kanaal van de betreffende app (media plat
   → kanaal `media`). Een app meldt alleen eigen functionele zaken (mislukte import, scanresultaat,
   kluis-sync faalt, ...).
2. **Problemen, geen berichtenstroom.** Elke melding heeft een vaste probleem-ID: de ntfy
   `sequence_id` (ntfy 2.16+, header `X-Sequence-ID` of veld `sequence_id` in JSON). Een
   "Opgelost"-bericht met dezelfde ID sluit het probleem: tag `opgelost` (of `resolved`), of een
   titel die begint met `Opgelost:`; een ntfy-*delete* van die ID sluit ook. Herhalingen met
   dezelfde ID tellen op (één regel, `3×`).
   Zonder sequence_id: een tag `id:<probleem-id>`, anders de titel (zonder `Opgelost:`).
3. **Vaste prioriteiten:**

   | Prio | Betekenis | Voorbeeld | Telefoon |
   |---|---|---|---|
   | 5 | dienst plat / dataverlies | media down | geluid, ook 's nachts |
   | 4 | verstoord / back-up mislukt | reservekopie mislukt, camera onbereikbaar | geluid |
   | 3 | waarschuwing | drempel van Inzichten | stil |
   | 2 | info | platform bijgewerkt | stil |
   | 1 | gelukt / ruis | back-up gelukt, opgelost | geen melding |

   Prioriteit 1-2 is geen probleem: meteen dicht (wel in de lijst). Prioriteit 1 telt nooit als
   ongelezen.
4. **Vangnet:** ligt media plat, dan stuurt ClusterForge "media down" ook via mail (relay);
   ClusterForge bewaakt ook ntfy zelf.

Voorbeeld (een app):

```sh
curl -H "Authorization: Bearer $NTFY_TOKEN" -H "X-Sequence-ID: import-nas" -H "Priority: 4" \
     -H "Title: Import mislukt" -d "De NAS-import faalt sinds 03:00" http://192.168.109.10/vaultx
# opgelost:
curl -H "Authorization: Bearer $NTFY_TOKEN" -H "X-Sequence-ID: import-nas" -H "Priority: 1" \
     -H "Tags: opgelost" -H "Title: Opgelost: Import mislukt" -d "Import loopt weer" \
     http://192.168.109.10/vaultx
```

## In media

- **Plugin `meldingen`** (Beheer → Plugins → Meldingscentrum): ntfy-server (leeg: `NTFY_URL`,
  anders het VIP), een token dat de kanalen mag **lezen** (`NTFY_READ_TOKEN`), de kanalen als
  `topic=Naam, ...` (`NTFY_KANALEN`, standaard `media=Media, clusterforge=ClusterForge`), en of
  gewone gebruikers het ook zien (standaard alleen de beheerder).
- **Pagina `/meldingen`** (Communicatie → Meldingen, de ene plek voor alle meldingen van de cluster; tabblad naast Mail en Pushmeldingen; Ctrl+K "meldingscentrum"): bovenaan het
  statusbord (per app groen = niets open, geel = waarschuwing, oranje = verstoord, rood = plat,
  grijs = geen gegevens/ntfy niet bereikbaar), klik op een tegel = filter op dat kanaal. Daaronder
  de problemen: filteren op kanaal, de 5 niveaus, open/opgelost en ongelezen; sorteren op tijd of
  ernst; per probleem (on)gelezen en de geschiedenis; "Alles als gelezen" (per kanaal als er een
  gekozen is). Gelezen is per gebruiker.
- **Ophalen:** elke minuut `GET /<topic>/json?poll=1&since=<laatste id>` per kanaal (elke node
  mag; unieke sleutels houden dubbels weg), en meteen met Vernieuwen. Live naar open pagina's via
  de gebeurtenis `meldingen`.
- **Media's eigen meldingen** gaan via plugin `ntfy-media` (schrijftoken, topic `media`) met de
  probleem-ID `media-<sleutel>` en "opgelost" volgens de afspraken hierboven.
- **Standalone:** zonder ntfy werkt media gewoon; het statusbord toont dan "geen gegevens".

API: zie de kop van `api/app/routers/meldingen.py`.

## Android-app (0.5.0)

Het belletje rechtsboven in Media opent het Meldingscentrum (statusbord + problemen; tik = gelezen).
Om de 15 minuten (WorkManager; Android laat niet vaker toe) haalt de app nieuwe problemen op
(`/problemen?after=`) en meldt ze in drie kanalen: *plat of dataverlies (5)* met geluid en hoge
prioriteit, *verstoord (4)* met geluid, *waarschuwing en info (3, 2)* stil; 1 geen melding. Een
opgelost probleem haalt zijn melding weg. Wie het meteen wil, volgt dezelfde kanalen ook in de
ntfy-app (die vervangt een melding met dezelfde sequence_id).

Sinds 0.8.3: onderaan het Meldingscentrum per kanaal *Op deze telefoon melden* aan of uit (een
opgelost probleem haalt zijn melding ook weg als je het kanaal niet volgt). Prioriteit 5 heeft een
eigen Android-kanaal (`meldingen_plat`) met het alarmgeluid op de alarmstroom: klinkt ook als de
telefoon op stil staat. *Niet storen* doorbreken zet je aan met *Instellingen voor prioriteit 5*
(Android laat een app dat niet zelf aanzetten zonder toegang tot Niet storen).

## Ontvanger bewaken (testronde 13/12)

Na 8/12 kwam er niets meer binnen in het Meldingscentrum, terwijl ClusterForge wel meldde. Nu:

- **Automatisch herstarten**: een ophaalronde die langer dan 120 s duurt (bv. een
  databaseverbinding naar een primaire die na een failover weg is) wordt afgebroken; de volgende
  ronde begint vers. Eén bericht dat niet opgeslagen kan worden (bv. een NUL-teken, dat
  PostgreSQL weigert) wordt gelogd en overgeslagen in plaats van het hele kanaal tegen te houden.
- **Laatste melding ontvangen om**: elke tegel van het statusbord toont wanneer het laatste
  bericht van dat kanaal binnenkwam, en een ophaalfout (token, server, onbereikbaar, of de
  ontvanger staat stil) ook als er open problemen zijn.
- **Lang stil**: optie `stil_uren` (standaard 24, 0 = uit). Komt er op een kanaal zo lang niets
  binnen, dan staat dat op de tegel en krijgen de beheerders één melding (`meldingen_stil`) in het
  belletje, tot er weer iets binnenkomt.
