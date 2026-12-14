"""De instellingen van Boeken (geen migratie: de tabel setting, rij `boeken`).

    {"languages": ["nl", "en"],            # talen van releases en boeken (de eerste gaat voor)
     "ebook_formats": ["epub", "azw3", …],  # welke e-books, de beste eerst (kwaliteitsprofiel)
     "audio_formats": ["m4b", "mp3", …],    # welke luisterboeken, de beste eerst
     "min_seeders": 1,
     "upgrade": false,                      # een slechter formaat vervangen (cutoff van Readarr)
     "ebook_cutoff": "epub",                # verbeteren tot (dit of beter is goed genoeg)
     "audio_cutoff": "m4b",
     # metadataprofiel: welke boeken van een schrijver erbij komen
     "min_editions": 1, "min_pages": 0, "skip_no_year": true, "skip_no_isbn": false,
     "skip_sets": true, "skip_secondary": false, "unknown_language": true,
     "ignore_terms": ["…"],                 # een boek met een van deze woorden in de titel: niet
     # releaseprofiel: welke releases mogen
     "must_contain": [], "must_not_contain": [], "preferred": [],
     "max_ebook_mb": 400, "max_audio_mb": 12288,
     "rss": true,                           # elke 15 minuten de nieuwste releases bekijken
     "prefer_usenet": false,
     # naamgeving (bij importeren en bij Bestanden ordenen)
     "rename": true,
     "author_folder": "{Schrijver}", "book_folder": "{Titel} ({Jaar})",
     "file_name": "{Titel} - {Schrijver}"}

Zonder rij gelden de standaarden hieronder. Een woord in de lijsten mag een reguliere expressie
zijn tussen schuine strepen (`/^retail$/`), zoals bij Readarr.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken.formats import AUDIO, DEFAULT_AUDIO, DEFAULT_EBOOK, EBOOK, MARC, Prefs
from app.models import Setting

SETTING = "boeken"
LANGUAGES = tuple(MARC)
MAX_TERMS = 30
TERM_LEN = 100
TEMPLATE_LEN = 120
# De stukjes van een sjabloon (Nederlands en Engels)
TOKENS = (
    "Schrijver", "Author", "Titel", "Title", "Jaar", "Year", "Reeks", "Series", "Deel",
    "Part", "Taal", "Language", "ISBN",
)  # fmt: skip
_TOKEN = re.compile(r"\{([A-Za-z]+)\}")


@dataclass
class BookSettings:
    languages: tuple[str, ...] = ("nl", "en")
    ebook_formats: tuple[str, ...] = DEFAULT_EBOOK
    audio_formats: tuple[str, ...] = DEFAULT_AUDIO
    min_seeders: int = 1
    upgrade: bool = False
    ebook_cutoff: str = "epub"
    audio_cutoff: str = "m4b"
    min_editions: int = 1
    min_pages: int = 0
    skip_no_year: bool = True
    skip_no_isbn: bool = False
    skip_sets: bool = True
    skip_secondary: bool = False
    unknown_language: bool = True
    ignore_terms: tuple[str, ...] = ()
    must_contain: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    preferred: tuple[str, ...] = ()
    max_ebook_mb: int = 400
    max_audio_mb: int = 12 * 1024
    rss: bool = True
    prefer_usenet: bool = False
    rename: bool = True
    author_folder: str = "{Schrijver}"
    book_folder: str = "{Titel} ({Jaar})"
    file_name: str = "{Titel} - {Schrijver}"

    def prefs(self) -> Prefs:
        return Prefs(
            languages=self.languages,
            ebook_formats=self.ebook_formats,
            audio_formats=self.audio_formats,
            min_seeders=self.min_seeders,
            must_contain=self.must_contain,
            must_not_contain=self.must_not_contain,
            preferred=self.preferred,
            max_ebook=self.max_ebook_mb * 1024**2,
            max_audio=self.max_audio_mb * 1024**2,
            prefer_usenet=self.prefer_usenet,
        )

    def marc(self) -> set[str]:
        """De talen zoals Open Library ze schrijft (dut, eng)."""
        return {MARC[c] for c in self.languages if c in MARC}

    def order(self, kind: str) -> tuple[str, ...]:
        return self.audio_formats if kind == "audiobook" else self.ebook_formats

    def cutoff(self, kind: str) -> int:
        """De plek van "verbeteren tot" in de volgorde (0 = het beste formaat)."""
        order = self.order(kind)
        value = self.audio_cutoff if kind == "audiobook" else self.ebook_cutoff
        return order.index(value) if value in order else 0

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


def _bool(value: Any, fallback: bool) -> bool:
    return value if isinstance(value, bool) else fallback


def terms(value: Any) -> tuple[str, ...]:
    """Een lijst woorden: zonder lege, dubbele en te lange; een kapotte /regex/ valt weg. Een
    string met komma's (zoals Readarr ze soms geeft) mag ook."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return ()
    out: list[str] = []
    for v in value:
        if not isinstance(v, str):
            continue
        v = v.strip()
        if not v or len(v) > TERM_LEN or v.casefold() in (o.casefold() for o in out):
            continue
        if is_regex(v):
            try:
                re.compile(v[1:-1])
            except re.error:
                continue
        out.append(v)
    return tuple(out[:MAX_TERMS])


