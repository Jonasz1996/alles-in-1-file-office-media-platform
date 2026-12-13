"""Mijn boeken (plugin boeken, deel 2 van Readarr uitzetten, 13-12; migratie 0065).

Per gebruiker en boek één rij (BookRead): de status (wil lezen, aan het lezen, gelezen, gestopt),
sterren, wanneer hij begon en klaar was, hoe ver hij is (percent) en zijn plek in het e-book
(place). Wat een gebruiker mag zien, kijkt de router na (de bibliotheek moet hij zien); hier
alleen de regels:

- "gelezen" zonder einddatum krijgt vandaag, en 100 %; "aan het lezen" zonder begindatum ook
  vandaag;
- de lezer bewaart de plek (place); zonder rij wordt het boek dan "aan het lezen";
- samenvoegen (manage.merge_books) neemt de rijen van het oude boek mee: wie op allebei iets
  had, houdt het verste (gelezen > aan het lezen > gestopt > wil lezen) en vult de rest aan;
- een CSV van Goodreads of The StoryGraph zet de status, sterren, data en recensie van boeken
  die al in een bibliotheek staan (op ISBN, anders titel en schrijver). Wat niet gevonden wordt,
  komt terug als lijst (toevoegen kan via Lijsten, die dezelfde CSV leest).

Luisteren: de voortgang van een luisterboek is die van de muziekspeler (de kijkvoortgang per
bestand, app/media/progress.py). resume() kiest waar het verder gaat.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken import formats
from app.boeken.lists import MAX_CSV, ListError, _isbn
from app.models import Book, BookAuthor, BookRead

STATUSES = ("want", "reading", "read", "stopped")
# Hoe ver een status is (samenvoegen houdt de verste)
RANK = {"want": 0, "stopped": 1, "reading": 2, "read": 3}
MAX_NOTE = 5000
MAX_UNMATCHED = 50
# Plekken in een e-book: hoofdstuk en een fractie (0-1) daarin
MAX_CHAPTER = 100_000

# Goodreads "Exclusive Shelf" en StoryGraph "Read Status"
SHELF = {
    "read": "read",
    "currently-reading": "reading",
    "to-read": "want",
    "did-not-finish": "stopped",
    "dnf": "stopped",
    "paused": "reading",
}


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return now().date()


def clean_place(raw: Any) -> dict[str, Any] | None:
    """Een plek uit de database of van de client: alleen node, chapter en fraction."""
    if not isinstance(raw, dict):
        return None
    try:
        node = str(uuid.UUID(str(raw.get("node"))))
        chapter = int(raw.get("chapter") or 0)
        fraction = float(raw.get("fraction") or 0.0)
    except (TypeError, ValueError):
        return None
    if not 0 <= chapter <= MAX_CHAPTER or not 0.0 <= fraction <= 1.0:
        return None
    return {"node": node, "chapter": chapter, "fraction": round(fraction, 5)}


def apply(
    row: BookRead,
    *,
    status: str,
    stars: int | None,
    started_on: date | None,
    finished_on: date | None,
    percent: float | None,
    note: str | None,
    on: date,
) -> None:
    """De velden van PUT …/mijn op een rij, met de regels voor de data en het percentage."""
    if status not in STATUSES:
        raise ValueError(status)
    row.status = status
    row.stars = stars if stars is None or 1 <= stars <= 5 else None
    row.started_on = started_on
    row.finished_on = finished_on
    row.note = (note or "").strip()[:MAX_NOTE] or None
    if percent is not None:
        row.percent = max(0.0, min(100.0, float(percent)))
    if status == "reading" and row.started_on is None:
        row.started_on = on
    if status == "read":
        row.finished_on = row.finished_on or on
        row.percent = 100.0
    row.updated_at = now()


async def get(session: AsyncSession, user_id: uuid.UUID, book_id: uuid.UUID) -> BookRead | None:
    return await session.get(BookRead, (user_id, book_id))


async def set_place(
    session: AsyncSession,
    user_id: uuid.UUID,
    book_id: uuid.UUID,
    place: dict[str, Any],
    percent: float,
) -> BookRead:
    """De lezer bewaart waar je bent. Zonder rij (of met "wil lezen") wordt het "aan het
    lezen", met vandaag als begindatum. Commit niet."""
    row = await get(session, user_id, book_id)
    if row is None:
        row = BookRead(user_id=user_id, book_id=book_id, status="reading", percent=0.0)
        session.add(row)
    if row.status == "want":
        row.status = "reading"
    if row.status == "reading" and row.started_on is None:
        row.started_on = today()
    row.place = clean_place(place)
    if row.status != "read":
        row.percent = max(0.0, min(100.0, round(float(percent), 2)))
    row.updated_at = now()
    return row


