"""Thuis en Netwerk testen in de browser (plugins thuis-* en netwerk-*): een voertuig met een
keuring (herinnering) en een tankbeurt, een plant water geven, een recept op de
boodschappenlijst, en de snelheidstest. De API-tests staan in api/tests/test_thuis.py en
api/tests/test_netwerk.py."""

from __future__ import annotations

import datetime as dt
import re

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def test_voertuig_herinnering_en_tanken(browsers, server: Server, user_factory) -> None:
    eva = user_factory(name="Eva Thuis")
    page = browsers.context_as(eva).new_page()
    page.goto("/")
    menu_link(page, "Voertuigen").click()
    # level 1: de lege lijst heeft ook een kop "Voertuigen" (h2), soms al bij deze vraag
    expect(page.get_by_role("heading", name="Voertuigen", level=1)).to_be_visible()
    page.get_by_role("button", name="Voertuig toevoegen", exact=True).first.click()
    page.get_by_label("Naam", exact=True).fill("Golf")
    soon = (dt.date.today() + dt.timedelta(days=10)).isoformat()
    page.get_by_label("Keuring geldig tot", exact=True).fill(soon)
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("heading", name="Golf", exact=True)).to_be_visible()
    expect(page.get_by_text(re.compile(r"Keuring"))).not_to_have_count(0)

    page.get_by_label("Soort", exact=True).select_option(label="Tanken")
    page.get_by_label("Liters", exact=True).fill("40")
    page.get_by_role("button", name="Toevoegen aan de log", exact=True).click()
    expect(page.get_by_role("cell", name="Tanken", exact=True)).to_be_visible()

    menu_link(page, "Overzicht").click()
    expect(page.get_by_role("heading", name="Thuis", exact=True)).to_be_visible()
    expect(page.get_by_text(re.compile("Golf")).first).to_be_visible()


def test_plant_en_recept(browsers, server: Server, user_factory) -> None:
    jan = user_factory(name="Jan Thuis")
    page = browsers.context_as(jan).new_page()
    page.goto("/thuis/planten")
    page.get_by_role("button", name="Plant toevoegen", exact=True).first.click()
    page.get_by_label("Naam", exact=True).fill("Monstera")
    page.get_by_label("Water geven om de (dagen)", exact=True).fill("7")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("heading", name="Monstera", exact=True)).to_be_visible()
    page.get_by_role("button", name="Water gegeven", exact=True).first.click()
    expect(page.get_by_text(re.compile("Laatst water")).first).to_be_visible()

    page.goto("/thuis/recepten")
    page.get_by_role("button", name="Recept toevoegen", exact=True).first.click()
    page.get_by_label("Naam", exact=True).fill("Pannenkoeken")
    page.get_by_label("Porties", exact=True).fill("4")
    page.get_by_label("Ingrediënten (één per regel)", exact=True).fill(
        "500 g bloem\n1 l melk\n3 eieren"
    )
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("heading", name="Pannenkoeken", exact=True)).to_be_visible()
    page.get_by_role("button", name="Op de boodschappenlijst", exact=True).click()
    page.get_by_role("tab", name="Boodschappenlijst").or_(
        page.get_by_role("link", name="Boodschappenlijst")
    ).first.click()
    expect(page.get_by_text(re.compile("bloem")).first).to_be_visible()


def test_snelheidstest(browsers, server: Server, user_factory) -> None:
    an = user_factory(name="An Netwerk")
    page = browsers.context_as(an).new_page()
    page.goto("/")
    menu_link(page, "Netwerk").click()  # Jonas 7-12: één pagina Netwerk
    expect(page.get_by_role("heading", name="Snelheidstest", exact=True)).to_be_visible()
    page.get_by_role("button", name="Start de test", exact=True).click()
    expect(page.locator(".toast-message", has_text="Meting bewaard")).to_be_visible(timeout=60_000)
    expect(page.get_by_role("table")).to_be_visible()
    expect(page.get_by_role("heading", name="Site-check", exact=True)).to_be_visible()
