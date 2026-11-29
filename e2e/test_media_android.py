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

from typing import Any

import pytest
from playwright.sync_api import expect
from test_media_m6 import (
    PLAYER,
    Plays,
    pages_away,  # noqa: F401 (autouse: na elke test elke pagina naar about:blank)
    playing_past,
    ready_state,
    watch,
)

from media_harness import open_app, require_codec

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
