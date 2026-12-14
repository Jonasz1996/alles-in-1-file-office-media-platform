"""Torrents → Zelf toevoegen (7-12): een beheerder plakt een magnet-link of kiest een
.torrent-bestand in plaats van te zoeken, en kiest daarna net als bij een zoekresultaat waar het
komt. Tegen de echte route POST /api/v1/arr/torrents/handmatig; de status (Prowlarr en
qBittorrent ingesteld) en het starten van de download zelf vangt de test af (geen qBittorrent)."""

from __future__ import annotations

import json
from typing import Any

from playwright.sync_api import expect

from media_harness import open_app

MAGNET = "magnet:?xt=urn:btih:" + "c" * 40 + "&dn=Mijn.Spel.2024"
TORRENT = (
    b"d8:announce8:http://t4:infod6:lengthi1234e4:name9:Spel.Repo"
    b"12:piece lengthi16e6:pieces20:" + b"x" * 20 + b"ee"
)


def test_zelf_toevoegen(media: Any, media_browsers: Any) -> None:
    admin = media.admin
    context = media_browsers.context_as(admin)
    page = context.new_page()
    open_app(page)
    status = {"ready": True, "admin": True, "sites": []}
    page.route("**/api/v1/arr/torrents", lambda r: r.fulfill(json=status))
    posted: list[dict] = []

    def downloads(route: Any) -> None:
        if route.request.method == "POST":
            posted.append(json.loads(route.request.post_data or "{}"))
            body = {
                "id": "00000000-0000-0000-0000-000000000001",
                "release": "x", "indexer": "Zelf toegevoegd", "size": 0, "library": "Films",
                "target_id": None, "state": "downloading", "reason": None, "progress": 0,
                "request_id": None, "created_at": "2026-12-07T10:00:00Z", "done_at": None,
            }  # fmt: skip
            route.fulfill(status=201, json=body)
        else:
            route.fulfill(json=[])

    page.route("**/api/v1/arr/torrents/downloads", downloads)
    films = media.folder(admin, "Films (torrents)")
    media.server.call(admin, "POST", "/api/v1/media/libraries", json={"root_id": films,
                      "kind": "movies", "name": "Films (torrents)"}, expect=201)  # fmt: skip
    page.goto("/media/torrents")
    page.get_by_label("Zelf toevoegen (link of .torrent)").check()
    page.get_by_label("Magnet-link of torrent-adres").fill(MAGNET)
    page.get_by_role("button", name="Verder").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Mijn.Spel.2024")
    dialog.get_by_role("button", name="Downloaden").click()
    expect(dialog).to_be_hidden()
    assert posted[-1]["n"] == 0 and posted[-1]["token"] and posted[-1]["library_id"]

    # Een kapot adres: de fout in de pagina
    page.get_by_label("Magnet-link of torrent-adres").fill("magnet:?dn=zonder-hash")
    page.get_by_role("button", name="Verder").click()
    expect(page.get_by_role("alert")).to_contain_text("magnet")

    # Een .torrent-bestand: naam en grootte uit het bestand
    page.get_by_label("Magnet-link of torrent-adres").fill("")
    page.get_by_label("Of kies een .torrent-bestand").set_input_files(
        {"name": "spel.torrent", "mimeType": "application/x-bittorrent", "buffer": TORRENT}
    )
    page.get_by_role("button", name="Verder").click()
    expect(page.get_by_role("dialog")).to_contain_text("Spel.Repo")
    page.screenshot(path="/tmp/scr/zelf.png")
