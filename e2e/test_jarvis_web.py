"""Jarvis in de browser (plugin jarvis, docs/jarvis.md): het tabblad Jarvis, handsfree luisteren
met een nep-microfoon (een WAV-bestand dat Chromium afspeelt als microfoon), het wekwoord in de
tekst van een nep-spraakdienst, de vraag naar de assistent (nep-Ollama) en het antwoord dat
voorgelezen wordt (nep-Piper). De API-tests staan in api/tests/test_jarvis.py."""

from __future__ import annotations

import json
import math
import os
import struct
import threading
import wave
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

from conftest import Server, chromium_path, menu_link

pytestmark = pytest.mark.p6
TOKEN = "e2e-spraak"


def _speechy_wav(path: Path) -> None:
    """1 s stil, 1,2 s "spraak" (een toon die op en neer gaat), 4 s stil: Chromium speelt het in
    een lus af als microfoon."""
    rate = 48_000
    frames = bytearray()
    for i in range(int(6.2 * rate)):
        t = i / rate
        amp = 0.35 * (0.6 + 0.4 * math.sin(2 * math.pi * 4 * t)) if 1.0 <= t < 2.2 else 0.0005
        frames += struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * 180 * t)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def _silent_wav(seconds: float = 0.3) -> bytes:
    n = int(16_000 * seconds) * 2
    head = b"RIFF" + struct.pack("<I", 36 + n) + b"WAVE"
    head += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16_000, 32_000, 2, 16)
    return head + b"data" + struct.pack("<I", n) + b"\0" * n


class Fakes:
    def __init__(self) -> None:
        self.stt: list[str] = []
        self.tts: list[str] = []
        self.chats: list[dict] = []
        # Wat de "microfoon" zegt: eerst het wekwoord met een vraag, daarna niets meer
        self.heard = ["Hé Jarvis, hoe laat is het?"]


def _serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture
def fakes() -> Iterator[tuple[Fakes, str, str]]:
    f = Fakes()

    class Base(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def send(self, code: int, data: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    class Spraak(Base):
        def do_GET(self) -> None:
            self.send(200, json.dumps({"stt": True, "tts": True, "model": "nep"}).encode())

        def do_POST(self) -> None:
            raw = self.body()
            if self.path.startswith("/stt"):
                f.stt.append(self.path)
                text = f.heard.pop(0) if f.heard else ""
                return self.send(200, json.dumps({"text": text, "language": "nl"}).encode())
            f.tts.append(json.loads(raw)["text"])
            return self.send(200, _silent_wav(), "audio/wav")

    class Ollama(Base):
        model = {"name": "qwen3:8b", "model": "qwen3:8b", "expires_at": "2318-01-01T00:00:00Z"}

        def do_GET(self) -> None:
            if self.path == "/api/ps":
                return self.send(200, json.dumps({"models": [self.model]}).encode())
            return self.send(200, json.dumps({"models": [self.model]}).encode())

        def do_POST(self) -> None:
            body = json.loads(self.body() or b"{}")
            if self.path == "/api/show":
                return self.send(200, json.dumps({"capabilities": ["completion", "tools"]}).encode())
            if self.path == "/api/chat":
                f.chats.append(body)
                lines = [
                    {"message": {"content": "Het is tien uur. "}},
                    {"message": {"content": "Fijne avond nog!"}},
                    {"done": True},
                ]
                data = b"".join((json.dumps(x) + "\n").encode() for x in lines)
                return self.send(200, data, "application/x-ndjson")
            return self.send(404, b"{}")

    s1, spraak_url = _serve(Spraak)
    s2, ollama_url = _serve(Ollama)
    try:
        yield f, spraak_url, ollama_url
    finally:
        s1.shutdown()
        s2.shutdown()


@pytest.fixture
def browser(pw: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """Chromium met een nep-microfoon die een WAV-bestand afspeelt, zonder vraag om toestemming."""
    from playwright.sync_api import expect as e

    e.set_options(timeout=20_000)
    wav = tmp_path_factory.mktemp("jarvis") / "spraak.wav"
    _speechy_wav(wav)
    b = pw.chromium.launch(
        executable_path=chromium_path(),
        args=[
            "--no-proxy-server",
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}",
            "--autoplay-policy=no-user-gesture-required",
        ],
        headless=os.environ.get("E2E_HEADED") != "1",
    )
    try:
        yield b
    finally:
        b.close()


def test_jarvis_handsfree(admin: Any, server: Server, browsers: Any, fakes: Any) -> None:
    f, spraak_url, ollama_url = fakes
    server.call(admin, "POST", "/api/v1/admin/plugins/assistent/enable", expect=200)
    server.call(
        admin, "PUT", "/api/v1/admin/plugins/assistent/options",
        json={"values": {"url": ollama_url}}, expect=200,
    )  # fmt: skip
    server.call(admin, "POST", "/api/v1/admin/plugins/jarvis/enable", expect=200)
    server.call(
        admin, "PUT", "/api/v1/admin/plugins/jarvis/options",
        json={"values": {"url": spraak_url, "token": TOKEN}}, expect=200,
    )  # fmt: skip
    try:
        page = browsers.context_as(admin, permissions=["microphone"]).new_page()
        page.goto("/")
        # Een eigen hoofdtabblad Jarvis (Jonas 13-12)
        menu_link(page, "Jarvis").click()
        expect(page).to_have_url(f"{server.url}/jarvis")
        expect(page.get_by_role("status").filter(has_text="Luistert niet")).to_be_visible()
        expect(page.get_by_text("Spraakdienst: klaar (nep)")).to_be_visible()

        # Handsfree aan: Jarvis hoort zijn naam met de vraag in één adem, de assistent antwoordt
        page.get_by_label('Luisteren naar "Jarvis"').check()
        expect(page.get_by_role("button", name="Jarvis luistert (klik om te stoppen)")).to_be_visible()
        expect(page.locator(".jarvis-heard")).to_contain_text("hoe laat is het?", timeout=30_000)
        expect(page.locator(".jarvis-answer")).to_contain_text("Het is tien uur. Fijne avond nog!")
        # Voorgelezen, zin per zin
        for _ in range(50):
            if len(f.tts) >= 2:
                break
            page.wait_for_timeout(200)
        assert f.tts[:2] == ["Het is tien uur.", "Fijne avond nog!"], f.tts
        assert any("prompt=Jarvis" in p for p in f.stt)  # een stukje voor het wekwoord
        system = f.chats[-1]["messages"][0]["content"]
        assert "Spraak: je heet Jarvis" in system and "Nederlands" in system
        assert f.chats[-1]["messages"][-1]["content"] == "hoe laat is het?"
        # Het gesprek staat ook in het paneel van de assistent
        page.get_by_role("button", name="Gesprek in het paneel").click()
        panel = page.locator("#assistent-paneel")
        expect(panel).to_contain_text("hoe laat is het?")
        expect(panel).to_contain_text("Fijne avond nog!")

        # Uit: de microfoon stopt
        page.get_by_label('Luisteren naar "Jarvis"').uncheck()
        expect(page.get_by_role("button", name="Jarvis laten luisteren")).to_be_visible()
    finally:
        server.call(admin, "POST", "/api/v1/admin/plugins/jarvis/disable")
        server.call(admin, "POST", "/api/v1/admin/plugins/assistent/disable")
