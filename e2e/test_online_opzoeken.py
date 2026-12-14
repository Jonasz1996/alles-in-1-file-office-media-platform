"""Online opzoeken aanzetten (Jonas 8-12: "films en series is nog altijd een slechte afbeelding,
geen omschrijving bij acteurs enzo; tmdb kon dat toch allemaal?").

De oorzaak: online opzoeken van een bibliotheek stond standaard uit en de web-app zette het nooit
aan, dus kwam er niets van TMDB binnen, ook met een sleutel. Nu:

1. Een bibliotheek met films zonder online opzoeken (zoals de bestaande van Jonas): het item blijft
   lokaal. Op de pagina van de bibliotheek zegt een melding dat het uit staat; de eigenaar klikt
   "Online opzoeken aanzetten" en de film krijgt meteen (zonder de housekeeping van 5 minuten) het
   goede id van TMDB en een poster, met de nep-providers als TMDB.
2. Op /beheer → Media zet de beheerder het uit en weer aan voor de bibliotheek van een ander, met
   het vinkje in de lijst Bibliotheken.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from playwright.sync_api import expect

from test_media_m3 import upload_bytes
from test_media_m8 import rows, tmdb_key  # noqa: F401 - de fixture zet de sleutel op /beheer

FILM = "De.Nephaven.2004.1080p.BluRay.x264-NEP.mkv"
FILM_ID = "900001"
WAIT_S = 50.0


def wait_row(media: Any, node: str, ok: Any, seconds: float = WAIT_S) -> dict[str, Any]:
    end = time.monotonic() + seconds
    found: dict[str, Any] = {}
    while time.monotonic() < end:
        found = rows(media, {node}).get(node, {})
        if found and ok(found):
            return found
        time.sleep(0.3)
    raise AssertionError(f"na {seconds:.0f} s: {found}\n{media.server.log_tail()}")


def library_of(media: Any, account: Any, library_id: str) -> dict[str, Any]:
    found = media.server.call(account, "GET", "/api/v1/media/libraries", expect=200).json()
    [lib] = [x for x in found if x["id"] == library_id]
    return lib


@pytest.mark.media
def test_online_opzoeken_aanzetten_haalt_tmdb_binnen(media, media_browsers, tmdb_key):  # noqa: F811
    owner = media.user()
    folder = media.folder(owner, "Films online")
    lib = media.server.call(
        owner, "POST", "/api/v1/media/libraries",
        json={"root_id": folder, "kind": "movies"}, expect=201,
    ).json()  # fmt: skip
    assert (lib["online"], lib["provider_ready"]) == (False, True)
    node = upload_bytes(media, owner, folder, FILM, b"nep nephaven")
    # gescand, en zonder online opzoeken blijft het lokaal
    wait_row(media, node, lambda r: r["state"] == "local")
    time.sleep(2)
    assert rows(media, {node})[node]["state"] == "local"

    # --- 1. de eigenaar zet het aan op de pagina van de bibliotheek ---
    page = media_browsers.context_as(owner).new_page()
    page.goto(f"/media/bibliotheek/{lib['id']}")
    off = page.locator("[data-online=off]")
    expect(off).to_contain_text("Online opzoeken staat uit")
    off.get_by_role("button", name="Online opzoeken aanzetten").click()
    expect(page.locator(".toast-message", has_text="Online opzoeken staat aan")).to_be_visible()
    on = page.locator("[data-online=on]")
    expect(on.get_by_role("checkbox", name="Online opzoeken")).to_be_checked()
    expect(on).not_to_contain_text("sleutel")  # de sleutel werkt: geen melding
    found = wait_row(
        media, node, lambda r: r["state"] == "matched" and bool(r["art"].get("poster"))
    )
    assert found["ids"].get("tmdb") == FILM_ID, found
    assert library_of(media, owner, lib["id"])["online"] is True

    # --- 2. de beheerder, voor de bibliotheek van een ander ---
    admin = media_browsers.context_as(media.admin).new_page()
    admin.goto("/beheer/media")
    box = admin.get_by_role("checkbox", name="Online opzoeken voor Films online")
    expect(box).to_be_checked()
    box.click()  # het vinkje volgt de server (na het herladen)
    expect(
        admin.locator(".toast-message", has_text="Films online: online opzoeken staat uit.")
    ).to_be_visible()
    expect(box).not_to_be_checked()
    assert library_of(media, owner, lib["id"])["online"] is False
    # wat al opgezocht is, blijft staan
    assert rows(media, {node})[node]["state"] == "matched"
    box.click()
    expect(box).to_be_checked()
    assert library_of(media, owner, lib["id"])["online"] is True
