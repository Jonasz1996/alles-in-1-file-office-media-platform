"""Afspelen in Chrome op Android (2026-11-29): video speelde op de desktop, niet op een gsm.

Een context zoals Chrome op Android (user-agent, mobiel, touch, de maat van een Pixel) en de
antwoorden van zijn mediastack die de desktop-Chromium niet geeft: canPlayType zegt "maybe" op
HLS (application/vnd.apple.mpegurl) en "probably" op AC-3 en E-AC-3 (het platform), terwijl MSE
die niet kan. Zo kreeg Android-Chrome een remux met het geluid gekopieerd (AC-3), wat MSE niet
speelt; de speler viel dan terug op native HLS, en dat speelde niet.

Nu: het profiel zegt native_hls false naast MSE, de server rekent native HLS alleen zonder MSE
(decide.plays), dus remux met AAC via MSE; en de i-knop toont dat (engine MSE, mode remux).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

from media_harness import open_app, require_codec
from test_media_m6 import (
    PLAYER,
    Plays,
    pages_away,  # noqa: F401 (autouse: na elke test elke pagina naar about:blank)
    playing_past,
    ready_state,
    upload_path,
    watch,
)

ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0.0.0 Mobile Safari/537.36"
)
ANDROID = {
    "user_agent": ANDROID_UA,
    "viewport": {"width": 412, "height": 915},
    "device_scale_factor": 2.625,
    "is_mobile": True,
    "has_touch": True,
}

# Wat Chrome op Android anders zegt dan de desktop: HLS "maybe", AC-3/E-AC-3 als bestand ja
ANDROID_MEDIA_JS = """(() => {
  const own = HTMLMediaElement.prototype.canPlayType;
  HTMLMediaElement.prototype.canPlayType = function (type) {
    const t = String(type);
    if (/mpegurl/i.test(t)) return "maybe";
    if (/(^|[",\\s])(ac-3|ec-3)/i.test(t)) return "probably";
    return own.call(this, type);
  };
})();"""


def android_page(media: Any, media_browsers: Any, name: str) -> tuple[Any, str, Any, Any]:
    owner = media.user()
    folder = media.folder(owner, name)
    context = media_browsers.context_as(owner, **ANDROID)
    context.add_init_script(ANDROID_MEDIA_JS)
    page = context.new_page()
    open_app(page)
    return owner, folder, context, page


@pytest.mark.media
def test_android_chrome_ac3_speelt_via_mse_met_aac(media, media_browsers, ffmpeg_count):
    owner, folder, context, page = android_page(media, media_browsers, "Android AC-3")
    # Remux met AAC: H.264 en AAC via MSE (de headless Chrome van CI kan dat; de Chromium van
    # de sandbox niet, dan overslaan)
    require_codec(page, "avc1.640028", "mse")
    require_codec(page, "mp4a.40.2", "mse")
    assert (
        page.evaluate(
            "() => document.createElement('video').canPlayType('application/vnd.apple.mpegurl')"
        )
        == "maybe"
    )
    plays = Plays(context)
    up = media.upload(owner, "h264_ac3_51.mkv", folder)
    media.analyse(up.sha)
    media.wait_probe(up.sha)
    watch(page, up.id)
    first = plays.wait(page, 1)
    profile = first["body"]["profile"]
    assert profile["engines"]["mse"] is True, profile["engines"]
    assert profile["engines"]["native_hls"] is False, profile["engines"]
    assert profile["codecs"]["ac-3"]["file"] is True and profile["codecs"]["ac-3"]["mse"] is False
    out = first["out"]
    assert out["mode"] == "remux", out
    assert "mp4a.40.2" in out["mime"] and "ac-3" not in out["mime"], out["mime"]
    assert "audio_codec" in out["reasons"], out["reasons"]
    assert out["source"] == {
        "container": "matroska",
        "video": out["source"]["video"],
        "audio": "ac-3",
        "audio_channels": 6,
    }, out["source"]
    ready_state(page, "remux")
    playing_past(page, 0.5)
    # De i-knop: de diagnose zegt MSE en remux
    page.locator(f"{PLAYER} button[aria-label='Info']").dispatch_event("click")
    info = page.locator("[data-player-info]")
    expect(info).to_be_visible()
    expect(info.locator("[data-diag=engine]")).to_have_text("MSE")
    expect(info.locator("[data-diag=mode]")).to_have_text("remux")
    expect(info.locator("[data-diag=hls]")).to_have_text("maybe")
    expect(info.locator("[data-diag=audio]")).to_have_text("ac-3 (6 kan.)")
    assert len(plays.ok) == 1, plays.calls


@pytest.mark.media
def test_android_chrome_ac3_in_mp4_stil_valt_terug_op_mse(
    media, media_browsers, ffmpeg_count, tmp_path: Path
):
    """Een .mp4 met AC-3: canPlayType zegt ja (Android), dus direct. Chrome decodeert AC-3 niet:
    stil beeld of een fout, zonder dat de speler het merkt. Nu: na 3 s geen geluid gedecodeerd
    (of media_decode), dan één keer opnieuw zonder bestand: remux met AAC via MSE (PR #26)."""
    from tests.media import fixtures

    owner, folder, context, page = android_page(media, media_browsers, "Android AC-3 mp4")
    require_codec(page, "avc1.640028", "mse")
    require_codec(page, "mp4a.40.2", "mse")
    if (
        page.evaluate("() => typeof document.createElement('video').webkitAudioDecodedByteCount")
        != "number"
    ):
        pytest.skip("deze browser heeft geen webkitAudioDecodedByteCount")
    src = tmp_path / "ac3.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(fixtures.make("h264_ac3_51.mkv")),
         "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", str(src)],
        check=True, timeout=60,
    )  # fmt: skip
    plays = Plays(context)
    node = upload_path(media, owner, folder, src)
    watch(page, node)
    first = plays.wait(page, 1)
    assert first["out"]["mode"] == "direct", first["out"]
    second = plays.wait(page, 2, seconds=45)
    body = second["body"]
    assert body["profile"]["file"] == [], body["profile"]["file"]
    assert body["profile"]["engines"]["native_hls"] is False
    assert body.get("replace") == first["out"]["sid"]
    out = second["out"]
    assert out["mode"] == "remux", out
    assert "mp4a.40.2" in out["mime"], out["mime"]
    ready_state(page, "remux")
    playing_past(page, 1.0)
    page.locator(f"{PLAYER} button[aria-label='Info']").dispatch_event("click")
    info = page.locator("[data-player-info]")
    expect(info.locator("[data-diag=engine]")).to_have_text("MSE")
    expect(info.locator("[data-diag=fallback]")).to_contain_text("ja")


def _now(page: Any) -> float:
    return float(page.evaluate("() => document.querySelector('.player-video').currentTime"))


@pytest.mark.media
def test_android_snelheid_dubbeltik_en_een_tik(media, media_browsers, ffmpeg_count):
    """Backlog 22: op een aanraakscherm. Dubbeltik rechts = +10 s (hier tot het eind); één tik
    terwijl de knoppen weg zijn toont alleen de knoppen; de snelheid via de knop 1× (VP9/Opus in
    webm: direct, ook in de Chromium van de sandbox)."""
    owner, folder, context, page = android_page(media, media_browsers, "Android tik")
    up = media.upload(owner, "vp9_opus.webm", folder)
    media.analyse(up.sha)
    media.wait_probe(up.sha)
    watch(page, up.id)
    ready_state(page, "direct")
    playing_past(page, 0.5)
    video = page.locator(f"{PLAYER} .player-video")
    box = video.bounding_box()
    assert box is not None
    y = box["y"] + box["height"] / 2
    right = box["x"] + box["width"] * 0.85
    before = _now(page)
    page.touchscreen.tap(right, y)
    page.touchscreen.tap(right, y)
    expect(page.locator(f"{PLAYER} .player-taphint")).to_be_visible()
    # De fixture duurt 6 s: +10 s komt op het eind uit (geklemd); een sprong van 10 s past er niet
    # in. Daarna weer vooraan en spelen voor de rest
    duration = float(page.evaluate("() => document.querySelector('.player-video').duration"))
    target = min(before + 9, duration - 0.3)
    page.wait_for_function(f"() => document.querySelector('.player-video').currentTime >= {target}")
    page.evaluate(
        "() => { const v = document.querySelector('.player-video');"
        " v.currentTime = 0; return v.play(); }"
    )
    playing_past(page, 0.3)
    # Eén tik terwijl de knoppen weg zijn: alleen de knoppen, geen pauze
    expect(page.locator(PLAYER)).to_have_class(re.compile(r"player-idle"), timeout=10_000)
    page.touchscreen.tap(box["x"] + box["width"] / 2, y)
    page.wait_for_timeout(600)
    expect(page.locator(PLAYER)).not_to_have_class(re.compile(r"player-idle"))
    assert page.evaluate("() => document.querySelector('.player-video').paused") is False
    # De snelheid: de knop 1× en dan 1,5×
    page.locator(f"{PLAYER} [data-player=speed]").dispatch_event("click")
    menu = page.locator("#player-menu-speed")
    expect(menu).to_be_visible()
    menu.get_by_role("menuitemradio", name=re.compile(r"^1[,.]5×$")).dispatch_event("click")
    page.wait_for_function("() => document.querySelector('.player-video').playbackRate === 1.5")
    expect(page.locator(f"{PLAYER} [data-player=speed]")).to_have_text(re.compile(r"^1[,.]5×$"))
