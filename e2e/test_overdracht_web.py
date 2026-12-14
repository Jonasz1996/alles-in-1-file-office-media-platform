"""Overdracht in de browser (plugin overdracht, de Gokapi-vervanger): bestanden versturen met
een downloadlimiet, de link openen zonder account en downloaden, het log zien; een
ontvangstlink waarmee iemand zonder account een bestand stuurt. De API-tests staan in
api/tests/test_overdracht.py."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def test_versturen_downloaden_log(browsers, server: Server, user_factory) -> None:
    eva = user_factory(name="Eva Overdracht")
    page = browsers.context_as(eva).new_page()
    page.goto("/")
    menu_link(page, "Bestandsoverdracht").click()
    expect(page.get_by_role("heading", name="Bestandsoverdracht", exact=True)).to_be_visible()
    page.get_by_role("button", name="Bestanden versturen", exact=True).click()
    page.locator("input[type=file]").first.set_input_files(
        [{"name": "hallo.txt", "mimeType": "text/plain", "buffer": b"hallo oma"}]
    )
    page.get_by_label("Titel", exact=True).fill("Voor oma")
    page.get_by_label("Hoeveel keer downloaden", exact=True).fill("2")
    page.get_by_role("button", name="Maken en uploaden", exact=True).click()
    expect(page.get_by_role("heading", name="Voor oma", exact=True)).to_be_visible()
    expect(page.get_by_role("cell", name="hallo.txt", exact=True)).to_be_visible()
    url = page.get_by_label("Link", exact=True).input_value()
    assert "/o/" in url

    # Zonder account openen en downloaden
    guest = browsers.new_context().new_page()
    guest.goto(url.split(server.url, 1)[-1] if url.startswith("http") else url)
    expect(guest.get_by_role("heading", name="Voor oma", exact=True)).to_be_visible()
    expect(guest.get_by_text("Nog 2 keer te downloaden")).to_be_visible()
    with guest.expect_download() as download:
        guest.get_by_role("link", name="Downloaden", exact=True).click()
    assert download.value.suggested_filename == "hallo.txt"

    # In het log, en de teller staat op 1
    page.reload()
    expect(page.get_by_role("cell", name="Gedownload (telt)")).to_be_visible()
    expect(page.get_by_text("1 van 2")).to_be_visible()


def test_ontvangstlink(browsers, server: Server, user_factory) -> None:
    jan = user_factory(name="Jan Ontvanger")
    page = browsers.context_as(jan).new_page()
    page.goto("/overdracht")
    page.get_by_role("button", name="Ontvangstlink maken", exact=True).click()
    page.get_by_label("Titel", exact=True).fill("Foto's van het feest")
    page.get_by_role("main").get_by_role("button", name="Ontvangstlink maken", exact=True).last.click()
    expect(page.get_by_role("heading", name="Foto's van het feest", exact=True)).to_be_visible()
    url = page.get_by_label("Link", exact=True).input_value()

    guest = browsers.new_context().new_page()
    guest.goto(url.split(server.url, 1)[-1] if url.startswith("http") else url)
    expect(guest.get_by_role("heading", name="Bestanden sturen naar Jan Ontvanger")).to_be_visible()
    guest.locator("input[type=file]").set_input_files(
        [{"name": "feest.txt", "mimeType": "text/plain", "buffer": b"feest"}]
    )
    expect(guest.get_by_role("heading", name="Verstuurd", exact=True)).to_be_visible()

    page.reload()
    expect(page.get_by_role("cell", name="feest.txt", exact=True)).to_be_visible()
    expect(page.get_by_role("cell", name="Ontvangen")).to_be_visible()
