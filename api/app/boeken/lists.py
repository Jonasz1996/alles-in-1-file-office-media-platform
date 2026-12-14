"""Lijsten voor Boeken (13-12, de "import lists" van Readarr): wat op een lijst staat, komt vanzelf
in de bibliotheek (gevolgd en meteen gezocht, of niet: per lijst in te stellen).

Soorten:

- `goodreads`: de RSS van een plank op Goodreads (het adres onder "RSS" onderaan een plank,
  `https://www.goodreads.com/review/list_rss/<id>?shelf=to-read`);
- `ol_shelf`: een leeslijst op Open Library (`<gebruiker>/want-to-read`, of het adres van de
  pagina);
- `ol_list`: een eigen lijst op Open Library (`https://openlibrary.org/people/<gebruiker>/lists/
  OL…L`);
- `csv`: een export van Goodreads of The StoryGraph, eenmalig (eventueel alleen één plank, bv.
  `to-read`).

Hoe: eens per `SYNC_HOURS` (of meteen na "Nu bijwerken") de lijst ophalen; wat de lijst nog niet
zag (`seen`), komt in `pending`. Per ronde hooguit `PER_ROUND` daarvan opzoeken bij Open Library
(op de sleutel, het ISBN, of titel en schrijver) en toevoegen zoals "Boek toevoegen" (de
schrijver erbij, alleen dit boek gevolgd). Een boek dat je later weghaalt, komt zo niet terug.
Een uitgesloten schrijver (`skip_authors`, bij verwijderen met "uitsluiten") of een uitgesloten
boek (de lijst `skip` van de schrijver) slaat hij over.

Alles in de tabel setting, rij `boeken_lijsten` (geen migratie). De ronde schrijft alleen de
velden van de ronde terug (`RUNTIME`), de instellingen van een lijst blijven van de beheerder.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.boeken import formats, openlibrary
from app.models import MediaLibrary, Setting

log = logging.getLogger("platform.boeken")

SETTING = "boeken_lijsten"
KINDS = ("goodreads", "ol_shelf", "ol_list", "csv")
SHELVES = ("want-to-read", "currently-reading", "already-read")
SYNC_HOURS = 12
RETRY_HOURS = 1
PER_ROUND = 10
MAX_LISTS = 20
MAX_SEEN = 5000
MAX_PENDING = 5000
MAX_CSV = 4 * 1024 * 1024
MAX_FEED = 4 * 1024 * 1024
MAX_PAGES = 20
MAX_SKIPPED_AUTHORS = 2000
RUNTIME = ("synced_at", "error", "added", "missed", "seen", "pending")
USER = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
LIST_KEY = re.compile(r"^OL\d{1,12}L$")
EDITION_KEY = re.compile(r"^OL\d{1,12}M$")
_BAD_XML = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
GOODREADS_HOSTS = ("goodreads.com", "www.goodreads.com")


class ListError(Exception):
    """Een vaste reden (nooit het adres: in een Goodreads-adres kan een sleutel staan)."""


@dataclass
class Item:
    key: str  # vast op de lijst: het work (OL…W), het boek op Goodreads, of titel|schrijver
    title: str
    author: str = ""
    isbn: str | None = None
    work: str | None = None  # OL…W, als de lijst het al zegt
    edition: str | None = None  # OL…M (een lijst van Open Library met een editie)

    def row(self) -> list[Any]:
        return [self.key, self.title, self.author, self.isbn, self.work, self.edition]

    @classmethod
    def of(cls, row: Any) -> Item | None:
        if not isinstance(row, list) or len(row) < 2 or not isinstance(row[0], str):
            return None
        vals = [*row, None, None, None, None][:6]
        return cls(
            key=row[0][:200],
            title=str(vals[1] or "")[:500],
            author=str(vals[2] or "")[:300],
            isbn=vals[3] if isinstance(vals[3], str) else None,
            work=vals[4] if isinstance(vals[4], str) else None,
            edition=vals[5] if isinstance(vals[5], str) else None,
        )


def _now() -> datetime:
    return datetime.now(UTC)


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        out = datetime.fromisoformat(value)
    except ValueError:
        return None
    return out if out.tzinfo else out.replace(tzinfo=UTC)


# --- de rij -------------------------------------------------------------------------------------


def _clean_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    try:
        list_id = str(uuid.UUID(str(raw.get("id"))))
        library_id = str(uuid.UUID(str(raw.get("library_id"))))
    except ValueError:
        return None
    want = raw.get("want") if raw.get("want") in ("ebook", "audiobook", "both") else "ebook"
    return {
        "id": list_id,
        "kind": raw["kind"],
        "name": str(raw.get("name") or "")[:120],
        "source": str(raw.get("source") or "")[:1000],
        "library_id": library_id,
        "monitor": bool(raw.get("monitor", True)),
        "want": want,
        "search": bool(raw.get("search", True)),
        "enabled": bool(raw.get("enabled", True)),
        "shelf": str(raw.get("shelf") or "")[:40],
        "synced_at": raw.get("synced_at") if isinstance(raw.get("synced_at"), str) else None,
        "error": str(raw["error"])[:200] if raw.get("error") else None,
        "added": int(raw.get("added") or 0),
        "missed": int(raw.get("missed") or 0),
        "seen": [k for k in raw.get("seen") or [] if isinstance(k, str)][-MAX_SEEN:],
        "pending": [r for r in raw.get("pending") or [] if isinstance(r, list)][:MAX_PENDING],
    }


async def load(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, SETTING, populate_existing=True)
    raw = row.value if row is not None and isinstance(row.value, dict) else {}
    lists = [e for e in (_clean_entry(r) for r in raw.get("lists") or []) if e is not None]
    skip = raw.get("skip_authors") if isinstance(raw.get("skip_authors"), dict) else {}
    skip_authors = {
        str(lib): {k: str(v)[:300] for k, v in names.items() if isinstance(k, str)}
        for lib, names in skip.items()
        if isinstance(names, dict)
    }
    return {"lists": lists[:MAX_LISTS], "skip_authors": skip_authors}


async def save(session: AsyncSession, data: dict[str, Any], *, commit: bool = True) -> None:
    row = await session.get(Setting, SETTING)
    value = {"lists": data["lists"], "skip_authors": data["skip_authors"]}
    if row is None:
        session.add(Setting(key=SETTING, value=value))
    else:
        row.value = value
    if commit:
        await session.commit()


def view(entry: dict[str, Any]) -> dict[str, Any]:
    """Voor de browser: zonder de lijsten seen en pending (alleen hoeveel)."""
    out = {k: v for k, v in entry.items() if k not in ("seen", "pending")}
    out["waiting"] = len(entry.get("pending") or [])
    out["seen"] = len(entry.get("seen") or [])
    return out


# --- uitgesloten schrijvers ---------------------------------------------------------------------


async def exclude_author(
    session: AsyncSession, library_id: uuid.UUID, key: str, name: str, *, commit: bool = True
) -> None:
    data = await load(session)
    names = data["skip_authors"].setdefault(str(library_id), {})
    names[key] = name[:300]
    while len(names) > MAX_SKIPPED_AUTHORS:
        names.pop(next(iter(names)))
    await save(session, data, commit=commit)


async def include_author(session: AsyncSession, library_id: uuid.UUID, key: str) -> bool:
    data = await load(session)
    names = data["skip_authors"].get(str(library_id), {})
    if key not in names:
        return False
    names.pop(key)
    await save(session, data)
    return True


# --- bronnen ------------------------------------------------------------------------------------


def check_source(kind: str, source: str) -> str:
    """De bron van een lijst, nagekeken en in een vaste vorm."""
    text = source.strip()
    if kind == "goodreads":
        parts = urlsplit(text)
        if (
            parts.scheme != "https"
            or (parts.hostname or "").lower() not in GOODREADS_HOSTS
            or not parts.path.startswith("/review/list_rss/")
        ):
            raise ListError("geen RSS-adres van een plank op Goodreads")
        return text[:1000]
    if kind == "ol_shelf":
        m = re.search(r"people/([^/?#]+)/books/([a-z\-]+)", text)
        user, shelf = (m.group(1), m.group(2)) if m else (text.split("/") + [""])[:2]
        shelf = shelf or "want-to-read"
        if not USER.match(user) or shelf not in SHELVES:
            raise ListError("geen leeslijst van Open Library (gebruiker/want-to-read)")
        return f"{user}/{shelf}"
    if kind == "ol_list":
        m = re.search(r"people/([^/?#]+)/lists/(OL\d{1,12}L)", text)
        user, key = (m.group(1), m.group(2)) if m else (text.split("/") + [""])[:2]
        if not USER.match(user) or not LIST_KEY.match(key):
            raise ListError("geen lijst van Open Library (…/people/gebruiker/lists/OL…L)")
        return f"{user}/{key}"
    if kind == "csv":
        return text[:200] or "export.csv"
    raise ListError("onbekende soort lijst")


def _isbn(value: Any) -> str | None:
    """ISBN uit een export: Goodreads zet ="0439023483" (zodat Excel de nullen laat staan)."""
    if not isinstance(value, str):
        return None
    clean = re.sub(r"[^0-9Xx]", "", value).upper()
    return clean if openlibrary.ISBN.match(clean) else None


def _key_of(title: str, author: str) -> str:
    return f"t:{formats.squash(title)[:120]}|{formats.squash(author)[:60]}"


def parse_csv(text: str, shelf: str = "") -> list[Item]:
    """Een export van Goodreads ("Title", "Author", "ISBN13", "Exclusive Shelf") of The
    StoryGraph ("Title", "Authors", "ISBN/UID", "Read Status"). shelf: alleen die plank."""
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
    id_f = fields.get("book id")
    out: list[Item] = []
    seen: set[str] = set()
    for row in reader:
        title = (row.get(title_f) or "").strip()
        author = (row.get(author_f) or "").split(",")[0].strip()
        if not title:
            continue
        if shelf and shelf_f and (row.get(shelf_f) or "").strip().lower() != shelf.lower():
            continue
        isbn = next((i for i in (_isbn(row.get(f)) for f in isbn_fs) if i), None)
        gr = (row.get(id_f) or "").strip() if id_f else ""
        key = f"gr:{gr}" if gr.isdigit() else _key_of(title, author)
        if key in seen:
            continue
        seen.add(key)
        out.append(Item(key, title[:500], author[:300], isbn))
        if len(out) >= MAX_PENDING:
            break
    return out


def parse_goodreads(body: bytes) -> list[Item]:
    """De RSS van een plank: <item> met <title>, <author_name>, <isbn>, <book_id>."""
    if _BAD_XML.search(body[:4096]) or _BAD_XML.search(body):
        raise ListError("ongeldige RSS (DOCTYPE)")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ListError("geen geldige RSS van Goodreads") from exc
    out: list[Item] = []
    for item in root.iter("item"):

        def text(tag: str, item=item) -> str:
            node = item.find(tag)
            return (node.text or "").strip() if node is not None and node.text else ""

        title = text("title")
        author = text("author_name")
        if not title:
            continue
        book_id = text("book_id")
        key = f"gr:{book_id}" if book_id.isdigit() else _key_of(title, author)
        out.append(
            Item(key, title[:500], author[:300], _isbn(text("isbn13")) or _isbn(text("isbn")))
        )
    return out


def parse_shelf(data: Any) -> list[Item]:
    out: list[Item] = []
    for e in (data or {}).get("reading_log_entries") or [] if isinstance(data, dict) else []:
        work = e.get("work") if isinstance(e, dict) else None
        if not isinstance(work, dict):
            continue
        key = openlibrary._key(work.get("key"), "W")
        title = work.get("title") if isinstance(work.get("title"), str) else ""
        if key is None or not title:
            continue
        names = work.get("author_names") if isinstance(work.get("author_names"), list) else []
        author = names[0] if names and isinstance(names[0], str) else ""
        out.append(Item(key, title[:500], author[:300], work=key))
    return out


def parse_seeds(data: Any) -> list[Item]:
    """De seeds van een lijst: works en edities (schrijvers en onderwerpen niet)."""
    out: list[Item] = []
    for e in (data or {}).get("entries") or [] if isinstance(data, dict) else []:
        if not isinstance(e, dict) or not isinstance(e.get("url"), str):
            continue
        url, title = e["url"], e.get("title") if isinstance(e.get("title"), str) else ""
        last = url.rstrip("/").rsplit("/", 1)[-1]
        if url.startswith("/works/") and openlibrary.WORK_KEY.match(last):
            out.append(Item(last, title[:500] or last, work=last))
        elif url.startswith("/books/") and EDITION_KEY.match(last):
            out.append(Item(last, title[:500] or last, edition=last))
    return out


def feed_transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie (Goodreads)."""
    return None


