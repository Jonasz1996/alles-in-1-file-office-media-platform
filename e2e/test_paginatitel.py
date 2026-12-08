"""Testronde 8/12, bug 4: de titel van het tabblad liep achter bij navigeren binnen de app (URL
/sport, tabblad nog "VaultX"). De schil zette hem pas als de nieuwe pagina er stond, dus een
trage pagina liet de vorige titel staan. Nu meteen bij het andere pad: de titel van de route als
het woordenboek er al is, anders eerst "Laden…". De test houdt de chunks van de nieuwe pagina
tegen (route zonder antwoord) en kijkt naar de titel vóór de pagina er is."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import expect

GO = "path => { history.pushState(null, '', path); dispatchEvent(new PopStateEvent('popstate')); }"


def test_titel_meteen_bij_navigeren(admin: Any, browsers: Any) -> None:
    page = browsers.context_as(admin).new_page()
    page.goto("/tools")
    expect(page).to_have_title(re.compile(r"^Tools · "), timeout=15_000)
    held: list[Any] = []
    hold = {"on": True}

    def assets(route: Any) -> None:
        if hold["on"]:
            held.append(route)
        else:
            route.continue_()

    page.route("**/assets/**", assets)

    # Studio: hetzelfde woordenboek als Tools (al geladen), het chunk nog niet
    page.evaluate(GO, "/studio")
    expect(page).to_have_title(re.compile(r"^Studio · "), timeout=2_000)
    assert held, "het chunk van Studio werd niet tegengehouden"

    # Account: woordenboek en chunk nog niet geladen: meteen niet meer "Studio", eerst "Laden…"
    page.evaluate(GO, "/account")
    expect(page).to_have_title(re.compile(r"^Laden… · "), timeout=2_000)

    hold["on"] = False
    for route in held:
        route.continue_()
    expect(page).to_have_title(re.compile(r"^Account · "), timeout=15_000)
    expect(page.locator("main h1")).to_have_text("Account", timeout=15_000)
