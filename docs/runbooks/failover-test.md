# Runbook: failover-test (fase 1, mijlpaal)

Doel uit het stappenplan: node 1 hard uitzetten geeft 0 verloren commits en 0 verloren
objecten, en de service is binnen 2 minuten terug.

## Voorbereiding

1. `https://app.<domein>/beheer` toont "Alles in orde".
2. Zoek de huidige PostgreSQL-primary (staat ook op de beheerpagina):
   `docker compose -f /opt/platform/compose.yaml exec postgres patronictl -c /etc/patroni/patroni.yml list`
3. Start een schrijver die elke seconde een rij en een object schrijft en de tijd logt
   (script volgt in fase 1 deel 2, `infra/scripts/failover-schrijver.py`).

## Test

1. Zet in Proxmox de container van de primary **hard uit** (Stop, niet Shutdown). Noteer de tijd.
2. Meet:
   - promotietijd: tot de beheerpagina een nieuwe primary toont (of `patronictl list` op een andere node)
   - VIP: `ping <vip>` en `curl -sk https://<vip>/` vanaf een ander apparaat
   - S3-writes: blijft de schrijver objecten kwijt kunnen?
3. Controleer na afloop: het aantal rijen en objecten is gelijk aan wat de schrijver
   als bevestigd heeft gelogd (0 verloren).

## Herstel

1. Zet de container weer aan.
2. Patroni zet de oude primary terug als standby (pg_rewind); controleer met `patronictl list`.
3. SeaweedFS: vul ontbrekende kopieën aan met
   `echo "lock; volume.fix.replication; unlock" | docker compose -f /opt/platform/compose.yaml exec -T seaweed-master weed shell`.
4. Leg de gemeten tijden vast in dit runbook.

## Resultaten

| Datum | Promotietijd | VIP-overname | Verloren commits | Verloren objecten | Opmerking |
|-------|--------------|--------------|------------------|-------------------|-----------|
| | | | | | |

## Wat de app doet tijdens een korte hapering (bugfixronde 8/12)

Een nieuwe verbinding met de database probeert het opnieuw als PostgreSQL even weigert (het VIP
dat verhuist, een herstart): na 0,2 s, dan steeds het dubbele tot 2 s, samen hooguit 15 s,
elke poging hooguit 5 s (`app/db.py`, `CONNECT_RETRY_S`, `CONNECT_TIMEOUT_S`). Een verzoek
wacht dan even in plaats van te falen. In het log: `Database niet bereikbaar (…); opnieuw
proberen` en `Database weer bereikbaar na … s`. Blijft de database langer weg, of valt een
verbinding midden in een verzoek weg, dan krijgt de web-app een 503 `db_unavailable` ("De
database is even niet bereikbaar. Probeer het zo opnieuw.") in plaats van een kale 500.
