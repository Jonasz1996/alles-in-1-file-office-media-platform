"""Elke bibliotheek apart met grootte en kopieën (bugfixronde 1 van 8/12, punt 4. Jonas: "bij
bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"), en daarna
(Jonas 8-12, na de blokken bovenaan): "iedere bibliotheek apart zoals onderaan mijn bestanden maar
met grote hoeveelheid files enzo bij, die ik bibliotheek per bibliotheek kan open en dichtvouwen en
herrangschikken. lijsten moeten blijven zoals ze vroeger waren allemaal onder elkaar".

1. Mijn bestanden (plugin blobinfo): geen blokken bovenaan, maar secties met de gewone lijst
   onder een kopregel (grootte, bestanden, kopieën). Bestanden toont alleen wat buiten de
   bibliotheken valt, op naam zonder hoofdletters; één klik op de naamkolom opent een map.
   Dichtklappen, omhoog en slepen blijven bewaard na herladen (per gebruiker). Onderaan het
   totaal met wat er vrij is.
2. /beheer → Opslag: de tabel Bestanden per bibliotheek met de eigenaar, en wat erbuiten valt.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from test_media_m3 import upload_bytes

LAYOUT = "/api/v1/blobinfo/layout"


@pytest.mark.media
def test_bibliotheken_met_grootte_en_kopieen(media, media_browsers):
    owner = media.user()
    folder = media.folder(owner, "Films opslag")
    lib = media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "movies"}, expect=201,
    ).json()  # fmt: skip
    film = media.folder(owner, "Een (2020)", folder)
    upload_bytes(media, owner, film, "Een (2020).mkv", b"a" * 1500)
    upload_bytes(media, owner, folder, "Kopie (2020).mkv", b"a" * 1500)  # zelfde inhoud
    upload_bytes(media, owner, folder, "Twee (2021).mkv", b"b" * 500)
    music = media.folder(owner, "Muziek opslag")
    lib2 = media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": music, "kind": "music"}, expect=201,
    ).json()  # fmt: skip
    artiest = media.folder(owner, "Een artiest", music)
    werk = media.folder(owner, "Werk")
    # Jonas: "Nu: mullertal, muziek, mijn afbeeldingen, Nieuwe map, mfa codes"
    for name in ("mullertal", "muziek", "mijn afbeeldingen", "Nieuwe map", "mfa codes"):
        media.folder(owner, name)
    upload_bytes(media, owner, owner.root_id, "los.txt", b"buiten")

    # --- 1. Mijn bestanden ---
    page = media_browsers.context_as(owner).new_page()
    page.set_viewport_size({"width": 1280, "height": 1400})
    page.goto("/")
    expect(page.locator("[data-files=libraries]")).to_have_count(0)  # geen blokken meer
    sections = page.locator("[data-files=sections] > section")
    expect(sections).to_have_count(3)
    order = ["outside", lib["id"], lib2["id"]]  # Bestanden eerst, dan op naam
    for i, section_id in enumerate(order):
        expect(sections.nth(i)).to_have_attribute("data-library", section_id)
    outside = page.locator("section[data-library=outside]")
    films = page.locator(f"section[data-library='{lib['id']}']")
    songs = page.locator(f"section[data-library='{lib2['id']}']")
    expect(outside.locator(".library-section-head")).to_contain_text("buiten je bibliotheken")
    expect(outside.locator("[data-fact=size]")).to_have_text("6 B")
    expect(outside.locator("[data-fact=files]")).to_have_text("1 bestand")
    expect(outside.locator("[data-fact=copies]")).to_have_text("1 kopie (één server)")
    # Bestanden: de gewone lijst, zonder de hoofdmappen van de bibliotheken, op naam zonder
    # hoofdletters
    names = outside.locator(".file-body .file-row .name")
    expect(names).to_have_text(
        ["mfa codes", "mijn afbeeldingen", "mullertal", "muziek", "Nieuwe map", "Werk", "los.txt"]
    )
    expect(outside.locator(f".file-row[data-id='{folder}']")).to_have_count(0)
    expect(outside.locator(f".file-row[data-id='{music}']")).to_have_count(0)
    # Elke bibliotheek: haar eigen lijst (de inhoud van haar hoofdmap) onder de kopregel
    expect(films.locator("[data-fact=size]")).to_have_text("3,4 KB")
    expect(films.locator("[data-fact=files]")).to_have_text("3 bestanden")
    expect(films.locator("[data-fact=copies]")).to_have_text("1 kopie (één server)")
    expect(films.locator(".file-body .file-row .name")).to_have_text(
        ["Een (2020)", "Kopie (2020).mkv", "Twee (2021).mkv"]
    )
    expect(songs.locator(".file-body .file-row .name")).to_have_text(["Een artiest"])
    expect(page.locator("[data-files=total]")).to_contain_text("3,4 KB · 4 bestanden · ")
    expect(page.locator("[data-files=total]")).to_contain_text("vrij")
    shot = media.server.data_dir.parent / "bestanden-secties.png"
    page.screenshot(path=str(shot), full_page=True)

    # Eén klik op de naamkolom (ook naast de naam) opent de map
    row = outside.locator(f".file-row[data-id='{werk}'] .cell-name")
    box = row.bounding_box()
    assert box is not None
    row.click(position={"x": box["width"] - 20, "y": box["height"] / 2})
    expect(page).to_have_url(f"/map/{werk}")
    page.go_back()
    songs.get_by_role("button", name="Een artiest", exact=True).click()
    expect(page).to_have_url(f"/map/{artiest}")
    page.go_back()
    # Een dubbelklik uit gewoonte: de eerste klik opent, de tweede doet niets in de nieuwe map
    films.get_by_role("button", name="Een (2020)", exact=True).dblclick()
    expect(page).to_have_url(f"/map/{film}")
    expect(page.get_by_role("button", name="Een (2020).mkv", exact=True)).to_be_visible()
    page.wait_for_timeout(300)
    expect(page).to_have_url(f"/map/{film}")  # niet ook het bestand erin geopend
    page.go_back()

    # Selecteren in de ene sectie maakt de andere leeg
    outside.locator(f".file-row[data-id='{werk}'] .cell-date").click()
    expect(outside.locator(".file-row[aria-selected=true]")).to_have_count(1)
    songs.locator(f".file-row[data-id='{artiest}'] .cell-date").click()
    expect(songs.locator(".selection-bar")).to_be_visible()
    expect(outside.locator(".file-row[aria-selected=true]")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(songs.locator(".file-row[aria-selected=true]")).to_have_count(0)

    # Dichtklappen, omhoog en slepen: bewaard per gebruiker
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        films.locator(".library-toggle").click()
    expect(films.locator(".library-toggle")).to_have_attribute("aria-expanded", "false")
    expect(films.locator(".file-row")).to_have_count(0)
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        songs.get_by_role("button", name="Muziek opslag omhoog").click()
    expect(sections.nth(1)).to_have_attribute("data-library", lib2["id"])
    box = films.bounding_box()
    assert box is not None
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        outside.locator(".library-grip").drag_to(
            films, target_position={"x": 40, "y": box["height"] - 4}
        )
    order = [lib2["id"], lib["id"], "outside"]
    for i, section_id in enumerate(order):
        expect(sections.nth(i)).to_have_attribute("data-library", section_id)
    page.reload()
    for i, section_id in enumerate(order):
        expect(sections.nth(i)).to_have_attribute("data-library", section_id)
    expect(films.locator(".library-toggle")).to_have_attribute("aria-expanded", "false")
    expect(outside.locator(".file-body .file-row .name").first).to_have_text("mfa codes")
    # Een ander apparaat (nieuwe context): dezelfde volgorde, van de server
    other = media_browsers.context_as(owner).new_page()
    other.goto("/")
    expect(other.locator("[data-files=sections] > section").first).to_have_attribute(
        "data-library", lib2["id"]
    )
    other.close()

    # --- 2. /beheer → Opslag ---
    admin = media_browsers.context_as(media.admin).new_page()
    admin.goto("/beheer/opslag")
    block = admin.locator("[data-storage=libraries]")
    expect(block.get_by_role("heading", name="Bestanden per bibliotheek")).to_be_visible()
    row = block.locator(f"tr[data-library='{lib['id']}']")
    expect(row).to_contain_text("Films opslag")
    expect(row).to_contain_text(owner.display_name)
    expect(row).to_contain_text("(2,0 KB na ontdubbelen)")
    expect(row.locator("[data-copies=single]")).to_have_text("1 kopie (één server)")
    expect(block.locator("tr[data-library=outside]")).to_contain_text("Buiten de bibliotheken")
    block.screenshot(path=str(media.server.data_dir.parent / "opslag-bibliotheken.png"))
