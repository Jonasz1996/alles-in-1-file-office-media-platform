# ruff: noqa: E501, F811 (fixtures uit test_boeken; lange regels met nepantwoorden van Readarr)
"""Boeken, alles van Readarr (13-12): profielen, upgrades, RSS, usenet, verwijderen met bestanden en
uitsluiten, samenvoegen, bulk, ordenen, lijsten, kalender (iCal), status en Readarr vergelijken."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.arr import settings as arr_settings
from app.boeken import engine, formats, library, lists, naming, readarr, usenet
from app.boeken import settings as book_settings
from app.models import Book, BookAuthor, BookGrab, Node
from tests.arr.test_engine import KEY, maker
from tests.arr.test_wanted import make_library
from tests.test_boeken import (  # noqa: F401 - fixtures
    EBOOKS,
    PRATCHETT,
    B,
    Readarr,
    _geen_boekenronde,
    add_pratchett,
    finish,
    grabs,
    ol,
    release,
    rt,
    world,
)
from tests.test_files import mkdir, put

pytestmark = pytest.mark.anyio


# --- zuiver: profielen en namen -----------------------------------------------------------------


def test_releaseprofiel_en_maten():
    want = formats.Want(title="Mort", author="Terry Pratchett", format="ebook")
    base = book_settings.BookSettings()

    def judge(title, size=900_000, conf=base, usenet_hit=False, better=None):
        cand = formats.Candidate(title, title, size, 0 if usenet_hit else 10, (), usenet_hit)
        return formats.judge(want, cand, conf.prefs(), set(), better)

    assert judge("Terry Pratchett - Mort [EPUB]").ok
    # Moet bevatten / mag niet bevatten (ook een /regex/)
    strict = book_settings.clean(
        {"must_contain": ["retail"], "must_not_contain": ["/sampl(e|er)/"]}
    )
    assert "required" in judge("Terry Pratchett - Mort [EPUB]", conf=strict).reasons
    assert judge("Terry Pratchett - Mort RETAIL EPUB", conf=strict).ok
    assert "ignored" in judge("Terry Pratchett - Mort retail sampler EPUB", conf=strict).reasons
    # Voorkeur geeft punten, maar maakt niets goed of fout
    pref = book_settings.clean({"preferred": ["retail"]})
    plain = judge("Terry Pratchett - Mort EPUB", conf=pref)
    better = judge("Terry Pratchett - Mort Retail EPUB", conf=pref)
    assert plain.ok and better.ok and better.score > plain.score
    # Te groot (eigen maximum)
    small = book_settings.clean({"max_ebook_mb": 1})
    assert "too_large" in judge("Terry Pratchett - Mort EPUB", size=5_000_000, conf=small).reasons
    # Usenet: geen seeders nodig, en met voorkeur meer punten
    nzb = judge("Terry Pratchett - Mort EPUB", usenet_hit=True)
    assert nzb.ok
    prefer = book_settings.clean({"prefer_usenet": True})
    assert judge("Terry Pratchett - Mort EPUB", conf=prefer, usenet_hit=True).score > nzb.score
    # Upgrade: alleen beter dan wat er staat (mobi staat er, epub is beter)
    order = base.order("ebook")
    assert "not_better" in judge("Terry Pratchett - Mort MOBI", better=order.index("mobi")).reasons
    assert judge("Terry Pratchett - Mort EPUB", better=order.index("mobi")).ok


def test_instellingen_schoonmaken():
    conf = book_settings.clean(
        {
            "upgrade": True,
            "ebook_formats": ["epub", "mobi"],
            "ebook_cutoff": "pdf",  # niet in de lijst: het beste
            "ignore_terms": "summary, /([/, , Sampler",  # kapotte regex valt weg
            "author_folder": "{Author}",
            "book_folder": "../{Titel}",  # mag niet: de standaard
            "file_name": "{Titel} {Onbekend}",  # onbekend stukje: de standaard
            "min_pages": 99999,
        }
    )
    assert conf.upgrade and conf.ebook_cutoff == "epub"
    assert conf.ignore_terms == ("summary", "Sampler")
    assert conf.author_folder == "{Author}"
    assert conf.book_folder == "{Titel} ({Jaar})" and conf.file_name == "{Titel} - {Schrijver}"
    assert conf.min_pages == 5000


def test_namen_en_ordenen():
    class Obj:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    conf = book_settings.BookSettings()
    author = Obj(name="Terry Pratchett")
    book = Obj(title="Mort: A Novel", year=1987, series="Discworld", series_pos="4",
             language="eng", isbn=None)  # fmt: skip
    assert naming.book_dir(book, author, conf) == "Mort A Novel (1987)"
    assert naming.file_stem(book, author, conf) == "Mort A Novel - Terry Pratchett"
    assert naming.render("{Titel} ({Jaar})", {"Titel": "X", "Jaar": None}) == "X"
    assert naming.render("{Series} - {Title}", {"Titel": "X", "Reeks": None}) == "X"

    def entry(path, files, is_dir=True):
        return library.Entry(uuid.uuid4(), path.rsplit("/", 1)[-1], is_dir, path,
                             path.split("/")[0] if "/" in path else None, files)  # fmt: skip

    def f(name, kind="ebook", rel=None):
        return library.BookFile(uuid.uuid4(), name, 10, None, kind, formats.ext_of(name),
                                rel or name)  # fmt: skip

    main = entry(
        "Pratchett, Terry/Mort", [f("mort.epub"), f("mort.mobi"), f("cover.mp3", "audiobook")]
    )
    loose = entry("Pratchett, Terry/Mort.pdf", [f("Mort.pdf")], is_dir=False)
    moves = naming.plan(book, author, [main, loose], conf)
    assert [(m.old, m.new) for m in moves] == [
        ("Pratchett, Terry/Mort", "Terry Pratchett/Mort A Novel (1987)"),
        ("Terry Pratchett/Mort A Novel (1987)/mort.epub",
         "Terry Pratchett/Mort A Novel (1987)/Mort A Novel - Terry Pratchett.epub"),
        ("Terry Pratchett/Mort A Novel (1987)/mort.mobi",
         "Terry Pratchett/Mort A Novel (1987)/Mort A Novel - Terry Pratchett.mobi"),
        ("Pratchett, Terry/Mort.pdf",
         "Terry Pratchett/Mort A Novel (1987)/Mort A Novel - Terry Pratchett.pdf"),
    ]  # fmt: skip
    # Al goed: niets te doen
    done = entry("Terry Pratchett/Mort A Novel (1987)",
                 [f("Mort A Novel - Terry Pratchett.epub")])  # fmt: skip
    assert naming.plan(book, author, [done], conf) == []


def test_lijsten_lezen():
    rss = b"""<?xml version="1.0"?><rss><channel>
      <item><title>Mort</title><author_name>Terry Pratchett</author_name>
        <book_id>386372</book_id><isbn>0552131067</isbn></item>
      <item><title>Zonder id</title><author_name>Iemand</author_name></item>
    </channel></rss>"""
    items = lists.parse_goodreads(rss)
    assert [(i.key, i.title, i.isbn) for i in items] == [
        ("gr:386372", "Mort", "0552131067"),
        ("t:zonderid|iemand", "Zonder id", None),
    ]
    with pytest.raises(lists.ListError):
        lists.parse_goodreads(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')
    csv_text = (
        "Book Id,Title,Author,ISBN,ISBN13,Exclusive Shelf\n"
        '386372,Mort,Terry Pratchett,"=""0552131067""","=""9780552131063""",to-read\n'
        "1,Gelezen,Iemand,,,read\n"
    )
    assert [i.title for i in lists.parse_csv(csv_text)] == ["Mort", "Gelezen"]
    [mort] = lists.parse_csv(csv_text, "to-read")
    assert (mort.key, mort.isbn) == ("gr:386372", "9780552131063")
    story = 'Title,Authors,ISBN/UID,Read Status\nMythos,"Stephen Fry, Iemand",,to-read\n'
    [mythos] = lists.parse_csv(story)
    assert (mythos.title, mythos.author) == ("Mythos", "Stephen Fry")
    with pytest.raises(lists.ListError):
        lists.parse_csv("a,b\n1,2\n")
    assert (
        lists.check_source("ol_shelf", "https://openlibrary.org/people/jonas/books/already-read")
        == "jonas/already-read"
    )
    assert (
        lists.check_source("ol_list", "https://openlibrary.org/people/jonas/lists/OL12L/Boeken")
        == "jonas/OL12L"
    )
    with pytest.raises(lists.ListError):
        lists.check_source("goodreads", "http://www.goodreads.com/review/list_rss/1")
    with pytest.raises(lists.ListError):
        lists.check_source("goodreads", "https://evil.example/review/list_rss/1")


