# infra/turn: eigen TURN-server voor Gesprekken

[English](README.md) · Nederlands

Zie `docs/gesprekken.md`, "Bellen buiten je eigen netwerk". Eén bestand (`turn.py`, alleen de
standaardbibliotheek van Python): STUN Binding en TURN over UDP en TCP met tijdelijke gegevens
(TURN REST API, zoals coturn's `use-auth-secret`). Getest met Chromium in
`e2e/test_turn_relay.py` (relay over UDP en TCP, fout en verlopen wachtwoord geweigerd).

| Instelling | Standaard | Wat |
|---|---|---|
| `TURN_SECRET` | (verplicht) | gedeeld geheim met de plugin-instelling |
| `TURN_RELAY_IP` | (verplicht) | LAN-IP van deze machine |
| `TURN_EXTERNAL_IP` | leeg | publiek IP achter NAT (wat de browsers als relay-adres krijgen) |
| `TURN_PORT` | 3478 | UDP en TCP |
| `TURN_MIN_PORT`–`TURN_MAX_PORT` | 49160–49200 | relay-poorten (UDP), ±20 oproepen tegelijk |

Doorgeven naar de eigen machine (loopback), multicast en link-local weigert hij, behalve naar zijn
eigen relay-adres.
