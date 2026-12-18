"""Live gebeurtenissen tussen de nodes (en processen) via PostgreSQL LISTEN/NOTIFY.

In het cluster draait de app op elke node (het ontwerp met Ansible) of op één node tegelijk
(ClusterForge). Een upload op node 1 moet ook live verschijnen bij wie via node 2 verbonden is,
en de map-ETags van WebDAV (app/nc/etags.py) op node 2 moeten mee. Zonder Redis (B17): de
database is er al op elke node, en NOTIFY is precies een pub/sub.

- **Versturen**: events.publish levert eerst in dit proces af en zet de gebeurtenis dan in een
  wachtrij (events.outbox). Een eigen taak stuurt ze met pg_notify op het kanaal `platform_live`,
  op een eigen verbinding. publish wacht dus nooit op de database.
- **Ontvangen**: een eigen verbinding met LISTEN. Wat van dit proces zelf komt (`o`), slaat hij
  over; de rest gaat naar events.deliver (de taps en de open verbindingen van die gebruikers).
- **Te groot** (NOTIFY neemt minder dan 8000 bytes): dan gaat er alleen "opnieuw laden" voor
  die gebruikers mee (`r`). Hun verbindingen op de andere nodes haken af; de client verbindt
  opnieuw en laadt alles, net als na achterlopen (events.QUEUE_SIZE). De taps krijgen RESET.
- **Verbinding weg** (failover van Patroni, herstart van PostgreSQL): opnieuw verbinden, met
  wachten dat verdubbelt tot 30 s. Na een nieuwe LISTEN kan er iets gemist zijn: dan haakt elke
  verbinding in dit proces af en krijgen de taps RESET. Een volle wachtrij (de database is lang
  weg) gooit de nieuwste weg en zegt het één keer in het log.

Alleen op PostgreSQL en met PLATFORM_LIVE_CLUSTER (standaard aan). Op SQLite is er één proces.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import uuid
from typing import Any

from sqlalchemy import make_url

from app import events
from app.config import Settings

CHANNEL = "platform_live"
# Zo zie je de verbindingen in pg_stat_activity (docs/runbooks/cluster.md)
APP_NAME = "platform-live"
# NOTIFY weigert vanaf 8000 bytes; wat erboven gaat, wordt "opnieuw laden"
MAX_PAYLOAD = 7900
OUTBOX_SIZE = 10_000
# Hoeveel notificaties per transactie
BATCH = 200
CHECK_S = 5.0
PING_S = 30.0
RETRY_FIRST_S = 0.5
RETRY_MAX_S = 30.0

log = logging.getLogger("platform.livebridge")


def encode(origin: str, user_ids: set[uuid.UUID], type: str, data: dict[str, Any]) -> str:
    """De tekst voor pg_notify: de gebeurtenis, of "opnieuw laden" als ze te groot is."""
    users = sorted(u.hex for u in user_ids)
    full = json.dumps(
        {"o": origin, "u": users, "t": type, "d": data},
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    if len(full.encode()) <= MAX_PAYLOAD:
        return full
    reset = json.dumps({"o": origin, "u": users, "r": 1}, separators=(",", ":"))
    if len(reset.encode()) <= MAX_PAYLOAD:
        return reset
    return json.dumps({"o": origin, "r": 1}, separators=(",", ":"))  # te veel gebruikers: allen


def reset(user_ids: set[uuid.UUID] | None = None) -> None:
    """Er kan iets gemist zijn: deze verbindingen (None: alle) laten afhaken, de taps RESET."""
    for tap in events.taps:
        try:
            tap(events.RESET, {})
        except Exception:  # noqa: BLE001 - één tap mag de rest niet tegenhouden
            log.exception("Tap bij opnieuw laden mislukt")
    events.hub.drop(user_ids)


class Bridge:
    def __init__(self, dsn: str, origin: str | None = None) -> None:
        self.dsn = dsn
        self.origin = origin or secrets.token_hex(8)
        self.queue: asyncio.Queue[str] = asyncio.Queue(OUTBOX_SIZE)
        self.listening = asyncio.Event()
        self.sent = 0
        self.received = 0
        self.dropped = 0
        self._tasks: list[asyncio.Task] = []

    # -- versturen

    def send(self, user_ids: set[uuid.UUID], type: str, data: dict[str, Any]) -> None:
        """events.outbox: synchroon en zonder I/O."""
        try:
            payload = encode(self.origin, user_ids, type, data)
        except (TypeError, ValueError):
            log.exception("Gebeurtenis %s niet naar de andere nodes (niet als JSON)", type)
            return
        try:
            self.queue.put_nowait(payload)
        except asyncio.QueueFull:
            if not self.dropped:
                log.warning("Wachtrij naar de andere nodes vol; gebeurtenissen vallen weg")
            self.dropped += 1

    async def _sender(self) -> None:
        import asyncpg

        wait = RETRY_FIRST_S
        conn = None
        try:
            while True:
                payload = await self.queue.get()
                batch = [payload]
                while len(batch) < BATCH and not self.queue.empty():
                    batch.append(self.queue.get_nowait())
                try:
                    if conn is None or conn.is_closed():
                        conn = await self._connect()
                    async with conn.transaction():
                        for item in batch:
                            await conn.execute("SELECT pg_notify($1, $2)", CHANNEL, item)
                    self.sent += len(batch)
                    wait = RETRY_FIRST_S
                except (TimeoutError, OSError, asyncpg.PostgresError) as exc:
                    self.dropped += len(batch)
                    log.warning(
                        "%d gebeurtenis(sen) niet naar de andere nodes: %s: %s",
                        len(batch),
                        type(exc).__name__,
                        exc,
                    )
                    if conn is not None:
                        with contextlib.suppress(Exception):
                            await conn.close(timeout=2)
                        conn = None
                    await asyncio.sleep(wait)
                    wait = min(wait * 2, RETRY_MAX_S)
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    await conn.close(timeout=2)

    # -- ontvangen

    def _on_notify(self, _conn: Any, _pid: int, _channel: str, payload: str) -> None:
        try:
            msg = json.loads(payload)
            if msg.get("o") == self.origin:
                return
            self.received += 1
            users = msg.get("u")
            ids = None if users is None else {uuid.UUID(u) for u in users}
            if msg.get("r"):
                reset(ids)
            else:
                events.deliver(ids or set(), str(msg["t"]), msg.get("d") or {})
        except Exception:  # noqa: BLE001 - een kapotte melding mag de luisteraar niet stoppen
            log.exception("Gebeurtenis van een andere node niet verwerkt")

    async def _listener(self) -> None:
        import asyncpg

        wait = RETRY_FIRST_S
        was_listening = False
        while True:
            conn = None
            try:
                conn = await self._connect()
                await conn.add_listener(CHANNEL, self._on_notify)
                if was_listening:
                    log.warning("Weer verbonden met de andere nodes; iedereen laadt opnieuw")
                    reset()
                was_listening = True
                wait = RETRY_FIRST_S
                self.listening.set()
                since_ping = 0.0
                while not conn.is_closed():
                    await asyncio.sleep(CHECK_S)
                    since_ping += CHECK_S
                    if since_ping >= PING_S:
                        await asyncio.wait_for(conn.fetchval("SELECT 1"), PING_S)
                        since_ping = 0.0
                raise ConnectionError("verbinding gesloten")
            except (TimeoutError, OSError, asyncpg.PostgresError, ConnectionError) as exc:
                if self.listening.is_set() or wait == RETRY_FIRST_S:
                    log.warning(
                        "Luisteren naar de andere nodes onderbroken: %s: %s",
                        type(exc).__name__,
                        exc,
                    )
                self.listening.clear()
                await asyncio.sleep(wait)
                wait = min(wait * 2, RETRY_MAX_S)
            finally:
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await conn.close(timeout=2)

    async def _connect(self):
        import asyncpg

        return await asyncpg.connect(
            self.dsn, timeout=10, server_settings={"application_name": APP_NAME}
        )

    # -- starten en stoppen

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._listener(), name="live luisteren"),
            asyncio.create_task(self._sender(), name="live versturen"),
        ]
        events.outbox = self.send

    async def stop(self) -> None:
        if events.outbox == self.send:
            events.outbox = None
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks = []
        self.listening.clear()


def dsn_of(database_url: str) -> str:
    """postgresql+asyncpg://… → postgresql://… (wat asyncpg zelf leest)."""
    url = make_url(database_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def maybe_start(settings: Settings) -> Bridge | None:
    """In de lifespan: een brug op PostgreSQL met PLATFORM_LIVE_CLUSTER, anders None."""
    if not settings.live_cluster or not settings.db_url.startswith("postgresql"):
        return None
    bridge = Bridge(dsn_of(settings.db_url))
    bridge.start()
    log.info("Live gebeurtenissen gaan ook naar de andere nodes (LISTEN %s)", CHANNEL)
    return bridge
