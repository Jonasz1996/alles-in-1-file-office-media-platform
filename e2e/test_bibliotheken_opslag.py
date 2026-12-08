"""Elke bibliotheek apart met grootte en kopieën (bugfixronde 1 van 8/12, punt 4. Jonas: "bij
bestanden iedere aparte bibliotheek duidelijk weergeven de grootte en hoeveel kopieën").

1. Bovenaan Mijn bestanden staan je bibliotheken als kaarten (plugin blobinfo): grootte,
   bestanden, kopieën (één server: 1) en wat dat op de schijven inneemt; de naam opent de map.
   Dichtklappen blijft dicht na herladen.
2. /beheer → Opslag: de tabel Bestanden per bibliotheek met de eigenaar, en wat erbuiten valt.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from test_media_m3 import upload_bytes


@pytest.mark.media
def test_bibliotheken_met_grootte_en_kopieen(media, media_browsers):
    owner = media.user()
    folder = media.folder(owner, "Films opslag")
    lib = media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "movies"}, expect=201,
    ).json()  # fmt: skip
    upload_bytes(media, owner, folder, "Een (2020).mkv", b"a" * 1500)
    upload_bytes(media, owner, folder, "Kopie (2020).mkv", b"a" * 1500)  # zelfde inhoud
    upload_bytes(media, owner, folder, "Twee (2021).mkv", b"b" * 500)
    upload_bytes(media, owner, owner.root_id, "los.txt", b"buiten")

    # --- 1. Mijn bestanden ---
    page = media_browsers.context_as(owner).new_page()
    page.goto("/")
    panel = page.locator("[data-files=libraries]")
    expect(panel.locator("summary")).to_contain_text("1 bibliotheek, samen 3,4 KB")
    card = panel.locator(f"[data-library='{lib['id']}']")
    expect(card).to_contain_text("Films opslag")
    expect(card).to_contain_text("Films")
    expect(card.locator("[data-fact=size]")).to_have_text("3,4 KB")
    expect(card.locator("[data-fact=files]")).to_have_text("3")
    expect(card.locator("[data-fact=copies]")).to_have_text("1 kopie (één server)")
    expect(card.locator("[data-fact=stored]")).to_have_text("2,0 KB")  # na ontdubbelen
    expect(panel.locator("[data-files=outside]")).to_contain_text("Buiten je bibliotheken: 6 B")
    card.screenshot(path=str(media.server.data_dir.parent / "bibliotheek-kaart.png"))
    # dichtklappen blijft dicht
    panel.locator("summary").click()
    expect(card).to_be_hidden()
    page.reload()
    expect(page.locator("[data-files=libraries] summary")).to_be_visible()
    expect(page.locator(f"[data-library='{lib['id']}']")).to_be_hidden()
    page.locator("[data-files=libraries] summary").click()
    page.get_by_role("link", name="Films opslag").first.click()
    expect(page).to_have_url(f"/map/{folder}")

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
