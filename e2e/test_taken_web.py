"""Taken in de browser (plugin taken, vervangt Microsoft To Do): een taak in Mijn dag met een stap,
een vervaldatum, een herhaling en een ster; een eigen lijst met een voltooide taak; overnemen uit
een CSV-bestand. De API-tests staan in api/tests/test_taken.py."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def test_taken_zoals_to_do(browsers, server: Server, user_factory) -> None:
    tine = user_factory(name="Tine Taken")
    page = browsers.context_as(tine).new_page()
    page.goto("/")
    menu_link(page, "Taken").click()
    expect(page.get_by_role("heading", name="Mijn dag", exact=True)).to_be_visible()

    # Een taak in Mijn dag
    add = page.get_by_label("Nieuwe taak", exact=True)
    add.fill("Brood kopen")
    add.press("Enter")
    page.get_by_role("button", name="Taak “Brood kopen” openen").click()
    detail = page.get_by_role("complementary", name="Details van de taak")
    expect(detail.get_by_label("Titel van de taak")).to_have_value("Brood kopen")
    expect(detail.get_by_role("button", name="Toegevoegd aan Mijn dag")).to_be_visible()

    # Een stap, morgen, wekelijks en een ster
    step = detail.get_by_label("Stap toevoegen", exact=True)
    step.fill("Bij de bakker")
    step.press("Enter")
    expect(detail.get_by_label("Stap", exact=True)).to_have_value("Bij de bakker")
    detail.get_by_role("button", name="Vervaldatum toevoegen").click()
    page.get_by_role("menuitem", name=re.compile(r"^Morgen")).click()
    expect(detail).to_contain_text("Vervalt: Morgen")
    detail.get_by_role("button", name="Herhalen").click()
    page.get_by_role("menuitemradio", name="Wekelijks").click()
    expect(detail).to_contain_text("Wekelijks")
    detail.get_by_role("button", name="“Brood kopen” als belangrijk markeren").click()
    expect(
        detail.get_by_role("button", name="“Brood kopen” als belangrijk markeren")
    ).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("button", name="Taak “Brood kopen” openen")).to_contain_text("0 van 1")

    # Belangrijk toont ze; afvinken maakt de volgende keer (een week later)
    side = page.get_by_role("navigation", name="Lijsten")
    side.get_by_role("link", name=re.compile(r"^Belangrijk")).click()
    expect(page.get_by_role("heading", name="Belangrijk", exact=True)).to_be_visible()
    # (klikken, niet check(): de nieuwe taak voor volgende week staat er meteen, niet afgevinkt)
    page.get_by_role("checkbox", name="“Brood kopen” als voltooid markeren").first.click()
    expect(
        page.get_by_role("region", name="Meldingen").get_by_text(re.compile(r"^Volgende keer: "))
    ).to_be_visible()

    # Een eigen lijst met een voltooide taak
    side.get_by_role("button", name="Nieuwe lijst").click()
    page.get_by_label("Naam van de lijst", exact=True).fill("Klussen")
    page.get_by_role("button", name="Maken", exact=True).click()
    expect(page.get_by_role("heading", name="Klussen", exact=True)).to_be_visible()
    add = page.get_by_label("Nieuwe taak", exact=True)
    add.fill("Lamp vervangen")
    add.press("Enter")
    page.get_by_role("checkbox", name="“Lamp vervangen” als voltooid markeren").check()
    expect(page.get_by_text("Voltooid (1)", exact=True)).to_be_visible()

    # Overnemen uit een CSV-bestand (zoals uit Excel)
    page.get_by_role("button", name="Overnemen", exact=True).click()
    dialog = page.get_by_role("dialog", name="Overnemen uit Microsoft To Do")
    csv = (
        "Titel;Lijst;Vervaldatum;Notitie\n"
        "Afwassen;Huishouden;8-12-2026;\n"
        "Stofzuigen;Huishouden;;Ook de trap\n"
    )
    dialog.locator('input[type="file"]').set_input_files(
        files=[{"name": "taken.csv", "mimeType": "text/csv", "buffer": csv.encode()}]
    )
    expect(dialog).to_contain_text("Overgenomen: 1 lijsten, 2 nieuwe taken")
    dialog.get_by_role("button", name="Sluiten", exact=True).last.click()
    side.get_by_role("link", name=re.compile(r"^Huishouden")).click()
    expect(page.get_by_role("button", name="Taak “Stofzuigen” openen")).to_be_visible()
