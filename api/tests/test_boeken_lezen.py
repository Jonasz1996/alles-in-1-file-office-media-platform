# ruff: noqa: E501, F811 (fixtures uit test_boeken; lange regels met exports van Goodreads)
"""Boeken, deel 2 (13-12): Mijn boeken, de plek van de lezer, importeren uit Goodreads en The
StoryGraph, luisteren (hervatten), OPDS, naar je e-reader en de melding bij een nieuw boek."""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import mail
from app.boeken import engine, reading
from app.models import Book, BookAuthor, BookRead, Notification, PlaybackState
from app.routers import boeken_lezen
from tests.arr.test_engine import maker
from tests.arr.test_wanted import make_library
from tests.test_boeken import B, _geen_boekenronde, ol, rt  # noqa: F401 - fixtures
from tests.test_files import mkdir, put
from tests.test_nextcloud import app_password
from tests.test_shares import person, share_with

pytestmark = pytest.mark.anyio

ATOM = "{http://www.w3.org/2005/Atom}"

GOODREADS = '''\ufeffBook Id,Title,Author,Author l-f,ISBN,ISBN13,My Rating,Date Read,Date Added,Exclusive Shelf,My Review,Read Count
1,"Mort (Discworld, #4)",Terry Pratchett,"Pratchett, Terry","=""0552131067""","=""9780552131063""",5,2021/03/15,2020/01/02,read,Heel goed<br/>echt,1
2,Guards! Guards!,Terry Pratchett,"Pratchett, Terry","","",0,,2020/01/02,currently-reading,,0
3,Onbekend Boek,Iemand Anders,"Anders, Iemand","","",3,,2020/01/02,read,,1
'''

STORYGRAPH = """Title,Authors,Contributors,ISBN/UID,Format,Read Status,Date Added,Last Date Read,Dates Read,Read Count,Star Rating,Review
Mort,Terry Pratchett,,9780552131063,paperback,read,2020/01/02,2022/05/01,2022/04/01-2022/05/01,1,4.5,
Dune,Frank Herbert,,,ebook,did-not-finish,2020/01/02,,,0,,
"""


async def _library(client, headers, settings) -> tuple[str, dict[str, dict]]:
    """Een bibliotheek met Mort (epub en mobi), een luisterboek (twee bestanden) en Dune."""
    lib = await make_library(client, headers, settings, "books", "Boeken")
    folder = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()["root_id"]
    terry = await mkdir(client, headers, folder, "Terry Pratchett")
    mort = await mkdir(client, headers, terry, "Mort (1987)")
    await put(client, headers, mort, "Mort - Terry Pratchett.epub", b"PK" + b"e" * 100)
    await put(client, headers, mort, "Mort - Terry Pratchett.mobi", b"m" * 50)
    guards = await mkdir(client, headers, terry, "Guards! Guards! (1989)")
    await put(client, headers, guards, "Guards.epub", b"PK" + b"g" * 80)
    fry = await mkdir(client, headers, folder, "Stephen Fry")
    mythos = await mkdir(client, headers, fry, "Mythos")
    await put(client, headers, mythos, "10 - Slot.mp3", b"b" * 300)
    await put(client, headers, mythos, "2 - Begin.mp3", b"a" * 300)
    await put(client, headers, folder, "Frank Herbert - Dune.epub", b"PK" + b"d" * 30)
    r = await client.post(f"{B}/scannen", params={"library": lib}, headers=headers)
    assert r.status_code == 200, r.text
    view = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()
    return lib, {b["title"]: b for b in view["books"]}


# --- zuiver -----------------------------------------------------------------------------------