def feed_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=8.0),
        headers={"User-Agent": openlibrary.USER_AGENT},
        follow_redirects=False,
        transport=feed_transport(),
    )


async def fetch(entry: dict[str, Any], ol: httpx.AsyncClient, web: httpx.AsyncClient) -> list[Item]:
    """Wat er nu op de lijst staat."""
    kind, source = entry["kind"], entry["source"]
    if kind == "goodreads":
        try:
            resp = await web.get(source)
        except httpx.HTTPError as exc:
            raise ListError("Goodreads is niet bereikbaar") from exc
        if resp.status_code == 404:
            raise ListError("deze plank bestaat niet (meer) op Goodreads")
        if resp.status_code >= 300:
            raise ListError(f"Goodreads antwoordt {resp.status_code}")
        if len(resp.content) > MAX_FEED:
            raise ListError("de RSS van Goodreads is te groot")
        return parse_goodreads(resp.content)
    if kind == "ol_shelf":
        user, shelf = source.split("/", 1)
        out: list[Item] = []
        for page in range(1, MAX_PAGES + 1):
            data = await openlibrary._json(ol, f"/people/{user}/books/{shelf}.json", page=page)
            if data is None:
                if page == 1:
                    raise ListError("deze leeslijst bestaat niet of is niet openbaar")
                break
            found = parse_shelf(data)
            out += found
            if not found:
                break
        return out
    if kind == "ol_list":
        user, key = source.split("/", 1)
        data = await openlibrary._json(ol, f"/people/{user}/lists/{key}/seeds.json", limit=1000)
        if data is None:
            raise ListError("deze lijst bestaat niet (meer) op Open Library")
        return parse_seeds(data)
    return []


