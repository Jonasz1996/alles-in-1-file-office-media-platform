"""Boeken in de browser (plugin boeken, vervangt Readarr): een bibliotheek Boeken met een map per
schrijver en per boek; Scannen maakt er schrijvers en boeken van. Dan de pagina's van de schrijver
en het boek, downloaden naar het apparaat (een bestand en alles als zip), de pagina Instellingen
(kwaliteit, naamgeving met ordenen, status, kopieën in het cluster), selecteren en veel tegelijk
wijzigen, de reeksen, weghalen met de bestanden, Gewenst, Kalender met de iCal-link en
Activiteit, en de soorten Boek en Luisterboek in Media → Torrents. Open Library, Prowlarr,
qBittorrent en usenet zijn er hier niet: dat doen de API-tests in api/tests/test_boeken.py en
test_boeken_meer.py met nepdiensten."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import expect

from conftest import menu_link
from media_harness import open_app

# Een zip-kop en wat vulling: de scan kijkt naar de extensie, niet naar de inhoud
EPUB = b"PK\x03\x04" + b"0" * 4000


def _put(media: Any, account: Any, parent: str, name: str, data: bytes) -> str:
    r = media.server.call(
        account,
        "PUT",
        f"/api/v1/files/{parent}/upload",
        params={"name": name},
        content=data,
        headers={"Content-Length": str(len(data))},
        expect=201,
    )
    return r.json()["id"]


def test_boeken_zoals_readarr(media: Any, media_browsers: Any) -> None:
    admin = media.admin
    root = media.folder(admin, "Boeken (e2e)")
    pratchett = media.folder(admin, "Terry Pratchett", root)
    mort = media.folder(admin, "Mort (1987)", pratchett)
    _put(media, admin, mort, "Mort.epub", EPUB)
    asimov = media.folder(admin, "Isaac Asimov", root)
    robot = media.folder(admin, "I, Robot", asimov)
    _put(media, admin, robot, "I, Robot.epub", EPUB)
    lib = media.server.call(
        admin,
        "POST",
        "/api/v1/media/libraries",
        json={"root_id": root, "kind": "books", "name": "Boeken (e2e)", "copies": 2},
        expect=201,
    ).json()
    scanned = media.server.call(
        admin, "POST", "/api/v1/boeken/scannen", params={"library": lib["id"]}, expect=200
    ).json()
    assert scanned["books"] == 2

    page = media_browsers.context_as(admin).new_page()
    open_app(page)
    menu_link(page, "Boeken").click()
    expect(page.get_by_role("heading", name="Boeken", level=1)).to_be_visible()
    line = page.locator(".boeken-library")
    expect(line).to_contain_text("2 schrijvers · 2 boeken · 2 kopieën in het cluster")

    # Schrijvers als raster, de boeken als tabel
    expect(page.get_by_role("link", name=re.compile(r"^Isaac Asimov"))).to_be_visible()
    page.get_by_role("navigation", name="Bibliotheek").get_by_role("link", name="Boeken").click()
    table = page.locator("table.boeken-table")
    expect(table.get_by_role("link", name="Mort", exact=True)).to_be_visible()
    expect(table).to_contain_text("I, Robot")
    page.get_by_placeholder("Zoek op titel, reeks of schrijver").fill("pratchett")
    expect(table.get_by_role("link", name="I, Robot")).to_be_hidden()

    # De schrijver
    table.get_by_role("link", name="Terry Pratchett").first.click()
    expect(page.get_by_role("heading", name="Terry Pratchett", level=1)).to_be_visible()
    # Van schijf: niet gevolgd (geen downloads zonder dat je het kiest); aanzetten kan hier
    follow = page.get_by_label("Volgen", exact=True)
    expect(follow).not_to_be_checked()
    follow.click()
    expect(follow).to_be_checked()
    page.locator("table.boeken-table").get_by_role("link", name="Mort", exact=True).click()

    # Het boek: de bestanden downloaden
    expect(page.get_by_role("heading", name="Mort", level=1)).to_be_visible()
    expect(page.locator(".boeken-status").first).to_have_text("In bezit")
    files = page.locator(".boeken-files")
    expect(files).to_contain_text("Mort.epub")
    with page.expect_download() as one:
        files.get_by_role("button", name="Downloaden").click()
    assert one.value.suggested_filename == "Mort.epub"
    with page.expect_download() as zipped:
        page.get_by_role("button", name="Alles als zip").click()
    assert zipped.value.suggested_filename.endswith(".zip")

    # Instellingen: een eigen pagina met onderdelen (zoals Settings van Readarr)
    page.get_by_role("navigation", name="Waar je bent").get_by_role("link", name="Boeken").click()
    page.get_by_role("button", name="Meer voor Boeken").click()
    page.get_by_role("menuitem", name="Instellingen").click()
    expect(page).to_have_url(re.compile(r"/boeken/instellingen$"))
    parts = page.get_by_role("navigation", name="Onderdelen van de instellingen")
    expect(page.get_by_label("Nederlands", exact=True)).to_be_checked()
    page.get_by_label("Minimum aantal seeders").fill("3")
    page.get_by_label("Een beter formaat zoeken", exact=False).check()
    expect(page.get_by_text("Nog niet opgeslagen")).to_be_visible()
    # Wisselen tussen de onderdelen van het formulier verliest niets
    parts.get_by_role("link", name="Welke boeken").click()
    page.get_by_label("Minimum aantal pagina's").fill("40")
    page.get_by_label("Titels met deze woorden overslaan").fill("summary\nstudy guide")
    parts.get_by_role("link", name="Releases").click()
    page.get_by_label("Moet bevatten").fill("retail")
    page.get_by_role("button", name="Opslaan", exact=True).click()
    expect(page.get_by_text("Nog niet opgeslagen")).to_be_hidden()
    stored = media.server.call(admin, "GET", "/api/v1/boeken/instellingen", expect=200).json()
    assert (stored["min_seeders"], stored["upgrade"], stored["min_pages"]) == (3, True, 40)
    assert stored["ignore_terms"] == ["summary", "study guide"]
    assert stored["must_contain"] == ["retail"]

    # Naamgeving: het voorbeeld, en de bestaande bestanden ordenen (eerst een voorbeeld)
    parts.get_by_role("link", name="Naamgeving").click()
    example = "Terry Pratchett/Guards! Guards! (1989)/Guards! Guards! - Terry Pratchett.epub"
    expect(page.get_by_text(example)).to_be_visible()
    page.get_by_role("button", name="Hele bibliotheek ordenen").click()
    organize = page.get_by_role("dialog", name="Bestanden ordenen")
    expect(organize).to_contain_text("Mort - Terry Pratchett.epub")
    organize.get_by_role("button", name="Ordenen", exact=True).click()
    expect(organize).to_contain_text("verplaatst of hernoemd")
    page.keyboard.press("Escape")
    expect(organize).to_be_hidden()

    # Status: wat er werkt en wat niet ingesteld is
    parts.get_by_role("link", name="Status").click()
    health = page.locator(".boeken-health")
    expect(health).to_contain_text("Open Library")
    expect(health.locator("li", has_text="Usenet")).to_contain_text("Niet ingesteld")
    # Het formulier van de eerste onderdelen hoort hier niet
    expect(page.get_by_role("button", name="Opslaan", exact=True)).to_have_count(0)

    # Bibliotheken: het aantal kopieën in het cluster
    parts.get_by_role("link", name="Bibliotheken").click()
    page.get_by_label("Kopieën in het cluster van Boeken (e2e)", exact=True).select_option("3")
    page.get_by_role("button", name="Kopieën in het cluster van Boeken (e2e) opslaan").click()
    expect(line).to_contain_text("3 kopieën in het cluster")

    # Selecteren: veel boeken tegelijk niet meer volgen (de Mass Editor van Readarr)
    tabs = page.get_by_role("navigation", name="Onderdelen van Boeken")
    tabs.get_by_role("link", name="Bibliotheek").click()
    page.get_by_role("navigation", name="Bibliotheek").get_by_role("link", name="Boeken").click()
    page.get_by_role("button", name="Selecteren").click()
    page.get_by_label("Alles selecteren").check()
    bar = page.get_by_role("group", name="Acties voor de selectie")
    expect(bar).to_contain_text("2 geselecteerd")
    bar.get_by_role("button", name="Niet volgen").click()
    expect(page.locator(".toast-message", has_text="2 aangepast.")).to_be_visible()
    books = media.server.call(admin, "GET", f"/api/v1/boeken/bibliotheek/{lib['id']}", expect=200)
    assert [b["monitored"] for b in books.json()["books"]] == [False, False]

    # Weghalen met de bestanden (naar de prullenbak)
    page.get_by_label("I, Robot selecteren").uncheck()
    bar.get_by_role("button", name="Meer voor Boeken").click()
    page.get_by_role("menuitem", name="Weghalen").click()
    remove = page.get_by_role("dialog", name="1 boek weghalen")
    remove.get_by_label("Ook de bestanden weghalen (naar de prullenbak)").check()
    remove.get_by_role("button", name="Weghalen").click()
    expect(remove).to_be_hidden()
    expect(
        page.locator("table.boeken-table").get_by_role("link", name="Mort", exact=True)
    ).to_be_hidden()

    # Reeksen (nog geen) en de kaften
    page.get_by_role("button", name="Klaar").click()
    page.get_by_label("Weergave").select_option("covers")
    expect(page.locator(".boeken-covers")).to_contain_text("I, Robot")
    page.get_by_role("navigation", name="Bibliotheek").get_by_role("link", name="Reeksen").click()
    expect(page.get_by_text("Nog geen reeksen.", exact=False)).to_be_visible()

    # Gewenst (ontbreekt en beter formaat), Kalender met de iCal-link, en Activiteit
    tabs.get_by_role("link", name="Gewenst").click()
    expect(page.get_by_text("Alles wat je volgt, is binnen.")).to_be_visible()
    page.get_by_role("tab", name=re.compile("^Beter formaat")).click()
    expect(page.get_by_text("Niets om te verbeteren.", exact=False)).to_be_visible()
    tabs.get_by_role("link", name="Kalender").click()
    expect(page.get_by_text("Geen boeken die net verschenen zijn of nog komen.")).to_be_visible()
    page.get_by_role("button", name="Link maken").click()
    feed = page.get_by_label("Link voor je agenda")
    key = re.compile(r"/api/v1/boeken/kalender\.ics\?key=[0-9a-f]{32}\.")
    expect(feed).to_have_value(key)
    ics = page.request.get(feed.input_value())
    assert ics.status == 200 and "BEGIN:VCALENDAR" in ics.text()
    tabs.get_by_role("link", name="Activiteit").click()
    expect(page.get_by_text("Er wordt niets gedownload.")).to_be_visible()

    # Media → Torrents kent de soorten Boek en Luisterboek
    status = {"ready": True, "admin": True, "sites": []}
    page.route("**/api/v1/arr/torrents", lambda r: r.fulfill(json=status))
    page.route("**/api/v1/arr/torrents/downloads", lambda r: r.fulfill(json=[]))
    page.goto("/media/torrents")
    expect(page.get_by_label("Boek", exact=True)).to_be_visible()
    expect(page.get_by_label("Luisterboek", exact=True)).to_be_visible()