def test_regels_van_mijn_boeken():
    on = date(2026, 12, 13)
    row = BookRead(user_id=uuid.uuid4(), book_id=uuid.uuid4(), percent=0.0)
    reading.apply(row, status="reading", stars=None, started_on=None, finished_on=None,
                  percent=None, note="  ", on=on)  # fmt: skip
    assert (row.status, row.started_on, row.finished_on, row.note) == ("reading", on, None, None)
    reading.apply(row, status="read", stars=4, started_on=row.started_on, finished_on=None,
                  percent=30, note="Mooi", on=on)  # fmt: skip
    assert (row.finished_on, row.percent, row.stars, row.note) == (on, 100.0, 4, "Mooi")
    with pytest.raises(ValueError):
        reading.apply(row, status="weg", stars=None, started_on=None, finished_on=None,
                      percent=None, note=None, on=on)  # fmt: skip
    assert reading.clean_place({"node": str(uuid.uuid4()), "chapter": 3, "fraction": 0.5})
    assert reading.clean_place({"node": "geen-uuid", "chapter": 1, "fraction": 0}) is None
    assert reading.clean_place({"node": str(uuid.uuid4()), "chapter": 1, "fraction": 2}) is None

    # Gelezen per jaar (op de einddatum) en de tellingen
    a, b, c = (uuid.uuid4() for _ in range(3))
    rows = [
        BookRead(book_id=a, status="read", finished_on=date(2025, 5, 1)),
        BookRead(book_id=b, status="read", finished_on=date(2026, 1, 2)),
        BookRead(book_id=c, status="want"),
    ]
    years = reading.years(rows, {a: 300, b: None})
    assert [(y.year, y.books, y.pages) for y in years] == [(2026, 1, 0), (2025, 1, 300)]
    assert reading.counts(rows) == {"want": 1, "reading": 0, "read": 2, "stopped": 0}


def test_luisteren_hervatten_en_volgorde():
    names = ["10 - Slot.mp3", "2 - Begin.mp3", "CD2/01.mp3", "CD1/01.mp3"]
    assert sorted(names, key=reading.natural) == [
        "2 - Begin.mp3", "10 - Slot.mp3", "CD1/01.mp3", "CD2/01.mp3"
    ]  # fmt: skip
    t0 = datetime(2026, 12, 13, 10, tzinfo=UTC)
    ids = [uuid.uuid4() for _ in range(3)]
    assert reading.resume([reading.Track(i) for i in ids]) == (0, 0)
    tracks = [
        reading.Track(ids[0], 0, 600_000, True, t0),
        reading.Track(ids[1], 120_000, 600_000, False, t0 + timedelta(minutes=5)),
        reading.Track(ids[2]),
    ]
    assert reading.resume(tracks) == (1, 120_000)
    # Het tweede is uit: verder met het derde
    tracks[1] = reading.Track(ids[1], 0, 600_000, True, t0 + timedelta(minutes=9))
    assert reading.resume(tracks) == (2, 0)
    # Het laatste is uit: opnieuw vooraan
    tracks[2] = reading.Track(ids[2], 0, 600_000, True, t0 + timedelta(minutes=20))
    assert reading.resume(tracks) == (0, 0)


def test_csv_van_goodreads_en_storygraph():
    gr = reading.parse_csv(GOODREADS)
    assert [(e.title, e.status, e.stars, e.finished_on, e.isbn) for e in gr] == [
        ("Mort (Discworld, #4)", "read", 5, date(2021, 3, 15), "9780552131063"),
        ("Guards! Guards!", "reading", None, None, None),
        ("Onbekend Boek", "read", 3, None, None),
    ]
    assert gr[0].note == "Heel goed\necht"
    sg = reading.parse_csv(STORYGRAPH)
    assert [(e.title, e.status, e.stars, e.started_on, e.finished_on) for e in sg] == [
        ("Mort", "read", 5, date(2022, 4, 1), date(2022, 5, 1)),
        ("Dune", "stopped", None, None, None),
    ]
    with pytest.raises(reading.ListError):
        reading.parse_csv("Naam,Iets\nx,y\n")

    # Zoeken: op ISBN, op titel en schrijver, "Mort (Discworld, #4)" is Mort, achternaam mag
    terry = BookAuthor(id=uuid.uuid4(), name="Terry Pratchett")
    mort = Book(id=uuid.uuid4(), author_id=terry.id, title="Mort", alt_titles=["Morta"])
    guards = Book(id=uuid.uuid4(), author_id=terry.id, title="Guards! Guards!", isbn=None)
    index = reading.Index.of([mort, guards], {terry.id: terry})
    assert index.find(gr[0]) is mort and index.find(gr[1]) is guards
    assert index.find(gr[2]) is None
    assert index.find(reading.Entry("Morta", "T. Pratchett")) is mort
    assert index.find(reading.Entry("Mort", "Iemand Anders")) is None

    row = BookRead(status="want", percent=0.0)
    assert reading.take(row, gr[0])
    assert (row.status, row.stars, row.finished_on, row.percent) == (
        "read", 5, date(2021, 3, 15), 100.0
    )  # fmt: skip
    assert not reading.take(row, gr[0])  # niets nieuws


