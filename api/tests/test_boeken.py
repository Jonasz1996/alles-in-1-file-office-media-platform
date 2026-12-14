"""Boeken (plugin boeken, vervangt Readarr; app/boeken/, routers/boeken.py, docs/boeken.md):
releases kiezen, Open Library, de bibliotheek op schijf, de ronde (zoeken, downloaden,
klaarzetten, importeren), zelf kiezen, activiteit, instellingen, hoezen en overnemen uit
Readarr, tegen een nep-Open Library, nep-Prowlarr, nep-qBittorrent en nep-Readarr."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select

from app.arr import settings as arr_settings
from app.arr import torrents, tpb
from app.boeken import covers, engine, formats, library, openlibrary, readarr
from app.db import Base, get_engine
from app.main import app
from app.models import Book, BookAuthor, BookGrab, Notification
from app.plugins import catalog, runtime
from tests.arr.test_engine import KEY, maker
from tests.arr.test_qbit import FakeQBit
from tests.arr.test_wanted import make_library
from tests.test_files import mkdir, put
from tests.test_shares import person, share_with

pytestmark = pytest.mark.anyio
B = "/api/v1/boeken"
PRATCHETT = "OL25712A"


# --- de nepdiensten -----------------------------------------------------------------------------


def jpeg(color=(180, 40, 40)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 90), color).save(buf, "JPEG")
    return buf.getvalue()


def work_doc(n: int, title: str, year: int | None, langs: list[str], editions: int = 5) -> dict:
    doc = {
        "key": f"/works/OL{n}W",
        "title": title,
        "author_name": ["Terry Pratchett"],
        "author_key": [PRATCHETT],
        "edition_count": editions,
        "language": langs,
        "cover_i": 100 + n,
        "number_of_pages_median": 300 + n,
        "isbn": ["0552134627", f"978055213{n:04d}"],
    }
    if year is not None:
        doc["first_publish_year"] = year
    return doc


WORKS = [
    work_doc(1, "Guards! Guards!", 1989, ["eng", "dut"], 80),
    work_doc(2, "Mort", 1987, ["eng"], 60),
    work_doc(3, "The Colour of Magic / The Light Fantastic", 1999, ["eng"]),  # een bundel
    work_doc(4, "Zonder jaar", None, ["eng"]),
    work_doc(5, "Discworld Boxed Set", 2005, ["eng"]),
    work_doc(6, "Der Zauberhut", 1990, ["ger"]),  # alleen Duits
    work_doc(7, "The Shepherd's Crown", 2099, ["eng"]),  # nog niet verschenen
]


class OpenLibrary:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down = False
        self.image = jpeg()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        if self.down:
            raise httpx.ConnectError("weg")
        path, params = request.url.path, request.url.params
        if request.headers.get("user-agent", "").find("alles-in-1-platform") < 0:
            return httpx.Response(403)
        if request.url.host == "covers.openlibrary.org":
            if "/999-" in path:
                return httpx.Response(404)
            if "/a/olid/" in path:  # de foto op de sleutel: een omleiding, zoals echt
                return httpx.Response(
                    302, headers={"location": "https://archive.org/download/foto/1.jpg"}
                )
            return httpx.Response(200, content=self.image, headers={"content-type": "image/jpeg"})
        if request.url.host == "archive.org":
            return httpx.Response(200, content=self.image)
        if path == "/search/authors.json":
            doc = {
                "key": PRATCHETT,
                "name": "Terry Pratchett",
                "birth_date": "28 April 1948",
                "death_date": "12 March 2015",
                "top_work": "Guards! Guards!",
                "work_count": 120,
            }
            return httpx.Response(200, json={"docs": [doc, {"key": "kapot"}]})
        if path == "/search.json":
            q = params.get("q", "")
            if q == f"author_key:{PRATCHETT}":
                return httpx.Response(200, json={"docs": WORKS})
            if params.get("title"):  # aanvullen: titel en schrijver
                found = [
                    d
                    for d in WORKS + [work_doc(9, "Mythos", 2017, ["eng"])]
                    if d["title"].lower() == params["title"].lower()
                ]
                return httpx.Response(200, json={"docs": found})
            found = [d for d in WORKS if q.lower() in d["title"].lower()]
            return httpx.Response(200, json={"docs": found})
        if path == f"/authors/{PRATCHETT}.json":
            return httpx.Response(
                200,
                json={
                    "name": "Terry Pratchett",
                    "bio": {"type": "/type/text", "value": "Engelse schrijver van Schijfwereld."},
                    "photos": [555, -1],
                },
            )
        if path.startswith("/works/") and path.endswith("/editions.json"):
            return httpx.Response(
                200,
                json={
                    "size": 3,
                    "entries": [
                        {
                            "key": "/books/OL10M",
                            "title": "Wacht! Wacht!",
                            "languages": [{"key": "/languages/dut"}],
                            "isbn_13": ["9789022554080"],
                            "publish_date": "2004",
                            "number_of_pages": 352,
                            "covers": [201],
                            "publishers": ["Meulenhoff"],
                        },
                        {
                            "key": "/books/OL11M",
                            "title": "Guards! Guards!",
                            "languages": [{"key": "/languages/eng"}],
                            "isbn_10": ["0552134627"],
                            "publish_date": "May 1, 1990",
                            "covers": [202],
                        },
                        {"title": "zonder sleutel"},
                    ],
                },
            )
        if path.startswith("/works/OL") and path.endswith(".json"):
            n = int(path.removeprefix("/works/OL").removesuffix("W.json"))
            doc = next((d for d in WORKS if d["key"] == f"/works/OL{n}W"), None)
            if doc is None:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={
                    "title": doc["title"],
                    "description": {"type": "/type/text", "value": f"Over {doc['title']}."},
                    "covers": [doc["cover_i"]],
                    "first_publish_date": str(doc.get("first_publish_year", "")),
                    "series": ["Discworld #8"] if n == 1 else [],
                    "authors": [{"author": {"key": f"/authors/{PRATCHETT}"}}],
                },
            )
        return httpx.Response(404)


def release(guid, title, size, seeders, cat=(7020, "Books/EBook"), magnet=True) -> dict:
    row = {
        "guid": guid,
        "title": title,
        "size": size,
        "seeders": seeders,
        "leechers": 1,
        "indexer": "Boekensite",
        "protocol": "torrent",
        "publishDate": "2024-01-01T00:00:00Z",
        "categories": [{"id": cat[0], "name": cat[1]}],
    }
    if magnet:
        row["magnetUrl"] = "magnet:?xt=urn:btih:" + hashlib.sha1(title.encode()).hexdigest()
    else:
        row["downloadUrl"] = f"http://prowlarr:9696/1/download?apikey={KEY}&link={guid}"
    return row


EBOOKS = [
    release("a", "Terry Pratchett - Guards! Guards! (1989) [EPUB]", 900_000, 30),
    release("b", "Terry Pratchett - Guards! Guards! [MOBI]", 1_200_000, 100, magnet=False),
    release("c", "Terry Pratchett - Guards! Guards! GERMAN EPUB", 900_000, 500),
    release("d", "Terry Pratchett - Discworld Collection 1-41 EPUB", 50_000_000, 900),
    release("e", "Terry Pratchett - Guards! Guards! (Audiobook) MP3", 300_000_000, 40),
]
AUDIOBOOKS = [
    release(
        "f",
        "Terry Pratchett - Guards! Guards! (Unabridged) [MP3]",
        350_000_000,
        12,
        cat=(3030, "Audio/Audiobook"),
    ),
]


class World:
    """Prowlarr en qBittorrent."""

    def __init__(self) -> None:
        self.qbit = FakeQBit(password="pw")
        self.searches: list[tuple[str, list[str]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "qbittorrent":
            return self.qbit(request)
        if request.headers.get("x-api-key") != KEY:
            return httpx.Response(401)
        if request.url.path == "/api/v1/search":
            query = request.url.params["query"]
            cats = request.url.params.get_list("categories")
            self.searches.append((query, cats))
            if "Guards" not in query:
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=AUDIOBOOKS if cats == ["3030"] else EBOOKS)
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def _geen_boekenronde(monkeypatch):
    """De ronde loopt niet vanzelf (de runtime start de taken van plugins): tests roepen
    engine.tick zelf aan."""
    monkeypatch.setattr(
        catalog,
        "PLUGINS",
        tuple(dataclasses.replace(p, tasks=()) if p.id == "boeken" else p for p in catalog.PLUGINS),
    )
    engine._last_scan.clear()
    engine._last_clean[0] = time.time()  # geen opruimronde tenzij een test het wil
    engine._last_rss[0] = time.monotonic()  # geen RSS-beurt tenzij een test het wil
    engine.status.clear()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def ol(monkeypatch):
    fake = OpenLibrary()
    monkeypatch.setattr(openlibrary, "transport", lambda: httpx.MockTransport(fake))
    return fake


@pytest.fixture
async def world(client, admin, settings, monkeypatch, rt, ol):
    w = World()
    monkeypatch.setattr(
        arr_settings, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(w))
    )
    imports: list[tuple[str, str]] = []

    async def start_import(source, lib):
        imports.append((source, str(lib.id)))

    monkeypatch.setattr(engine, "start_import", start_import)
    w.imports = imports
    async with maker(settings)() as session:
        await arr_settings.store_prowlarr(
            session, settings, arr_settings.ProwlarrConf("http://prowlarr:9696", KEY)
        )
        await arr_settings.store_qbit(
            session, settings, arr_settings.QBitConf("http://qbittorrent:8080", "admin", "pw")
        )
    return w


async def grabs(settings) -> list[BookGrab]:
    async with maker(settings)() as session:
        return list(await session.scalars(select(BookGrab).order_by(BookGrab.created_at)))


async def book_named(settings, title: str) -> Book:
    async with maker(settings)() as session:
        return await session.scalar(select(Book).where(Book.title == title))


def finish(world: World, grab: BookGrab, settings, name: str, files: dict[str, bytes], **extra):
    """qBittorrent is klaar: de bestanden staan in de downloadmap."""
    folder = settings.data_dir / "import" / "torrents" / name
    for rel, data in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(data)
    world.qbit.torrents.append(
        {
            "hash": uuid.uuid4().hex + "0" * 8,
            "name": name,
            "state": "stalledUP",
            "progress": 1,
            "tags": engine.tag_of(grab.id),
            "category": "platform",
            "content_path": f"/downloads/{name}",
            **extra,
        }
    )


async def add_pratchett(client, headers, lib: str, **extra) -> dict:
    body = {"library_id": lib, "ol_key": PRATCHETT, "monitor": "all", "want": "ebook", **extra}
    r = await client.post(f"{B}/schrijvers", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# --- zuiver -----------------------------------------------------------------------------------


def test_manifest_en_categorieen():
    p = catalog.by_id()["boeken"]
    assert p.builtin and p.default_on and p.migrations == ("0056", "0065")
    assert p.routers == (
        "app.routers.boeken:router",
        "app.routers.boeken:covers_router",
        "app.routers.boeken_meer:router",
        "app.routers.boeken_lezen:router",
        "app.routers.boeken_opds:router",
    )
    assert torrents.CATEGORIES["book"] == (7000,) and torrents.CATEGORIES["audiobook"] == (3030,)
    assert tpb.CATS["book"] == "601,602" and tpb.CATS["audiobook"] == "102"


async def test_modellen_gelijk_aan_de_migratie(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "book_" in repr(c) or "'book'" in repr(c)] == []


def test_releases_lezen_en_kiezen():
    r = formats.parse("Terry Pratchett - Mort (1987) [EPUB] NL")
    assert (r.format, r.audio, r.languages, r.pack) == ("epub", False, frozenset({"nl"}), False)
    r = formats.parse("Pratchett - Mort", ("Audio/Audiobook",))
    assert r.audio and r.format is None
    r = formats.parse("Stephen Fry - Mythos [m4b]")
    assert r.audio and r.format == "m4b"
    # "IT" is de titel, geen taal; "en" in een Nederlandse zin ook niet
    assert formats.languages_in("Stephen King - IT (1986) EPUB", "IT") == frozenset()
    assert formats.languages_in("Kees en Klaas gaan naar zee") == frozenset()
    assert formats.languages_in("Boek [nl] epub") == frozenset({"nl"})
    assert formats.languages_in("Boek Nederlands epub") == frozenset({"nl"})

    want = formats.Want("Guards! Guards!", "Terry Pratchett", "ebook")
    prefs = formats.Prefs()
    cands = [
        formats.Candidate(
            r["guid"],
            r["title"],
            r["size"],
            r["seeders"],
            tuple(c["name"] for c in r["categories"]),
        )  # fmt: skip
        for r in EBOOKS
    ]
    best, verdicts = formats.choose(want, cands, prefs)
    assert best.candidate.id == "a" and best.release.format == "epub"
    by = {v.candidate.id: v for v in verdicts}
    assert by["b"].ok and by["b"].score < by["a"].score  # mobi na epub
    assert by["c"].reasons == ["language"]
    assert "pack" in by["d"].reasons and "title" in by["d"].reasons
    assert "audio" in by["e"].reasons
    best, _ = formats.choose(want, cands, prefs, blocked={"a"})
    assert best.candidate.id == "b"

    # Een Nederlands boek: de Nederlandse uitgave (andere titel) wint van de Engelse
    nl = formats.Want("Guards! Guards!", "Terry Pratchett", "ebook", ("Wacht! Wacht!",), "dut")
    best, _ = formats.choose(nl, [
        formats.Candidate("en", "Terry Pratchett - Guards! Guards! ENG EPUB", 900_000, 90),
        formats.Candidate("nl", "Terry Pratchett - Wacht! Wacht! NL EPUB", 900_000, 3),
    ], prefs)  # fmt: skip
    assert best.candidate.id == "nl"
    # Een korte titel alleen met de achternaam erbij
    mort = formats.Want("Mort", "Terry Pratchett", "ebook")
    assert formats.fits(mort, "Terry Pratchett - Mort EPUB")
    assert not formats.fits(mort, "Mortal Engines EPUB")
    # Luisterboek: te klein en geen audio vallen af
    audio = formats.Want("Mort", "Terry Pratchett", "audiobook")
    v = formats.judge(audio, formats.Candidate("x", "Pratchett - Mort MP3", 1000, 5), prefs)
    assert v.reasons == ["too_small"]
    v = formats.judge(audio, formats.Candidate("y", "Pratchett - Mort EPUB", 900_000, 5), prefs)
    assert "not_audio" in v.reasons


def test_open_library_lezen():
    hits = openlibrary.parse_work_hits({"docs": WORKS[:2] + [{"key": "/works/kapot"}, "x"]})
    assert [h.key for h in hits] == ["OL1W", "OL2W"]
    assert hits[0].authors == [(PRATCHETT, "Terry Pratchett")]
    assert hits[0].isbn == "9780552130001" and hits[0].languages == ["eng", "dut"]
    assert openlibrary.parse_work_hits([1, 2]) == [] and openlibrary.parse_author_hits([]) == []
    assert openlibrary.split_series("Discworld #8") == ("Discworld", "8")
    assert openlibrary.split_series("De Kronieken van Narnia, deel 2") == (
        "De Kronieken van Narnia",
        "2",
    )
    assert openlibrary.split_series("(Mistborn)") == ("Mistborn", None)
    w = openlibrary.parse_work("OL1W", {"title": "X", "series": ["Reeks nr. 3"], "covers": [-1]})
    assert (w.series, w.series_pos, w.cover_id) == ("Reeks", "3", None)
    editions = openlibrary.parse_editions(
        {"entries": [{"key": "/books/OL1M", "title": "A", "publish_date": "2001",
                      "languages": [{"key": "/languages/dut"}], "isbn_13": ["9789022554080"]}]}
    )  # fmt: skip
    hit = openlibrary.work_hit(openlibrary.Work(key="OL1W", title="A"), editions)
    assert (hit.year, hit.languages, hit.editions, hit.isbn) == (2001, ["dut"], 1, "9789022554080")
    assert openlibrary.cover_url(5, "M") == (
        "https://covers.openlibrary.org/b/id/5-M.jpg?default=false"
    )


def _rows(root_id, spec: list[tuple[str, int]]) -> list[library._Row]:
    """spec: (pad, grootte); een pad dat op / eindigt is een map."""
    ids: dict[str, uuid.UUID] = {"": root_id}
    rows = []
    for path, size in spec:
        is_dir = path.endswith("/")
        clean = path.rstrip("/")
        parent = clean.rsplit("/", 1)[0] if "/" in clean else ""
        ids[clean] = uuid.uuid4()
        rows.append(
            library._Row(ids[clean], ids[parent], clean.rsplit("/", 1)[-1],
                         "dir" if is_dir else "file", size, None if is_dir else "a" * 64, None)
        )  # fmt: skip
    return rows


def test_bibliotheek_op_schijf_lezen_en_koppelen():
    root_id = uuid.uuid4()
    tree = library.build(root_id, _rows(root_id, [
        ("Terry Pratchett/", 0),
        ("Terry Pratchett/Guards! Guards! (1989)/", 0),
        ("Terry Pratchett/Guards! Guards! (1989)/Guards! Guards! - Terry Pratchett.epub", 10),
        ("Terry Pratchett/Guards! Guards! (1989)/cover.jpg", 3),
        ("Terry Pratchett/Mort.mobi", 20),
        ("Terry Pratchett/Schijfwereld/", 0),
        ("Terry Pratchett/Schijfwereld/08 - Wacht! Wacht!.epub", 5),
        ("Terry Pratchett/Schijfwereld/02 - Het licht van de toverkunst.epub", 6),
        ("Terry Pratchett/Thud!/", 0),
        ("Terry Pratchett/Thud!/Thud!.epub", 4),
        ("Terry Pratchett/Thud!/Thud!.mobi", 4),
        ("Stephen Fry/", 0),
        ("Stephen Fry/Mythos/", 0),
        ("Stephen Fry/Mythos/CD1/", 0),
        ("Stephen Fry/Mythos/CD1/01.mp3", 100),
        ("Stephen Fry/Mythos/CD2/", 0),
        ("Stephen Fry/Mythos/CD2/01.mp3", 100),
        ("Frank Herbert - Dune.epub", 7),
        ("notities.txt", 1),
    ]))  # fmt: skip
    by_path = {e.path: e for e in tree.entries}
    assert set(by_path) == {
        "Terry Pratchett/Guards! Guards! (1989)",
        "Terry Pratchett/Mort.mobi",
        "Terry Pratchett/Schijfwereld/08 - Wacht! Wacht!.epub",
        "Terry Pratchett/Schijfwereld/02 - Het licht van de toverkunst.epub",
        "Terry Pratchett/Thud!",  # epub en mobi met dezelfde naam: één boek, geen reeks
        "Stephen Fry/Mythos",
        "Frank Herbert - Dune.epub",
    }
    assert by_path["Stephen Fry/Mythos"].kinds == {"audiobook"}
    assert by_path["Stephen Fry/Mythos"].size == 200
    assert by_path["Terry Pratchett/Guards! Guards! (1989)"].cover_blob == "a" * 64
    assert set(tree.authors) == {"Terry Pratchett", "Stephen Fry"}

    lib_id = uuid.uuid4()
    tp = BookAuthor(id=uuid.uuid4(), library_id=lib_id, name="Terry Pratchett",
                    sort_name="Pratchett, Terry")  # fmt: skip
    guards = Book(id=uuid.uuid4(), library_id=lib_id, author_id=tp.id, title="Guards! Guards!",
                  alt_titles=["Wacht! Wacht!"], want="both")  # fmt: skip
    mort = Book(id=uuid.uuid4(), library_id=lib_id, author_id=tp.id, title="Mort",
                alt_titles=[], want="ebook")  # fmt: skip
    m = library.match(tree, [tp], [guards, mort])
    assert m.authors == {"Terry Pratchett": tp}
    assert {e.path for e in m.books[guards.id]} == {
        "Terry Pratchett/Guards! Guards! (1989)",
        "Terry Pratchett/Schijfwereld/08 - Wacht! Wacht!.epub",
    }
    assert [e.path for e in m.books[mort.id]] == ["Terry Pratchett/Mort.mobi"]
    assert {e.path for e in m.unmatched} == {
        "Stephen Fry/Mythos",
        "Frank Herbert - Dune.epub",
        "Terry Pratchett/Schijfwereld/02 - Het licht van de toverkunst.epub",
        "Terry Pratchett/Thud!",
    }
    present = library.presence(m)
    assert present[guards.id].formats == ["ebook"] and present[guards.id].size == 15
    assert library.missing(guards, present[guards.id]) == ["audiobook"]
    assert library.missing(mort, None) == ["ebook"]
    assert library.sort_name("Terry Pratchett") == "Pratchett, Terry"


def test_paden_van_readarr():
    roots = ["/books/", "/media/luisterboeken"]
    assert readarr.relative("/books/A/B (1999)/b.epub", roots) == "A/B (1999)/b.epub"
    assert readarr.book_path("/books/A/B (1999)/b.epub", roots, None) == "A/B (1999)"
    assert readarr.book_path("/media/luisterboeken/A/B/CD1/01.mp3", roots, None) == "A/B"
    assert readarr.book_path("/books/A/b.epub", roots, None) == "A/b.epub"
    assert readarr.book_path("/elders/A/B/b.epub", roots, "/elders/A") == "A/B"
    assert readarr.book_path("/elders/A/B/b.epub", roots, None) is None
    with pytest.raises(readarr.ReadarrError):
        readarr.check_base("ftp://readarr")
    assert covers.allowed("https://images.gr-assets.com/books/1.jpg")
    assert not covers.allowed("http://covers.openlibrary.org/b/id/1-L.jpg")  # geen https
    assert not covers.allowed("https://user@covers.openlibrary.org/x.jpg")
    assert not covers.allowed("https://evil.example/covers.openlibrary.org.jpg")


async def test_klaarzetten(settings, tmp_path):
    def files(spec):
        top = tmp_path / spec[0]
        for rel in spec[1:]:
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_bytes(b"x" * 10)
        return top

    lib_id = uuid.uuid4()
    author = BookAuthor(id=uuid.uuid4(), library_id=lib_id, name="Stephen Fry", path=None)
    book = Book(id=uuid.uuid4(), library_id=lib_id, author_id=author.id,
                title="Mythos: A Retelling", year=2017, alt_titles=[], want="audiobook",
                path=None)  # fmt: skip
    row = BookGrab(id=uuid.uuid4(), book_id=book.id, format="audiobook")
    src = files(["torrent", "Stephen Fry - Mythos/CD1/01.mp3", "Stephen Fry - Mythos/CD2/01.mp3",
                 "Stephen Fry - Mythos/cover.jpg", "Stephen Fry - Mythos/info.nfo"])  # fmt: skip
    conf = engine.book_settings.clean({})
    staged = engine.stage(settings, row, book, author, src, conf)
    assert staged == f"boeken/{row.id}"
    top = settings.data_dir / "import" / "boeken" / str(row.id)
    got = sorted(str(p.relative_to(top)) for p in top.rglob("*") if p.is_file())
    assert got == [
        "Stephen Fry/Mythos A Retelling (2017)/CD1/01.mp3",
        "Stephen Fry/Mythos A Retelling (2017)/CD2/01.mp3",
        "Stephen Fry/Mythos A Retelling (2017)/cover.jpg",
    ]
    # Een tweede formaat komt in de map van het boek
    book.path = "Stephen Fry/Mythos (2017)"
    assert engine.target_dirs(book, author) == ["Stephen Fry", "Mythos (2017)"]
    book.path = "Stephen Fry/Mythos.epub"
    assert engine.target_dirs(book, author) == ["Stephen Fry", "Mythos A Retelling (2017)"]
    # Een e-book zonder de titel in een groot pakket: niets
    ebook = BookGrab(id=uuid.uuid4(), book_id=book.id, format="ebook")
    pack = files(["pakket"] + [f"boek{i}.epub" for i in range(8)])
    assert engine.stage(settings, ebook, book, author, pack, conf) is None
    assert engine.queries(book, author) == ["Stephen Fry Mythos"]  # "Mythos" alleen: te kort
    book.alt_titles = ["Mythos: De Griekse mythen"]
    assert engine.queries(book, author) == ["Stephen Fry Mythos"]  # dezelfde, één keer


# --- de API -------------------------------------------------------------------------------------


async def test_schrijver_toevoegen_volgen_en_aanpassen(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")

    r = await client.get(f"{B}/zoeken", params={"q": "pratchett", "soort": "schrijver",
                                                "library": lib}, headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    [hit] = r.json()
    assert hit["key"] == PRATCHETT and hit["editions"] == 120 and hit["added"] is None
    assert "1948" in hit["detail"] and "Guards! Guards!" in hit["detail"]
    assert hit["cover"].startswith(f"{B}/ol/a/{PRATCHETT}.webp?sig=")

    author = await add_pratchett(client, headers, lib)
    assert author["name"] == "Terry Pratchett" and author["sort_name"] == "Pratchett, Terry"
    assert author["bio"].startswith("Engelse") and author["monitored"]
    assert author["books"] == 3  # bundel, zonder jaar, set en alleen Duits vallen af
    r = await client.post(f"{B}/schrijvers", json={"library_id": lib, "ol_key": PRATCHETT},
                          headers=headers)  # fmt: skip
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boeken_author_exists"

    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    titles = {b["title"]: b for b in view["books"]}
    assert set(titles) == {"Guards! Guards!", "Mort", "The Shepherd's Crown"}
    guards = titles["Guards! Guards!"]
    assert guards["language"] == "dut" and guards["missing"] == ["ebook"] and guards["monitored"]
    assert guards["have"] == [] and guards["cover"] is None  # nog niet opgehaald

    # Zoeken toont dat hij er al is
    r = await client.get(f"{B}/zoeken", params={"q": "pratchett", "soort": "schrijver",
                                                "library": lib}, headers=headers)  # fmt: skip
    assert r.json()[0]["added"] == author["id"]
    r = await client.get(f"{B}/zoeken", params={"q": "mort", "library": lib}, headers=headers)
    assert r.json()[0]["added"] == titles["Mort"]["id"]

    # Aanpassen: luisterboek erbij, alle boeken niet meer volgen
    change = {"want": "both", "books_monitored": False}
    r = await client.patch(f"{B}/schrijvers/{author['id']}", json=change, headers=headers)
    assert r.status_code == 200 and r.json()["want"] == "both"
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    assert all(not b["monitored"] and b["missing"] == ["ebook", "audiobook"] for b in view["books"])

    # Een boek: andere titels, taal; edities van Open Library
    change = {"alt_titles": ["Wacht! Wacht!", " Wacht! Wacht! "], "language": "dut",
              "monitored": True}  # fmt: skip
    r = await client.patch(f"{B}/boeken/{guards['id']}", json=change, headers=headers)
    assert r.status_code == 200 and r.json()["alt_titles"] == ["Wacht! Wacht!"]
    r = await client.get(f"{B}/boeken/{guards['id']}/edities", headers=headers)
    eds = r.json()
    assert [e["key"] for e in eds] == ["OL10M", "OL11M"]  # de gekozen talen eerst (nl)
    assert eds[0]["cover"].startswith(f"{B}/ol/b/201.webp?sig=")

    # Vernieuwen: niets nieuws; een boek los toevoegen
    r = await client.post(f"{B}/schrijvers/{author['id']}/vernieuwen", headers=headers)
    assert r.status_code == 200 and r.json()["books"] == 3
    r = await client.post(f"{B}/boeken", json={"library_id": lib, "ol_key": "OL6W"},
                          headers=headers)  # fmt: skip
    assert r.status_code == 201, r.text
    zauber = r.json()
    assert zauber["title"] == "Der Zauberhut" and zauber["author_id"] == author["id"]
    assert zauber["description"] == "Over Der Zauberhut." and zauber["language"] == "dut"
    r = await client.post(f"{B}/boeken", json={"library_id": lib, "ol_key": "OL6W"},
                          headers=headers)  # fmt: skip
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boeken_book_exists"

    # Open Library weg: een nette fout
    ol.down = True
    r = await client.get(f"{B}/zoeken", params={"q": "mort"}, headers=headers)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "boeken_openlibrary"
    ol.down = False

    r = await client.delete(f"{B}/boeken/{zauber['id']}", headers=headers)
    assert r.status_code == 204
    r = await client.delete(f"{B}/schrijvers/{author['id']}", headers=headers)
    assert r.status_code == 204
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    assert view["authors"] == [] and view["books"] == []


async def test_de_ronde_zoekt_downloadt_en_importeert(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib)

    await engine.tick(settings)
    [grab] = await grabs(settings)
    assert grab.release == "Terry Pratchett - Guards! Guards! (1989) [EPUB]"
    assert (grab.state, grab.format, grab.quality) == ("downloading", "ebook", "epub")
    assert world.qbit.added[0]["tags"] == engine.tag_of(grab.id)
    assert world.qbit.added[0]["urls"].startswith("magnet:")
    queries = [q for q, _ in world.searches]
    assert sorted(queries) == ["Terry Pratchett Guards! Guards!", "Terry Pratchett Mort"]
    assert all(c == ["7000"] for _, c in world.searches)
    assert not any("Shepherd" in q for q in queries)  # nog niet verschenen
    assert len(grab.guid) == 40 and KEY not in grab.guid

    # Gegevens aangevuld, hoezen opgehaald (de echte omzetting)
    guards = await book_named(settings, "Guards! Guards!")
    assert guards.description == "Over Guards! Guards!." and guards.series == "Discworld"
    assert guards.series_pos == "8" and guards.cover and guards.enriched_at
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    cover = next(b for b in view["books"] if b["title"] == "Guards! Guards!")["cover"]
    assert cover.startswith(f"{B}/hoes/{guards.cover}/w256.webp?sig=")
    r = await client.get(cover)  # zonder login: ondertekend
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    r = await client.get(cover.replace("sig=", "sig=0"))
    assert r.status_code == 404
    assert view["authors"][0]["photo"].startswith(f"{B}/hoes/")

    # Nog een ronde: niets opnieuw (er loopt een download, Mort was net gezocht)
    searched = len(world.searches)
    await engine.tick(settings)
    assert len(world.searches) == searched

    # Klaar in qBittorrent: het beste e-book, hernoemd, naar de import
    name = "Terry Pratchett - Guards! Guards! (1989) [EPUB]"
    finish(world, grab, settings, name, {
        "Guards Guards.epub": b"PK" + b"e" * 9000,
        "Guards Guards.mobi": b"m" * 9000,
        "Extra/Guards Guards.pdf": b"p" * 9000,
        "cover.jpg": jpeg(),
    })  # fmt: skip
    await engine.tick(settings)
    [grab] = await grabs(settings)
    assert grab.state == "imported", grab.reason
    assert world.imports == [(f"boeken/{grab.id}", lib)]
    staged = (settings.data_dir / "import" / "boeken" / str(grab.id) / "Terry Pratchett"
              / "Guards! Guards! (1989)")  # fmt: skip
    assert [p.name for p in staged.iterdir()] == ["Guards! Guards! - Terry Pratchett.epub"]
    assert world.qbit.torrents == []
    assert not (settings.data_dir / "import" / "torrents" / name).exists()
    guards = await book_named(settings, "Guards! Guards!")
    assert guards.path == "Terry Pratchett/Guards! Guards! (1989)"
    async with maker(settings)() as session:
        author = await session.scalar(select(BookAuthor))
        note = await session.scalar(select(Notification).where(Notification.kind == "download"))
    assert author.path == "Terry Pratchett"
    assert note.params["state"] == "done" and note.link == f"/boeken/boek/{guards.id}"

    # De import zet het bestand in de bibliotheek: dan staat het boek er
    folder = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()["root_id"]
    tp = await mkdir(client, headers, folder, "Terry Pratchett")
    gg = await mkdir(client, headers, tp, "Guards! Guards! (1989)")
    r = await put(
        client, headers, gg, "Guards! Guards! - Terry Pratchett.epub", b"PK" + b"e" * 9000
    )
    assert r.status_code == 201, r.text
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    book = next(b for b in view["books"] if b["title"] == "Guards! Guards!")
    assert book["have"] == ["ebook"] and book["missing"] == [] and book["grab"] is None
    assert view["authors"][0]["have"] == 1
    detail = (await client.get(f"{B}/boeken/{book['id']}", headers=headers)).json()
    assert [f["name"] for f in detail["files"]] == ["Guards! Guards! - Terry Pratchett.epub"]
    assert detail["entries"][0]["dir"] and detail["entries"][0]["folder_id"] == gg
    assert detail["grabs"][0]["state"] == "imported"

    activity = (await client.get(f"{B}/activiteit", headers=headers)).json()
    assert activity["queue"] == [] and activity["history"][0]["book"] == "Guards! Guards!"
    assert activity["history"][0]["author"] == "Terry Pratchett"


async def test_fout_in_qbittorrent_kiest_de_volgende(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib)
    await engine.tick(settings)
    [first] = await grabs(settings)
    world.qbit.torrents.append({"hash": "c" * 40, "name": "x", "state": "error",
                                "progress": 0.2, "tags": engine.tag_of(first.id),
                                "category": "platform"})  # fmt: skip
    await engine.tick(settings)
    first_after, second = await grabs(settings)
    assert first_after.state == "failed" and "fout" in first_after.reason
    assert second.release == "Terry Pratchett - Guards! Guards! [MOBI]"  # de volgende goede
    # Een adres van Prowlarr (met de sleutel) gaat naar qBittorrent, niet in de database
    assert world.qbit.added[-1]["urls"].startswith("http://prowlarr:9696/1/download?apikey=")
    assert KEY not in second.guid and KEY not in json.dumps(second.release)

    # Klaar, maar geen e-book in de download: mislukt
    finish(world, second, settings, "leeg", {"readme.txt": b"x" * 100})
    await engine.tick(settings)
    rows = await grabs(settings)
    assert rows[1].state == "failed" and rows[1].reason == "geen e-book in de download"
    # Niets goeds meer over (epub en mobi op de zwarte lijst)
    assert len(rows) == 2


async def test_zelf_kiezen_stoppen_en_vergeten(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib, search=False, want="both")
    guards = await book_named(settings, "Guards! Guards!")

    r = await client.get(f"{B}/boeken/{guards.id}/releases", params={"format": "audiobook"},
                         headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    assert [x["title"] for x in r.json()["results"] if x["ok"]] == [AUDIOBOOKS[0]["title"]]
    r = await client.get(f"{B}/boeken/{guards.id}/releases", headers=headers)
    body = r.json()
    ok = [x for x in body["results"] if x["ok"]]
    assert [x["format"] for x in ok] == ["epub", "mobi"]
    assert all(set(x) >= {"n", "score", "reasons", "languages", "indexer"} for x in body["results"])
    german = next(x for x in body["results"] if "GERMAN" in x["title"])
    assert german["reasons"] == ["language"] and german["languages"] == ["de"]

    mobi = ok[1]
    r = await client.post(f"{B}/boeken/{guards.id}/releases",
                          json={"token": body["token"], "n": mobi["n"], "format": "ebook"},
                          headers=headers)  # fmt: skip
    assert r.status_code == 201, r.text
    grab = r.json()
    assert grab["release"] == mobi["title"] and grab["state"] == "downloading"
    assert world.qbit.added[-1]["tags"] == engine.tag_of(uuid.UUID(grab["id"]))
    r = await client.post(f"{B}/boeken/{guards.id}/releases",
                          json={"token": "verlopen-token", "n": 0, "format": "ebook"},
                          headers=headers)  # fmt: skip
    assert r.status_code == 410

    # Live stand uit qBittorrent in de activiteit
    world.qbit.torrents.append({"hash": "d" * 40, "name": "x", "state": "downloading",
                                "progress": 0.5, "dlspeed": 1000, "eta": 60, "num_seeds": 4,
                                "tags": engine.tag_of(uuid.UUID(grab["id"])),
                                "category": "platform"})  # fmt: skip
    activity = (await client.get(f"{B}/activiteit", headers=headers)).json()
    [row] = activity["queue"]
    assert (row["progress"], row["speed"], row["eta"], row["seeds"]) == (0.5, 1000, 60, 4)
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    book = next(b for b in view["books"] if b["id"] == str(guards.id))
    assert book["grab"]["state"] == "downloading"

    # Stoppen: weg uit qBittorrent, op de zwarte lijst
    r = await client.delete(f"{B}/activiteit/{grab['id']}", headers=headers)
    assert r.status_code == 204
    assert world.qbit.torrents == []
    [row] = await grabs(settings)
    assert (row.state, row.reason) == ("failed", "gestopt")
    body = (await client.get(f"{B}/boeken/{guards.id}/releases", headers=headers)).json()
    stopped = next(x for x in body["results"] if x["title"] == mobi["title"])
    assert stopped["reasons"] == ["blocked"]
    # Vergeten: uit de geschiedenis en van de zwarte lijst
    r = await client.delete(f"{B}/activiteit/{grab['id']}", headers=headers)
    assert r.status_code == 204 and await grabs(settings) == []
    body = (await client.get(f"{B}/boeken/{guards.id}/releases", headers=headers)).json()
    assert next(x for x in body["results"] if x["title"] == mobi["title"])["ok"]

    # Nu zoeken: de ronde pakt het boek meteen
    r = await client.post(f"{B}/boeken/{guards.id}/zoeken", headers=headers)
    assert r.status_code == 202
    await engine.tick(settings)
    assert {g.format for g in await grabs(settings)} == {"ebook", "audiobook"}
    r = await client.post(f"{B}/zoek-alles", params={"library": lib}, headers=headers)
    assert r.status_code == 200 and r.json()["books"] >= 1


async def test_zonder_qbittorrent_geen_downloads(client, admin, settings, rt, ol, monkeypatch):
    headers, _ = admin

    async def no_sources(session):
        return []  # The Pirate Bay (een plugin) zou anders echt zoeken

    monkeypatch.setattr(engine, "extras", no_sources)
    lib = await make_library(client, headers, settings, "books", "Boeken")
    overview = (await client.get(B, headers=headers)).json()
    assert overview["admin"] and not overview["ready"]
    assert overview["libraries"][0]["id"] == lib and overview["default_copies"] is not None
    await add_pratchett(client, headers, lib)
    guards = await book_named(settings, "Guards! Guards!")
    r = await client.get(f"{B}/boeken/{guards.id}/releases", headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boeken_download_off"
    await engine.tick(settings)  # geen fout, geen downloads
    assert await grabs(settings) == []


async def test_bibliotheek_scannen_en_herkennen(client, admin, settings, world, ol, monkeypatch):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    folder = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()["root_id"]
    asimov = await mkdir(client, headers, folder, "Isaac Asimov")
    found = await mkdir(client, headers, asimov, "Foundation (1951)")
    await put(client, headers, found, "Foundation - Isaac Asimov.epub", b"f" * 100)
    await put(client, headers, asimov, "I, Robot.mobi", b"r" * 50)
    await put(client, headers, asimov, "I, Robot.epub", b"r" * 60)
    sanderson = await mkdir(client, headers, folder, "Brandon Sanderson")
    mistborn = await mkdir(client, headers, sanderson, "Mistborn")
    await put(client, headers, mistborn, "01 - The Final Empire.epub", b"m" * 70)
    await put(client, headers, mistborn, "02 - The Well of Ascension.epub", b"w" * 80)
    fry = await mkdir(client, headers, folder, "Stephen Fry")
    mythos = await mkdir(client, headers, fry, "Mythos")
    for cd in ("CD1", "CD2"):
        part = await mkdir(client, headers, mythos, cd)
        await put(client, headers, part, "01.mp3", b"a" * 300)
    await put(client, headers, folder, "Frank Herbert - Dune.epub", b"d" * 30)
    await put(client, headers, folder, "notities.txt", b"n")

    r = await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"books": 6, "new_authors": 4, "new_books": 6, "unmatched": 0}
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    books = {b["title"]: b for b in view["books"]}
    assert set(books) == {"Foundation", "I, Robot", "The Final Empire", "The Well of Ascension",
                          "Mythos", "Dune"}  # fmt: skip
    assert books["Mythos"]["have"] == ["audiobook"] and books["Mythos"]["size"] == 600
    assert books["Mythos"]["want"] == "audiobook" and books["I, Robot"]["size"] == 110
    assert books["The Final Empire"]["series"] == "Mistborn"
    assert books["The Final Empire"]["series_pos"] == "1"
    assert books["The Well of Ascension"]["series_pos"] == "2"
    assert books["Foundation"]["year"] == 1951 and books["Foundation"]["source"] == "lokaal"
    assert all(not b["monitored"] for b in view["books"])
    authors = {a["name"]: a for a in view["authors"]}
    assert set(authors) == {"Isaac Asimov", "Brandon Sanderson", "Stephen Fry", "Frank Herbert"}
    assert authors["Isaac Asimov"]["have"] == 2 and authors["Isaac Asimov"]["folder_id"] == asimov
    assert authors["Frank Herbert"]["path"] is None

    # Opnieuw scannen: niets nieuws
    r = await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    assert r.json()["new_books"] == 0 and r.json()["books"] == 6

    # Aanvullen: Mythos krijgt een sleutel, het jaar en de hoes van Open Library
    monkeypatch.setattr(engine, "ENRICH_PER_ROUND", 10)
    await engine.tick(settings)
    async with maker(settings)() as session:
        mythos_row = await session.scalar(select(Book).where(Book.title == "Mythos"))
    assert mythos_row.ol_key == "OL9W" and mythos_row.year == 2017 and mythos_row.enriched_at


async def test_rechten(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib, search=False)
    guards = await book_named(settings, "Guards! Guards!")
    user, user_id = await person(client, headers, "gezin@example.nl")

    overview = (await client.get(B, headers=user)).json()
    assert overview == {"admin": False, "ready": False, "libraries": [], "default_copies": None,
                        "split": False}  # fmt: skip
    assert (await client.get(f"{B}/bibliotheek/{lib}", headers=user)).status_code == 404
    assert (await client.get(f"{B}/boeken/{guards.id}", headers=user)).status_code == 404
    for method, path in [
        ("GET", f"{B}/zoeken?q=mort"),
        ("POST", f"{B}/schrijvers"),
        ("GET", f"{B}/activiteit"),
        ("GET", f"{B}/instellingen"),
        ("POST", f"{B}/boeken/{guards.id}/zoeken"),
        ("GET", f"{B}/boeken/{guards.id}/releases"),
        ("POST", f"{B}/overnemen/readarr"),
        ("POST", f"{B}/scannen?library={lib}"),
    ]:
        r = await client.request(method, path, headers=user, json={})
        assert r.status_code == 403, path

    folder = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()["root_id"]
    await share_with(client, headers, folder, user_id=user_id, permission="read")
    overview = (await client.get(B, headers=user)).json()
    assert [x["id"] for x in overview["libraries"]] == [lib]
    assert not overview["libraries"][0]["mine"] and not overview["libraries"][0]["can_edit"]
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=user)).json()
    assert not view["can_edit"] and len(view["books"]) == 3
    assert (await client.get(f"{B}/boeken/{guards.id}", headers=user)).status_code == 200


async def test_instellingen(client, admin, settings, rt):
    headers, _ = admin
    r = await client.get(f"{B}/instellingen", headers=headers)
    body = r.json()
    assert body["languages"] == ["nl", "en"] and body["ebook_formats"][0] == "epub"
    assert "m4b" in body["all_audio_formats"] and body["rename"]
    body.update(languages=["nl"], ebook_formats=["pdf", "kapot", "epub"], audio_formats=[],
                min_seeders=3)  # fmt: skip
    del body["all_ebook_formats"], body["all_audio_formats"]
    r = await client.put(f"{B}/instellingen", json=body, headers=headers)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["languages"] == ["nl"] and got["ebook_formats"] == ["pdf", "epub"]
    assert got["audio_formats"] == list(formats.DEFAULT_AUDIO) and got["min_seeders"] == 3
    assert (await client.get(f"{B}/instellingen", headers=headers)).json() == got
    r = await client.put(f"{B}/instellingen", json={**body, "languages": ["xx"]}, headers=headers)
    assert r.status_code == 422


# --- overnemen uit Readarr ------------------------------------------------------------------------


class Readarr:
    def __init__(self, profile: str = "eBook") -> None:
        self.profile = profile
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        if request.headers.get("x-api-key") != "readarr-sleutel-123":
            return httpx.Response(401)
        path = request.url.path
        if path == "/api/v1/system/status":
            return httpx.Response(200, json={"appName": "Readarr", "version": "0.4.18.2805"})
        if path == "/api/v1/rootfolder":
            return httpx.Response(200, json=[{"path": "/books/"}])
        if path == "/api/v1/qualityprofile":
            return httpx.Response(200, json=[{"id": 1, "name": self.profile}])
        if path == "/api/v1/author":
            return httpx.Response(200, json=[{
                "id": 1, "authorName": "Terry Pratchett", "sortName": "pratchett, terry",
                "foreignAuthorId": "1654", "monitored": True, "monitorNewItems": "new",
                "path": "/books/Terry Pratchett", "qualityProfileId": 1,
                "overview": "Schrijver uit Readarr",
            }])  # fmt: skip
        if path == "/api/v1/book":
            return httpx.Response(200, json=[
                {"id": 10, "title": "Guards! Guards!", "authorId": 1, "foreignBookId": "64216",
                 "monitored": True, "releaseDate": "1989-11-01T00:00:00Z",
                 "seriesTitle": "Discworld #8; Discworld - City Watch #1",
                 "editions": [{"monitored": True, "isbn13": "9780552134620",
                               "language": "English", "pageCount": 416}],
                 "images": [{"coverType": "cover",
                             "url": "https://images.gr-assets.com/books/1.jpg"}],
                 "statistics": {"bookFileCount": 2}},
                {"id": 11, "title": "Mort", "authorId": 1, "foreignBookId": "386372",
                 "monitored": False, "releaseDate": "1987-11-12T00:00:00Z",
                 "images": [{"coverType": "cover", "url": "http://ergens/1.jpg"}],
                 "statistics": {"bookFileCount": 0}},
                {"id": 12, "title": "Zwerfboek", "authorId": 99},
            ])  # fmt: skip
        if path == "/api/v1/bookfile":
            assert request.url.params.get_list("bookId") == ["10"]
            return httpx.Response(200, json=[
                {"bookId": 10, "path": "/books/Terry Pratchett/Guards! Guards! (1989)/a.epub"},
                {"bookId": 10, "path": "/books/Terry Pratchett/Guards! Guards! (1989)/a.mobi"},
            ])  # fmt: skip
        return httpx.Response(404)


async def test_overnemen_uit_readarr(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    fake = Readarr()
    monkeypatch.setattr(readarr, "transport", lambda: httpx.MockTransport(fake))
    body = {"library_id": lib, "url": "http://readarr:8787/", "key": "readarr-sleutel-123"}

    r = await client.post(f"{B}/overnemen/readarr", json={**body, "key": "verkeerd-123"},
                          headers=headers)  # fmt: skip
    assert r.status_code == 422 and "weigert" in r.json()["detail"]["message"]
    assert "verkeerd" not in r.text

    r = await client.post(f"{B}/overnemen/readarr", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"version": "0.4.18.2805", "authors": 1, "new_authors": 1, "books": 2,
                        "new_books": 2, "with_files": 1, "settings": []}  # fmt: skip
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    [author] = view["authors"]
    assert (author["name"], author["sort_name"], author["source"], author["monitor_new"]) == (
        "Terry Pratchett", "pratchett, terry", "readarr", "all",
    )  # fmt: skip
    books = {b["title"]: b for b in view["books"]}
    assert books["Guards! Guards!"]["series"] == "Discworld"
    assert books["Guards! Guards!"]["series_pos"] == "8"
    assert (
        books["Guards! Guards!"]["language"] == "eng" and books["Guards! Guards!"]["year"] == 1989
    )
    assert not books["Mort"]["monitored"] and books["Guards! Guards!"]["monitored"]
    async with maker(settings)() as session:
        guards = await session.scalar(select(Book).where(Book.title == "Guards! Guards!"))
        mort = await session.scalar(select(Book).where(Book.title == "Mort"))
    assert guards.path == "Terry Pratchett/Guards! Guards! (1989)"
    assert guards.cover_url == "https://images.gr-assets.com/books/1.jpg"
    assert mort.cover_url is None  # geen https: niet ophalen
    assert guards.ids == {"readarr": "10", "foreign": "64216"}

    # Een tweede Readarr voor luisterboeken: dezelfde boeken, nu e-book én luisterboek
    fake.profile = "Spoken Word"
    r = await client.post(f"{B}/overnemen/readarr", json=body, headers=headers)
    assert r.json()["new_authors"] == 0 and r.json()["new_books"] == 0
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    assert view["authors"][0]["want"] == "both"
    assert {b["want"] for b in view["books"]} == {"both"}

    # Geen Readarr
    monkeypatch.setattr(readarr, "transport", lambda: httpx.MockTransport(
        lambda request: httpx.Response(200, json={"appName": "Sonarr"})
    ))  # fmt: skip
    r = await client.post(f"{B}/overnemen/readarr", json=body, headers=headers)
    assert r.status_code == 422 and "geen Readarr" in r.json()["detail"]["message"]


# --- plaatjes van Open Library bij het zoeken ---------------------------------------------------


async def test_hoezen_van_open_library_bij_zoeken(client, admin, settings, rt, ol):
    headers, _ = admin
    r = await client.get(f"{B}/zoeken", params={"q": "guards"}, headers=headers)
    [hit] = r.json()
    assert hit["cover"].startswith(f"{B}/ol/b/101.webp?sig=")
    r = await client.get(hit["cover"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    calls = len(ol.calls)
    assert (await client.get(hit["cover"])).status_code == 200
    assert len(ol.calls) == calls  # de tweede keer uit de eigen opslag
    assert (
        await client.get(hit["cover"].replace("101", "102"))
    ).status_code == 404  # sig klopt niet
    # Een schrijver op zijn sleutel (via een omleiding naar archive.org)
    r = await client.get(f"{B}/zoeken", params={"q": "pratchett", "soort": "schrijver"},
                         headers=headers)  # fmt: skip
    r = await client.get(r.json()[0]["cover"])
    assert r.status_code == 200
    # Open Library weg: 503, niets kapot
    ol.down = True
    from app.routers import boeken as router

    router._ol_cache.clear()
    r = await client.get(hit["cover"])
    assert r.status_code == 503


async def test_oude_hoezen_opruimen(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib, search=False)
    await engine.tick(settings)
    guards = await book_named(settings, "Guards! Guards!")
    base = covers.root(settings)
    stray = base / ("f" * 64)
    stray.mkdir(parents=True)
    old = time.time() - 7200
    for p in [stray, base / guards.cover]:
        os.utime(p, (old, old))
    engine._last_clean[0] = 0.0
    await engine.tick(settings)
    assert not stray.exists() and (base / guards.cover).is_dir()


async def test_restanten_opnieuw_importeren(client, admin, settings, world, ol, monkeypatch):
    """De import liet iets staan (bv. "in gebruik"): de ronde probeert het een uur later opnieuw,
    en ruimt lege mappen op."""
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib)
    await engine.tick(settings)
    [grab] = await grabs(settings)
    finish(world, grab, settings, "klaar", {"Guards Guards.epub": b"e" * 9000})
    await engine.tick(settings)
    assert world.imports == [(f"boeken/{grab.id}", lib)]
    async with maker(settings)() as session:
        row = await session.get(BookGrab, grab.id)
        row.updated_at = datetime.now(UTC) - timedelta(hours=2)
        await session.commit()
    empty = settings.data_dir / "import" / "boeken" / str(uuid.uuid4())
    empty.mkdir(parents=True)
    await engine.tick(settings)
    assert world.imports[-1] == (f"boeken/{grab.id}", lib) and len(world.imports) == 2
    assert not empty.exists()