async def resolve(ol: httpx.AsyncClient, item: Item) -> str | None:
    """Het work bij Open Library (OL…W) van een regel op een lijst, of None."""
    if item.work:
        return item.work
    if item.edition:
        data = await openlibrary._json(ol, f"/books/{item.edition}.json")
        works = data.get("works") if isinstance(data, dict) else None
        for w in works if isinstance(works, list) else []:
            key = openlibrary._key(w.get("key") if isinstance(w, dict) else None, "W")
            if key:
                return key
        return None
    want = formats.squash(formats.clean_title(item.title))
    if item.isbn:
        hits = await openlibrary.search_books(ol, item.isbn, limit=3)
        if hits:
            return hits[0].key
    if not item.title:
        return None
    hits = await openlibrary.search_books(
        ol, formats.clean_title(item.title), limit=8, author=item.author
    )
    if not hits and item.author:
        hits = await openlibrary.search_books(ol, f"{item.title} {item.author}", limit=8)
    author = formats.squash(item.author)
    for h in hits:
        title_ok = formats.squash(formats.clean_title(h.title)) == want or want.startswith(
            formats.squash(formats.clean_title(h.title))
        )
        author_ok = not author or any(
            formats.squash(n) == author or author in formats.squash(n) for _, n in h.authors
        )
        if title_ok and author_ok:
            return h.key
    return None