def is_regex(term: str) -> bool:
    return len(term) > 2 and term.startswith("/") and term.endswith("/")


def template(value: Any, fallback: str) -> str:
    """Een sjabloon met alleen bekende stukjes; leeg of onbekend: de standaard."""
    if not isinstance(value, str):
        return fallback
    value = " ".join(value.split())[:TEMPLATE_LEN]
    if not value or "/" in value or "\\" in value or ".." in value:
        return fallback
    names = _TOKEN.findall(value)
    if not names or any(n not in TOKENS for n in names):
        return fallback
    return value


def _cutoff(value: Any, order: tuple[str, ...], fallback: str) -> str:
    if isinstance(value, str) and value in order:
        return value
    return fallback if fallback in order else order[0]


def clean(value: Any) -> BookSettings:
    """Een opgeslagen of gestuurde waarde → geldige instellingen (onbekend valt weg)."""
    d = value if isinstance(value, dict) else {}
    base = BookSettings()
    # Geen enkel formaat aan kan niet: dan de standaard
    ebook = _pick(d.get("ebook_formats"), EBOOK, base.ebook_formats) or base.ebook_formats
    audio = _pick(d.get("audio_formats"), AUDIO, base.audio_formats) or base.audio_formats
    return BookSettings(
        languages=_pick(d.get("languages"), LANGUAGES, base.languages),
        ebook_formats=ebook,
        audio_formats=audio,
        min_seeders=_int(d.get("min_seeders"), base.min_seeders, 0, 1000),
        upgrade=_bool(d.get("upgrade"), base.upgrade),
        ebook_cutoff=_cutoff(d.get("ebook_cutoff"), ebook, base.ebook_cutoff),
        audio_cutoff=_cutoff(d.get("audio_cutoff"), audio, base.audio_cutoff),
        min_editions=_int(d.get("min_editions"), base.min_editions, 0, 1000),
        min_pages=_int(d.get("min_pages"), base.min_pages, 0, 5000),
        skip_no_year=_bool(d.get("skip_no_year"), base.skip_no_year),
        skip_no_isbn=_bool(d.get("skip_no_isbn"), base.skip_no_isbn),
        skip_sets=_bool(d.get("skip_sets"), base.skip_sets),
        skip_secondary=_bool(d.get("skip_secondary"), base.skip_secondary),
        unknown_language=_bool(d.get("unknown_language"), base.unknown_language),
        ignore_terms=terms(d.get("ignore_terms")),
        must_contain=terms(d.get("must_contain")),
        must_not_contain=terms(d.get("must_not_contain")),
        preferred=terms(d.get("preferred")),
        max_ebook_mb=_int(d.get("max_ebook_mb"), base.max_ebook_mb, 1, 10_000),
        max_audio_mb=_int(d.get("max_audio_mb"), base.max_audio_mb, 10, 100_000),
        rss=_bool(d.get("rss"), base.rss),
        prefer_usenet=_bool(d.get("prefer_usenet"), base.prefer_usenet),
        rename=_bool(d.get("rename"), base.rename),
        author_folder=template(d.get("author_folder"), base.author_folder),
        book_folder=template(d.get("book_folder"), base.book_folder),
        file_name=template(d.get("file_name"), base.file_name),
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
