"""Jonas 8-12: Moonlight Web ingebed in de tab Gaming (plugin gaming, docs/gaming.md). Een
nagebootste Moonlight Web op een andere poort (een andere origin, dezelfde site) met de echte
aanvulling van het platform (infra/gaming/platform/platform.js) en de stukken van Moonlight Web
3.0.2 die ertoe doen:
- een spel opent met window.open("/stream.html?…", "_blank") (de aanvulling houdt het in het kader);
- in volledig scherm vraagt de stream de ouder om het toetsenbord vast te zetten
  (REQUEST_KEYBOARD_LOCK), want dat kan alleen het bovenste venster;
- Afsluiten probeert window.close() en gaat anders terug naar "/".
Zonder de aanvulling opent een spel in een nieuw tabblad en vraagt de pagina om de container bij
te werken. Op een andere site dan media bedt de pagina niets in (Moonlight Web bewaart zijn
login als SameSite=Strict-cookie) en blijft alleen Spelen in een eigen venster."""

from __future__ import annotations

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import expect

HELPER = Path(__file__).resolve().parents[1] / "infra" / "gaming" / "platform" / "platform.js"

# Neemt Keyboard Lock op in het bovenste venster (headless Chromium kan het niet echt)
KEYBOARD = """
if (window === window.top) {
  window.__locks = [];
  Object.defineProperty(navigator, "keyboard", {
    configurable: true,
    value: {
      lock: (keys) => {
        window.__locks.push(keys === undefined ? "alle" : keys);
        return Promise.resolve();
      },
      unlock: () => { window.__locks.push("los"); },
    },
  });
}
"""


class _Moonlight(BaseHTTPRequestHandler):
    """Moonlight Web zoals start.sh het klaarzet: <script src=platform.js> vlak voor </head>."""

    helper = True

    def do_GET(self) -> None:  # noqa: N802 - http.server
        path = self.path.split("?", 1)[0]
        script = "<script src=platform.js></script>" if _Moonlight.helper else ""
        if path == "/platform.js":
            body, kind = HELPER.read_bytes(), "text/javascript"
        elif path == "/stream.html":
            body = (
                f"<!doctype html><html><head><title>Stream</title>{script}</head><body>"
                "<h1>Stream</h1><button id=vol>Beeld</button><button id=stop>Afsluiten</button>"
                "<script>"
                "document.getElementById('vol').onclick=async()=>{"
                "await document.body.requestFullscreen({navigationUI:'hide'});"
                "window.parent.postMessage({type:'REQUEST_KEYBOARD_LOCK',requestId:'x',"
                "keys:undefined},'*')};"
                "document.getElementById('stop').onclick=()=>{window.close();"
                "setTimeout(()=>{window.closed||location.replace('/')},0)};"
                "</script></body></html>"
            ).encode()
            kind = "text/html; charset=utf-8"
        else:
            body = (
                f"<!doctype html><html><head><title>Moonlight</title>{script}</head><body>"
                "<h1>Moonlight</h1><button id=spel>Spel</button><script>"
                "document.getElementById('spel').onclick=()=>{"
                "window.open('/stream.html?'+new URLSearchParams({hostId:1,appId:2}),'_blank')};"
                "</script></body></html>"
            ).encode()
            kind = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


def _token(word: str) -> re.Pattern[str]:
    """Een woord in allow (gescheiden door ;) of sandbox (gescheiden door spaties)."""
    return re.compile(rf"(^|[ ;])\s*{re.escape(word)}(\s|;|$)")


def _set_url(server: Any, admin: Any, url: str) -> None:
    server.call(
        admin,
        "PUT",
        "/api/v1/admin/plugins/gaming/options",
        json={"values": {"url": url}},
        expect=200,
    )


def _moonlight(page: Any, url: str) -> Any:
    return next(f for f in page.frames if f.url.startswith(url))


