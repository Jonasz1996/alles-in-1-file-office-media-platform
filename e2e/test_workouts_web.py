"""Workouts in de browser (plugin workouts, vervangt wger): Sport heeft de tabbladen Activiteiten
en Workouts; een schema maken, er een training mee starten en de sets afvinken, de voortgang van
een oefening, en het lichaamsgewicht. De API-tests staan in api/tests/test_workouts.py."""

from __future__ import annotations

import os
import re

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def test_workouts_zoals_wger(browsers, server: Server, user_factory) -> None:
    sam = user_factory(name="Sam Sport")
    page = browsers.context_as(sam).new_page()
    page.goto("/")
    menu_link(page, "Sport").click()
    tabs = page.get_by_role("navigation", name="Sport")
    expect(tabs.get_by_role("link", name="Activiteiten")).to_have_attribute("aria-current", "page")
    tabs.get_by_role("link", name="Workouts").click()
    expect(page).to_have_url(re.compile(r"/sport/workouts$"))
    expect(page.get_by_role("heading", name="Trainingen per week")).to_be_visible()

    # Een schema met een dag Push: bankdrukken 3 x 5 op 80 kg
    page.get_by_role("link", name="Schema's", exact=True).click()
    page.get_by_role("button", name="Nieuw schema").click()
    page.get_by_label("Naam", exact=True).fill("Push/Pull")
    page.get_by_role("button", name="Oefening toevoegen").click()
    picker = page.get_by_role("dialog", name="Oefening kiezen")
    picker.get_by_label("Zoeken").fill("bankdr")
    picker.get_by_role("button", name=re.compile(r"^Bankdrukken")).first.click()
    page.get_by_label("Herhalingen van Bankdrukken").fill("5")
    page.get_by_label("Gewicht van Bankdrukken").fill("80")
    page.get_by_role("button", name="Opslaan", exact=True).click()
    expect(page).to_have_url(re.compile(r"/sport/workouts/schema/[0-9a-f-]{36}$"))

    # Een training van die dag: de sets staan klaar, afvinken en afronden
    page.get_by_role("button", name="Deze dag starten").click()
    expect(page).to_have_url(re.compile(r"/sport/workouts/training/"))
    expect(page.get_by_label("Gewicht van set 1")).to_have_value("80")
    page.get_by_label("Gewicht van set 3").fill("85")
    for n in (1, 2, 3):
        page.get_by_label(f"Set {n} gedaan").check()
    expect(page.get_by_text("Opgeslagen")).to_be_visible()
    if os.environ.get("WORKOUTS_SCREENSHOT"):
        page.screenshot(path=os.environ["WORKOUTS_SCREENSHOT"] + "-training.png", full_page=True)
    page.get_by_role("button", name="Training afronden").click()
    expect(page).to_have_url(re.compile(r"/sport/workouts$"))
    expect(page.get_by_role("link", name="Push/Pull · Dag 1")).to_be_visible()

    # De voortgang van bankdrukken: zwaarste set 85 kg
    page.get_by_role("link", name="Oefeningen", exact=True).click()
    page.get_by_role("link", name="Bankdrukken", exact=True).click()
    expect(page.get_by_role("heading", name="Geschiedenis")).to_be_visible()
    expect(page.locator(".wo-stats")).to_contain_text("85 kg")

    # Lichaamsgewicht (tabblad Lichaam, deel Gewicht)
    page.get_by_role("link", name="Lichaam", exact=True).click()
    expect(page.get_by_role("link", name="Gewicht", exact=True)).to_have_attribute("aria-current", "page")
    page.get_by_label("Gewicht (kg)").fill("81,5")
    page.get_by_role("button", name="Bewaren").click()
    expect(page.locator(".wo-list")).to_contain_text("81,5 kg")
    if os.environ.get("WORKOUTS_SCREENSHOT"):
        page.get_by_role("link", name="Overzicht", exact=True).click()
        expect(page.get_by_role("heading", name="Laatste trainingen")).to_be_visible()
        page.screenshot(path=os.environ["WORKOUTS_SCREENSHOT"] + "-overzicht.png", full_page=True)
