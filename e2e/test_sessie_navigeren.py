"""Testronde 8/12, bug 1: de sessie viel weg bij snel navigeren. Een navigatie breekt
/auth/refresh af terwijl de server het nieuwe token al bewaarde; de browser houdt dan het oude
cookie, en de volgende pagina biedt dat opnieuw aan. Vroeger gold dat na 5 s als hergebruik en
trok de server de hele login in. De test bootst het verloren antwoord na: het verzoek gaat echt
naar de server met het cookie van de browser, maar de browser krijgt het antwoord nooit
(route.abort): zijn cookie blijft het oude. (route.fetch kan dat niet: dat zet het nieuwe cookie
toch in de context.)"""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import expect

MENU = "nav#hoofdmenu, button[aria-controls='hoofdmenu']"


def test_verloren_refresh_bij_navigeren_houdt_de_sessie(admin: Any, browsers: Any) -> None:
    context = browsers.context_as(admin)
    page = context.new_page()
    lose = {"next": False}
    dropped: list[int] = []

    def refresh(route: Any) -> None:
        if lose["next"]:
            lose["next"] = False
            jar = {
                c["name"]: c["value"] for c in context.cookies() if c["name"] == "platform_refresh"
            }
            # De server draait het token, maar de browser krijgt het antwoord nooit
            r = httpx.post(
                f"{browsers.server.url}/api/v1/auth/refresh", cookies=jar, trust_env=False
            )
            dropped.append(r.status_code)
            route.abort()
        else:
            route.continue_()

    page.route("**/api/v1/auth/refresh", refresh)
    for n, path in enumerate(["/", "/apps", "/zoeken"], start=1):
        lose["next"] = True
        page.goto(path)
        for _ in range(200):
            if len(dropped) == n:
                break
            page.wait_for_timeout(50)
        assert dropped == [200] * n, dropped
        # Meteen naar dezelfde pagina: die biedt het vorige cookie nog eens aan, en blijft
        # ingelogd (vroeger: drie keer refresh_raced, na 5 s hergebruik en uitgelogd)
        page.goto(path)
        expect(page.locator(MENU).filter(visible=True).first).to_be_visible(timeout=15_000)
