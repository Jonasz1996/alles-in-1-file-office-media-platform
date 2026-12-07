"""Budget in de browser (plugin budget): een budget maken, een rekening met beginsaldo, een
uitgave met categorie, een envelop vullen (Te budgetteren zakt, het saldo klopt) en de
rapporten. De API-tests staan in api/tests/test_budget.py."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6


def test_budget_rekening_uitgave_en_envelop(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Budget")
    page = browsers.context_as(ann).new_page()
    page.goto("/")
    menu_link(page, "Budget").click()
    expect(page.get_by_role("heading", name="Nog geen budget", exact=True)).to_be_visible()
    page.get_by_role("button", name="Nieuw budget", exact=True).last.click()
    page.get_by_role("button", name="Maken", exact=True).click()

    page.get_by_role("link", name="Rekeningen", exact=True).click()
    page.get_by_role("button", name="Rekening toevoegen", exact=True).click()
    page.get_by_label("Naam", exact=True).fill("Zicht")
    page.get_by_label("Beginsaldo", exact=True).fill("1000")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("heading", name="Zicht", exact=True)).to_be_visible()

    page.get_by_role("button", name="Transactie toevoegen", exact=True).click()
    page.get_by_label("Bedrag", exact=True).fill("45,20")
    page.get_by_label("Begunstigde", exact=True).fill("Delhaize")
    page.get_by_label("Categorie", exact=True).select_option(label="Boodschappen")
    page.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("button", name="Delhaize", exact=True)).to_be_visible()

    page.get_by_role("link", name="Maand", exact=True).click()
    status = page.get_by_role("status").filter(has_text="Te budgetteren")
    expect(status).to_contain_text(re.compile(r"1\.000,00"))
    cell = page.get_by_label("Gebudgetteerd: Boodschappen", exact=True)
    cell.fill("200")
    cell.press("Enter")
    expect(status).to_contain_text(re.compile(r"800,00"))
    row = page.get_by_role("row").filter(has=page.get_by_role("button", name="Boodschappen"))
    expect(row).to_contain_text(re.compile(r"154,80"))

    page.get_by_role("link", name="Rapporten", exact=True).click()
    expect(page.get_by_role("heading", name="Vermogen", exact=True)).to_be_visible()
    expect(page.get_by_role("img", name="Inkomsten en uitgaven")).to_be_visible()
