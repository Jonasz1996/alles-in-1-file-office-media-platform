"""De grenzen voor zware tools (PDF, omzetten, archieven, OCR): hoeveel tegelijk op de server en
per gebruiker. In de kern, los van de routers van de plugin tools (app/routers/pdf_tools.py en de
andere), zodat /metrics en de start van de app ze lezen zonder die te importeren."""

from __future__ import annotations

import contextvars
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app import errors
from app.config import Settings

_KIND: contextvars.ContextVar[str] = contextvars.ContextVar("tools_kind", default="other")


class ToolSlots:
    """Zware tools (PDF, omzetten, archieven, OCR): hooguit `total` tegelijk op de server en
    `per_user` per gebruiker; is er geen plek, dan meteen 429 (niet wachten). Eén proces, één
    event loop: tellen en verhogen gebeurt zonder await ertussen, dus zonder lock. `runs`,
    `refused`, de duur (`seconds`: per soort een histogram met BUCKETS) en de mislukte
    (`failed`: per soort en foutcode) tellen voor /metrics (sinds de start van dit proces)."""

    BUCKETS = (0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0)

    def __init__(self, total: int = 2, per_user: int = 1):
        self.total, self.per_user = total, per_user
        self.users: dict[uuid.UUID, int] = {}
        self.runs: dict[str, int] = {}
        self.refused = 0
        self.refused_kind: dict[str, int] = {}
        # soort -> (aantal per bucket, niet opgeteld; som in seconden; aantal)
        self.seconds: dict[str, tuple[list[int], float, int]] = {}
        # (soort, foutcode) -> aantal; de soort komt uit hold(), via een contextvar
        self.failed: dict[tuple[str, str], int] = {}
        # PDF-bewerking -> (som in seconden, aantal), voor de duur per bewerking (punt 107)
        self.op_seconds: dict[str, tuple[float, int]] = {}

    def fail(self, code: str) -> None:
        """Een mislukte bewerking tellen bij de soort van de hold() waarin ze liep."""
        key = (_KIND.get(), code)
        self.failed[key] = self.failed.get(key, 0) + 1

    def observe(self, kind: str, seconds: float) -> None:
        counts, total, n = self.seconds.get(kind) or ([0] * len(self.BUCKETS), 0.0, 0)
        for i, edge in enumerate(self.BUCKETS):
            if seconds <= edge:
                counts[i] += 1
                break
        self.seconds[kind] = (counts, total + seconds, n + 1)

    def busy(self, user_id: uuid.UUID) -> bool:
        return sum(self.users.values()) >= self.total or self.users.get(user_id, 0) >= self.per_user

    def check(self, user_id: uuid.UUID, kind: str = "other") -> None:
        """429 als er nu geen plek is (vóór het werk begint: geen werkmap voor niets)."""
        if self.busy(user_id):
            self.refused += 1
            self.refused_kind[kind] = self.refused_kind.get(kind, 0) + 1
            raise errors.fail(429, "rate_limited", "Even te druk; probeer het zo opnieuw")

    @asynccontextmanager
    async def hold(
        self, user_id: uuid.UUID, kind: str = "other", op: str | None = None
    ) -> AsyncIterator[None]:
        self.check(user_id, kind)
        self.users[user_id] = self.users.get(user_id, 0) + 1
        self.runs[kind] = self.runs.get(kind, 0) + 1
        started = time.monotonic()
        token = _KIND.set(kind)
        try:
            yield
        finally:
            _KIND.reset(token)
            took = time.monotonic() - started
            self.observe(kind, took)
            if op:
                total, n = self.op_seconds.get(op, (0.0, 0))
                self.op_seconds[op] = (total + took, n + 1)
            left = self.users[user_id] - 1
            if left:
                self.users[user_id] = left
            else:
                del self.users[user_id]


SLOTS = ToolSlots()


def configure_slots(settings: Settings) -> None:
    """De grenzen uit de instellingen (PLATFORM_TOOLS_SLOTS_TOTAL, ..._PER_USER), bij de start.
    Per gebruiker nooit meer dan op de hele node."""
    SLOTS.total = max(1, min(64, settings.tools_slots_total))
    SLOTS.per_user = max(1, min(SLOTS.total, settings.tools_slots_per_user))
