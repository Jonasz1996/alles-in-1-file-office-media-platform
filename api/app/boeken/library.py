"""De boom van een bibliotheek Boeken: wat er op schijf staat, gekoppeld aan schrijvers en boeken.

Zoals Readarr het zet: per schrijver een map, daarin per boek een map (of een los bestand).
Ook goed: een map per reeks met daarin de boeken (`Schrijver/Reeks/Titel/`), een luisterboek in
delen (`Titel/CD1/…`), en losse bestanden in de hoofdmap (`Schrijver - Titel.epub`).

- `read_tree` leest alles onder de hoofdmap in één recursieve query (levend, hooguit
  `MAX_DEPTH` diep en `MAX_NODES` knopen) en maakt er `Entry`'s van: één per boek op schijf.
- `match` (zuiver) koppelt elke entry aan een boek: eerst op het bewaarde pad, dan op de titel
  (zonder jaar, haakjes en de naam van de schrijver) bij de schrijver van de map.
- `sync` bewaart wat `match` vond (het pad van boek en schrijver) en maakt van wat niet herkend
  is een schrijver en een boek ("lokaal", niet gevolgd: het staat er al). Zo staat alles wat op
  schijf staat ook in de lijst; Open Library vult de gegevens later aan (engine).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import Integer, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken import formats
from app.models import Book, BookAuthor, MediaLibrary, Node

MAX_DEPTH = 6
MAX_NODES = 200_000
PART = re.compile(r"(?i)^(?:cd|dis[ck]|part|deel|schijf|disc)\s*\d+\b|^\d{1,3}$")
YEAR = re.compile(r"[\(\[]\s*(1[0-9]{3}|20[0-9]{2})\s*[\)\]]")
SERIES_NR = re.compile(r"^(\d{1,3})(?:\s*[-–.]\s*|\s+)(\S.*)$")  # "01 - Titel", "2. Titel"
BRACKETS = re.compile(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]\s*")


@dataclass
class BookFile:
    id: uuid.UUID
    name: str
    size: int
    blob_id: str | None
    kind: str  # ebook | audiobook
    format: str  # de extensie (epub, m4b, …)
    rel: str = ""  # het pad binnen de map van het boek ("CD1/01.mp3"); een los bestand: de naam
    modified_at: datetime | None = None
    folder_id: uuid.UUID | None = None  # de map waar het bestand in staat (de viewer, 13-12)


@dataclass
class Entry:
    """Eén boek op schijf: een map of een los bestand."""

    node_id: uuid.UUID
    name: str
    dir: bool
    path: str  # relatief aan de hoofdmap
    author_dir: str | None  # de map van de schrijver (None: los in de hoofdmap)
    files: list[BookFile] = field(default_factory=list)
    cover_blob: str | None = None
    modified_at: datetime | None = None
    folder_id: uuid.UUID | None = None  # de map zelf, of bij een los bestand de map erboven

    @property
    def kinds(self) -> set[str]:
        return {f.kind for f in self.files}

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


@dataclass
class Tree:
    root_id: uuid.UUID
    authors: dict[str, uuid.UUID] = field(default_factory=dict)  # map van de schrijver → knoop
    entries: list[Entry] = field(default_factory=list)
    truncated: bool = False


@dataclass
class _Row:
    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    kind: str
    size: int
    blob_id: str | None
    modified_at: datetime | None


async def read_tree(session: AsyncSession, library: MediaLibrary) -> Tree:
    start = select(
        Node.id.label("id"),
        Node.parent_id.label("parent_id"),
        Node.name.label("name"),
        Node.kind.label("kind"),
        Node.size.label("size"),
        Node.blob_id.label("blob_id"),
        Node.modified_at.label("modified_at"),
        literal(0, type_=Integer).label("depth"),
    ).where(Node.id == library.root_id)
    tree = start.cte("book_tree", recursive=True)
    child = select(
        Node.id,
        Node.parent_id,
        Node.name,
        Node.kind,
        Node.size,
        Node.blob_id,
        Node.modified_at,
        (tree.c.depth + 1),
    ).where(Node.parent_id == tree.c.id, Node.deleted_at.is_(None), tree.c.depth < MAX_DEPTH)
    tree = tree.union_all(child)
    result = await session.execute(
        select(
            tree.c.id,
            tree.c.parent_id,
            tree.c.name,
            tree.c.kind,
            tree.c.size,
            tree.c.blob_id,
            tree.c.modified_at,
        )
        .where(tree.c.depth > 0)
        .limit(MAX_NODES + 1)
    )
    rows = [_Row(*r) for r in result.all()]
    out = build(library.root_id, rows[:MAX_NODES])
    out.truncated = len(rows) > MAX_NODES
    return out


def build(root_id: uuid.UUID, rows: list[_Row]) -> Tree:
    """De entries uit de knopen onder de hoofdmap (zuiver, voor de tests)."""
    kids: dict[uuid.UUID | None, list[_Row]] = {}
    for r in rows:
        kids.setdefault(r.parent_id, []).append(r)
    for children in kids.values():
        children.sort(key=lambda r: r.name.casefold())
    tree = Tree(root_id=root_id)

    def files_under(node: _Row) -> list[BookFile]:
        found: list[BookFile] = []
        stack: list[tuple[_Row, str]] = [(node, "")]
        while stack:
            cur, prefix = stack.pop()
            for c in kids.get(cur.id, []):
                if c.kind == "dir":
                    stack.append((c, f"{prefix}{c.name}/"))
                elif (kind := formats.kind_of(c.name)) is not None:
                    found.append(_file(c, kind, f"{prefix}{c.name}"))
        found.sort(key=lambda f: f.rel.casefold())
        return found

    def cover_in(node: _Row) -> str | None:
        for c in kids.get(node.id, []):
            if c.kind == "file" and c.blob_id and formats.is_cover(c.name):
                return c.blob_id
        return None

    def entry(node: _Row, path: str, author_dir: str | None) -> Entry | None:
        if node.kind == "file":
            kind = formats.kind_of(node.name)
            if kind is None:
                return None
            return Entry(
                node.id, node.name, False, path, author_dir, [_file(node, kind)], None,
                node.modified_at, node.parent_id,
            )  # fmt: skip
        found = files_under(node)
        if not found:
            return None
        return Entry(node.id, node.name, True, path, author_dir, found, cover_in(node),
                     node.modified_at, node.id)  # fmt: skip

    def is_book_dir(node: _Row, author: str | None = None) -> bool:
        """Een map met boekbestanden erin, of alleen delen (CD1, Deel 2, 01) eronder. Een map
        met e-books met verschillende titels ("01 - Titel.epub", "02 - Andere.epub") is een
        reeks: elk bestand een boek. Audiobestanden met verschillende namen zijn hoofdstukken.
        Eén boek blijft het als de namen een titel delen ("Schrijver - Titel.mobi" naast
        "Titel - Schrijver.epub", bv. na een upgrade), of als elk bestand een ander formaat
        heeft zonder nummer vooraan."""
        children = kids.get(node.id, [])
        files = [c for c in children if c.kind == "file" and formats.kind_of(c.name)]
        if files:
            if any(formats.kind_of(c.name) == "audiobook" for c in files):
                return True
            if len({formats.squash(c.name.rsplit(".", 1)[0]) for c in files}) <= 1:
                return True
            keys = [title_keys(c.name, author, True) for c in files]
            if set.intersection(*keys):
                return True
            exts = [formats.ext_of(c.name) for c in files]
            numbered = any(re.match(r"^\s*\d", c.name) for c in files)
            return len(set(exts)) == len(exts) <= 4 and not numbered
        subdirs = [c for c in children if c.kind == "dir"]
        return bool(subdirs) and all(PART.match(c.name.strip()) for c in subdirs)

    for top in kids.get(root_id, []):
        if top.kind == "file":
            e = entry(top, top.name, None)
            if e is not None:
                tree.entries.append(e)
            continue
        tree.authors[top.name] = top.id
        for item in kids.get(top.id, []):
            path = f"{top.name}/{item.name}"
            if item.kind == "file" or is_book_dir(item, top.name):
                e = entry(item, path, top.name)
                if e is not None:
                    tree.entries.append(e)
                continue
            # Een map per reeks: elk ding eronder is een boek
            for sub in kids.get(item.id, []):
                e = entry(sub, f"{path}/{sub.name}", top.name)
                if e is not None:
                    tree.entries.append(e)
    return tree


def _file(row: _Row, kind: str, rel: str = "") -> BookFile:
    return BookFile(row.id, row.name, int(row.size or 0), row.blob_id, kind,
                    formats.ext_of(row.name), rel or row.name, row.modified_at,
                    row.parent_id)  # fmt: skip


# --- koppelen ---------------------------------------------------------------------------------


def title_keys(name: str, author: str | None, is_file: bool) -> set[str]:
    """De mogelijke titels in een map- of bestandsnaam, gesquasht: het geheel zonder jaar en
    haakjes, en elk deel rond " - " (Schrijver - Titel, Titel - Schrijver, Reeks 08 - Titel)."""
    if is_file and "." in name:
        name = name.rsplit(".", 1)[0]
    name = BRACKETS.sub(" ", name).strip()
    keys = {formats.squash(name)}
    for part in re.split(r"\s+[-–]\s+", name):
        keys.add(formats.squash(part))
        # "Discworld 08" of "08 Titel": een nummer vooraan of achteraan weg
        keys.add(formats.squash(re.sub(r"^\d+[\s.]+|[\s.]+\d+$", "", part.strip())))
    if author:
        keys.discard(formats.squash(author))
    keys.discard("")
    return keys


def year_in(name: str) -> int | None:
    m = YEAR.search(name)
    return int(m.group(1)) if m else None


def author_keys(author: BookAuthor) -> set[str]:
    keys = {formats.squash(author.name), formats.squash(author.sort_name)}
    parts = author.name.split()
    if len(parts) > 1:  # "Pratchett, Terry" en "Pratchett Terry"
        keys.add(formats.squash(parts[-1] + " " + " ".join(parts[:-1])))
    keys.discard("")
    return keys


def book_keys(book: Book) -> set[str]:
    out = set()
    for t in [book.title, *(book.alt_titles or [])]:
        if isinstance(t, str):
            out.add(formats.squash(t))
            out.add(formats.squash(formats.clean_title(t)))
            out.add(formats.squash(BRACKETS.sub(" ", t)))
    out.discard("")
    return out


@dataclass
class Matched:
    books: dict[uuid.UUID, list[Entry]] = field(default_factory=dict)
    authors: dict[str, BookAuthor] = field(default_factory=dict)  # map → schrijver
    unmatched: list[Entry] = field(default_factory=list)


def match(tree: Tree, authors: list[BookAuthor], books: list[Book]) -> Matched:
    out = Matched()
    by_path = {b.path.casefold(): b for b in books if b.path}
    # Na samenvoegen: de paden van het boek dat erin opging (ids["paths"])
    for b in books:
        for alias in (b.ids or {}).get("paths") or []:
            if isinstance(alias, str) and alias:
                by_path.setdefault(alias.casefold(), b)
    by_author: dict[uuid.UUID, list[Book]] = {}
    for b in books:
        by_author.setdefault(b.author_id, []).append(b)
    author_by_path = {a.path.casefold(): a for a in authors if a.path}
    # Na samenvoegen: de mappen van de schrijver die erin opging (ids["paths"])
    for a in authors:
        for alias in (a.ids or {}).get("paths") or []:
            if isinstance(alias, str) and alias:
                author_by_path.setdefault(alias.casefold(), a)
    author_by_key: dict[str, BookAuthor] = {}
    for a in authors:
        for k in author_keys(a):
            author_by_key.setdefault(k, a)
    for dir_name in tree.authors:
        a = author_by_path.get(dir_name.casefold()) or author_by_key.get(formats.squash(dir_name))
        if a is not None:
            out.authors[dir_name] = a
    for e in tree.entries:
        book = by_path.get(e.path.casefold())
        if book is None:
            author = out.authors.get(e.author_dir) if e.author_dir else None
            pool = by_author.get(author.id, []) if author is not None else books
            keys = title_keys(e.name, author.name if author else None, not e.dir)
            book = next((b for b in pool if book_keys(b) & keys), None)
        if book is None:
            out.unmatched.append(e)
        else:
            out.books.setdefault(book.id, []).append(e)
    return out


# --- bewaren ----------------------------------------------------------------------------------


@dataclass
class SyncResult:
    tree: Tree
    matched: Matched
    new_authors: int = 0
    new_books: int = 0


def _guess_author_title(stem: str) -> tuple[str, str]:
    """ "Schrijver - Titel" (een los bestand in de hoofdmap); zonder streepje: onbekend."""
    stem = BRACKETS.sub(" ", stem).strip()
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        return a.strip() or "Onbekend", t.strip() or stem
    return "Onbekend", stem


def _clean_name(name: str) -> str:
    name = BRACKETS.sub(" ", name).strip()
    return re.sub(r"\s+", " ", name)[:500] or "Onbekend"


async def sync(session: AsyncSession, library: MediaLibrary) -> SyncResult:
    """Lees de boom, bewaar de paden en maak wat niet herkend is aan (zie boven)."""
    tree = await read_tree(session, library)
    authors = list(
        await session.scalars(select(BookAuthor).where(BookAuthor.library_id == library.id))
    )
    books = list(await session.scalars(select(Book).where(Book.library_id == library.id)))
    m = match(tree, authors, books)
    result = SyncResult(tree, m)
    by_id = {b.id: b for b in books}
    for book_id, entries in m.books.items():
        book = by_id[book_id]
        paths = {e.path for e in entries}
        if book.path not in paths:
            book.path = entries[0].path[:1000]
    for dir_name, author in m.authors.items():
        if author.path is None or author.path not in tree.authors:
            author.path = dir_name[:255]
    # Niet herkend: een schrijver per map (of uit de naam van het bestand) en een boek
    new_by_dir: dict[str, BookAuthor] = {}
    new_books: dict[tuple[uuid.UUID, str], Book] = {}
    known = {k: a for a in authors for k in author_keys(a)}
    for e in m.unmatched:
        series = pos = None
        if e.author_dir is not None:
            author = m.authors.get(e.author_dir) or new_by_dir.get(e.author_dir)
            name, title = (
                _clean_name(e.author_dir),
                _clean_name(e.name.rsplit(".", 1)[0] if not e.dir else e.name),
            )
            # "Schrijver - Titel" in de map van de schrijver: de titel zonder de naam
            parts = [p.strip() for p in re.split(r"\s+[-–]\s+", title) if p.strip()]
            if len(parts) > 1:
                rest = [p for p in parts if formats.squash(p) != formats.squash(name)]
                title = " - ".join(rest) or title
            # Schrijver/Reeks/01 - Titel: de reeks en het nummer
            segments = e.path.split("/")
            if len(segments) == 3:
                series = _clean_name(segments[1])[:300]
                numbered = SERIES_NR.match(title)
                if numbered:
                    pos, title = str(int(numbered.group(1))), numbered.group(2).strip()
        else:
            name, title = _guess_author_title(e.name.rsplit(".", 1)[0] if not e.dir else e.name)
            author = known.get(formats.squash(name)) or new_by_dir.get("\0" + name.casefold())
        if author is None:
            author = BookAuthor(
                id=uuid.uuid4(),
                library_id=library.id,
                name=name[:300],
                sort_name=sort_name(name)[:300],
                path=e.author_dir[:255] if e.author_dir else None,
                monitored=False,
                monitor_new="none",
                want=_want_of(e.kinds),
                source="lokaal",
                ids={},
            )
            session.add(author)
            await session.flush()  # geen relationship: eerst de schrijver, dan zijn boeken
            result.new_authors += 1
            known.update({k: author for k in author_keys(author)})
            new_by_dir[e.author_dir if e.author_dir else "\0" + name.casefold()] = author
        same = new_books.get((author.id, formats.squash(title)))
        if same is not None:  # "Titel.epub" en "Titel.mobi": één boek
            same.want = _want_of(e.kinds | _kinds(same.want))
            m.books.setdefault(same.id, []).append(e)
            continue
        book = Book(
            id=uuid.uuid4(),
            library_id=library.id,
            author_id=author.id,
            title=title[:500],
            alt_titles=[],
            year=year_in(e.name),
            series=series,
            series_pos=pos,
            monitored=False,
            want=_want_of(e.kinds),
            path=e.path[:1000],
            source="lokaal",
            ids={},
        )
        session.add(book)
        new_books[(author.id, formats.squash(title))] = book
        m.books.setdefault(book.id, []).append(e)
        result.new_books += 1
    await session.commit()
    return result


def _kinds(want: str) -> set[str]:
    return {"ebook", "audiobook"} if want == "both" else {want}


def _want_of(kinds: set[str]) -> str:
    if kinds == {"audiobook"}:
        return "audiobook"
    if kinds == {"ebook", "audiobook"}:
        return "both"
    return "ebook"


def sort_name(name: str) -> str:
    """ "Terry Pratchett" → "Pratchett, Terry" (zoals Readarr sorteert)."""
    parts = name.split()
    if len(parts) < 2 or "," in name:
        return name
    return f"{parts[-1]}, {' '.join(parts[:-1])}"


@dataclass
class Present:
    """Wat er van een boek op schijf staat."""

    ebook: bool = False
    audio: bool = False
    size: int = 0
    files: list[BookFile] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    cover_blob: str | None = None  # cover.jpg in de map
    first_ebook_blob: str | None = None  # het e-book zelf (zijn voorbeeld is de hoes)

    @property
    def formats(self) -> list[str]:
        return [k for k, on in (("ebook", self.ebook), ("audiobook", self.audio)) if on]


def presence(matched: Matched) -> dict[uuid.UUID, Present]:
    out: dict[uuid.UUID, Present] = {}
    for book_id, entries in matched.books.items():
        p = Present(entries=entries)
        for e in entries:
            p.files.extend(e.files)
            p.cover_blob = p.cover_blob or e.cover_blob
        p.ebook = any(f.kind == "ebook" for f in p.files)
        p.audio = any(f.kind == "audiobook" for f in p.files)
        p.size = sum(f.size for f in p.files)
        p.first_ebook_blob = next(
            (f.blob_id for f in p.files if f.kind == "ebook" and f.format in ("epub", "pdf")),
            None,
        )
        out[book_id] = p
    return out


def missing(book: Book, present: Present | None) -> list[str]:
    """De formaten die het boek wil en die er nog niet zijn."""
    want = ["ebook", "audiobook"] if book.want == "both" else [book.want]
    have = set(present.formats) if present else set()
    return [w for w in want if w not in have]


def best_rank(present: Present | None, kind: str, order: tuple[str, ...]) -> int | None:
    """De plek in de volgorde van het beste bestand van deze soort (0 = het beste formaat), of
    None als er geen is. Een formaat dat niet in de lijst staat, telt als het slechtste."""
    found = [f.format for f in (present.files if present else []) if f.kind == kind]
    if not found:
        return None
    return min(formats.rank(f, order) for f in found)


def upgrades(book: Book, present: Present | None, conf) -> dict[str, int]:
    """De soorten die er zijn maar nog niet goed genoeg (de cutoff van Readarr): soort → de plek
    van wat er nu staat (een upgrade moet beter zijn). Leeg als upgraden uit staat."""
    if not getattr(conf, "upgrade", False):
        return {}
    want = ["ebook", "audiobook"] if book.want == "both" else [book.want]
    out: dict[str, int] = {}
    for kind in want:
        best = best_rank(present, kind, conf.order(kind))
        if best is not None and best > conf.cutoff(kind):
            out[kind] = best
    return out
