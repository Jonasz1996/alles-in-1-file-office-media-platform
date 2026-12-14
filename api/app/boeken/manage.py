"""Beheren in Boeken (13-12, alles van Readarr): verwijderen (ook de bestanden, met een
uitsluiting), samenvoegen, veel tegelijk wijzigen (de "mass editor" van Readarr), Bestanden
ordenen en wat er bij het toevoegen van een schrijver gevolgd wordt.

Alles op schijf gaat via de gewone functies van Bestanden (`routers/files`), als de eigenaar van
de bibliotheek: naar de prullenbak (terug te halen), mappen maken, hernoemen en verplaatsen. Zo
kloppen de rechten, de meldingen aan open web-apps en de activiteit vanzelf.

- **Verwijderen**: een boek of schrijver uit de lijst. Met `files` gaan ook de mappen en
  bestanden naar de prullenbak; met `exclude` komt het boek niet terug bij het vernieuwen (de
  lijst `skip` van de schrijver) en de schrijver niet via een lijst (`lists.exclude_author`).
- **Samenvoegen**: twee boeken ("Mort" uit Readarr en "Mort" van Open Library) of twee
  schrijvers ("Terry Pratchett" en "Pratchett, Terry"). Wat het ene mist, komt van het andere;
  de downloads, de mappen (`ids["paths"]`, zodat de scan ze blijft herkennen) en de uitsluitingen
  gaan mee.
- **Bulk**: volgen, niet volgen, formaat, zoeken, vernieuwen of verwijderen voor veel boeken of
  schrijvers tegelijk (hooguit `MAX_BULK`).
- **Ordenen**: de namen uit de sjablonen op de mappen en e-books zetten (`naming.plan`), eerst
  als voorbeeld, dan echt. Lege mappen die achterblijven, gaan naar de prullenbak.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.arr import qbit
from app.arr import settings as arr_settings
from app.boeken import engine, formats, library, naming, reading, usenet
from app.boeken import settings as book_settings
from app.config import Settings
from app.errors import fail
from app.models import Book, BookAuthor, BookGrab, MediaLibrary, Node, User

log = logging.getLogger("platform.boeken")

MAX_BULK = 2000
MAX_MOVES = 2000
MAX_ALIASES = 20
MONITOR = ("all", "future", "missing", "existing", "first", "latest", "none")
COPY_FIELDS = (
    "year", "release_date", "isbn", "language", "pages", "description", "series", "series_pos",
    "cover_id", "cover_url", "cover",
)  # fmt: skip


class ManageError(Exception):
    """Een vaste reden (409/422 in de router)."""


# --- de bestanden -------------------------------------------------------------------------------


async def owner_of(session: AsyncSession, lib: MediaLibrary) -> User | None:
    return await session.get(User, lib.owner_id)


async def trash_nodes(session: AsyncSession, lib: MediaLibrary, node_ids: list[uuid.UUID]) -> int:
    """Naar de prullenbak van de eigenaar van de bibliotheek; geeft hoeveel het lukte. Wat al weg
    is of niet mag, slaat hij over (de log zegt waarom)."""
    from app.routers import files

    owner = await owner_of(session, lib)
    if owner is None:
        return 0
    done = 0
    for node_id in dict.fromkeys(node_ids):
        try:
            await files.trash(node_id, owner, session)
        except HTTPException as exc:
            log.info("boeken: %s niet naar de prullenbak (%s)", node_id, exc.status_code)
            await session.rollback()
            continue
        done += 1
    return done


async def presence_of(
    session: AsyncSession, lib: MediaLibrary
) -> tuple[library.Tree, dict[uuid.UUID, library.Present]]:
    tree = await library.read_tree(session, lib)
    authors = list(await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id)))
    books = list(await session.scalars(select(Book).where(Book.library_id == lib.id)))
    return tree, library.presence(library.match(tree, authors, books))


def entry_nodes(present: library.Present | None) -> list[uuid.UUID]:
    """De knopen van een boek op schijf: zijn mappen en losse bestanden."""
    return [e.node_id for e in (present.entries if present else [])]


# --- downloads stoppen --------------------------------------------------------------------------


async def stop_grabs(session: AsyncSession, settings: Settings, book_ids: list[uuid.UUID]) -> None:
    """Lopende downloads van deze boeken stoppen (zo goed als het gaat): de torrent weg uit
    qBittorrent, de NZB weg uit SABnzbd of NZBGet, met wat er al binnen was."""
    if not book_ids:
        return
    rows = list(
        await session.scalars(
            select(BookGrab).where(BookGrab.book_id.in_(book_ids), BookGrab.state == "downloading")
        )
    )
    torrent = [g for g in rows if not engine.is_usenet(g)]
    nzb = [g for g in rows if engine.is_usenet(g)]
    if torrent:
        conf = await arr_settings.load_qbit(session, settings)
        if conf is not None:
            async with engine.http_client() as client:
                q = qbit.QBit(client, conf.url, conf.username, conf.password)
                try:
                    for g in torrent:
                        found = await q.torrents(category=conf.category, tag=engine.tag_of(g.id))
                        if found:
                            await q.delete([t.hash for t in found], files=True)
                except qbit.QBitError:
                    pass
    if nzb:
        uconf = await usenet.load(session, settings)
        if uconf is not None:
            async with usenet.http_client() as http:
                dl = usenet.downloader(http, uconf)
                try:
                    jobs = {j.name: j for j in await dl.jobs()}
                    for g in nzb:
                        job = jobs.get(usenet.name_of(g.id))
                        if job is not None:
                            await dl.remove(job, files=True)
                except usenet.UsenetError:
                    pass


# --- verwijderen --------------------------------------------------------------------------------


@dataclass
class Removed:
    books: int = 0
    authors: int = 0
    trashed: int = 0


async def remove_books(
    session: AsyncSession, settings: Settings, books: list[Book], *, files: bool, exclude: bool
) -> Removed:
    out = Removed()
    if not books:
        return out
    await stop_grabs(session, settings, [b.id for b in books])
    if files:
        for lib_id in {b.library_id for b in books}:
            lib = await session.get(MediaLibrary, lib_id)
            if lib is None:
                continue
            _tree, present = await presence_of(session, lib)
            nodes = [
                n for b in books if b.library_id == lib_id for n in entry_nodes(present.get(b.id))
            ]
            out.trashed += await trash_nodes(session, lib, nodes)
    ids = [b.id for b in books]
    books = list(await session.scalars(select(Book).where(Book.id.in_(ids))))
    if exclude:
        authors = {
            a.id: a
            for a in await session.scalars(
                select(BookAuthor).where(BookAuthor.id.in_({b.author_id for b in books}))
            )
        }
        for b in books:
            a = authors.get(b.author_id)
            if a is not None and b.ol_key:
                engine.skip(a, [b.ol_key], titles={b.ol_key: b.title})
    for b in books:
        await session.delete(b)
    await session.commit()
    out.books = len(books)
    return out


async def remove_authors(
    session: AsyncSession,
    settings: Settings,
    authors: list[BookAuthor],
    *,
    files: bool,
    exclude: bool,
) -> Removed:
    """Schrijvers met al hun boeken. Met files: de map van de schrijver naar de prullenbak (als
    er geen boeken van een ander in staan; anders alleen zijn eigen boeken), en zijn boeken die
    elders staan (los in de hoofdmap)."""
    from app.boeken import lists

    out = Removed()
    if not authors:
        return out
    ids = [a.id for a in authors]
    books = list(await session.scalars(select(Book).where(Book.author_id.in_(ids))))
    mine = {b.id for b in books}
    await stop_grabs(session, settings, list(mine))
    if files:
        for lib_id in {a.library_id for a in authors}:
            lib = await session.get(MediaLibrary, lib_id)
            if lib is None:
                continue
            tree, present = await presence_of(session, lib)
            owner_of_entry = {e.path: book_id for book_id, p in present.items() for e in p.entries}
            folders: dict[str, uuid.UUID] = {}
            for a in authors:
                if a.library_id != lib_id:
                    continue
                for name in [a.path, *((a.ids or {}).get("paths") or [])]:
                    if isinstance(name, str) and name in tree.authors:
                        folders[name] = tree.authors[name]
            # Een map met een boek van een ander erin blijft staan (alleen de eigen boeken weg)
            shared = {
                name
                for name in folders
                if any(
                    book_id not in mine
                    for path, book_id in owner_of_entry.items()
                    if path.split("/", 1)[0] == name
                )
            }
            nodes = [node for name, node in folders.items() if name not in shared]
            for b in books:
                if b.library_id != lib_id:
                    continue
                for e in present.get(b.id).entries if present.get(b.id) else []:
                    if (
                        e.author_dir is None
                        or e.author_dir not in folders
                        or e.author_dir in shared
                    ):
                        nodes.append(e.node_id)
            out.trashed += await trash_nodes(session, lib, nodes)
    authors = list(await session.scalars(select(BookAuthor).where(BookAuthor.id.in_(ids))))
    if exclude:
        for a in authors:
            if a.ol_key:
                await lists.exclude_author(session, a.library_id, a.ol_key, a.name, commit=False)
    for b in books:
        await session.delete(b)
    for a in authors:
        await session.delete(a)
    await session.commit()
    out.books, out.authors = len(books), len(authors)
    return out


# --- samenvoegen --------------------------------------------------------------------------------


def combine_want(a: str, b: str) -> str:
    kinds = set()
    for w in (a, b):
        kinds |= {"ebook", "audiobook"} if w == "both" else {w}
    return "both" if kinds == {"ebook", "audiobook"} else (kinds.pop() if kinds else "ebook")


def _paths(*values) -> list[str]:
    out: list[str] = []
    for v in values:
        if isinstance(v, str) and v:
            out.append(v)
        elif isinstance(v, list):
            out.extend(p for p in v if isinstance(p, str) and p)
    return list(dict.fromkeys(out))


async def merge_books(session: AsyncSession, keep: Book, gone: Book) -> Book:
    """gone gaat op in keep: de andere titel als alternatieve titel, wat keep mist, de
    downloads, het pad (als alias) en het volgen. Commit."""
    if keep.id == gone.id:
        raise ManageError("hetzelfde boek")
    if keep.library_id != gone.library_id:
        raise ManageError("niet in dezelfde bibliotheek")
    main = formats.squash(keep.title)
    titles = [
        t.strip()
        for t in [*(keep.alt_titles or []), gone.title, *(gone.alt_titles or [])]
        if isinstance(t, str) and t.strip() and formats.squash(t) != main
    ]
    keep.alt_titles = list(dict.fromkeys(titles))[:10]
    for name in COPY_FIELDS:
        if getattr(keep, name) in (None, "") and getattr(gone, name) not in (None, ""):
            setattr(keep, name, getattr(gone, name))
    if keep.ol_key is None and gone.ol_key:
        key, gone.ol_key = gone.ol_key, None
        await session.flush()  # uq_book_ol: eerst weg bij gone
        keep.ol_key = key
    keep.want = combine_want(keep.want, gone.want)
    keep.monitored = keep.monitored or gone.monitored
    aliases = _paths((keep.ids or {}).get("paths"), gone.path, (gone.ids or {}).get("paths"))
    if keep.path is None and aliases:
        keep.path = aliases.pop(0)
    aliases = [p for p in aliases if p != keep.path][:MAX_ALIASES]
    ids = {**(gone.ids or {}), **(keep.ids or {})}
    if aliases:
        ids["paths"] = aliases
    keep.ids = ids
    keep.searched_at = None
    await session.execute(
        update(BookGrab).where(BookGrab.book_id == gone.id).values(book_id=keep.id)
    )
    await _move_reading(session, gone.id, keep.id)
    await session.delete(gone)
    await session.commit()
    return keep


async def _move_reading(session: AsyncSession, old: uuid.UUID, new: uuid.UUID) -> None:
    """Mijn boeken: wat gebruikers van het oude boek bijhouden, gaat mee (app/boeken/reading.py)."""
    await reading.move(session, old, new)


async def merge_authors(session: AsyncSession, keep: BookAuthor, gone: BookAuthor) -> BookAuthor:
    """gone gaat op in keep: zijn boeken (een boek dat keep al heeft, op sleutel of titel, gaat
    erin op), zijn mappen (als alias), zijn uitsluitingen en het volgen. Commit."""
    if keep.id == gone.id:
        raise ManageError("dezelfde schrijver")
    if keep.library_id != gone.library_id:
        raise ManageError("niet in dezelfde bibliotheek")
    own = list(await session.scalars(select(Book).where(Book.author_id == keep.id)))
    by_key = {b.ol_key: b for b in own if b.ol_key}
    by_title: dict[str, Book] = {}
    for b in own:
        for t in [b.title, *(b.alt_titles or [])]:
            if isinstance(t, str):
                by_title.setdefault(formats.squash(formats.clean_title(t)), b)
    theirs = list(await session.scalars(select(Book).where(Book.author_id == gone.id)))
    for b in theirs:
        same = (by_key.get(b.ol_key) if b.ol_key else None) or by_title.get(
            formats.squash(formats.clean_title(b.title))
        )
        b.author_id = keep.id
        await session.flush()
        if same is not None:
            await merge_books(session, same, b)
        else:
            own.append(b)
            if b.ol_key:
                by_key[b.ol_key] = b
    if keep.ol_key is None and gone.ol_key:
        key, gone.ol_key = gone.ol_key, None
        await session.flush()  # uq_book_author_ol
        keep.ol_key = key
    for name in ("bio", "photo_id", "photo"):
        if getattr(keep, name) in (None, "") and getattr(gone, name) not in (None, ""):
            setattr(keep, name, getattr(gone, name))
    keep.want = combine_want(keep.want, gone.want)
    keep.monitored = keep.monitored or gone.monitored
    if gone.monitor_new == "all" and gone.monitored:
        keep.monitor_new = "all"
    aliases = _paths((keep.ids or {}).get("paths"), gone.path, (gone.ids or {}).get("paths"))
    if keep.path is None and aliases:
        keep.path = aliases.pop(0)
    aliases = [p for p in aliases if p != keep.path][:MAX_ALIASES]
    ids = {**(gone.ids or {}), **(keep.ids or {})}
    ids["paths"] = aliases
    keep.ids = ids
    engine.skip(
        keep,
        engine.skipped(gone),
        titles=(gone.ids or {}).get("skip_titles")
        if isinstance((gone.ids or {}).get("skip_titles"), dict)
        else None,
    )
    await session.delete(gone)
    await session.commit()
    return keep


# --- een boek toevoegen -------------------------------------------------------------------------


async def add_work(
    session: AsyncSession,
    http,
    lib: MediaLibrary,
    key: str,
    *,
    want: str,
    monitored: bool = True,
    search: bool = True,
    by: uuid.UUID | None = None,
    manual: bool = False,
    skip_authors: set[str] | None = None,
) -> Book | None:
    """Eén work van Open Library in de bibliotheek, met zijn schrijver (een nieuwe schrijver
    volgt alleen dit boek, zoals bij Readarr). None: het work bestaat niet. ManageError: het
    staat er al, of het is uitgesloten (niet als een beheerder het zelf toevoegt: dan gaat de
    uitsluiting eraf)."""
    from app.boeken import lists, openlibrary

    exists = await session.scalar(
        select(Book.id).where(Book.library_id == lib.id, Book.ol_key == key)
    )
    if exists is not None:
        raise ManageError("exists")
    work = await openlibrary.work(http, key)
    if work is None:
        return None
    found = await openlibrary.editions(http, key)
    author_key = work.author_keys[0] if work.author_keys else None
    if author_key and skip_authors is not None and author_key in skip_authors and not manual:
        raise ManageError("excluded")
    info = await openlibrary.author(http, author_key) if author_key else None
    name = info.name if info else "Onbekend"
    author = None
    if author_key:
        author = await session.scalar(
            select(BookAuthor).where(
                BookAuthor.library_id == lib.id, BookAuthor.ol_key == author_key
            )
        )
    if author is None:
        author = next(
            (
                a
                for a in await session.scalars(
                    select(BookAuthor).where(BookAuthor.library_id == lib.id)
                )
                if formats.squash(a.name) == formats.squash(name)
            ),
            None,
        )
    if author is not None and key in engine.skipped(author):
        if not manual:
            raise ManageError("excluded")
        engine.skip(author, [key], add=False)
    if manual and author_key:
        await lists.include_author(session, lib.id, author_key)
    if author is None:
        author = BookAuthor(
            id=uuid.uuid4(),
            library_id=lib.id,
            name=name[:300],
            sort_name=library.sort_name(name)[:300],
            ol_key=author_key,
            bio=info.bio if info else None,
            photo_id=info.photo_id if info else None,
            monitored=True,
            monitor_new="none",
            want=want,
            source="openlibrary",
            ids={},
            added_by=by,
            refreshed_at=engine._now(),
        )
        session.add(author)
        await session.flush()
    elif monitored and not author.monitored:
        author.monitored = True  # anders zoekt de ronde dit boek nooit
    book = engine.book_from_hit(
        openlibrary.work_hit(work, found), author, monitored=monitored, by=by
    )
    book.want = want
    book.description = work.description
    book.series, book.series_pos = work.series, work.series_pos
    book.enriched_at = engine._now()
    if not search:
        book.searched_at = engine._now()
    session.add(book)
    await session.commit()
    return book


# --- volgen bij het toevoegen -------------------------------------------------------------------


def apply_monitor(
    books: list[Book], option: str, present: dict[uuid.UUID, library.Present], today: date
) -> None:
    """Wat er gevolgd wordt na het toevoegen van een schrijver (Monitor van Readarr): alles, de
    toekomstige, de ontbrekende, de bestaande, het eerste of het nieuwste boek, of niets."""
    if option not in MONITOR:
        option = "all"

    def released_on(b: Book) -> date | None:
        if b.release_date is not None:
            return b.release_date
        return date(b.year, 1, 1) if b.year else None

    out_now = [b for b in books if engine.released(b, today)]
    first = min(out_now, key=lambda b: released_on(b) or date.max, default=None)
    latest = max(out_now, key=lambda b: released_on(b) or date.min, default=None)
    for b in books:
        have = present.get(b.id) is not None
        if option == "all":
            b.monitored = True
        elif option == "future":
            b.monitored = not engine.released(b, today)
        elif option == "missing":
            b.monitored = not have
        elif option == "existing":
            b.monitored = have
        elif option == "first":
            b.monitored = first is not None and b.id == first.id
        elif option == "latest":
            b.monitored = latest is not None and b.id == latest.id
        else:
            b.monitored = False


# --- bulk ---------------------------------------------------------------------------------------


@dataclass
class Bulk:
    action: str
    want: str | None = None
    monitor_new: str | None = None
    files: bool = False
    exclude: bool = False


BOOK_ACTIONS = ("monitor", "unmonitor", "want", "search", "delete")
AUTHOR_ACTIONS = ("monitor", "unmonitor", "monitor_new", "want", "search", "refresh", "delete")


async def bulk_books(
    session: AsyncSession, settings: Settings, lib: MediaLibrary, ids: list[uuid.UUID], op: Bulk
) -> int:
    books = list(
        await session.scalars(
            select(Book).where(Book.library_id == lib.id, Book.id.in_(ids[:MAX_BULK]))
        )
    )
    if op.action == "delete":
        return (
            await remove_books(session, settings, books, files=op.files, exclude=op.exclude)
        ).books
    authors = {
        a.id: a
        for a in await session.scalars(
            select(BookAuthor).where(BookAuthor.id.in_({b.author_id for b in books}))
        )
    } if books else {}  # fmt: skip
    for b in books:
        if op.action in ("monitor", "search"):
            b.monitored = True
            b.searched_at = None
            a = authors.get(b.author_id)
            if a is not None and not a.monitored:
                a.monitored = True
        elif op.action == "unmonitor":
            b.monitored = False
        elif op.action == "want" and op.want in ("ebook", "audiobook", "both"):
            b.want = op.want
            b.searched_at = None
    await session.commit()
    return len(books)


async def bulk_authors(
    session: AsyncSession, settings: Settings, lib: MediaLibrary, ids: list[uuid.UUID], op: Bulk
) -> int:
    authors = list(
        await session.scalars(
            select(BookAuthor).where(
                BookAuthor.library_id == lib.id, BookAuthor.id.in_(ids[:MAX_BULK])
            )
        )
    )
    if op.action == "delete":
        done = await remove_authors(session, settings, authors, files=op.files, exclude=op.exclude)
        return done.authors
    books = (
        list(await session.scalars(select(Book).where(Book.author_id.in_([a.id for a in authors]))))
        if authors
        else []
    )
    for a in authors:
        if op.action == "monitor":
            a.monitored = True
        elif op.action == "unmonitor":
            a.monitored = False
        elif op.action == "monitor_new" and op.monitor_new in ("all", "none"):
            a.monitor_new = op.monitor_new
        elif op.action == "want" and op.want in ("ebook", "audiobook", "both"):
            a.want = op.want
        elif op.action == "refresh":
            a.refreshed_at = None  # de ronde vernieuwt hem (een paar per minuut)
        elif op.action == "search":
            a.monitored = True
    mine = {a.id for a in authors}
    for b in books:
        if b.author_id not in mine:
            continue
        if op.action == "want" and op.want in ("ebook", "audiobook", "both"):
            b.want = op.want
            b.searched_at = None
        elif op.action == "search" and b.monitored:
            b.searched_at = None
    await session.commit()
    return len(authors)


# --- ordenen ------------------------------------------------------------------------------------


@dataclass
class Step:
    book_id: uuid.UUID
    book: str
    move: naming.Move


@dataclass
class Organized:
    steps: list[Step] = field(default_factory=list)
    done: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)  # (pad, reden)
    truncated: bool = False


async def organize_plan(
    session: AsyncSession,
    lib: MediaLibrary,
    *,
    book_ids: list[uuid.UUID] | None = None,
    author_ids: list[uuid.UUID] | None = None,
) -> Organized:
    """Het voorbeeld: per boek (op schijf) de stappen van `naming.plan`."""
    conf = await book_settings.load(session)
    tree, present = await presence_of(session, lib)
    authors = {
        a.id: a
        for a in await session.scalars(select(BookAuthor).where(BookAuthor.library_id == lib.id))
    }
    query = select(Book).where(Book.library_id == lib.id)
    if book_ids is not None:
        query = query.where(Book.id.in_(book_ids[:MAX_BULK]))
    if author_ids is not None:
        query = query.where(Book.author_id.in_(author_ids[:MAX_BULK]))
    books = {b.id: b for b in await session.scalars(query)}
    out = Organized()
    for b in sorted(books.values(), key=lambda b: (b.author_id, b.title.casefold())):
        here = present.get(b.id)
        author = authors.get(b.author_id)
        if here is None or author is None:
            continue
        for move in naming.plan(b, author, here.entries, conf):
            if len(out.steps) >= MAX_MOVES:
                out.truncated = True
                break
            out.steps.append(Step(b.id, b.title, move))
    return out


async def organize_apply(
    session: AsyncSession, settings: Settings, lib: MediaLibrary, plan: Organized
) -> Organized:
    """Doe de stappen, als de eigenaar van de bibliotheek. Een stap die niet kan (de naam is al
    bezet), slaat hij over met de reden. Daarna: de paden van boek en schrijver bij, lege mappen
    die achterblijven naar de prullenbak."""
    from app.routers import files
    from app.storage import BlobStore

    owner = await owner_of(session, lib)
    if owner is None:
        plan.failed.append(("", "de eigenaar van de bibliotheek bestaat niet meer"))
        return plan
    blobs = BlobStore(settings.blob_dir)
    made: dict[tuple[str, ...], uuid.UUID] = {}
    left: set[uuid.UUID] = set()  # de mappen waar iets uit wegging
    new_paths: dict[uuid.UUID, str] = {}
    for step in plan.steps:
        m = step.move
        try:
            parent = await _ensure_dirs(session, owner, lib.root_id, m.parent, made)
            node = await session.get(Node, m.node_id)
            if node is None or node.deleted_at is not None:
                plan.failed.append((m.old, "staat er niet meer"))
                continue
            old_parent = node.parent_id
            await files.change(
                m.node_id, files.Change(name=m.name, parent_id=parent), owner, session, blobs
            )
        except HTTPException as exc:
            await session.rollback()
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            plan.failed.append((m.old, str(detail.get("message") or exc.status_code)[:200]))
            continue
        if old_parent is not None and old_parent != parent:
            left.add(old_parent)
        plan.done += 1
        # Elke stap eindigt in de map van het boek (Schrijver/Titel (Jaar)/…): dat is zijn pad
        new_paths.setdefault(step.book_id, "/".join(m.new.split("/")[:2]))
    # De paden bij: de scan vindt ze ook zelf, maar zo klopt de lijst meteen
    for book_id, path in new_paths.items():
        book = await session.get(Book, book_id)
        if book is None:
            continue
        book.path = path[:1000]
        author = await session.get(BookAuthor, book.author_id)
        if author is not None:
            author.path = path.split("/", 1)[0][:255]
    await session.commit()
    await _trash_empty(session, lib, left)
    engine._last_scan.pop(lib.id, None)
    return plan


async def _ensure_dirs(
    session: AsyncSession,
    owner: User,
    root_id: uuid.UUID,
    parts: list[str],
    made: dict[tuple[str, ...], uuid.UUID],
) -> uuid.UUID:
    """De map parts onder de hoofdmap: de bestaande of een nieuwe (per stuk)."""
    from app.routers import files

    parent = root_id
    for i, part in enumerate(parts):
        key = tuple(p.casefold() for p in parts[: i + 1])
        if key in made:
            parent = made[key]
            continue
        found = await files.sibling(session, parent, part)
        if found is not None and found.kind == "dir":
            parent = found.id
        elif found is not None:
            raise fail(409, "name_taken", f"{part} is een bestand")
        else:
            out = await files.new_folder(parent, files.NewFolder(name=part), owner, session)
            parent = out.id
        made[key] = parent
    return parent


async def _trash_empty(session: AsyncSession, lib: MediaLibrary, folders: set[uuid.UUID]) -> None:
    """Lege mappen (en lege mappen erboven, niet de hoofdmap) naar de prullenbak."""
    todo = set(folders)
    for _ in range(4):  # Schrijver/Reeks/Titel: hooguit een paar niveaus omhoog
        empty: list[uuid.UUID] = []
        parents: set[uuid.UUID] = set()
        for folder_id in todo:
            if folder_id == lib.root_id:
                continue
            node = await session.get(Node, folder_id)
            if node is None or node.deleted_at is not None or node.kind != "dir":
                continue
            child = await session.scalar(
                select(Node.id)
                .where(Node.parent_id == folder_id, Node.deleted_at.is_(None))
                .limit(1)
            )
            if child is None:
                empty.append(folder_id)
                if node.parent_id is not None:
                    parents.add(node.parent_id)
        if not empty:
            return
        await trash_nodes(session, lib, empty)
        todo = parents