def test_naamgeving_van_readarr():
    assert readarr.naming_template("{Author Name}") == "{Schrijver}"
    assert readarr.naming_template("{Book Title}{ (PartNumber)}") == "{Titel}"
    assert readarr.naming_template("{Quality Title}") is None


# --- de API -------------------------------------------------------------------------------------


async def _lib_with_pratchett(client, headers, settings, **extra) -> str:
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib, **extra)
    return lib


async def _view(client, headers, lib) -> dict:
    r = await client.get(f"{B}/bibliotheek/{lib}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_instellingen_van_readarr_bewaren(client, admin, settings, rt):
    headers, _ = admin
    r = await client.get(f"{B}/instellingen", headers=headers)
    body = {k: v for k, v in r.json().items() if not k.startswith("all_")}
    body.update(upgrade=True, ebook_cutoff="epub", must_contain=["retail"], preferred=["kepub"],
                min_pages=50, rss=False, prefer_usenet=True, book_folder="{Titel}",
                file_name="{Schrijver} - {Titel}")  # fmt: skip
    r = await client.put(f"{B}/instellingen", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["upgrade"] and out["must_contain"] == ["retail"] and out["min_pages"] == 50
    assert out["book_folder"] == "{Titel}" and not out["rss"] and out["prefer_usenet"]
    # Een oude web-app zonder de nieuwe velden: de standaarden
    old = {k: body[k] for k in ("languages", "ebook_formats", "audio_formats", "min_seeders",
                                "min_editions", "skip_no_year", "skip_sets", "rename")}  # fmt: skip
    r = await client.put(f"{B}/instellingen", json=old, headers=headers)
    assert r.status_code == 200 and r.json()["upgrade"] is False


async def test_upgrade_zoekt_een_beter_formaat(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await _lib_with_pratchett(client, headers, settings)
    folder = (await _view(client, headers, lib))["root_id"]
    tp = await mkdir(client, headers, folder, "Terry Pratchett")
    gg = await mkdir(client, headers, tp, "Guards! Guards! (1989)")
    await put(client, headers, gg, "Terry Pratchett - Guards! Guards!.mobi", b"m" * 100)
    await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    async with maker(settings)() as session:
        conf = book_settings.BookSettings(upgrade=True, ebook_cutoff="epub")
        await book_settings.store(session, conf)
        for b in await session.scalars(select(Book)):
            b.monitored = b.title == "Guards! Guards!"
            b.searched_at = None
        await session.commit()
    view = await _view(client, headers, lib)
    gg_out = next(b for b in view["books"] if b["title"] == "Guards! Guards!")
    assert gg_out["have"] == ["ebook"] and gg_out["upgrade"] == ["ebook"] and not gg_out["missing"]
    # "Alles wat beter kan" zoeken
    r = await client.post(f"{B}/zoek-alles", params={"library": lib, "soort": "beter"},
                          headers=headers)  # fmt: skip
    assert r.json() == {"books": 1}
    await engine.tick(settings)
    [grab] = await grabs(settings)
    # De mobi staat er al: het moet beter (epub), en het is een upgrade
    assert grab.quality == "epub" and grab.reason == engine.UPGRADE
    finish(world, grab, settings, "gg", {"Guards.epub": b"e" * 200})
    await engine.tick(settings)
    # De import van fase 5 is nep: zet het bestand zelf in de map
    await put(client, headers, gg, "Guards! Guards! - Terry Pratchett.epub", b"e" * 200)
    engine._last_scan.clear()
    await engine.tick(settings)
    async with maker(settings)() as session:
        row = await session.get(BookGrab, grab.id)
        mobi = await session.scalar(
            select(Node).where(Node.name == "Terry Pratchett - Guards! Guards!.mobi")
        )
    assert row.state == "imported" and row.reason == engine.REPLACED
    assert mobi.deleted_at is not None  # de mobi in de prullenbak


async def test_rss_kiest_uit_de_nieuwste_releases(client, admin, settings, world, ol):
    headers, _ = admin
    await _lib_with_pratchett(client, headers, settings)
    async with maker(settings)() as session:
        for b in await session.scalars(select(Book)):
            # Net gezocht: alleen RSS kan nu iets vinden
            b.searched_at = engine._now()
        await session.commit()

    def rss(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == "/api/v1/search" and request.url.params.get("query") == "":
            return httpx.Response(200, json=EBOOKS + [release("z", "Iets anders EPUB", 1000, 5)])
        return None

    original = world.__call__
    world.__class__ = type("RssWorld", (type(world),), {
        "__call__": lambda self, req: rss(req) or original(req)
    })  # fmt: skip
    engine._last_rss[0] = 0.0
    await engine.tick(settings)
    [grab] = await grabs(settings)
    assert grab.release == "Terry Pratchett - Guards! Guards! (1989) [EPUB]"
    assert engine.status["rss"]["ok"] and engine.status["rss"]["chosen"] == 1
    # Uit in de instellingen: geen RSS meer
    engine._last_rss[0] = 0.0
    async with maker(settings)() as session:
        await book_settings.store(session, book_settings.BookSettings(rss=False))
    before = len(world.searches)
    await engine.tick(settings)
    assert all(q != "" for q, _ in world.searches[before:])


class Sab:
    """SABnzbd: addurl, queue, history, delete."""

    def __init__(self) -> None:
        self.added: list[dict] = []
        self.history: list[dict] = []
        self.deleted: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p.get("apikey") != "sab-sleutel":
            return httpx.Response(200, json={"status": False, "error": "API Key Incorrect"})
        mode = p.get("mode")
        if mode == "version":
            return httpx.Response(200, json={"version": "4.3.3"})
        if mode == "addurl":
            self.added.append(dict(p))
            return httpx.Response(200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_1"]})
        if mode in ("queue", "history") and p.get("name") == "delete":
            self.deleted.append((mode, p.get("value")))
            self.history = [h for h in self.history if h["nzo_id"] != p.get("value")]
            return httpx.Response(200, json={"status": True})
        if mode == "queue":
            slots = [{"nzo_id": "SABnzbd_nzo_1", "filename": a["nzbname"], "percentage": "40",
                      "timeleft": "0:01:00"} for a in self.added if not self.history]  # fmt: skip
            return httpx.Response(200, json={"queue": {"slots": slots}})
        if mode == "history":
            return httpx.Response(200, json={"history": {"slots": self.history}})
        return httpx.Response(404)


async def test_usenet_van_zoeken_tot_importeren(client, admin, settings, rt, ol, monkeypatch):
    headers, _ = admin
    sab = Sab()
    monkeypatch.setattr(usenet, "transport", lambda: httpx.MockTransport(sab))

    searches: list[str] = []

    def prowlarr(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") != KEY:
            return httpx.Response(401)
        searches.append(request.url.params.get("query", ""))
        if "Guards" not in request.url.params.get("query", ""):
            return httpx.Response(200, json=[])
        hit = {**release("n1", "Terry Pratchett - Guards! Guards! EPUB", 900_000, 0, magnet=False),
               "protocol": "usenet"}  # fmt: skip
        return httpx.Response(200, json=[hit])

    monkeypatch.setattr(
        arr_settings, "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(prowlarr)),
    )  # fmt: skip
    imports: list[str] = []

    async def start_import(source, lib):
        imports.append(source)

    monkeypatch.setattr(engine, "start_import", start_import)
    async with maker(settings)() as session:
        await arr_settings.store_prowlarr(
            session, settings, arr_settings.ProwlarrConf("http://prowlarr:9696", KEY)
        )
    # Instellen: de sleutel komt nooit terug
    body = {"client": "sabnzbd", "url": "http://sab:8080", "key": "verkeerd", "category": "boeken",
            "remote_path": "/downloads/complete"}  # fmt: skip
    r = await client.post(f"{B}/usenet/test", json=body, headers=headers)
    assert r.status_code == 422 and "weigert" in r.json()["detail"]["message"]
    r = await client.put(f"{B}/usenet", json={**body, "key": "sab-sleutel"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["key_set"] and "sab-sleutel" not in r.text
    r = await client.post(f"{B}/usenet/test", json={**body, "key": None}, headers=headers)
    assert r.json() == {"version": "4.3.3"}
    assert (await client.get(B, headers=headers)).json()["ready"]

    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib)
    await engine.tick(settings)
    [grab] = await grabs(settings)
    assert engine.is_usenet(grab) and grab.state == "downloading"
    assert sab.added[0]["nzbname"] == usenet.name_of(grab.id) and sab.added[0]["cat"] == "boeken"
    assert sab.added[0]["name"].startswith("http://prowlarr:9696/")
    # De wachtrij: de voortgang komt mee
    await engine.tick(settings)
    async with maker(settings)() as session:
        assert (await session.get(BookGrab, grab.id)).progress == pytest.approx(0.4)
    act = (await client.get(f"{B}/activiteit", headers=headers)).json()
    assert act["queue"][0]["eta"] == 60 and act["queue"][0]["protocol"] == "usenet"
    # Klaar: de map staat in <data>/import/usenet (zoals de downloader hem deelt)
    folder = usenet.staging_root(settings) / "boeken" / usenet.name_of(grab.id)
    folder.mkdir(parents=True)
    (folder / "Guards.epub").write_bytes(b"e" * 50)
    sab.history = [{"nzo_id": "SABnzbd_nzo_1", "name": usenet.name_of(grab.id),
                    "status": "Completed", "storage": f"/downloads/complete/boeken/{usenet.name_of(grab.id)}"}]  # fmt: skip
    await engine.tick(settings)
    async with maker(settings)() as session:
        row = await session.get(BookGrab, grab.id)
    assert row.state in ("importing", "imported") and imports
    assert ("history", "SABnzbd_nzo_1") in sab.deleted and not folder.exists()
    # Status: usenet ingesteld, torrents niet
    st = {c["name"]: c for c in (await client.get(f"{B}/status", headers=headers)).json()["checks"]}
    assert st["usenet"]["configured"] and not st["torrents"]["configured"]
    # Uit
    r = await client.put(f"{B}/usenet", json={"client": None}, headers=headers)
    assert r.json()["client"] is None


async def test_verwijderen_met_bestanden_en_uitsluiten(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await _lib_with_pratchett(client, headers, settings)
    folder = (await _view(client, headers, lib))["root_id"]
    tp = await mkdir(client, headers, folder, "Terry Pratchett")
    mort_dir = await mkdir(client, headers, tp, "Mort (1987)")
    await put(client, headers, mort_dir, "mort.epub", b"m" * 10)
    await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    view = await _view(client, headers, lib)
    mort = next(b for b in view["books"] if b["title"] == "Mort")
    assert mort["have"] == ["ebook"]
    r = await client.delete(f"{B}/boeken/{mort['id']}", params={"bestanden": 1, "uitsluiten": 1},
                            headers=headers)  # fmt: skip
    assert r.status_code == 204
    async with maker(settings)() as session:
        node = await session.get(Node, uuid.UUID(mort_dir))
    assert node.deleted_at is not None  # in de prullenbak (terug te halen)
    ex = (await client.get(f"{B}/uitsluitingen", params={"library": lib}, headers=headers)).json()
    assert [(b["key"], b["title"]) for b in ex["books"]] == [("OL2W", "Mort")]
    # Vernieuwen: Mort komt niet terug
    author = view["authors"][0]["id"]
    await client.post(f"{B}/schrijvers/{author}/vernieuwen", headers=headers)
    titles = {b["title"] for b in (await _view(client, headers, lib))["books"]}
    assert "Mort" not in titles
    # Uitsluiting weg: bij vernieuwen komt hij terug
    r = await client.delete(f"{B}/uitsluitingen", params={"library": lib, "key": "OL2W"},
                            headers=headers)  # fmt: skip
    assert r.status_code == 204
    await client.post(f"{B}/schrijvers/{author}/vernieuwen", headers=headers)
    assert "Mort" in {b["title"] for b in (await _view(client, headers, lib))["books"]}
    # Een schrijver met bestanden en uitsluiten: zijn map gaat mee, en hij staat bij de lijsten
    r = await client.delete(f"{B}/schrijvers/{author}", params={"bestanden": 1, "uitsluiten": 1},
                            headers=headers)  # fmt: skip
    assert r.status_code == 204
    async with maker(settings)() as session:
        assert (await session.get(Node, uuid.UUID(tp))).deleted_at is not None
    ex = (await client.get(f"{B}/uitsluitingen", params={"library": lib}, headers=headers)).json()
    assert ex["authors"] == [{"key": PRATCHETT, "name": "Terry Pratchett"}]
    # Zelf weer toevoegen haalt de uitsluiting weg
    await add_pratchett(client, headers, lib)
    ex = (await client.get(f"{B}/uitsluitingen", params={"library": lib}, headers=headers)).json()
    assert ex["authors"] == []


async def test_samenvoegen_en_bulk(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await _lib_with_pratchett(client, headers, settings)
    folder = (await _view(client, headers, lib))["root_id"]
    other = await mkdir(client, headers, folder, "Pratchett, Terry")
    await put(client, headers, other, "Wacht! Wacht!.epub", b"w" * 10)
    await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    view = await _view(client, headers, lib)
    authors = {a["name"]: a for a in view["authors"]}
    # De map "Pratchett, Terry" is herkend als dezelfde schrijver; het boek niet
    local = next(b for b in view["books"] if b["title"] == "Wacht! Wacht!")
    guards = next(b for b in view["books"] if b["title"] == "Guards! Guards!")
    r = await client.post(f"{B}/samenvoegen", json={"kind": "book", "keep": guards["id"],
                                                    "gone": local["id"]}, headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    detail = (await client.get(f"{B}/boeken/{guards['id']}", headers=headers)).json()
    assert "Wacht! Wacht!" in detail["alt_titles"] and detail["have"] == ["ebook"]
    # Na een scan blijft het gekoppeld
    await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    view = await _view(client, headers, lib)
    assert "Wacht! Wacht!" not in {b["title"] for b in view["books"]}
    assert len(authors) == 1

    # Twee schrijvers samenvoegen
    async with maker(settings)() as session:
        dup = BookAuthor(id=uuid.uuid4(), library_id=uuid.UUID(lib), name="T. Pratchett",
                         sort_name="Pratchett, T.", source="lokaal", ids={"skip": ["OL99W"]},
                         path="T Pratchett")  # fmt: skip
        session.add(dup)
        await session.flush()
        session.add(Book(id=uuid.uuid4(), library_id=uuid.UUID(lib), author_id=dup.id, title="Mort",
                         alt_titles=[], source="lokaal", ids={}, want="audiobook"))  # fmt: skip
        session.add(Book(id=uuid.uuid4(), library_id=uuid.UUID(lib), author_id=dup.id,
                         title="Eigen boek", alt_titles=[], source="lokaal", ids={}))  # fmt: skip
        await session.commit()
    keep = view["authors"][0]["id"]
    r = await client.post(f"{B}/samenvoegen", json={"kind": "author", "keep": keep,
                                                    "gone": str(dup.id)}, headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    view = await _view(client, headers, lib)
    assert len(view["authors"]) == 1
    mort = [b for b in view["books"] if b["title"] == "Mort"]
    assert len(mort) == 1 and mort[0]["want"] == "both"  # opgegaan in de Mort van Open Library
    assert "Eigen boek" in {b["title"] for b in view["books"]}
    async with maker(settings)() as session:
        a = await session.get(BookAuthor, uuid.UUID(keep))
    assert "OL99W" in engine.skipped(a) and "T Pratchett" in a.ids["paths"]

    # Bulk: niet volgen, formaat, en zoeken zet weer aan
    ids = [b["id"] for b in view["books"]]
    r = await client.post(f"{B}/bulk", json={"library_id": lib, "target": "books", "ids": ids,
                                             "action": "unmonitor"}, headers=headers)  # fmt: skip
    assert r.json() == {"changed": len(ids)}
    assert not any(b["monitored"] for b in (await _view(client, headers, lib))["books"])
    r = await client.post(f"{B}/bulk", json={"library_id": lib, "target": "authors", "ids": [keep],
                                             "action": "want", "want": "audiobook"},
                          headers=headers)  # fmt: skip
    assert all(b["want"] == "audiobook" for b in (await _view(client, headers, lib))["books"])
    r = await client.post(f"{B}/bulk", json={"library_id": lib, "target": "books", "ids": ids[:1],
                                             "action": "refresh"}, headers=headers)  # fmt: skip
    assert r.status_code == 422


async def test_ordenen_met_voorbeeld(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await _lib_with_pratchett(client, headers, settings)
    folder = (await _view(client, headers, lib))["root_id"]
    old = await mkdir(client, headers, folder, "Pratchett, Terry")
    gg = await mkdir(client, headers, old, "Guards! Guards!")
    await put(client, headers, gg, "guards.epub", b"g" * 10)
    await put(client, headers, old, "Mort.pdf", b"m" * 10)
    await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    r = await client.post(f"{B}/ordenen", json={"library_id": lib}, headers=headers)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["done"] == 0 and {(m["old"], m["new"]) for m in plan["moves"]} >= {
        ("Pratchett, Terry/Guards! Guards!", "Terry Pratchett/Guards! Guards! (1989)"),
        ("Pratchett, Terry/Mort.pdf", "Terry Pratchett/Mort (1987)/Mort - Terry Pratchett.pdf"),
    }
    r = await client.post(f"{B}/ordenen", json={"library_id": lib, "apply": True}, headers=headers)
    out = r.json()
    assert out["done"] == len(out["moves"]) and out["failed"] == []
    async with maker(settings)() as session:
        node = await session.get(Node, uuid.UUID(gg))
        assert node.name == "Guards! Guards! (1989)"
        epub = await session.scalar(select(Node).where(Node.parent_id == node.id))
        assert epub.name == "Guards! Guards! - Terry Pratchett.epub"
        # De oude map is leeg: naar de prullenbak
        assert (await session.get(Node, uuid.UUID(old))).deleted_at is not None
        guards = await session.scalar(select(Book).where(Book.title == "Guards! Guards!"))
        assert guards.path == "Terry Pratchett/Guards! Guards! (1989)"
    view = await _view(client, headers, lib)
    assert {b["title"] for b in view["books"] if b["have"]} == {"Guards! Guards!", "Mort"}
    # Nog eens: niets meer te doen
    r = await client.post(f"{B}/ordenen", json={"library_id": lib}, headers=headers)
    assert r.json()["moves"] == []


async def test_schrijver_toevoegen_met_volgen(client, admin, settings, world, ol):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    await add_pratchett(client, headers, lib, monitor="latest", monitor_new="none")
    view = await _view(client, headers, lib)
    on = [b["title"] for b in view["books"] if b["monitored"]]
    assert on == ["Guards! Guards!"]  # het nieuwste dat al verschenen is
    assert view["authors"][0]["monitor_new"] == "none"
    await client.delete(f"{B}/schrijvers/{view['authors'][0]['id']}", headers=headers)
    await add_pratchett(client, headers, lib, monitor="first")
    view = await _view(client, headers, lib)
    assert [b["title"] for b in view["books"] if b["monitored"]] == ["Mort"]


async def test_lijsten_voegen_boeken_toe(client, admin, settings, world, ol, monkeypatch):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    original = ol.__call__

    def with_shelf(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/people/jonas/books/want-to-read.json":
            page = int(request.url.params.get("page", "1"))
            entries = [{"work": {"key": "/works/OL2W", "title": "Mort",
                                 "author_names": ["Terry Pratchett"]}}] if page == 1 else []  # fmt: skip
            return httpx.Response(200, json={"reading_log_entries": entries})
        return original(request)

    monkeypatch.setattr(lists.openlibrary, "transport", lambda: httpx.MockTransport(with_shelf))
    r = await client.post(f"{B}/lijsten", json={"kind": "ol_shelf", "name": "Leeslijst",
                                                "source": "jonas/want-to-read", "library_id": lib,
                                                "search": False}, headers=headers)  # fmt: skip
    assert r.status_code == 201, r.text
    csv_text = "Title,Author,ISBN13,Exclusive Shelf\nGuards! Guards!,Terry Pratchett,,to-read\nNergens,Niemand,,to-read\n"
    r = await client.post(f"{B}/lijsten", json={"kind": "csv", "name": "Export", "csv": csv_text,
                                                "library_id": lib, "monitor": False},
                          headers=headers)  # fmt: skip
    assert r.status_code == 201 and r.json()["waiting"] == 2
    await engine.tick(settings)
    view = await _view(client, headers, lib)
    books = {b["title"]: b for b in view["books"]}
    assert set(books) == {"Mort", "Guards! Guards!"}
    assert books["Mort"]["monitored"] and not books["Guards! Guards!"]["monitored"]
    out = {x["name"]: x for x in (await client.get(f"{B}/lijsten", headers=headers)).json()}
    assert (out["Leeslijst"]["added"], out["Export"]["added"], out["Export"]["missed"]) == (1, 1, 1)
    assert out["Export"]["waiting"] == 0 and out["Leeslijst"]["synced_at"]
    # Weggehaald boek komt niet terug van de lijst (al gezien)
    await client.delete(f"{B}/boeken/{books['Mort']['id']}", headers=headers)
    r = await client.post(f"{B}/lijsten/{out['Leeslijst']['id']}/nu", headers=headers)
    assert r.json()["synced_at"] is None
    await engine.tick(settings)
    assert "Mort" not in {b["title"] for b in (await _view(client, headers, lib))["books"]}
    r = await client.delete(f"{B}/lijsten/{out['Export']['id']}", headers=headers)
    assert r.status_code == 204
    assert len((await client.get(f"{B}/lijsten", headers=headers)).json()) == 1


async def test_kalender_als_ical(client, admin, settings, world, ol):
    headers, _ = admin
    await _lib_with_pratchett(client, headers, settings)
    async with maker(settings)() as session:
        soon = date.today() + timedelta(days=10)
        for b in await session.scalars(select(Book)):
            b.release_date = soon if b.title == "Mort" else None
        await session.commit()
    assert (await client.get(f"{B}/kalender", headers=headers)).json() == {"path": None}
    r = await client.post(f"{B}/kalender", headers=headers)
    path = r.json()["path"]
    assert (await client.get(f"{B}/kalender", headers=headers)).json()["path"] == path
    r = await client.get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:Terry Pratchett – Mort" in r.text
    assert f"DTSTART;VALUE=DATE:{soon:%Y%m%d}" in r.text
    assert (await client.get(path + "x")).status_code == 404
    # Nieuwe sleutel: de oude werkt niet meer
    await client.post(f"{B}/kalender", headers=headers)
    assert (await client.get(path)).status_code == 404
    await client.delete(f"{B}/kalender", headers=headers)
    assert (await client.get(f"{B}/kalender", headers=headers)).json() == {"path": None}


class ReadarrPlus(Readarr):
    """Readarr met profielen en naamgeving."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.headers.get("x-api-key") == "readarr-sleutel-123":
            if path == "/api/v1/metadataprofile":
                return httpx.Response(200, json=[{
                    "id": 1, "name": "Standard", "minPages": 40, "skipMissingDate": True,
                    "skipMissingIsbn": True, "skipPartsAndSets": True, "skipSeriesSecondary": False,
                    "allowedLanguages": "eng, dut, null", "ignored": "summary,study guide"}])  # fmt: skip
            if path == "/api/v1/qualityprofile":
                q = lambda i, n: {"quality": {"id": i, "name": n}, "allowed": True}  # noqa: E731
                return httpx.Response(200, json=[{
                    "id": 1, "name": "eBook", "upgradeAllowed": True, "cutoff": 3,
                    "items": [q(1, "PDF"), q(2, "MOBI"), q(3, "EPUB"), q(4, "AZW3"),
                              {"quality": {"id": 0, "name": "Unknown Text"}, "allowed": False}]}])  # fmt: skip
            if path == "/api/v1/releaseprofile":
                return httpx.Response(200, json=[{"enabled": True, "required": ["retail"],
                    "ignored": "sample", "preferred": [{"key": "kepub", "value": 10}]}])  # fmt: skip
            if path == "/api/v1/config/naming":
                return httpx.Response(200, json={
                    "renameBooks": True, "authorFolderFormat": "{Author Name}",
                    "standardBookFormat": "{Book Title}/{Author Name} - {Book Title}{ (PartNumber)}"})  # fmt: skip
        return super().__call__(request)


async def test_readarr_instellingen_en_vergelijken(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "books", "Boeken")
    monkeypatch.setattr(readarr, "transport", lambda: httpx.MockTransport(ReadarrPlus()))
    body = {"library_id": lib, "url": "http://readarr:8787/", "key": "readarr-sleutel-123"}
    # Eerst vergelijken: nog niets hier
    r = await client.post(f"{B}/overnemen/readarr/vergelijken", json=body, headers=headers)
    assert r.status_code == 200, r.text
    cmp = r.json()
    assert (cmp["authors"], cmp["books"], cmp["with_files"], cmp["files"]) == (1, 3, 1, 2)
    assert (cmp["monitored"], cmp["here_authors"], cmp["here_books"]) == (1, 0, 0)
    assert cmp["missing_authors"] == ["Terry Pratchett"]
    r = await client.post(f"{B}/overnemen/readarr", json={**body, "settings": True},
                          headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    assert {"ebook_formats", "upgrade", "must_contain", "file_name"} <= set(r.json()["settings"])
    conf = (await client.get(f"{B}/instellingen", headers=headers)).json()
    assert (
        conf["ebook_formats"] == ["azw3", "epub", "mobi", "pdf"] and conf["ebook_cutoff"] == "epub"
    )
    assert conf["upgrade"] and conf["min_pages"] == 40 and conf["skip_no_isbn"]
    assert conf["languages"] == ["en", "nl"] and conf["unknown_language"]
    assert conf["ignore_terms"] == ["summary", "study guide"]
    assert (conf["must_contain"], conf["must_not_contain"], conf["preferred"]) == (
        ["retail"], ["sample"], ["kepub"],
    )  # fmt: skip
    assert (conf["author_folder"], conf["book_folder"], conf["file_name"]) == (
        "{Schrijver}", "{Titel}", "{Schrijver} - {Titel}",
    )  # fmt: skip
    # Nu staat alles er (zonder bestanden: die komen pas met de map)
    cmp = (
        await client.post(f"{B}/overnemen/readarr/vergelijken", json=body, headers=headers)
    ).json()
    assert (cmp["here_authors"], cmp["here_books"], cmp["here_with_files"]) == (1, 2, 0)
    assert cmp["here_monitored"] == 1
    assert cmp["missing_books"] == ["? – Zwerfboek"]
    assert cmp["missing_files"] == ["Terry Pratchett – Guards! Guards!"]


async def test_status_en_rss_nu(client, admin, settings, world, ol):
    headers, _ = admin
    await _lib_with_pratchett(client, headers, settings)
    r = await client.get(f"{B}/status", headers=headers)
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["torrents"]["configured"] and checks["prowlarr"]["configured"]
    assert not checks["usenet"]["configured"] and checks["library"]["ok"]
    r = await client.post(f"{B}/rss", headers=headers)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"releases", "chosen"}
    # Status overleeft een andere node: uit de tabel setting
    engine.status.clear()
    engine._saved_status[0] = ""
    engine.note("openlibrary", False, reason="Open Library is niet bereikbaar")
    async with maker(settings)() as session:
        await engine.save_status(session)
    engine.status.clear()
    checks = {
        c["name"]: c for c in (await client.get(f"{B}/status", headers=headers)).json()["checks"]
    }
    assert not checks["openlibrary"]["ok"] and "bereikbaar" in checks["openlibrary"]["detail"]
