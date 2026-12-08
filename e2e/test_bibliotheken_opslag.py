"""Elke bibliotheek apart met grootte en kopieën (bugfixronde 1 van 8/12, punt 4. Jonas: "bij
bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel kopieën"), en daarna
(Jonas 8-12) als blokken: "elke bibliotheek ook mogelijkheid om open en dicht te klappen ... en
verschuiven van volgorde".

1. Bovenaan Mijn bestanden (plugin blobinfo) een totaalregel (grootte, bestanden, vrij), dan
   Bestanden (wat buiten je bibliotheken valt) en elke bibliotheek als blok: grootte, bestanden,
   kopieën (één server: 1), wat dat op de schijven inneemt en de mappen erin. Dichtklappen,
   omhoog en slepen blijven bewaard na herladen (per gebruiker); een map opent hij.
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
    upload_bytes(media, owner, owner.root_id, "los.txt", b"buiten")

    # --- 1. Mijn bestanden ---
    page = media_browsers.context_as(owner).new_page()
    page.goto("/")
    panel = page.locator("[data-files=libraries]")
    expect(panel.locator("summary")).to_contain_text("Totaal")
    expect(panel.locator("[data-files=total]")).to_contain_text("3,4 KB · 4 bestanden · ")
    expect(panel.locator("[data-files=total]")).to_contain_text("vrij")
    blocks = panel.locator("li.library-block")
    expect(blocks).to_have_count(3)
    expect(blocks.nth(0)).to_have_attribute("data-library", "outside")  # Bestanden eerst
    outside = panel.locator("[data-library=outside]")
    expect(outside).to_contain_text("buiten je bibliotheken")
    expect(outside.locator("[data-fact=size]")).to_have_text("6 B")
    expect(outside.locator("[data-fact=files]")).to_have_text("1 bestand")
    expect(outside.get_by_role("link", name="Werk")).to_be_visible()
    expect(outside.get_by_role("link", name="Films opslag")).to_have_count(0)  # eigen blok
    card = panel.locator(f"[data-library='{lib['id']}']")
    expect(card).to_contain_text("Films opslag")
    expect(card.locator("[data-fact=size]")).to_have_text("3,4 KB")
    expect(card.locator("[data-fact=files]")).to_have_text("3 bestanden")
    expect(card.locator("[data-fact=copies]")).to_have_text("1 kopie (één server)")
    expect(card.locator("[data-fact=stored]")).to_have_text("2,0 KB op de schijven")  # ontdubbeld
    expect(card.get_by_role("link", name="Een (2020)")).to_be_visible()
    expect(card).to_contain_text("2 losse bestanden")
    panel.screenshot(path=str(media.server.data_dir.parent / "bibliotheek-blokken.png"))

    # Dichtklappen, omhoog en slepen: bewaard per gebruiker
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        card.locator(".library-toggle").click()
    expect(card.locator(".library-toggle")).to_have_attribute("aria-expanded", "false")
    expect(card.get_by_role("link", name="Een (2020)")).to_be_hidden()
    songs = panel.locator(f"[data-library='{lib2['id']}']")
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        songs.get_by_role("button", name="Muziek opslag omhoog").click()
    expect(blocks.nth(1)).to_have_attribute("data-library", lib2["id"])
    box = card.bounding_box()
    assert box is not None
    with page.expect_response(lambda r: LAYOUT in r.url and r.ok):
        outside.locator(".library-grip").drag_to(
            card, target_position={"x": 40, "y": box["height"] - 4}
        )
    order = [lib2["id"], lib["id"], "outside"]
    for i, block_id in enumerate(order):
        expect(blocks.nth(i)).to_have_attribute("data-library", block_id)
    page.reload()
    for i, block_id in enumerate(order):
        expect(blocks.nth(i)).to_have_attribute("data-library", block_id)
    expect(card.locator(".library-toggle")).to_have_attribute("aria-expanded", "false")
    # Een ander apparaat (nieuwe context): dezelfde volgorde, van de server
    other = media_browsers.context_as(owner).new_page()
    other.goto("/")
    expect(other.locator("li.library-block").first).to_have_attribute("data-library", lib2["id"])
    other.close()
    # Een map in een blok opent die map
    songs.get_by_role("link", name="Een artiest").click()
    expect(page).to_have_url(f"/map/{artiest}")
    page.go_back()
    outside.get_by_role("link", name="Werk").click()
    expect(page).to_have_url(f"/map/{werk}")
    page.go_back()

    # Het hele paneel dichtklappen blijft dicht (op dit apparaat)
    panel.locator("summary").click()
    expect(card).to_be_hidden()
    page.reload()
    expect(page.locator("[data-files=libraries] summary")).to_be_visible()
    expect(page.locator(f"[data-library='{lib['id']}']")).to_be_hidden()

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