def _combine(keep: BookRead, gone: BookRead) -> None:
    """Twee rijen van één gebruiker voor hetzelfde (samengevoegde) boek: de verste status, en
    wat keep niet heeft uit gone."""
    if RANK.get(gone.status, 0) > RANK.get(keep.status, 0):
        keep.status = gone.status
        keep.place = gone.place or keep.place
    keep.stars = keep.stars or gone.stars
    keep.started_on = min(
        (d for d in (keep.started_on, gone.started_on) if d is not None), default=None
    )
    keep.finished_on = keep.finished_on or gone.finished_on
    keep.percent = max(keep.percent or 0.0, gone.percent or 0.0)
    keep.note = keep.note or gone.note
    keep.place = keep.place or gone.place
    keep.updated_at = now()


async def move(session: AsyncSession, old: uuid.UUID, new: uuid.UUID) -> None:
    """Samenvoegen: de rijen van het oude boek gaan naar het nieuwe. Commit niet."""
    rows = list(await session.scalars(select(BookRead).where(BookRead.book_id == old)))
    if not rows:
        return
    have = {
        r.user_id: r
        for r in await session.scalars(
            select(BookRead).where(
                BookRead.book_id == new, BookRead.user_id.in_([r.user_id for r in rows])
            )
        )
    }
    for row in rows:
        target = have.get(row.user_id)
        if target is None:
            session.add(
                BookRead(
                    user_id=row.user_id,
                    book_id=new,
                    status=row.status,
                    stars=row.stars,
                    started_on=row.started_on,
                    finished_on=row.finished_on,
                    percent=row.percent,
                    place=row.place,
                    note=row.note,
                    updated_at=row.updated_at,
                )
            )
        else:
            _combine(target, row)
        await session.delete(row)
    await session.flush()


# --- statistieken -----------------------------------------------------------------------------


@dataclass
class Year:
    year: int
    books: int = 0
    pages: int = 0


def counts(rows: list[BookRead]) -> dict[str, int]:
    out = dict.fromkeys(STATUSES, 0)
    for r in rows:
        if r.status in out:
            out[r.status] += 1
    return out


def years(rows: list[BookRead], pages: dict[uuid.UUID, int | None]) -> list[Year]:
    """Gelezen per jaar (op de einddatum), het nieuwste jaar eerst."""
    out: dict[int, Year] = {}
    for r in rows:
        if r.status != "read" or r.finished_on is None:
            continue
        y = out.setdefault(r.finished_on.year, Year(r.finished_on.year))
        y.books += 1
        y.pages += pages.get(r.book_id) or 0
    return sorted(out.values(), key=lambda y: -y.year)


# --- luisteren --------------------------------------------------------------------------------