def test_moonlight_web_ingebed(admin: Any, server: Any, browsers: Any) -> None:
    moon = ThreadingHTTPServer(("127.0.0.1", 0), _Moonlight)
    threading.Thread(target=moon.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{moon.server_address[1]}"
    _Moonlight.helper = True
    server.call(admin, "POST", "/api/v1/admin/plugins/gaming/enable", expect=200)
    _set_url(server, admin, url)
    try:
        context = browsers.context_as(admin, viewport={"width": 1280, "height": 900})
        context.add_init_script(KEYBOARD)
        page = context.new_page()
        page.goto("/gaming")
        expect(page.get_by_role("heading", name="Gaming", level=1)).to_be_visible()
        iframe = page.locator("iframe.gaming-frame")
        for feature in ("fullscreen", "pointer-lock", "keyboard-map", "gamepad", "autoplay"):
            expect(iframe).to_have_attribute("allow", _token(feature))
        expect(iframe).to_have_attribute("sandbox", _token("allow-pointer-lock"))
        frame = page.frame_locator("iframe.gaming-frame")
        expect(frame.get_by_role("heading", name="Moonlight")).to_be_visible()
        own = page.get_by_role("link", name="In eigen venster")
        expect(own).to_have_attribute("href", url)
        expect(own).to_have_attribute("target", "moonlight-web")

        # De standaard van de aanvulling: muis Relative, volledig scherm bij de eerste klik
        inner = _moonlight(page, url)
        settings = inner.evaluate("JSON.parse(localStorage.getItem('mlSettings'))")
        assert settings["mouseMode"] == "relative", settings
        assert settings["enterFullscreenOnStreamStart"] is True, settings
        h265 = inner.evaluate(
            "(RTCRtpReceiver.getCapabilities('video')?.codecs ?? [])"
            ".some((c) => /^video\\/(h265|hevc)$/i.test(c.mimeType))"
        )
        assert settings.get("videoCodec") == ("h265" if h265 else None), settings
        # Eén keer: wat je daarna zelf kiest, blijft
        inner.evaluate("localStorage.setItem('mlSettings', JSON.stringify({mouseMode: 'follow'}))")
        page.get_by_role("button", name="Opnieuw laden").click()
        expect(frame.get_by_role("heading", name="Moonlight")).to_be_visible()
        inner = _moonlight(page, url)
        assert inner.evaluate("JSON.parse(localStorage.getItem('mlSettings'))") == {
            "mouseMode": "follow"
        }

        # Een spel opent in hetzelfde kader, niet in een nieuw tabblad
        frame.get_by_role("button", name="Spel").click()
        expect(frame.get_by_role("heading", name="Stream")).to_be_visible()
        assert len(context.pages) == 1
        assert "/stream.html?hostId=1&appId=2" in _moonlight(page, url).url

        # Volledig scherm vanuit de stream: media zet het toetsenbord vast, en weer los
        frame.get_by_role("button", name="Beeld").click()
        page.wait_for_function("() => window.__locks.length === 1")
        assert page.evaluate("document.fullscreenElement?.tagName") == "IFRAME"
        assert page.evaluate("window.__locks") == ["alle"]
        page.evaluate("document.exitFullscreen()")
        page.wait_for_function("() => document.fullscreenElement === null")
        page.wait_for_function("() => window.__locks.at(-1) === 'los'")

        # De knop Volledig scherm van media
        page.get_by_role("button", name="Volledig scherm").click()
        page.wait_for_function("() => document.fullscreenElement?.tagName === 'IFRAME'")
        page.evaluate("document.exitFullscreen()")
        page.wait_for_function("() => document.fullscreenElement === null")

        # Afsluiten: terug naar de lijst, in het kader
        frame.get_by_role("button", name="Afsluiten").click()
        expect(frame.get_by_role("heading", name="Moonlight")).to_be_visible()
        expect(page.get_by_text("aanvulling van media ontbreekt")).to_have_count(0)
        assert browsers.guard(context).take() == []

        # Zonder de aanvulling: een spel opent in een nieuw tabblad en de pagina zegt het
        _Moonlight.helper = False
        page.get_by_role("button", name="Opnieuw laden").click()
        expect(frame.get_by_role("heading", name="Moonlight")).to_be_visible()
        expect(page.get_by_text("aanvulling van media ontbreekt")).to_be_visible()
        with page.expect_popup() as opened:
            frame.get_by_role("button", name="Spel").click()
        expect(opened.value.get_by_role("heading", name="Stream")).to_be_visible()
        opened.value.close()
        assert browsers.guard(context).take() == []

        # Een andere site dan media (localhost ≠ 127.0.0.1): niet ingebed, wel in een eigen venster
        other = f"http://localhost:{moon.server_address[1]}"
        _set_url(server, admin, other)
        page.goto("/gaming")
        expect(page.get_by_text("op een ander domein dan media")).to_be_visible()
        expect(page.locator("iframe")).to_have_count(0)
        play = page.get_by_role("link", name="Spelen")
        expect(play).to_have_attribute("href", other)
        expect(play).to_have_attribute("target", "moonlight-web")
        assert browsers.guard(context).take() == []
    finally:
        # De sessieserver is gedeeld: alles terug zoals het was
        _set_url(server, admin, "")
        server.call(admin, "POST", "/api/v1/admin/plugins/gaming/disable")
        moon.shutdown()
