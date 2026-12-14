"""Jonas 8-12: "video mag terug opgesplitst worden in films en series". Media → Films en Media →
Series zijn de start van media voor één soort (/media/films, /media/series), met bovenaan de
tabbladen Alles, Films en Series (en Video's als je een bibliotheek met eigen video's hebt)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import menu_link


@pytest.mark.media
def test_films_en_series_als_eigen_pagina(media, media_browsers):
    owner = media.user()
    folder = media.folder(owner, "Mijn films")
    media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "movies"}, expect=201,
    )  # fmt: skip

    page = media_browsers.context_as(owner).new_page()
    page.goto("/vandaag")
    menu_link(page, "Films").click()
    expect(page).to_have_url(re.compile(r"/media/films$"))
    expect(page.get_by_role("heading", name="Films", level=1)).to_be_visible()
    kinds = page.get_by_role("navigation", name="Soort media")
    expect(kinds.get_by_role("link")).to_have_text(["Alles", "Films", "Series"])
    expect(kinds.get_by_role("link", name="Films")).to_have_attribute("aria-current", "page")
    libraries = page.locator(".media-libraries")
    expect(libraries.get_by_role("link", name=re.compile(r"^Mijn films"))).to_be_visible()

    # Series: geen bibliotheek met series, dus de uitleg (en de film staat er niet)
    kinds.get_by_role("link", name="Series").click()
    expect(page).to_have_url(re.compile(r"/media/series$"))
    expect(page.get_by_role("heading", name="Series", level=1)).to_be_visible()
    expect(page.get_by_text("Nog geen bibliotheek voor Series")).to_be_visible()
    expect(libraries).to_have_count(0)

    # Alles: de start zoals vroeger, met alle bibliotheken
    kinds.get_by_role("link", name="Alles").click()
    expect(page).to_have_url(re.compile(r"/media$"))
    expect(page.get_by_role("heading", name="Media", level=1)).to_be_visible()
    expect(libraries.get_by_role("link", name=re.compile(r"^Mijn films"))).to_be_visible()
