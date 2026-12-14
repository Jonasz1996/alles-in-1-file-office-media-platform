"""Bugfixronde 8/12, punten 10 en 11 (camera's), met de echte camera-opnemer (infra/camera) als
apart proces en een nagebootste ffmpeg die faalt zoals bij een fout wachtwoord:
- 10: een merk kiezen zet de ONVIF-poort (Reolink 8000) en toont waar je ONVIF/RTSP aanzet, met
  voorbeeldadressen die je met één klik invult; ONVIF opvragen bij een nagebootste camera
  herkent het merk;
- 11: de opnemer zegt in gewone woorden waarom er geen beeld is, en de camera staat op de
  pagina als "Onbereikbaar sinds …"."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import expect

from conftest import free_port

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "e2e-camera-token-1234567890"


class _Onvif(BaseHTTPRequestHandler):
    """Een nagebootste Reolink met ONVIF (zonder login)."""

    port = 0

    def do_POST(self) -> None:  # noqa: N802 - http.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if "GetSystemDateAndTime" in body:
            n = datetime.now(UTC)
            inner = (
                f"<UTCDateTime><Date><Year>{n.year}</Year><Month>{n.month}</Month><Day>{n.day}</Day>"
                f"</Date><Time><Hour>{n.hour}</Hour><Minute>{n.minute}</Minute>"
                f"<Second>{n.second}</Second></Time></UTCDateTime>"
            )
        elif "GetCapabilities" in body:
            inner = f"<Media><XAddr>http://127.0.0.1:{self.port}/onvif/media</XAddr></Media>"
        elif "GetDeviceInformation" in body:
            inner = "<Manufacturer>Reolink</Manufacturer><Model>RLC-510A</Model>"
        elif "GetProfiles" in body:
            inner = "".join(
                f'<Profiles token="{t}"><Name>{t}</Name><VideoEncoderConfiguration><Encoding>H264'
                f"</Encoding><Resolution><Width>{w}</Width><Height>{h}</Height></Resolution>"
                "</VideoEncoderConfiguration></Profiles>"
                for t, w, h in (("main", 2560, 1440), ("sub", 640, 360))
            )
        elif "GetStreamUri" in body:
            which = "main" if ">main<" in body else "sub"
            inner = f"<Uri>rtsp://127.0.0.1:554/h264Preview_01_{which}</Uri>"
        else:
            inner = ""
        data = (
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
            f"<R>{inner}</R></s:Body></s:Envelope>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/soap+xml")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        pass


def _recorder(tmp: Path) -> tuple[subprocess.Popen, str]:
    fake = tmp / "ffmpeg"
    fake.write_text(
        "#!/bin/sh\n"
        "sleep 0.2\n"
        "echo '[rtsp @ 0x55d0c0ffee00] method DESCRIBE failed: 401 Unauthorized' >&2\n"
        "exit 1\n"
    )
    fake.chmod(0o755)
    port = free_port()
    env = {
        **os.environ,
        "CAMERA_TOKEN": TOKEN,
        "CAMERA_DATA": str(tmp / "data"),
        "CAMERA_PORT": str(port),
        "CAMERA_BIND": "127.0.0.1",
        "CAMERA_FFMPEG": str(fake),
        "CAMERA_DOWN_AFTER_S": "1",
    }
    proc = subprocess.Popen(  # noqa: S603 - vaste argumenten
        [sys.executable, "-u", str(ROOT / "infra" / "camera" / "opnemer.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    url = f"http://127.0.0.1:{port}"
    end = time.monotonic() + 15
    while time.monotonic() < end:
        try:
            if httpx.get(f"{url}/health", timeout=1, trust_env=False).status_code == 200:
                return proc, url
        except httpx.HTTPError:
            time.sleep(0.1)
    proc.kill()
    raise AssertionError("de opnemer startte niet: " + (proc.stdout.read() if proc.stdout else ""))


def test_camera_merk_voorbeelden_en_onbereikbaar(
    admin: Any, server: Any, browsers: Any, tmp_path: Path
) -> None:
    proc, url = _recorder(tmp_path)
    onvif = ThreadingHTTPServer(("127.0.0.1", 0), _Onvif)
    _Onvif.port = onvif.server_address[1]
    threading.Thread(target=onvif.serve_forever, daemon=True).start()
    server.call(admin, "POST", "/api/v1/admin/plugins/camera/enable", expect=200)
    values = {"recorder_url": url, "token": TOKEN}
    server.call(
        admin, "PUT", "/api/v1/admin/plugins/camera/options", json={"values": values}, expect=200
    )
    try:
        page = browsers.context_as(admin, viewport={"width": 1280, "height": 900}).new_page()
        page.goto("/camera")
        page.get_by_role("button", name="Camera's beheren").first.click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Camera toevoegen").click()
        form = dialog.locator("fieldset.camera-form").first

        # Punt 10: merk → ONVIF-poort, waar aanzetten, voorbeeldadressen met één klik
        form.get_by_label("Merk").select_option("reolink")
        expect(form.get_by_label("Poort")).to_have_value("8000")
        expect(form.get_by_text("Server Settings")).to_be_visible()
        expect(form.get_by_role("button", name="Voorbeeld invullen")).to_be_disabled()
        form.get_by_label("ONVIF-adres (IP)").fill("192.0.2.10")
        expect(form.get_by_text("rtsp://192.0.2.10:554/h264Preview_01_sub")).to_be_visible()
        form.get_by_role("button", name="Voorbeeld invullen").click()
        expect(form.get_by_label("Stream om op te nemen")).to_have_value(
            "rtsp://192.0.2.10:554/h264Preview_01_main"
        )
        expect(form.get_by_label("Stream voor beweging en live (optioneel)")).to_have_value(
            "rtsp://192.0.2.10:554/h264Preview_01_sub"
        )

        # ONVIF opvragen bij een (nagebootste) Reolink: merk herkend, adressen ingevuld
        form.get_by_label("Merk").select_option("")
        form.get_by_label("ONVIF-adres (IP)").fill("127.0.0.1")
        form.get_by_label("Poort").fill(str(_Onvif.port))
        form.get_by_role("button", name="Stream-adressen opvragen").click()
        expect(form.locator(".camera-profiles li")).to_have_count(2)
        expect(form.get_by_label("Merk")).to_have_value("reolink")
        expect(form.get_by_label("Stream om op te nemen")).to_have_value(
            "rtsp://127.0.0.1:554/h264Preview_01_main"
        )
        form.get_by_label("Gebruiker van de camera").fill("admin")
        form.get_by_label("Wachtwoord van de camera").fill("fout-wachtwoord")
        form.get_by_label("Opnemen").select_option("geen")
        dialog.get_by_role("button", name="Bewaren").click()
        expect(page.locator(".toast-message", has_text="Camera's bewaard")).to_be_visible()
        dialog.get_by_role("button", name="Sluiten", exact=True).first.click()

        # Punt 11: de nagebootste ffmpeg faalt met 401 → onbereikbaar, met de reden
        end = time.monotonic() + 20
        while time.monotonic() < end:
            st = server.call(admin, "GET", "/api/v1/admin/camera/status", expect=200).json()
            cam = next(iter(st["cameras"].values()))
            if cam.get("down_since") and cam.get("reason"):
                break
            time.sleep(0.3)
        assert cam["reason"] == "gebruiker of wachtwoord klopt niet", cam
        assert st["version"] == "1.2.0"
        page.reload()
        expect(page.locator(".camera-badge.offline", has_text="Onbereikbaar sinds")).to_be_visible()
        page.get_by_role("button", name="Camera's beheren").first.click()
        status = page.get_by_role("dialog").locator(".camera-status")
        expect(status).to_contain_text("Onbereikbaar sinds")
        expect(status).to_contain_text("gebruiker of wachtwoord klopt niet")
    finally:
        # De sessieserver is gedeeld: alles terug zoals het was
        server.call(admin, "PUT", "/api/v1/admin/camera/config", json={"cameras": []})
        server.call(admin, "POST", "/api/v1/admin/plugins/camera/disable")
        onvif.shutdown()
        proc.terminate()
        try:
            out, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
    # Het log van de opnemer noemt de fout van ffmpeg, niet alleen "gestopt (1)"
    line = "detect gestopt (1): method DESCRIBE failed: 401 Unauthorized"
    assert f"{line} (gebruiker of wachtwoord klopt niet)" in out
    assert "fout-wachtwoord" not in out
