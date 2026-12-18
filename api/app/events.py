"""Gebeurtenissen live naar de web-app en apps: een bestand erbij, een preview klaar, een
nieuwe deling. In het geheugen van het proces; op PostgreSQL gaat elke gebeurtenis ook naar de
andere nodes en processen (app/livebridge.py, LISTEN/NOTIFY), zodat een upload op node 1 ook
live verschijnt bij wie via node 2 verbonden is.

Publiceer pas na de commit, zodat wie de gebeurtenis ziet en opnieuw laadt, de wijziging
ook echt vindt.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Any

# Wie zoveel gebeurtenissen achterloopt, haakt af en moet opnieuw verbinden (en laadt dan
# alles opnieuw); zo houdt één trage verbinding niemand anders op.
QUEUE_SIZE = 256


class Subscription:
    def __init__(self, hub: "Hub", user_id: uuid.UUID):
        self.hub = hub
        self.user_id = user_id
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(QUEUE_SIZE)

    def __aiter__(self) -> AsyncIterator[dict[str, Any]]:
        return self._events()

    async def _events(self) -> AsyncIterator[dict[str, Any]]:
        while (event := await self.queue.get()) is not None:
            yield event

    def end(self) -> None:
        """Laat de lus over deze inschrijving stoppen (ook als de wachtrij vol zit)."""
        while True:
            try:
                self.queue.put_nowait(None)
                return
            except asyncio.QueueFull:
                self.queue.get_nowait()

    def __enter__(self) -> "Subscription":
        return self

    def __exit__(self, *_exc) -> None:
        self.hub._remove(self)


class Hub:
    def __init__(self) -> None:
        self._subs: dict[uuid.UUID, set[Subscription]] = {}
        self.closed = False

    def subscribe(self, user_id: uuid.UUID) -> Subscription:
        """Gebruik als `with hub.subscribe(id) as sub: async for event in sub: ...`."""
        sub = Subscription(self, user_id)
        if self.closed:
            sub.end()
        else:
            self._subs.setdefault(user_id, set()).add(sub)
        return sub

    def _remove(self, sub: Subscription) -> None:
        subs = self._subs.get(sub.user_id)
        if subs is not None:
            subs.discard(sub)
            if not subs:
                del self._subs[sub.user_id]

    def publish(self, user_ids: Iterable[uuid.UUID], type: str, data: dict[str, Any]) -> None:
        """Stuurt {"type": type, "data": data} naar elke open verbinding van deze gebruikers.
        Wacht nooit: een volle wachtrij betekent dat die verbinding afhaakt."""
        event = {"type": type, "data": data}
        for user_id in set(user_ids):
            for sub in list(self._subs.get(user_id, ())):
                try:
                    sub.queue.put_nowait(event)
                except asyncio.QueueFull:
                    self._remove(sub)
                    sub.end()

    def close(self) -> None:
        """Bij het stoppen: alle verbindingen afronden, anders wacht de server erop."""
        self.closed = True
        for subs in list(self._subs.values()):
            for sub in list(subs):
                sub.end()
        self._subs.clear()

    def drop(self, user_ids: Iterable[uuid.UUID] | None = None) -> None:
        """Laat deze verbindingen (None: alle) afhaken. De client verbindt opnieuw en laadt
        alles opnieuw, net als na achterlopen: voor gebeurtenissen die gemist kunnen zijn."""
        for user_id in list(self._subs) if user_ids is None else set(user_ids):
            for sub in list(self._subs.get(user_id, ())):
                self._remove(sub)
                sub.end()

    def listeners(self, user_id: uuid.UUID) -> int:
        return len(self._subs.get(user_id, ()))


hub = Hub()
# Wie elke gebeurtenis ook wil zien, synchroon en zonder I/O: (type, data). Nu de map-ETags
# van WebDAV (app/nc/etags.py).
# Een tap krijgt ook de gebeurtenissen van andere nodes, en RESET als er gemist kunnen zijn.
taps: list[Callable[[str, dict[str, Any]], None]] = []
# Naar de andere nodes (app/livebridge.py zet hem op PostgreSQL); None = alleen dit proces
outbox: Callable[[set[uuid.UUID], str, dict[str, Any]], None] | None = None
# Naar de taps als de brug gebeurtenissen van andere nodes gemist kan hebben
RESET = "live.reset"


def publish(user_ids: Iterable[uuid.UUID], type: str, data: dict[str, Any]) -> None:
    ids = set(user_ids)
    deliver(ids, type, data)
    if outbox is not None:
        outbox(ids, type, data)


def deliver(user_ids: Iterable[uuid.UUID], type: str, data: dict[str, Any]) -> None:
    """In dit proces: de taps en de open verbindingen. Ook voor wat van een andere node komt."""
    for tap in taps:
        tap(type, data)
    hub.publish(user_ids, type, data)
