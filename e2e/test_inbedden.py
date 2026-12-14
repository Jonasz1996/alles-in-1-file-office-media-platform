"""Bugfixronde 8/12, punt 18: Home Assistant (en een eigen homepage) ingebed in media, als
plugin. Twee nagebootste sites op een andere poort (= een andere origin):
- de plugin aan met het adres van de eerste: Thuis → Home Assistant toont die site in een
  iframe (de CSP van de web-app laat precies die origin toe), met "In eigen venster openen";
- het adres wijzigen terwijl de web-app open staat: het geladen document heeft nog de oude CSP,
  de browser blokkeert het nieuwe frame, en de pagina herlaadt één keer en toont het dan wel.
Het platform logt nergens in: dat gebeurt in de ingebedde site zelf."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import expect

from conftest import menu_link

HELPER = Path(__file__).resolve().parents[1] / "infra" / "home-assistant" / "platform-popup.js"


def _site(title: str) -> ThreadingHTTPServer:
    body = f"<!doctype html><title>{title}</title><h1>{title}</h1>".encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    site = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    return site


def _set_url(server: Any, admin: Any, url: str) -> None:
    server.call(
        admin,
        "PUT",
        "/api/v1/admin/plugins/home-assistant/options",
        json={"values": {"url": url}},
        expect=200,
    )


def test_home_assistant_ingebed(admin: Any, server: Any, browsers: Any) -> None:
    first, second = _site("Nep Home Assistant"), _site("Tweede Home Assistant")
    a = f"http://127.0.0.1:{first.server_address[1]}"
    b = f"http://127.0.0.1:{second.server_address[1]}"
    server.call(admin, "POST", "/api/v1/admin/plugins/home-assistant/enable", expect=200)
    _set_url(server, admin, f"{a}/lovelace/0")
    try:
        context = browsers.context_as(admin, viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.goto("/vandaag")
        menu_link(page, "Home Assistant").click()
        expect(page).to_have_url(f"{server.url}/home-assistant")
        expect(page.get_by_role("heading", name="Home Assistant", level=1)).to_be_visible()
        frame = page.frame_locator("iframe.embed-frame")
        expect(frame.get_by_role("heading", name="Nep Home Assistant")).to_be_visible()
        own = page.get_by_role("link", name="In eigen venster openen")
        expect(own).to_have_attribute("href", f"{a}/lovelace/0")
        expect(own).to_have_attribute("target", "_blank")
        assert browsers.guard(context).take() == []

        # Een ander adres terwijl de app open staat: de oude CSP blokkeert het, één keer herladen
        _set_url(server, admin, f"{b}/")
        menu_link(page, "Bestanden").click()
        expect(page).to_have_url(f"{server.url}/")
        menu_link(page, "Home Assistant").click()
        frame = page.frame_locator("iframe.embed-frame")
        expect(frame.get_by_role("heading", name="Tweede Home Assistant")).to_be_visible()
        expect(page.get_by_role("alert")).to_have_count(0)
        seen = browsers.guard(context).take()
        assert seen and all(f"frame-src geblokkeerd: {b}" in line for line in seen), seen
    finally:
        # De sessieserver is gedeeld: alles terug zoals het was
        _set_url(server, admin, "")
        server.call(admin, "POST", "/api/v1/admin/plugins/home-assistant/disable")
        first.shutdown()
        second.shutdown()


class _Ha(BaseHTTPRequestHandler):
    """Een nagebootste Home Assistant: "ingelogd" als de frontend hassTokens bewaarde (zoals de
    echte), anders een inlogscherm met een knop. Met of zonder de helper van media
    (infra/home-assistant/platform-popup.js, als extra module van de frontend)."""

    helper = True

    def do_GET(self) -> None:  # noqa: N802 - http.server
        headers: dict[str, str] = {}
        if self.path == "/platform-popup.js":
            body, kind = HELPER.read_bytes(), "text/javascript"
        elif self.path == "/sso":
            # Zoals een SSO-site die het venster afschermt van wie het opende
            headers["Cross-Origin-Opener-Policy"] = "same-origin"
            body = (
                b"<!doctype html><title>SSO</title><h1>SSO</h1><button id=b>Log in</button><script>"
                b"document.getElementById('b').onclick=()=>{localStorage.setItem('hassTokens','{}');"
                b"location.href='/?auth_callback=1'};</script>"
            )
            kind = "text/html; charset=utf-8"
        else:
            script = '<script src="/platform-popup.js"></script>' if _Ha.helper else ""
            body = (
                "<!doctype html><title>Nep HA</title><h1 id=kop></h1>"
                "<button id=login hidden>Log in</button><button id=sso hidden>SSO</button>"
                + script
                + "<script>"
                "const ok=Boolean(localStorage.getItem('hassTokens'));"
                "document.getElementById('kop').textContent=ok?'Ingelogd':'Inlogscherm';"
                "const b=document.getElementById('login');b.hidden=ok;"
                "const s=document.getElementById('sso');s.hidden=ok;"
                "s.onclick=()=>{location.href='/sso'};"
                "b.onclick=()=>{localStorage.setItem('hassTokens','{}');"
                "location.href='/?auth_callback=1'};</script>"
            ).encode()
            kind = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


def _log_out(page: Any, url: str) -> None:
    """Uitloggen in het kader en het opnieuw laden: weer het inlogscherm."""
    inner = next(f for f in page.frames if f.url.startswith(url))
    inner.evaluate("localStorage.removeItem('hassTokens')")
    page.get_by_role("button", name="Herladen").click()
    expect(
        page.frame_locator("iframe.embed-frame").get_by_role("heading", name="Inlogscherm")
    ).to_be_visible()


def test_home_assistant_inloggen_in_een_venster(admin: Any, server: Any, browsers: Any) -> None:
    """Jonas 8-12: Authentik weigert ingebed te worden, dus de SSO-knop van Home Assistant werkt
    niet in het kader. Inloggen opent een venster; venster en kader delen de login (zelfde site).
    Met de helper sluit het venster vanzelf, zonder sluit je het zelf; daarna herlaadt het kader."""
    ha = ThreadingHTTPServer(("127.0.0.1", 0), _Ha)
    threading.Thread(target=ha.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{ha.server_address[1]}/"
    _Ha.helper = True
    server.call(admin, "POST", "/api/v1/admin/plugins/home-assistant/enable", expect=200)
    _set_url(server, admin, url)
    try:
        context = browsers.context_as(admin, viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.goto("/home-assistant")
        frame = page.frame_locator("iframe.embed-frame")
        expect(frame.get_by_role("heading", name="Inlogscherm")).to_be_visible()
        login = page.get_by_role("button", name="Inloggen", exact=True)

        # Met de helper: inloggen in het venster, het sluit vanzelf en het kader is ingelogd
        with page.expect_popup() as opened:
            login.click()
        popup = opened.value
        assert popup.evaluate("window.name") == "platform-ha-login"
        expect(page.get_by_role("status").filter(has_text="Log in in het venster")).to_be_visible()
        with popup.expect_event("close"):
            popup.get_by_role("button", name="Log in").click()
        expect(frame.get_by_role("heading", name="Ingelogd")).to_be_visible()
        expect(page.get_by_text("Log in in het venster")).to_have_count(0)

        # Zonder helper: het venster blijft open tot je het sluit; dan herlaadt het kader
        _Ha.helper = False
        _log_out(page, url)
        with page.expect_popup() as opened:
            login.click()
        popup = opened.value
        popup.get_by_role("button", name="Log in").click()
        expect(popup.get_by_role("heading", name="Ingelogd")).to_be_visible()
        expect(frame.get_by_role("heading", name="Inlogscherm")).to_be_visible()
        popup.close()
        expect(frame.get_by_role("heading", name="Ingelogd")).to_be_visible()
        expect(page.get_by_text("Log in in het venster")).to_have_count(0)

        # De SSO-login loopt via een site met Cross-Origin-Opener-Policy: media ziet het venster dan
        # niet meer (window.closed). Het kader herlaadt toch zodra je terugkomt naar media.
        _log_out(page, url)
        with page.expect_popup() as opened:
            login.click()
        popup = opened.value
        popup.get_by_role("button", name="SSO").click()
        expect(popup.get_by_role("heading", name="SSO")).to_be_visible()
        expect(page.get_by_text("Log in in het venster")).to_have_count(0)
        popup.get_by_role("button", name="Log in").click()
        expect(popup.get_by_role("heading", name="Ingelogd")).to_be_visible()
        expect(frame.get_by_role("heading", name="Inlogscherm")).to_be_visible()
        popup.close()
        page.evaluate("window.dispatchEvent(new Event('focus'))")  # terug naar media
        expect(frame.get_by_role("heading", name="Ingelogd")).to_be_visible()
        assert browsers.guard(context).take() == []
    finally:
        _set_url(server, admin, "")
        server.call(admin, "POST", "/api/v1/admin/plugins/home-assistant/disable")
        ha.shutdown()
