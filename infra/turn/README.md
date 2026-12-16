# infra/turn: your own TURN server for Conversations

English · [Nederlands](README.nl.md)

See `docs/gesprekken.md`, "Calling outside your own network". One file (`turn.py`, Python's
standard library only): STUN Binding and TURN over UDP and TCP with temporary credentials (TURN
REST API, like coturn's `use-auth-secret`). Tested with Chromium in `e2e/test_turn_relay.py`
(relay over UDP and TCP, wrong and expired password refused).

| Setting | Default | What |
|---|---|---|
| `TURN_SECRET` | (required) | shared secret with the plugin setting |
| `TURN_RELAY_IP` | (required) | LAN IP of this machine |
| `TURN_EXTERNAL_IP` | empty | public IP behind NAT (what browsers get as relay address) |
| `TURN_PORT` | 3478 | UDP and TCP |
| `TURN_MIN_PORT`–`TURN_MAX_PORT` | 49160–49200 | relay ports (UDP), ±20 calls at once |

It refuses relaying to its own machine (loopback), multicast and link-local, except to its own
relay address.
