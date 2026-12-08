"""Opnames beheren op /camera (Jonas 8-12: camera-opnames beheren vanuit media), met de echte
camera-opnemer 1.2.0 (infra/camera) als apart proces en echte stukken (ffmpeg testsrc):
- per dag de opnames (aaneengesloten stukken samen), met schijfgebruik en bewaartijd;
- downloaden als één mp4 met een naam, en naar Bestanden kopiëren (taak camera.clip);
- de beheerder zet een stuk vast (verwijderen laat het staan), maakt het los en verwijdert;
- alle dagen met wat ze innemen."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from playwright.sync_api import expect

from conftest import free_port

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "e2e-camera-token-opnames-123456"
# De tijdzone van de browser in de e2e (conftest: nl-NL, Europe/Amsterdam)
ZONE = ZoneInfo("Europe/Amsterdam")


def _mp4(ffmpeg: str) -> bytes:
    """Een stuk zoals de opnemer het schrijft: gefragmenteerde mp4 van 2 s."""
    out = subprocess.run(  # noqa: S603 - vaste argumenten
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "testsrc=duration=2:size=160x120:rate=10", "-c:v", "libx264", "-g", "10",
         "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
         "-f", "mp4", "pipe:1"],
        capture_output=True, check=True, timeout=60,
    )  # fmt: skip
    return out.stdout


def _segment(data: Path, cam: str, start: float, body: bytes, seconds: float = 2) -> None:
    when = datetime.fromtimestamp(start, UTC)
    p = data / "rec" / cam / when.strftime("%Y-%m-%d") / when.strftime("%H%M%S.mp4")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    os.utime(p, (start + seconds, start + seconds))


def _recorder(tmp: Path, ffmpeg: str) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {
        **os.environ,
        "CAMERA_TOKEN": TOKEN,
        "CAMERA_DATA": str(tmp / "data"),
        "CAMERA_PORT": str(port),
        "CAMERA_BIND": "127.0.0.1",
        "CAMERA_FFMPEG": ffmpeg,
        # Niets opruimen omdat de schijf van de sandbox "vol" lijkt
        "CAMERA_MIN_FREE_GB": "0",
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


def _hms(ts: float) -> str:
    return datetime.fromtimestamp(ts, ZONE).strftime("%H:%M:%S")


def test_opnames_beheren(admin: Any, server: Any, browsers: Any, tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg ontbreekt")
    body = _mp4(ffmpeg)
    proc, url = _recorder(tmp_path, ffmpeg)
    server.call(admin, "POST", "/api/v1/admin/plugins/camera/enable", expect=200)
    values = {"recorder_url": url, "token": TOKEN}
    server.call(
        admin, "PUT", "/api/v1/admin/plugins/camera/options", json={"values": values}, expect=200
    )
    # Een camera die niet zelf opneemt (geen echte camera): de stukken leggen we zelf neer
    cams = {
        "cameras": [
            {"id": "tuin", "name": "Tuin", "url": "rtsp://127.0.0.1:9/geen", "mode": "geen",
             "retention_days": 7, "motion": {"enabled": False}},
        ]
    }  # fmt: skip
    server.call(admin, "PUT", "/api/v1/admin/camera/config", json=cams, expect=200)
    now = time.time()
    midnight = datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0).timestamp()
    # Vandaag (in de tijdzone van de browser), op een hele minuut, ruim voor nu
    start = max(midnight + 120, now - 3600)
    start -= start % 60
    data = tmp_path / "data"
    _segment(data, "tuin", start, body)  # stuk A: twee stukken na elkaar
    _segment(data, "tuin", start + 2, body)
    later = start + 600 if start + 602 < now else start + 20
    _segment(data, "tuin", later, body)  # stuk B, los
    folder = server.call(admin, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    clips: list[dict[str, Any]] = []
    try:
        page = browsers.context_as(
            admin, viewport={"width": 1280, "height": 1000}, device_scale_factor=2
        ).new_page()
        page.goto("/camera?c=tuin")
        rec = page.locator("section.camera-recordings")
        expect(rec.get_by_role("heading", name="Opnames")).to_be_visible()
        usage = rec.locator(".camera-usage")
        expect(usage).to_contain_text("aan opnames, bewaard 7 dagen")
        expect(usage).to_contain_text("schijf van de opnemer:")
        runs = rec.locator(":scope > ul.camera-runs > li")
        expect(runs).to_have_count(2)
        # Binnen dezelfde minuut: met seconden
        span_a = f"{_hms(start)} – {_hms(start + 4)}"
        run_a = runs.filter(has_text=span_a)
        expect(run_a).to_have_count(1)
        expect(run_a).to_contain_text("1 min ·")  # 4 s = afgerond 1 min

        # Downloaden: één mp4 met de naam van de camera en het stuk
        link = run_a.get_by_role("link", name=f"{span_a} downloaden")
        href = link.get_attribute("href")
        assert href and "clip.mp4?" in href and "download=1" in href
        r = page.request.get(href)
        assert r.status == 200, r.text()
        assert r.headers["content-type"] == "video/mp4"
        assert r.headers["content-disposition"].startswith("attachment;")
        assert "Tuin " in r.headers["content-disposition"]
        assert len(r.body()) > len(body)  # twee stukken achter elkaar

        # Naar Bestanden: kies de map, de taak zet de clip erin
        run_a.get_by_role("button", name=f"{span_a} naar Bestanden kopiëren").click()
        picker = page.get_by_role("dialog")
        expect(picker).to_contain_text(f"{span_a} kopiëren naar")
        picker.get_by_role("button", name="Hierheen kopiëren").click()
        expect(page.locator(".toast-message", has_text="komt in Bestanden")).to_be_visible()
        end = time.monotonic() + 30
        while time.monotonic() < end:
            rows = server.call(admin, "GET", f"/api/v1/files/{folder}/children", expect=200).json()[
                "children"
            ]
            clips.extend(x for x in rows if x["name"].startswith("Tuin "))
            if clips:
                break
            time.sleep(0.5)
        assert len(clips) == 1 and clips[0]["name"].endswith(".mp4"), clips
        assert clips[0]["size"] > len(body)

        # Vastzetten: blauw in de tijdlijn en een badge; verwijderen laat het staan
        run_a.get_by_role("button", name=f"{span_a} vastzetten (niet opruimen)").click()
        expect(page.locator(".toast-message", has_text="Vastgezet")).to_be_visible()
        expect(run_a.locator(".camera-badge.pin")).to_have_text("Vastgezet")
        expect(page.locator(".camera-pin")).to_have_count(1)
        shot = Path("/mnt/project-files/bugs-7-12")
        if shot.is_dir():
            page.screenshot(path=str(shot / "camera-opnames-08-12.png"), full_page=True)
        run_a.get_by_role("button", name=f"{span_a} verwijderen").click()
        page.get_by_role("dialog").get_by_role("button", name="Verwijderen").click()
        expect(
            page.locator(".toast-message", has_text="2 vastgezette stukken bleven staan")
        ).to_be_visible()
        expect(runs).to_have_count(2)

        # Losmaken en dan verwijderen
        run_a.get_by_role("button", name=f"{span_a} losmaken").click()
        expect(page.locator(".toast-message", has_text="Losgemaakt")).to_be_visible()
        expect(run_a.locator(".camera-badge.pin")).to_have_count(0)
        run_a.get_by_role("button", name=f"{span_a} verwijderen").click()
        page.get_by_role("dialog").get_by_role("button", name="Verwijderen").click()
        expect(page.locator(".toast-message", has_text="2 stukken verwijderd")).to_be_visible()
        expect(runs).to_have_count(1)
        gone = datetime.fromtimestamp(start, UTC).strftime("%H%M%S.mp4")
        assert not any((data / "rec" / "tuin").rglob(gone))

        # Alle dagen: vandaag met wat er nog is
        rec.locator("details.camera-days > summary").click()
        days = rec.locator("details.camera-days li")
        expect(days).to_have_count(1)
        expect(days.first).to_contain_text("1 min ·")
        expect(days.first.get_by_role("button", name="Bekijken")).to_be_visible()
    finally:
        # De sessieserver is gedeeld: alles terug zoals het was
        for clip in clips:
            server.call(admin, "DELETE", f"/api/v1/files/{clip['id']}")
            server.call(admin, "DELETE", f"/api/v1/trash/{clip['id']}")
        server.call(admin, "PUT", "/api/v1/admin/camera/config", json={"cameras": []})
        server.call(admin, "POST", "/api/v1/admin/plugins/camera/disable")
        proc.terminate()
        try:
            proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