# --- de ronde -----------------------------------------------------------------------------------


def due(entry: dict[str, Any], now: datetime) -> bool:
    if not entry["enabled"]:
        return False
    last = _when(entry.get("synced_at"))
    return last is None or now - last >= timedelta(hours=SYNC_HOURS)


async def _write_back(session: AsyncSession, entries: dict[str, dict[str, Any]]) -> None:
    """Alleen de velden van de ronde terug, op de rij zoals hij nu is (een beheerder kan intussen
    iets gewijzigd hebben)."""
    data = await load(session)
    for e in data["lists"]:
        mine = entries.get(e["id"])
        if mine is not None:
            for k in RUNTIME:
                e[k] = mine[k]
    await save(session, data)


async def sync_due(session: AsyncSession) -> list[uuid.UUID]:
    """Stap 7 van de ronde: lijsten ophalen die aan de beurt zijn en hooguit PER_ROUND regels
    toevoegen. Geeft de ids van de nieuwe boeken."""
    from app.boeken import manage

    data = await load(session)
    now = _now()
    work = [e for e in data["lists"] if e["enabled"] and (due(e, now) or e["pending"])]
    if not work:
        return []
    added: list[uuid.UUID] = []
    touched: dict[str, dict[str, Any]] = {}
    budget = PER_ROUND
    async with openlibrary.client() as ol, feed_client() as web:
        for entry in work:
            if budget <= 0:
                break
            touched[entry["id"]] = entry
            lib = await session.get(MediaLibrary, uuid.UUID(entry["library_id"]))
            if lib is None or lib.kind != "books":
                entry["error"] = "de bibliotheek bestaat niet meer"
                entry["pending"] = []
                entry["synced_at"] = now.isoformat()
                continue
            if due(entry, now) and entry["kind"] != "csv":
                try:
                    items = await fetch(entry, ol, web)
                except (ListError, openlibrary.OpenLibraryError) as exc:
                    entry["error"] = str(exc)[:200]
                    entry["synced_at"] = (
                        now - timedelta(hours=SYNC_HOURS - RETRY_HOURS)
                    ).isoformat()
                    log.info("boeken: lijst %s: %s", entry["name"], exc)
                    continue
                seen = set(entry["seen"])
                queued = {r[0] for r in entry["pending"] if r and isinstance(r[0], str)}
                entry["pending"] += [
                    i.row() for i in items if i.key not in seen and i.key not in queued
                ][: MAX_PENDING - len(entry["pending"])]
                entry["synced_at"] = now.isoformat()
                entry["error"] = None
                budget -= 1
            elif entry["kind"] == "csv" and entry["synced_at"] is None:
                entry["synced_at"] = now.isoformat()
            skip_authors = set(data["skip_authors"].get(entry["library_id"], {}))
            while entry["pending"] and budget > 0:
                item = Item.of(entry["pending"][0])
                budget -= 1
                if item is None:
                    entry["pending"].pop(0)
                    continue
                try:
                    key = await resolve(ol, item)
                    book = (
                        await manage.add_work(
                            session, ol, lib, key, want=entry["want"],
                            monitored=entry["monitor"], search=entry["search"],
                            skip_authors=skip_authors,
                        )
                        if key
                        else None
                    )  # fmt: skip
                except openlibrary.OpenLibraryError as exc:
                    entry["error"] = str(exc)[:200]
                    budget = 0
                    await session.rollback()
                    break
                except manage.ManageError:
                    book = None  # al in de bibliotheek of uitgesloten
                    await session.rollback()
                entry["pending"].pop(0)
                entry["seen"] = (entry["seen"] + [item.key])[-MAX_SEEN:]
                if key is None:
                    entry["missed"] += 1
                elif book is not None:
                    entry["added"] += 1
                    added.append(book.id)
    await _write_back(session, touched)
    return added
