"""Wanneer een GPU-helper (upscaler, ondertitelaar) zich laatst meldde, en wat hij te horen kreeg
(bug 4 van 6/12: de ondertitelaar draaide, maar /beheer zei "nog niet gemeld" zolang hij geen job
kreeg, en een fout token zag je nergens).

In het geheugen van de app (één proces op de node met het VIP): na een herstart weer leeg tot de
volgende vraag, binnen een minuut.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass
class Beat:
    seen_at: datetime | None = None
    note: str | None = None  # waarom er niets te doen was (uit, buiten venster, ...)
    bad_token_at: datetime | None = None
    # Testronde 13/12: de upscaler vond geen bruikbare GPU (de reden; None = in orde)
    gpu_error: str | None = None


BEATS: dict[str, Beat] = {}


def seen(kind: str, note: str | None = None) -> None:
    beat = BEATS.setdefault(kind, Beat())
    beat.seen_at = datetime.now(UTC)
    beat.note = note


def bad_token(kind: str) -> None:
    BEATS.setdefault(kind, Beat()).bad_token_at = datetime.now(UTC)


def get(kind: str) -> Beat:
    return BEATS.get(kind, Beat())


def latest(*values: datetime | None) -> datetime | None:
    aware = [v if v.tzinfo else v.replace(tzinfo=UTC) for v in values if v is not None]
    return max(aware) if aware else None
