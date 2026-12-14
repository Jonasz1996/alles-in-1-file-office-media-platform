"""Testronde 8/12 (Jonas 03:10): Beheer → Plugins was één lange lijst van ±80. Nu bovenaan zoeken,
Stand (Aan/Uit), Categorie en Sorteren; en een plugin uit het zoekveld (Ctrl+F, Ga naar → Plugin …)
opent die plugin alleen, gemarkeerd, ook als je al op Plugins stond (de router keek niet naar de
hash: een tweede zoekresultaat deed niets)."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import expect


def ga_naar(page: Any, typed: str, option: str) -> None:
    page.keyboard.press("Control+f")
    page.keyboard.type(typed)
    page.get_by_role("option", name=option).click()


def test_plugins_zoeken_filteren_en_ga_naar(admin: Any, browsers: Any) -> None:
    page = browsers.context_as(admin, viewport={"width": 1400, "height": 900}).new_page()
    page.goto("/beheer/plugins")
    cards = page.locator(".plugin-card")
    expect(cards.first).to_be_visible(timeout=15_000)
    total = cards.count()
    assert total > 50
    tools = page.get_by_role("search", name="Plugins zoeken en filteren")
    expect(tools.get_by_text(f"{total} van {total}")).to_be_visible()

    # Zoeken: alleen wat past, ook zonder accenten en op de beschrijving
    tools.get_by_role("searchbox").fill("changedetection")
    expect(cards).to_have_count(1)
    expect(cards.first).to_have_attribute("data-plugin", "websites")
    tools.get_by_role("searchbox").fill("")

    # Categorie Thuis en Stand Uit: alleen plugins van Thuis die uit staan (in een verse
    # installatie staan ze aan, behalve Home Assistant: standaard uit, bugfixronde 8/12 punt 18)
    tools.get_by_label("Categorie").select_option("thuis")
    expect(page.get_by_role("heading", name=re.compile(r"^Thuis \d+$"))).to_be_visible()
    expect(page.get_by_role("heading", name=re.compile(r"^Media \d+$"))).to_have_count(0)
    thuis = cards.count()
    assert 5 <= thuis < total
    tools.get_by_label("Stand").select_option("off")
    expect(cards).to_have_count(1)
    expect(cards.first).to_have_attribute("data-plugin", "home-assistant")
    tools.get_by_role("searchbox").fill("budget")
    expect(page.get_by_text("Geen plugin past bij je zoekopdracht.")).to_be_visible()
    page.get_by_role("button", name="Filters wissen").click()
    expect(cards).to_have_count(total)

    # Sorteren op naam: één lijst zonder koppen per categorie
    tools.get_by_label("Sorteren").select_option("name")
    expect(page.get_by_role("heading", name=re.compile(r"^Thuis \d"))).to_have_count(0)
    tools.get_by_label("Sorteren").select_option("menu")

    # Ga naar → Plugin: alleen die plugin, gemarkeerd
    ga_naar(page, "websites", "Plugin Websites volgen")
    expect(page).to_have_url(re.compile(r"/beheer/plugins#plugin-websites$"))
    expect(cards).to_have_count(1)
    expect(page.locator("#plugin-websites.plugin-found")).to_be_visible()
    expect(page.get_by_text("Gevonden via zoeken: Websites volgen")).to_be_visible()

    # Een tweede zoekresultaat op dezelfde pagina (vroeger: niets)
    ga_naar(page, "webscraper", "Plugin Webscraper")
    expect(page.locator("#plugin-webscraper.plugin-found")).to_be_visible()
    expect(cards).to_have_count(1)

    # Alle plugins tonen: de hele lijst, de kaart nog gemarkeerd en in beeld
    page.get_by_role("button", name="Alle plugins tonen").click()
    expect(cards).to_have_count(total)
    expect(page.locator("#plugin-webscraper.plugin-found")).to_be_in_viewport()
