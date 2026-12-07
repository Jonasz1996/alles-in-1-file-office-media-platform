"""De instellingen van Boeken (geen migratie: de tabel setting, rij `boeken`).

    {"languages": ["nl", "en"],            # talen van releases en boeken (de eerste gaat voor)
     "ebook_formats": ["epub", "azw3", …],  # welke e-books, de beste eerst
     "audio_formats": ["m4b", "mp3", …],    # welke luisterboeken, de beste eerst
     "min_seeders": 1,
     "min_editions": 1,                     # een boek met minder edities bij Open Library: niet
     "skip_no_year": true,                  # een boek zonder jaar: niet
     "skip_sets": true,                     # bundels en verzamelingen ("Boek 1-3"): niet
     "rename": true}                        # e-books hernoemen naar "Titel - Schrijver.epub"

Zonder rij gelden de standaarden hieronder.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken.formats import AUDIO, DEFAULT_AUDIO, DEFAULT_EBOOK, EBOOK, MARC, Prefs
from app.models import Setting

SETTING = "boeken"
LANGUAGES = tuple(MARC)


@dataclass
class BookSettings:
    languages: tuple[str, ...] = ("nl", "en")
    ebook_formats: tuple[str, ...] = DEFAULT_EBOOK
    audio_formats: tuple[str, ...] = DEFAULT_AUDIO
    min_seeders: int = 1
    min_editions: int = 1
    skip_no_year: bool = True
    skip_sets: bool = True
    rename: bool = True

    def prefs(self) -> Prefs:
        return Prefs(
            languages=self.languages,
            ebook_formats=self.ebook_formats,
            audio_formats=self.audio_formats,
            min_seeders=self.min_seeders,
        )

    def marc(self) -> set[str]:
        """De talen zoals Open Library ze schrijft (dut, eng)."""
        return {MARC[c] for c in self.languages if c in MARC}

    def view(self) -> dict[str, Any]:
        out = asdict(self)
        return {k: list(v) if isinstance(v, tuple) else v for k, v in out.items()}


def _pick(value: Any, allowed: tuple[str, ...], fallback: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(value, list):
        return fallback
    return tuple(dict.fromkeys(v for v in value if isinstance(v, str) and v in allowed))


def _int(value: Any, fallback: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return fallback
    return max(low, min(high, value))


def clean(value: Any) -> BookSettings:
    """Een opgeslagen of gestuurde waarde → geldige instellingen (onbekend valt weg)."""
    d = value if isinstance(value, dict) else {}
    base = BookSettings()
    return BookSettings(
        languages=_pick(d.get("languages"), LANGUAGES, base.languages),
        # Geen enkel formaat aan kan niet: dan de standaard
        ebook_formats=_pick(d.get("ebook_formats"), EBOOK, base.ebook_formats)
        or base.ebook_formats,
        audio_formats=_pick(d.get("audio_formats"), AUDIO, base.audio_formats)
        or base.audio_formats,
        min_seeders=_int(d.get("min_seeders"), base.min_seeders, 0, 1000),
        min_editions=_int(d.get("min_editions"), base.min_editions, 0, 1000),
        skip_no_year=bool(d.get("skip_no_year", base.skip_no_year)),
        skip_sets=bool(d.get("skip_sets", base.skip_sets)),
        rename=bool(d.get("rename", base.rename)),
    )


async def load(session: AsyncSession) -> BookSettings:
    row = await session.get(Setting, SETTING)
    return clean(row.value if row is not None else None)


async def store(session: AsyncSession, value: BookSettings) -> None:
    row = await session.get(Setting, SETTING)
    data = value.view()
    if row is None:
        session.add(Setting(key=SETTING, value=data))
    else:
        row.value = data
    await session.commit()