# --- Mijn boeken via de API --------------------------------------------------------------------


async def test_mijn_boeken_en_de_plek(client, admin, settings, rt, ol):
    headers, _ = admin
    lib, books = await _library(client, headers, settings)
    mort = books["Mort"]
    detail = (await client.get(f"{B}/boeken/{mort['id']}", headers=headers)).json()
    assert detail["mine"] is None
    epub = next(f for f in detail["files"] if f["format"] == "epub")

    # De lezer bewaart de plek: het boek wordt "aan het lezen" met vandaag als begin
    place = {"node": epub["id"], "chapter": 2, "fraction": 0.25, "percent": 31.5}
    r = await client.put(f"{B}/boeken/{mort['id']}/plek", json=place, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "reading" and r.json()["percent"] == 31.5
    assert r.json()["started_on"] == reading.today().isoformat()
    detail = (await client.get(f"{B}/boeken/{mort['id']}", headers=headers)).json()
    assert detail["mine"]["place"] == {"node": epub["id"], "chapter": 2, "fraction": 0.25}

    # Gelezen met sterren; dan staat het bij dit jaar
    body = {"status": "read", "stars": 5, "note": "Heerlijk"}
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["finished_on"] == reading.today().isoformat() and r.json()["percent"] == 100
    r = await client.put(
        f"{B}/boeken/{books['Dune']['id']}/mijn", json={"status": "want"}, headers=headers
    )
    assert r.status_code == 200
    mine = (await client.get(f"{B}/mijn", headers=headers)).json()
    assert [b["title"] for b in mine["books"]] == ["Dune", "Mort"]
    assert mine["counts"] == {"want": 1, "reading": 0, "read": 1, "stopped": 0}
    assert mine["years"] == [{"year": reading.today().year, "books": 1, "pages": 0}]
    assert mine["books"][1]["have"] == ["ebook"] and mine["books"][1]["author"] == "Terry Pratchett"
    # Alleen de status: sterren, data en notitie blijven; null wist wel
    r = await client.put(
        f"{B}/boeken/{mort['id']}/mijn", json={"status": "stopped"}, headers=headers
    )
    assert r.json()["stars"] == 5 and r.json()["note"] == "Heerlijk" and r.json()["finished_on"]
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json={"status": "read", "stars": None},
                         headers=headers)  # fmt: skip
    assert r.json()["stars"] is None and r.json()["note"] == "Heerlijk"
    # Ongeldige sterren
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json={"status": "read", "stars": 6},
                         headers=headers)  # fmt: skip
    assert r.status_code == 422

    # Weg uit Mijn boeken
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json={"status": None}, headers=headers)
    assert r.status_code == 204
    assert [b["title"] for b in (await client.get(f"{B}/mijn", headers=headers)).json()["books"]] == [
        "Dune"
    ]  # fmt: skip

    # Iemand die de bibliotheek niet ziet: 404, en zijn eigen lijst blijft leeg
    user, user_id = await person(client, headers, "gezin@example.nl")
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json={"status": "want"}, headers=user)
    assert r.status_code == 404
    # Met een deling wel, en elk heeft zijn eigen rij
    folder = (await client.get(f"{B}/bibliotheek/{lib}", headers=headers)).json()["root_id"]
    await share_with(client, headers, folder, user_id=user_id, permission="read")
    r = await client.put(f"{B}/boeken/{mort['id']}/mijn", json={"status": "want"}, headers=user)
    assert r.status_code == 200
    assert [b["title"] for b in (await client.get(f"{B}/mijn", headers=user)).json()["books"]] == [
        "Mort"
    ]  # fmt: skip
    assert len((await client.get(f"{B}/mijn", headers=headers)).json()["books"]) == 1


