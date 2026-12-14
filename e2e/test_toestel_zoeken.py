"""Toestel zoeken in de browser (plugin toestel-zoeken, docs/toestel-zoeken.md): een nagemaakt
toestel (zoals de Android-app: aanmelden met de login, dan met zijn eigen sleutel plekken melden
en opdrachten ophalen) en de pagina: via het menu erheen, het toestel met zijn plek en batterij,
laten rinkelen (live: "rinkelt nu", dan stoppen), rinkelen met een bericht, nu zoeken, de route van
24 uur, hernoemen en verwijderen. De API-tests staan in api/tests/test_toestel_zoeken.py."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from playwright.sync_api import expect

from conftest import menu_link

API = "/api/v1/toestel-zoeken"


def toast(page, text):
    """Een melding (niet de kopie voor schermlezers)."""
    return page.get_by_role("region", name="Meldingen").get_by_text(text)


class Phone:
    """Een toestel zoals de Android-app het doet, met zijn eigen sleutel."""

    def __init__(self, server, account) -> None:
        self.server = server
        r = server.call(
            account,
            "POST",
            f"{API}/devices",
            json={
                "install_id": "e2e-installatie-1",
                "name": "Pixel van Ines",
                "model": "Google Pixel 8",
                "os": "Android 15",
                "app_version": "0.4.0",
            },
            expect=200,
        )
        self.token = r.json()["token"]

    def call(self, method: str, path: str, **kw):
        return self.server.request(method, f"{API}/device{path}", token=self.token, **kw)

    def report(self, lat: float, lon: float, minutes_ago: float = 0, **extra) -> list[dict]:
        at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
        body = {"lat": lat, "lon": lon, "accuracy": 18, "at": at.isoformat(), **extra}
        return self.call("POST", "/report", json=body, expect=200).json()["commands"]

    def take(self) -> list[dict]:
        return self.call("GET", "/commands", expect=200).json()["commands"]

    def ack(self, command_id: str, status: str) -> None:
        self.call("POST", f"/commands/{command_id}", json={"status": status}, expect=204)


def test_toestel_zoeken(context_as, server, admin, user_factory, tmp_path):
    shots = Path(tmp_path)
    # Een raster in plaats van tegels: de test praat niet met OpenStreetMap
    server.call(
        admin,
        "PUT",
        "/api/v1/admin/plugins/toestel-zoeken/options",
        json={"values": {"tiles_url": ""}},
        expect=200,
    )
    try:
        ines = user_factory(name="Ines")
        page = context_as(ines).new_page()
        page.goto("/")
        menu_link(page, "Toestel zoeken").click()
        expect(page).to_have_url(re.compile(r"/toestel-zoeken$"))
        expect(page.get_by_text("Nog geen toestel")).to_be_visible()

        phone = Phone(server, ines)
        phone.report(51.0543, 3.7174, minutes_ago=50, battery=80, network="wifi", interval_min=15)
        phone.report(51.0500, 3.7300, minutes_ago=30, battery=72, network="wifi", interval_min=15)
        phone.report(51.0466, 3.7270, minutes_ago=3, battery=64, network="mobile", interval_min=15)
        # Live: de pagina laadt zelf opnieuw
        devices = page.get_by_role("list", name="Toestellen")
        expect(devices.get_by_role("button", name=re.compile("Pixel van Ines"))).to_be_visible()
        expect(page.get_by_role("heading", name="Pixel van Ines")).to_be_visible()
        expect(devices).to_contain_text("Batterij 64 %")
        expect(devices).to_contain_text("Bereikbaar bij de volgende ronde")
        expect(page.get_by_text("tot op 18 m")).to_be_visible()
        expect(page.get_by_role("img", name="Kaart met de plek van Pixel van Ines")).to_be_visible()
        expect(page.locator(".tz-here")).to_have_count(1)
        expect(page.locator(".tz-facts")).to_contain_text("Google Pixel 8")
        expect(page.locator(".tz-facts")).to_contain_text("mobiel")
        expect(page.get_by_role("link", name="Openen in OpenStreetMap")).to_have_attribute(
            "href", re.compile(r"openstreetmap\.org/\?mlat=51\.046600&mlon=3\.727000")
        )

        # Laten rinkelen: het toestel haalt de opdracht op, rinkelt, en de pagina ziet het live
        page.get_by_role("button", name="Laten rinkelen").click()
        expect(toast(page, "Opdracht verstuurd")).to_be_visible()
        expect(page.locator(".tz-status")).to_contain_text("Laten rinkelen: verstuurd, wacht op het toestel")
        got = phone.take()
        assert [c["kind"] for c in got] == ["ring"] and got[0]["message"] == ""
        phone.ack(got[0]["id"], "busy")
        expect(page.locator(".tz-status")).to_contain_text("Laten rinkelen: rinkelt nu")
        page.screenshot(path=str(shots / "toestel-rinkelt.png"), full_page=True)

        # Stoppen (de hoofdknop wisselt zolang het rinkelt)
        page.get_by_role("button", name="Stoppen met rinkelen").click()
        expect(page.locator(".tz-status")).to_contain_text("Stoppen: verstuurd")
        stop = phone.take()
        assert [c["kind"] for c in stop] == ["stop"]
        phone.ack(got[0]["id"], "done")
        phone.ack(stop[0]["id"], "done")
        expect(page.locator(".tz-status")).to_contain_text("Stoppen: klaar")
        expect(page.get_by_role("button", name="Laten rinkelen")).to_be_visible()

        # Rinkelen met een bericht
        page.get_by_role("button", name="Bericht tonen…").click()
        dialog = page.get_by_role("dialog", name="Rinkelen met een bericht")
        dialog.get_by_role("textbox").fill("Gevonden? Bel 0471 12 34 56")
        dialog.get_by_role("button", name="Laten rinkelen").click()
        expect(page.locator(".tz-status")).to_contain_text("Laten rinkelen: verstuurd")
        got = phone.take()
        assert got[0]["kind"] == "ring" and got[0]["message"] == "Gevonden? Bel 0471 12 34 56"
        phone.ack(got[0]["id"], "done")

        # Nu zoeken: het toestel meldt meteen een nieuwe plek
        page.get_by_role("button", name="Nu zoeken").click()
        expect(page.locator(".tz-status")).to_contain_text("Nu zoeken: verstuurd")
        got = phone.take()
        assert [c["kind"] for c in got] == ["locate"]
        phone.report(51.0450, 3.7260, reason="locate", battery=63, network="mobile", interval_min=15)
        phone.ack(got[0]["id"], "done")
        expect(page.locator(".tz-status")).to_contain_text("Nu zoeken: klaar")
        expect(devices).to_contain_text("Batterij 63 %")

        # De route van de laatste 24 uur
        page.get_by_label("Route").select_option(label="Laatste 24 uur")
        expect(page.get_by_text("4 plekken")).to_be_visible()
        expect(page.locator(".tz-trail")).to_have_count(1)
        expect(page.locator(".tz-trail-dot")).to_have_count(4)
        page.screenshot(path=str(shots / "toestel-route.png"), full_page=True)

        # Hernoemen
        page.get_by_role("button", name="Meer voor Pixel van Ines").click()
        page.get_by_role("menuitem", name="Naam wijzigen…").click()
        dialog = page.get_by_role("dialog", name="Naam van het toestel")
        dialog.get_by_role("textbox").fill("Werkgsm")
        dialog.get_by_role("button", name="Opslaan").click()
        expect(page.get_by_role("heading", name="Werkgsm")).to_be_visible()

        # Verwijderen: daarna kan het toestel niets meer melden
        page.get_by_role("button", name="Meer voor Werkgsm").click()
        page.get_by_role("menuitem", name="Verwijderen…").click()
        page.get_by_role("dialog", name="Werkgsm verwijderen?").get_by_role(
            "button", name="Verwijderen"
        ).click()
        expect(toast(page, "Toestel verwijderd")).to_be_visible()
        expect(page.get_by_text("Nog geen toestel")).to_be_visible()
        assert phone.call("GET", "/commands").status_code == 401
    finally:
        server.call(
            admin,
            "PUT",
            "/api/v1/admin/plugins/toestel-zoeken/options",
            json={"values": {}},
            expect=200,
        )