def natural(text: str) -> list[Any]:
    """Sorteren zoals een mens: "2.mp3" vóór "10.mp3"."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", text)]


@dataclass
class Track:
    node_id: uuid.UUID
    position_ms: int = 0
    duration_ms: int = 0
    watched: bool = False
    updated_at: datetime | None = None


def resume(tracks: list[Track]) -> tuple[int, int]:
    """Waar luisteren verder gaat: (index, positie in ms). Het laatst beluisterde bestand op zijn
    plek; was dat uit, dan het volgende vanaf het begin; alles uit of nog niets: vooraan."""
    heard = [(t.updated_at, i) for i, t in enumerate(tracks) if t.updated_at is not None]
    if not heard:
        return 0, 0
    _when, i = max(heard)
    t = tracks[i]
    if t.watched:
        return (i + 1, 0) if i + 1 < len(tracks) else (0, 0)
    return i, max(0, t.position_ms)


# --- importeren uit Goodreads of The StoryGraph -------------------------------------------------


@dataclass
class Entry:
    title: str
    author: str
    isbn: str | None = None
    status: str | None = None
    stars: int | None = None
    started_on: date | None = None
    finished_on: date | None = None
    note: str | None = None


def _date(value: Any) -> date | None:
    """2021/03/15, 2021-03-15 of 2021/3/5."""
    m = re.match(r"\s*(\d{4})[/-](\d{1,2})[/-](\d{1,2})", str(value or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


RANGE = re.compile(r"\s*(\d{4}/\d{1,2}/\d{1,2})\s*-\s*\d{4}/\d{1,2}/\d{1,2}")


def _stars(value: Any) -> int | None:
    """Goodreads: 0-5 (0 = geen); StoryGraph: 4.5 of 3.75 (afgerond)."""
    try:
        n = float(str(value or "").strip().replace(",", "."))
    except ValueError:
        return None
    if n <= 0:
        return None
    return max(1, min(5, int(n + 0.5)))


def parse_csv(text: str) -> list[Entry]:
    """Een export van Goodreads (Title, Author, ISBN13, My Rating, Date Read, Exclusive Shelf,
    My Review) of The StoryGraph (Title, Authors, ISBN/UID, Star Rating, Last Date Read,
    Dates Read, Read Status, Review)."""
    if len(text) > MAX_CSV:
        raise ListError("het bestand is te groot (hooguit 4 MB)")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = {f.strip().lower(): f for f in reader.fieldnames or []}
    title_f = fields.get("title")
    author_f = fields.get("author") or fields.get("authors")
    if title_f is None or author_f is None:
        raise ListError("geen export van Goodreads of The StoryGraph (kolommen Title en Author)")
    isbn_fs = [fields[f] for f in ("isbn13", "isbn", "isbn/uid") if f in fields]
    shelf_f = fields.get("exclusive shelf") or fields.get("read status")
    stars_f = fields.get("my rating") or fields.get("star rating")
    read_f = fields.get("date read") or fields.get("last date read")
    dates_f = fields.get("dates read")
    note_f = fields.get("my review") or fields.get("review")
    out: list[Entry] = []
    for row in reader:
        title = (row.get(title_f) or "").strip()
        if not title:
            continue
        shelf = (row.get(shelf_f) or "").strip().lower() if shelf_f else ""
        started = finished = None
        if dates_f and row.get(dates_f):
            # "2021/01/01-2021/03/15" (meer keren gelezen: komma's ertussen)
            span = RANGE.match(str(row.get(dates_f)).split(",")[0])
            started = _date(span.group(1)) if span else None
        if read_f:
            finished = _date(row.get(read_f))
        note = (row.get(note_f) or "").strip() if note_f else ""
        out.append(
            Entry(
                title=title[:500],
                author=(row.get(author_f) or "").split(",")[0].strip()[:300],
                isbn=next((i for i in (_isbn(row.get(f)) for f in isbn_fs) if i), None),
                status=SHELF.get(shelf),
                stars=_stars(row.get(stars_f)) if stars_f else None,
                started_on=started,
                finished_on=finished,
                note=re.sub(r"<br\s*/?>", "\n", note)[:MAX_NOTE] or None,
            )
        )
    return out


def _title_keys(title: str) -> set[str]:
    """Een titel als "Mort (Discworld, #4)" is ook "Mort"; een ondertitel mag weg."""
    bare = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()
    keys = {formats.squash(title), formats.squash(bare), formats.squash(formats.clean_title(bare))}
    keys.discard("")
    return keys


def _surname(name: str) -> str:
    parts = name.replace(",", " ").split()
    return formats.squash(parts[-1]) if parts else ""


@dataclass
class Index:
    isbn: dict[str, Book] = field(default_factory=dict)
    title: dict[tuple[str, str], Book] = field(default_factory=dict)
    # Per titel de boeken met de achternaam van hun schrijver ("J. Rowling" = "J.K. Rowling")
    only_title: dict[str, list[tuple[Book, str]]] = field(default_factory=dict)

    @classmethod
    def of(cls, books: list[Book], authors: dict[uuid.UUID, BookAuthor]) -> Index:
        out = cls()
        for b in books:
            if b.isbn:
                out.isbn.setdefault(b.isbn.upper(), b)
            a = authors.get(b.author_id)
            who = formats.squash(a.name) if a is not None else ""
            surname = _surname(a.name) if a is not None else ""
            for t in [b.title, *(x for x in b.alt_titles or [] if isinstance(x, str))]:
                for key in _title_keys(t):
                    out.title.setdefault((key, who), b)
                    out.only_title.setdefault(key, []).append((b, surname))
        return out

    def find(self, e: Entry) -> Book | None:
        if e.isbn and e.isbn.upper() in self.isbn:
            return self.isbn[e.isbn.upper()]
        who = formats.squash(e.author)
        for key in _title_keys(e.title):
            if (key, who) in self.title:
                return self.title[(key, who)]
        # Dezelfde titel en achternaam, als dat maar één boek kan zijn
        surname = _surname(e.author)
        for key in _title_keys(e.title):
            found = {b.id: b for b, s in self.only_title.get(key, []) if s and s == surname}
            if len(found) == 1:
                return next(iter(found.values()))
        return None


def take(row: BookRead, e: Entry) -> bool:
    """Wat de export weet, op de rij (wat leeg is, blijft). True als er iets veranderde."""
    before = (row.status, row.stars, row.started_on, row.finished_on, row.note, row.percent)
    if e.status:
        row.status = e.status
    row.stars = e.stars or row.stars
    row.started_on = e.started_on or row.started_on
    row.finished_on = e.finished_on or row.finished_on
    row.note = e.note or row.note
    if row.status == "read":
        row.percent = 100.0
    changed = before != (row.status, row.stars, row.started_on, row.finished_on, row.note,
                         row.percent)  # fmt: skip
    if changed:
        row.updated_at = now()
    return changed