async def test_importeren_uit_goodreads(client, admin, settings, rt, ol):
    headers, _ = admin
    _lib, books = await _library(client, headers, settings)
    r = await client.post(f"{B}/mijn/import", json={"csv": GOODREADS}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"rows": 3, "matched": 2, "updated": 2,
                        "unmatched": ["Onbekend Boek (Iemand Anders)"]}  # fmt: skip
    mine = {
        b["title"]: b["mine"]
        for b in (await client.get(f"{B}/mijn", headers=headers)).json()["books"]
    }
    assert mine["Mort"]["status"] == "read" and mine["Mort"]["stars"] == 5
    assert (
        mine["Mort"]["finished_on"] == "2021-03-15"
        and mine["Guards! Guards!"]["status"] == "reading"
    )
    # Nog eens: niets nieuws
    r = await client.post(f"{B}/mijn/import", json={"csv": GOODREADS}, headers=headers)
    assert r.json()["updated"] == 0
    # StoryGraph: Dune gestopt, Mort andere sterren en data
    r = await client.post(f"{B}/mijn/import", json={"csv": STORYGRAPH}, headers=headers)
    assert r.json()["matched"] == 2 and r.json()["updated"] == 2
    r = await client.post(f"{B}/mijn/import", json={"csv": "Naam\nx\n"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "boeken_import"
    assert books["Dune"]["id"]


async def test_samenvoegen_neemt_mijn_boeken_mee(client, admin, settings, rt, ol):
    headers, me = admin
    _lib, books = await _library(client, headers, settings)
    mort, guards = books["Mort"]["id"], books["Guards! Guards!"]["id"]
    await client.put(
        f"{B}/boeken/{guards}/mijn", json={"status": "read", "stars": 4}, headers=headers
    )
    await client.put(
        f"{B}/boeken/{mort}/mijn", json={"status": "want", "note": "Lenen"}, headers=headers
    )
    r = await client.post(f"{B}/samenvoegen", json={"kind": "book", "keep": mort, "gone": guards},
                          headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    async with maker(settings)() as session:
        rows = list(await session.scalars(select(BookRead)))
    assert len(rows) == 1 and str(rows[0].book_id) == mort
    assert (rows[0].status, rows[0].stars, rows[0].note) == ("read", 4, "Lenen")


async def test_luisteren_waar_je_was(client, admin, settings, rt, ol):
    headers, me = admin
    _lib, books = await _library(client, headers, settings)
    mythos = books["Mythos"]
    r = await client.get(f"{B}/boeken/{mythos['id']}/luisteren", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [t["name"] for t in body["tracks"]] == ["2 - Begin.mp3", "10 - Slot.mp3"]
    assert (body["index"], body["position_ms"], body["title"]) == (0, 0, "Mythos")
    # De muziekspeler meldde: het eerste uit, het tweede op 95 s
    first, second = (uuid.UUID(t["node_id"]) for t in body["tracks"])
    user_id = uuid.UUID((await client.get("/api/v1/auth/me", headers=headers)).json()["id"])
    now = datetime.now(UTC)
    async with maker(settings)() as session:
        session.add(PlaybackState(user_id=user_id, node_id=first, position_ms=0, duration_ms=1000,
                                  watched=True, updated_at=now - timedelta(minutes=10)))  # fmt: skip
        session.add(PlaybackState(user_id=user_id, node_id=second, position_ms=95_000,
                                  duration_ms=600_000, updated_at=now))  # fmt: skip
        await session.commit()
    body = (await client.get(f"{B}/boeken/{mythos['id']}/luisteren", headers=headers)).json()
    assert (body["index"], body["position_ms"]) == (1, 95_000)
    assert body["tracks"][0]["watched"] is True
    # Een e-book heeft geen luisterboek
    r = await client.get(f"{B}/boeken/{books['Mort']['id']}/luisteren", headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "boeken_no_audio"


# --- OPDS ----------------------------------------------------------------------------------------


def _feed(r) -> ET.Element:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/atom+xml;profile=opds-catalog")
    assert b"ns0:" not in r.content  # Atom zonder voorvoegsel
    return ET.fromstring(r.content)


def _links(el: ET.Element, rel: str) -> list[str]:
    return [x.get("href") for x in el.iter(f"{ATOM}link") if x.get("rel") == rel]


async def test_opds_met_een_app_wachtwoord(client, admin, settings, rt, ol):
    headers, _ = admin
    lib, books = await _library(client, headers, settings)
    opds = f"{B}/opds"
    assert (await client.get(opds)).status_code == 401
    assert (await client.get(opds, headers=headers)).status_code == 401  # alleen Basic
    basic = await app_password(client, headers)

    # Eén bibliotheek: meteen zijn navigatie
    start = _feed(await client.get(opds, headers=basic))
    subs = _links(start, "subsection")
    assert (
        f"{opds}/bibliotheek/{lib}/nieuw" in subs and f"{opds}/bibliotheek/{lib}/schrijvers" in subs
    )
    assert _links(start, "search") == [f"{opds}/opensearch.xml"]

    # Alles: alleen e-books (geen luisterboek), met hun bestanden
    feed = _feed(await client.get(f"{opds}/bibliotheek/{lib}/alles", headers=basic))
    titles = [e.findtext(f"{ATOM}title") for e in feed.iter(f"{ATOM}entry")]
    assert titles == ["Dune", "Guards! Guards!", "Mort"]
    mort = next(e for e in feed.iter(f"{ATOM}entry") if e.findtext(f"{ATOM}title") == "Mort")
    acq = [
        x for x in mort.iter(f"{ATOM}link") if x.get("rel") == "http://opds-spec.org/acquisition"
    ]
    assert sorted(x.get("type") for x in acq) == [
        "application/epub+zip",
        "application/x-mobipocket-ebook",
    ]
    assert mort.find(f"{ATOM}author/{ATOM}name").text == "Terry Pratchett"

    # Downloaden met hetzelfde wachtwoord
    epub = next(x.get("href") for x in acq if x.get("type") == "application/epub+zip")
    r = await client.get(epub, headers=basic)
    assert r.status_code == 200 and r.content == b"PK" + b"e" * 100
    assert "attachment" in r.headers["content-disposition"]

    # Schrijvers en hun boeken
    people = _feed(await client.get(f"{opds}/bibliotheek/{lib}/schrijvers", headers=basic))
    names = [e.findtext(f"{ATOM}title") for e in people.iter(f"{ATOM}entry")]
    assert names == ["Frank Herbert", "Terry Pratchett"]
    terry = next(
        e for e in people.iter(f"{ATOM}entry") if e.findtext(f"{ATOM}title") == "Terry Pratchett"
    )
    feed = _feed(await client.get(_links(terry, "subsection")[0], headers=basic))
    assert {e.findtext(f"{ATOM}title") for e in feed.iter(f"{ATOM}entry")} == {
        "Mort",
        "Guards! Guards!",
    }

    # Zoeken (en de OpenSearch-beschrijving)
    r = await client.get(f"{opds}/opensearch.xml", headers=basic)
    assert r.status_code == 200 and b"{searchTerms}" in r.content
    feed = _feed(
        await client.get(f"{opds}/zoeken", params={"q": "pratchett guards"}, headers=basic)
    )
    assert [e.findtext(f"{ATOM}title") for e in feed.iter(f"{ATOM}entry")] == ["Guards! Guards!"]

    # Mijn boeken
    await client.put(
        f"{B}/boeken/{books['Dune']['id']}/mijn", json={"status": "reading"}, headers=headers
    )
    feed = _feed(await client.get(f"{opds}/bibliotheek/{lib}/mijn/reading", headers=basic))
    assert [e.findtext(f"{ATOM}title") for e in feed.iter(f"{ATOM}entry")] == ["Dune"]

    # Een ander ziet de bibliotheek niet, en het bestand ook niet
    _user, _id = await person(client, headers, "gezin@example.nl")
    other = await app_password(client, _user)
    assert len(list(_feed(await client.get(opds, headers=other)).iter(f"{ATOM}entry"))) == 0
    assert (await client.get(f"{opds}/bibliotheek/{lib}/alles", headers=other)).status_code == 404
    assert (await client.get(epub, headers=other)).status_code == 404


# --- naar je e-reader ----------------------------------------------------------------------------


async def test_naar_je_e_reader(client, admin, settings, rt, ol, monkeypatch):
    headers, _ = admin
    _lib, books = await _library(client, headers, settings)
    mort = (await client.get(f"{B}/boeken/{books['Mort']['id']}", headers=headers)).json()
    epub = next(f for f in mort["files"] if f["format"] == "epub")
    url = f"{B}/boeken/{mort['id']}/naar-ereader"

    # Zonder mail: geen accounts, en versturen kan niet
    r = await client.get(f"{B}/ereader", headers=headers)
    assert r.json()["accounts"] == [] and r.json()["address"] == ""
    r = await client.post(url, json={"node": epub["id"]}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boeken_mail_off"

    account = mail.Account(
        "a1", "Jonas", "jonas@example.nl", "imap.example.nl", 993, "smtp.example.nl", 465,
        "jonas", "geheim",
    )  # fmt: skip
    sent = []

    async def accounts(session, settings, user_id):
        return [account]

    monkeypatch.setattr(boeken_lezen.plugins, "on", lambda pid: pid == "mail" or pid == "boeken")
    monkeypatch.setattr(boeken_lezen.mail, "accounts", accounts)
    monkeypatch.setattr(boeken_lezen.mail, "send", lambda a, msg: sent.append((a, msg)))

    r = await client.post(url, json={"node": epub["id"]}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boeken_ereader"
    r = await client.put(f"{B}/ereader", json={"address": "geen adres"}, headers=headers)
    assert r.status_code == 422
    r = await client.put(
        f"{B}/ereader", json={"address": "jonas_kindle@kindle.com"}, headers=headers
    )
    assert r.status_code == 200
    assert r.json() == {"mail": True, "address": "jonas_kindle@kindle.com", "account": "a1",
                        "accounts": [{"id": "a1", "name": "Jonas", "email": "jonas@example.nl"}]}  # fmt: skip

    r = await client.post(url, json={"node": epub["id"]}, headers=headers)
    assert r.status_code == 204, r.text
    ((a, msg),) = sent
    assert a is account and msg["To"] == "jonas_kindle@kindle.com"
    assert msg["Subject"] == "Mort - Terry Pratchett"
    att = next(msg.iter_attachments())
    assert att.get_filename() == "Mort - Terry Pratchett.epub"
    assert att.get_content_type() == "application/epub+zip"
    assert att.get_content() == b"PK" + b"e" * 100

    # Geen e-book van dit boek, te groot, of de mailserver weigert
    other = (await client.get(f"{B}/boeken/{books['Dune']['id']}", headers=headers)).json()
    r = await client.post(url, json={"node": other["files"][0]["id"]}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "boeken_not_ebook"
    monkeypatch.setattr(boeken_lezen, "MAIL_MAX", 10)
    r = await client.post(url, json={"node": epub["id"]}, headers=headers)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "boeken_too_big"
    monkeypatch.setattr(boeken_lezen, "MAIL_MAX", 50 * 1024 * 1024)

    def refuse(a, msg):
        raise mail.MailError("auth")

    monkeypatch.setattr(boeken_lezen.mail, "send", refuse)
    r = await client.post(url, json={"node": epub["id"]}, headers=headers)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "boeken_ereader_send"


# --- melding bij een nieuw boek ------------------------------------------------------------------


async def test_melding_bij_een_nieuw_boek(client, admin, settings, rt, ol):
    headers, _ = admin
    _lib, books = await _library(client, headers, settings)
    user, user_id = await person(client, headers, "gezin@example.nl")
    async with maker(settings)() as session:
        mort = await session.get(Book, uuid.UUID(books["Mort"]["id"]))
        author = await session.get(BookAuthor, mort.author_id)
        author.monitored = True
        # Een lezer zonder toegang tot de bibliotheek krijgt niets
        session.add(BookRead(user_id=uuid.UUID(user_id), book_id=mort.id, status="read"))
        year = datetime.now(UTC).year
        old = Book(library_id=mort.library_id, author_id=author.id, title="Oud", year=1990)
        new = Book(library_id=mort.library_id, author_id=author.id, title="Nieuw", year=year + 1)
        session.add_all([old, new])
        await session.commit()
        await engine.announce(session, author, [old])
        assert (await session.scalars(select(Notification))).all() == []
        await engine.announce(session, author, [old, new])
        rows = (await session.scalars(select(Notification))).all()
    assert len(rows) == 1 and rows[0].kind == "book"
    assert rows[0].params == {"author": "Terry Pratchett", "title": "Nieuw", "count": 1,
                              "where": "Boeken"}  # fmt: skip
    assert rows[0].link == f"/boeken/boek/{new.id}"
    r = await client.get("/api/v1/notifications", headers=headers)
    assert r.status_code == 200
