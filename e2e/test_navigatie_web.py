"""Navigatie in de browser (plugin navigatie): MapLibre start onder de CSP van het platform (worker
van dezelfde origin, tegels, lettertypes en iconen met het token), het beheerblok Regio's en een
klik op de kaart. De sandbox heeft geen internet: de test zet zelf een kleine kaart klaar (lege
vectortegels) zoals een installatie hem zou schrijven. De API-tests staan in
api/tests/test_navigatie.py."""

from __future__ import annotations

import gzip
import sys
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from app.navigatie import pmtiles as P  # noqa: E402

pytestmark = pytest.mark.p6
BE = (2.50, 49.48, 6.42, 51.52)


def _kaart(path: Path, maxzoom: int = 8) -> None:
    """Een geldige PMTiles-kaart van België tot maxzoom: elke tegel een lege vectortegel."""
    blob = gzip.compress(b"", mtime=0)
    ids = sorted(
        P.zxy_to_id(z, x, y)
        for z in range(maxzoom + 1)
        for x in range(P.lon_to_x(BE[0], z), P.lon_to_x(BE[2], z) + 1)
        for y in range(P.lat_to_y(BE[3], z), P.lat_to_y(BE[1], z) + 1)
    )
    entries: list[P.Entry] = []
    for tid in ids:
        last = entries[-1] if entries else None
        if last and last.tile_id + last.run_length == tid:
            entries[-1] = P.Entry(last.tile_id, 0, len(blob), last.run_length + 1)
        else:
            entries.append(P.Entry(tid, 0, len(blob), 1))
    root, leaves = P.build_directories(entries, P.C_GZIP)
    h = P.Header(
        root_offset=P.HEADER_LEN,
        root_length=len(root),
        metadata_offset=P.HEADER_LEN + len(root),
        metadata_length=0,
        leaf_offset=P.HEADER_LEN + len(root),
        leaf_length=len(leaves),
        data_offset=P.HEADER_LEN + len(root) + len(leaves),
        data_length=len(blob),
        addressed_tiles=len(ids),
        tile_entries=len(entries),
        tile_contents=1,
        clustered=True,
        max_zoom=maxzoom,
        min_lon=BE[0],
        min_lat=BE[1],
        max_lon=BE[2],
        max_lat=BE[3],
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(h.serialize() + root + leaves + blob)


def test_navigatie_kaart_en_regios(admin: Any, server: Any, browsers: Any) -> None:
    server.call(admin, "POST", "/api/v1/admin/plugins/navigatie/enable", expect=200)
    _kaart(server.data_dir / "navigatie" / "kaart" / "belgie.pmtiles")
    page = browsers.context_as(
        admin,
        viewport={"width": 1280, "height": 900},
        geolocation={"latitude": 51.05, "longitude": 3.72},
        permissions=["geolocation"],
    ).new_page()
    tiles: list[str] = []
    page.on(
        "response",
        lambda r: tiles.append(r.url) if "/api/v1/navigatie/tegels/" in r.url and r.ok else None,
    )
    response = page.goto("/navigatie")
    assert response is not None
    assert response.headers["permissions-policy"].endswith("geolocation=(self)")
    expect(page.get_by_role("heading", name="Navigatie", exact=True)).to_be_visible()
    expect(page.locator(".nav-map canvas.maplibregl-canvas")).to_be_visible(timeout=20_000)
    page.wait_for_function("() => document.querySelector('.maplibregl-canvas')?.width > 0")
    for _ in range(100):
        if tiles:
            break
        page.wait_for_timeout(200)
    assert tiles, "MapLibre vroeg geen tegels op"
    expect(page.get_by_text("Er is nog geen routeserver ingesteld")).to_be_visible()
    expect(page.get_by_role("button", name="Route berekenen")).to_be_disabled()

    # "Mijn locatie": met de plugin aan mag de pagina de plek vragen (Permissions-Policy
    # geolocation=(self)). Eerst stond die voor alles dicht en faalde de knop altijd (review 13-12)
    page.get_by_role("button", name="Mijn locatie").first.click()
    expect(page.get_by_role("searchbox", name="Van")).to_have_value("Mijn locatie")

    # Beheer → Plugins → Navigatie: het blok Regio's
    page.goto("/beheer/plugins#plugin-navigatie")
    card = page.locator("#plugin-navigatie")
    card.get_by_text("Regio's en routeserver").click()
    table = card.locator(".nav-admin-table")
    expect(table.get_by_role("row", name="België")).to_contain_text("Geïnstalleerd")
    expect(table.get_by_role("row", name="Wereld")).to_contain_text("Niet geïnstalleerd")
    expect(card.get_by_text("download.geofabrik.de/europe/belgium-latest.osm.pbf")).to_be_visible()
