"""Nederlandse ondertitels op /beheer → Media (bugfixronde 1 van 8/12, punt 3: "vind er bijna geen
in nl tegenover plex", "media zou moeten scannen of nl ondertitels beschikbaar zijn"). Het blok
Ondertitels in het Nederlands telt de films met en zonder, toont de nieuwste zonder en doet met
Nu zoeken meteen een ronde. Hier zonder bronnen (de tests vragen niets aan Podnapisi of Gestdown,
media_harness.start_media), dus zegt het blok ook dat er geen enkele bron is.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Any

import pytest
from playwright.sync_api import expect

from test_media_m3 import upload_bytes

WAIT_S = 60.0
SRT = b"1\n00:00:01,000 --> 00:00:02,000\nHallo\n"


def items(media: Any) -> dict[str, list[Any]]:
    """node_id → de losse ondertitels (subs) van elk item, uit de database (alleen lezen)."""
    uri = f"file:{media.server.data_dir / 'platform.db'}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
        found = conn.execute("SELECT node_id, subs FROM media_item").fetchall()
    out: dict[str, list[Any]] = {}
    for node, subs in found:
        nid = uuid.UUID(bytes=node) if isinstance(node, bytes) else uuid.UUID(str(node))
        out[str(nid)] = json.loads(subs or "[]")
    return out


def wait_items(media: Any, ok: Any) -> dict[str, list[Any]]:
    end = time.monotonic() + WAIT_S
    found: dict[str, list[Any]] = {}
    while time.monotonic() < end:
        found = items(media)
        if ok(found):
            return found
        time.sleep(0.3)
    raise AssertionError(f"na {WAIT_S:.0f} s: {found}\n{media.server.log_tail()}")


@pytest.mark.media
def test_ondertitels_nederlands_in_beheer(media, media_browsers):
    owner = media.user()
    folder = media.folder(owner, "Films ondertitels")
    media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "movies"}, expect=201,
    )  # fmt: skip
    met = upload_bytes(media, owner, folder, "Met Ondertitel (2020).mkv", b"nep film met")
    upload_bytes(media, owner, folder, "Met Ondertitel (2020).nl.srt", SRT)
    zonder = upload_bytes(media, owner, folder, "Zonder Ondertitel (2021).mkv", b"nep film zonder")
    # gescand, en de losse .nl.srt hoort bij de eerste film
    wait_items(media, lambda f: zonder in f and any(s.get("lang") for s in f.get(met, [])))

    page = media_browsers.context_as(media.admin).new_page()
    page.goto("/beheer/media")
    block = page.locator("[data-media=subtitles]")
    expect(block.get_by_role("heading", name="Ondertitels in het Nederlands")).to_be_visible()
    # opnieuw tellen (de telling blijft anders twee minuten staan)
    block.get_by_role("button", name="Opnieuw tellen").click()
    missing = block.locator("[data-subtitles=missing]")
    expect(missing).to_contain_text("Zonder Ondertitel", timeout=WAIT_S * 1000)
    expect(missing).not_to_contain_text("Met Ondertitel")
    expect(missing.locator("tr", has_text="Zonder Ondertitel")).to_contain_text("nog niet gezocht")
    expect(block.locator("[data-subtitles=coverage]")).to_contain_text(
        re.compile(
            r"\d+ van de \d+ films en afleveringen (heeft|hebben) een ondertitel in het Nederlands"
        )
    )
    expect(block.locator("[data-subtitles=no-sources]")).to_contain_text("Geen enkele bron")
    expect(block.locator("[data-subtitles=fill]")).to_be_visible()
    block.screenshot(path=str(media.server.data_dir.parent / "ondertitels-nl.png"))

    # Nu zoeken: de ronde loopt op de achtergrond (zonder bronnen meteen klaar)
    block.get_by_role("button", name="Nu zoeken").click()
    expect(
        page.locator(
            ".toast-message", has_text="De ronde loopt; tel over een paar minuten opnieuw."
        ).or_(page.locator(".toast-message", has_text="Er loopt al een ronde."))
    ).to_be_visible()
