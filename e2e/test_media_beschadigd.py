"""Beschadigde bestanden (bugfixronde 1 van 8/12, Jonas: "kunnen we voorkomen dat dit nog
voorvalt? zelfherstel?"). Een bestand waarvan de opslag stukken mist, staat op /beheer → Media
in het blok Beschadigde bestanden (de melding linkt naar #beschadigd), met Herstellen per
bestand. Herstellen leest het eerst opnieuw: hier is de inhoud in orde (de beschadiging is
nagebootst in de database), dus verdwijnt het uit de lijst en staat bij "Laatst hersteld" dat
het toch weer leesbaar is. Controleren in de lijst Bibliotheken zet de controle klaar.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import closing
from typing import Any

import pytest
from playwright.sync_api import expect

from test_media_m3 import upload_bytes

WAIT_S = 60.0


def node_sha(media: Any, node: str) -> str:
    uri = f"file:{media.server.data_dir / 'platform.db'}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
        for nid, sha in conn.execute("SELECT id, blob_id FROM node").fetchall():
            value = uuid.UUID(bytes=nid) if isinstance(nid, bytes) else uuid.UUID(str(nid))
            if str(value) == node:
                return sha
    raise AssertionError(f"node {node} niet gevonden")


def mark_damaged(media: Any, sha: str) -> None:
    """Zoals de analyse het doet bij een leesfout EIO: de probe op failed/damaged. Wacht tot de
    analyse zijn eigen probe schreef (anders overschrijft die het)."""
    path = media.server.data_dir / "platform.db"
    end = time.monotonic() + WAIT_S
    while time.monotonic() < end:
        with closing(sqlite3.connect(path, timeout=10)) as conn:
            if conn.execute("SELECT 1 FROM media_probe WHERE blob_sha = ?", (sha,)).fetchone():
                conn.execute(
                    "UPDATE media_probe SET state = 'failed', error = 'damaged' "
                    "WHERE blob_sha = ?",
                    (sha,),
                )
                conn.commit()
                return
        time.sleep(0.3)
    raise AssertionError(f"geen probe na {WAIT_S:.0f} s\n{media.server.log_tail()}")


@pytest.mark.media
def test_beschadigd_bestand_herstellen(media, media_browsers):
    owner = media.user()
    folder = media.folder(owner, "Series kapot")
    lib = media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "shows"}, expect=201,
    ).json()  # fmt: skip
    node = upload_bytes(media, owner, folder, "Kapotte Serie S01E01.mkv", b"nep aflevering")
    sha = node_sha(media, node)
    mark_damaged(media, sha)

    page = media_browsers.context_as(media.admin).new_page()
    page.goto("/beheer/media#beschadigd")
    block = page.locator("[data-media=damaged]")
    row = block.locator(f"tr[data-sha='{sha}']")
    expect(row).to_contain_text("Kapotte Serie S01E01", timeout=WAIT_S * 1000)
    expect(row).to_contain_text(lib["name"])
    expect(block.locator("[data-damaged=count]")).to_have_text("1")
    expect(block.get_by_role("checkbox", name="Automatisch herstellen")).to_be_checked()
    page.screenshot(path=str(media.server.data_dir.parent / "beschadigd.png"))

    # Herstellen: eerst opnieuw lezen; de inhoud is in orde, dus weg uit de lijst
    row.get_by_role("button", name="Kapotte Serie S01E01 herstellen").click()
    expect(page.locator(".toast-message", has_text="1 bestand wordt hersteld.")).to_be_visible()
    expect(block).to_contain_text("Geen beschadigde bestanden.", timeout=WAIT_S * 1000)
    block.locator("[data-damaged=repairs] summary").click()
    expect(block.locator("[data-damaged=repairs]")).to_contain_text(
        "Kapotte Serie S01E01: toch weer leesbaar"
    )

    # Controleren in de lijst Bibliotheken (met bevestiging)
    page.get_by_role("button", name=f"{lib['name']} controleren").click()
    page.get_by_role("dialog").get_by_role("button", name="Controleren").click()
    expect(
        page.locator(".toast-message", has_text=f"{lib['name']}: 1 bestand wordt gecontroleerd.")
    ).to_be_visible()
