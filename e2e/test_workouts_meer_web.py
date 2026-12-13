"""Workouts deel 2 en Voeding in de browser (Jonas 13-12, wger uitzetten): een schema uit een
sjabloon, de gym-modus met de rusttimer en de schijvencalculator, statistieken met spierkaart en
trofeeën, de kalender, lichaamsmaten, instellingen (lb), en Voeding: een eigen voedingsmiddel,
een plan met doelen en het dagboek. De API-tests staan in api/tests/test_workouts_meer.py en
api/tests/test_voeding.py."""

from __future__ import annotations

import os
import re

import pytest
from playwright.sync_api import expect

from conftest import Server

pytestmark = pytest.mark.p6


def _shot(page, name: str) -> None:
    if os.environ.get("WORKOUTS_SCREENSHOT"):
        page.screenshot(path=f"{os.environ['WORKOUTS_SCREENSHOT']}-{name}.png", full_page=True)


def test_workouts_deel_2(browsers, server: Server, user_factory) -> None:
    sam = user_factory(name="Sam Sjabloon")
    page = browsers.context_as(sam).new_page()
    page.goto("/sport/workouts/schemas")

    # Een schema uit een sjabloon: 5×5 met progressie
    page.get_by_role("button", name="Uit een sjabloon").click()
    dialog = page.get_by_role("dialog", name="Kant-en-klare schema's")
    dialog.get_by_role("button", name="Dit schema nemen").first.click()
    expect(page).to_have_url(re.compile(r"/sport/workouts/schema/[0-9a-f-]{36}$"))
    expect(page.get_by_label("Progressie van Squat").first).to_have_value("linear:2.5")
    page.get_by_role("group", name="Op welke dagen").first.get_by_label("ma", exact=False).first.check()
    page.get_by_role("button", name="Opslaan", exact=True).click()
    _shot(page, "schema")

    # Training in de gym-modus: één oefening tegelijk, afvinken start de rust
    page.get_by_role("button", name="Deze dag starten").first.click()
    expect(page).to_have_url(re.compile(r"/sport/workouts/training/"))
    page.get_by_role("button", name="Gym-modus").click()
    expect(page.get_by_text(re.compile(r"Oefening 1 van \d"))).to_be_visible()
    page.get_by_label("Gewicht van set 1").fill("60")
    page.get_by_label("Set 1 gedaan").check()
    expect(page.get_by_role("timer", name="Rust")).to_be_visible()
    _shot(page, "gym")
    page.get_by_role("button", name="Verder").click()
    expect(page.get_by_role("timer")).to_have_count(0)
    page.get_by_role("button", name="Schijven voor set 1").click()
    plates = page.get_by_role("dialog", name="Schijven")
    expect(plates.get_by_role("status")).to_contain_text("Per kant: 20")
    plates.get_by_role("button", name="Sluiten", exact=True).last.click()
    page.get_by_role("button", name="Training afronden").click()
    expect(page).to_have_url(re.compile(r"/sport/workouts$"))

    # Statistieken met spierkaart en trofeeën; de kalender
    page.get_by_role("link", name="Statistieken", exact=True).click()
    expect(page.get_by_role("img", name=re.compile("Spierkaart"))).to_be_visible()
    expect(page.locator(".wo-trophies .wo-earned").first).to_contain_text("Eerste training")
    _shot(page, "statistieken")
    page.get_by_role("link", name="Kalender", exact=True).click()
    expect(page.locator(".wo-cal .wo-cal-session")).not_to_have_count(0)

    # Lichaamsmaten
    page.get_by_role("link", name="Lichaam", exact=True).click()
    page.get_by_role("link", name="Maten", exact=True).click()
    page.get_by_role("button", name="Nieuwe maat").click()
    page.get_by_role("dialog").get_by_role("textbox").fill("Taille")
    page.get_by_role("dialog").get_by_role("button", name="Opslaan").click()
    page.get_by_role("dialog").get_by_role("button", name="Opslaan").click()  # eenheid cm
    page.get_by_label("Waarde").fill("84")
    page.get_by_role("button", name="Bewaren").click()
    expect(page.locator(".wo-list")).to_contain_text("84 cm")

    # Instellingen: lb
    page.get_by_role("button", name="Instellingen").click()
    page.get_by_role("dialog").get_by_label("Gewicht in").select_option("lb")
    page.get_by_role("dialog").get_by_role("button", name="Opslaan").click()
    page.get_by_role("link", name="Gewicht", exact=True).click()
    expect(page.get_by_label("Gewicht (lb)")).to_be_visible()


def test_voeding(browsers, server: Server, user_factory) -> None:
    vic = user_factory(name="Vic Voeding")
    page = browsers.context_as(vic).new_page()
    page.goto("/sport")
    page.get_by_role("navigation", name="Sport").get_by_role("link", name="Voeding").click()
    expect(page).to_have_url(re.compile(r"/sport/voeding$"))

    # Een eigen voedingsmiddel
    page.get_by_role("link", name="Voedingsmiddelen", exact=True).click()
    page.get_by_role("button", name="Nieuw voedingsmiddel").click()
    d = page.get_by_role("dialog")
    d.get_by_label("Naam").fill("Havermout")
    d.get_by_label("Energie (kcal)").fill("370")
    d.get_by_label("Eiwit (g)").fill("13")
    d.get_by_label("Portie (bijv. 1 snee)").fill("kom")
    d.get_by_label("Gram per portie").fill("50")
    d.get_by_role("button", name="Opslaan").click()
    expect(page.locator(".wo-list")).to_contain_text("Havermout")

    # Een plan met doelen
    page.get_by_role("link", name="Plannen", exact=True).click()
    page.get_by_role("button", name="Nieuw plan").click()
    d = page.get_by_role("dialog")
    d.get_by_label("Naam").fill("Bulk")
    d.get_by_label("Energie (kcal)").fill("2800")
    d.get_by_role("button", name="Opslaan").click()
    expect(page.locator(".wo-cards")).to_contain_text("Bulk")

    # Het dagboek: 2 kommen havermout
    page.get_by_role("link", name="Dagboek", exact=True).click()
    page.get_by_role("button", name="Eten toevoegen").click()
    d = page.get_by_role("dialog", name="Eten toevoegen")
    d.get_by_label("Zoeken").fill("haver")
    d.get_by_role("button", name=re.compile("Havermout")).click()
    d.get_by_label("Aantal (kom)").fill("2")
    d.get_by_role("button", name="Toevoegen").click()
    expect(page.locator(".vo-goals")).to_contain_text("370 van 2.800 kcal")
    _shot(page, "voeding")
