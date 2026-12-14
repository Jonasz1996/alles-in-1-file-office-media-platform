"""Een wacht op de event loop (8/12: "naar Plugins en alles blijft laden, geen fouten").

Blokkeert iets de event loop (een aanroep zonder await die op het netwerk of een hangende mount
wacht, of lang rekenwerk), dan antwoordt de app aan niemand meer, en zonder dit stond er niets in
de log. Nu tikt de loop elke HEARTBEAT_S; een eigen thread kijkt of die tik er nog komt. Staat de
loop langer dan STALL_S stil, dan schrijft de thread in de log wat de loop op dat moment doet
(de stack, de laatste MAX_FRAMES stappen), na AGAIN_S nog een keer, en als hij weer loopt hoe
lang het duurde. Zo staat de oorzaak in `docker logs`.

Kost een callback per HEARTBEAT_S in de loop en een thread die slaapt. Alleen code-plaatsen in de
log, nooit waarden (geen locals, geen parameters).
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback

log = logging.getLogger("platform.loop")

HEARTBEAT_S = 0.5
STALL_S = 2.0  # zo lang zonder tik: de eerste stack
AGAIN_S = 15.0  # nog altijd stil: nog een stack (wat hij nu doet)
MAX_FRAMES = 30


def stack_of(thread_id: int, limit: int = MAX_FRAMES) -> str:
    """De stack van een thread nu (de binnenste `limit` stappen), of "" als hij er niet is."""
    frame = sys._current_frames().get(thread_id)  # noqa: SLF001 - daar is het voor
    if frame is None:
        return ""
    return "".join(traceback.format_stack(frame, limit=limit))


class LoopWatch:
    """start() vanuit de loop zelf (die thread wordt bewaakt); stop() bij het afsluiten."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        *,
        heartbeat: float = HEARTBEAT_S,
        stall: float = STALL_S,
        again: float = AGAIN_S,
    ) -> None:
        self.loop = loop
        self.heartbeat = heartbeat
        self.stall = stall
        self.again = again
        self.beat = time.monotonic()
        self.thread_id = threading.get_ident()
        self.stalls = 0  # hoe vaak de loop stilstond (voor tests en /metrics later)
        self._stop = threading.Event()
        self._handle: asyncio.TimerHandle | None = None
        self._thread = threading.Thread(target=self._watch, name="loopwatch", daemon=True)

    def start(self) -> None:
        self.thread_id = threading.get_ident()
        self._tick()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None

    def _tick(self) -> None:
        self.beat = time.monotonic()
        if not self._stop.is_set():
            self._handle = self.loop.call_later(self.heartbeat, self._tick)

    def _watch(self) -> None:
        stuck_at: float | None = None  # de laatste tik vóór het stilstaan
        reported = 0
        while not self._stop.wait(self.heartbeat / 2):
            beat = self.beat
            quiet = time.monotonic() - beat
            if stuck_at is not None and beat != stuck_at:
                log.warning("Event loop loopt weer, na %.1f s stil", beat - stuck_at)
                stuck_at, reported = None, 0
                continue
            if quiet < self.stall:
                continue
            if stuck_at is None:
                stuck_at = beat
                self.stalls += 1
            if reported == 0 or (reported == 1 and quiet >= self.again):
                reported += 1
                log.warning(
                    "Event loop staat al %.1f s stil (de app antwoordt niemand). Bezig met:\n%s",
                    quiet,
                    stack_of(self.thread_id) or "(stack onbekend)",
                )


def start(loop: asyncio.AbstractEventLoop | None = None) -> LoopWatch:
    """Bewaakt de loop waarin dit draait (of `loop`)."""
    watch = LoopWatch(loop or asyncio.get_running_loop())
    watch.start()
    return watch
