"""Bugfixronde 8/12, punten 9, 15 en 16 (Meldingen op je telefoon en Pushmeldingen):
- 16: aanzetten in Account toont een QR-code (ntfy://-link) en een knop Testmelding; de
  ingebouwde server staat dan vanzelf in Pushmeldingen, met de testmelding;
- 15: per topic een minimumprioriteit;
- 9: een lange tekst zonder spaties blijft in het kaartje (ook op een telefoon).
Een kleine nagebootste ntfy-server (http.server) levert dat lange bericht."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from playwright.sync_api import expect

LONG = "https://voorbeeld.be/" + "heel-lang-pad-zonder-spaties-" * 12


class _Ntfy(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server
        if self.path.startswith("/v1/health"):
            body = b'{"healthy":true}'
        elif self.path.startswith("/e2e-lang/json"):
            msg = {"id": "lang1", "time": 1765000000, "event": "message", "topic": "e2e-lang",
                   "title": "Monitoring", "message": LONG, "priority": 4}  # fmt: skip
            body = (json.dumps(msg) + "\n").encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


def _no_horizontal_scroll(page: Any) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    card = page.locator(".ntfyc-messages li", has_text="heel-lang-pad").first
    box, list_box = card.bounding_box(), page.locator(".ntfyc-list").bounding_box()
    assert box and list_box and box["x"] + box["width"] <= list_box["x"] + list_box["width"] + 1


def test_meldingen_op_je_telefoon_en_pushmeldingen(admin: Any, server: Any, browsers: Any) -> None:
    fake = ThreadingHTTPServer(("127.0.0.1", 0), _Ntfy)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{fake.server_address[1]}"
    try:
        page = browsers.context_as(admin, viewport={"width": 1280, "height": 900}).new_page()
        page.goto("/account")
        block = page.locator(
            "section", has=page.get_by_role("heading", name="Meldingen op je telefoon")
        )
        block.get_by_role("button", name="Aanzetten").click()
        expect(
            block.get_by_role("img", name="QR-code om dit onderwerp te volgen in de ntfy-app")
        ).to_be_visible()
        link = block.get_by_role("link", name="Op deze telefoon openen")
        assert (link.get_attribute("href") or "").startswith("ntfy://")
        origin = page.evaluate("window.location.origin")
        expect(block.get_by_label("Server")).to_have_value(origin)
        block.get_by_role("button", name="Testmelding sturen").click()
        expect(page.locator(".toast-message", has_text="Testmelding verstuurd")).to_be_visible()

        # Pushmeldingen: de ingebouwde server staat er vanzelf, met de testmelding
        page.goto("/pushmeldingen")
        page.get_by_role("button", name="Vernieuwen").click()
        expect(page.get_by_text("Testmelding: je meldingen komen aan").first).to_be_visible()
        expect(page.get_by_text("(ingebouwd)")).to_be_visible()

        # Een eigen server met een topic dat een lange regel zonder spaties stuurt
        page.get_by_role("button", name="Server toevoegen").click()
        page.get_by_label("Adres van de server").fill(url)
        page.get_by_label("Naam (optioneel)").fill("Monitoring")
        page.get_by_role("button", name="Opslaan").click()
        page.get_by_role("button", name="Topic volgen").click()
        page.get_by_label("Server").select_option(label="Monitoring")
        page.get_by_label("Topic", exact=True).fill("e2e-lang")
        page.locator("form").get_by_role("button", name="Topic volgen").click()
        expect(page.get_by_text("heel-lang-pad").first).to_be_visible()
        _no_horizontal_scroll(page)

        # Minimumprioriteit per topic (punt 15)
        page.get_by_role("navigation", name="Topics").get_by_role("button", name="e2e-lang").click()
        page.get_by_label("Minimale prioriteit").select_option("5")
        page.reload()
        page.get_by_role("navigation", name="Topics").get_by_role("button", name="e2e-lang").click()
        expect(page.get_by_label("Minimale prioriteit")).to_have_value("5")
        expect(page.locator(".ntfyc-messages li.below")).to_have_count(1)

        # Op een telefoon blijft de lange regel ook in het kaartje
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        expect(page.get_by_text("heel-lang-pad").first).to_be_visible()
        _no_horizontal_scroll(page)
    finally:
        fake.shutdown()
        # De sessieserver is gedeeld: alles terug zoals het was
        server.call(admin, "DELETE", "/api/v1/ntfy", expect=204)
        state = server.call(admin, "GET", "/api/v1/ntfy-client", expect=200).json()
        for s in state["servers"]:
            server.call(admin, "DELETE", f"/api/v1/ntfy-client/servers/{s['id']}", expect=204)
