"""Plugin "tpb": The Pirate Bay als extra zoekbron bij Torrents (app/arr/tpb.py), tegen een
nep-apibay naast de nep-Prowlarr van test_torrents."""

from __future__ import annotations

import json

import httpx
import pytest

from app.arr import settings as arr_settings
from app.arr import tpb
from tests.arr.test_engine import maker
from tests.arr.test_torrents import BASE, world  # noqa: F401 (fixture)
from tests.arr.test_wanted import make_library

pytestmark = pytest.mark.anyio

HASH = "ab" * 20
NO_RESULTS = [
    {"id": "0", "name": "No results returned", "info_hash": "0" * 40, "seeders": "0",
     "leechers": "0", "size": "0", "added": "0", "category": "0"}
]  # fmt: skip
HIT = {
    "id": "123",
    "name": "Inception 2010 2160p",
    "info_hash": HASH,
    "seeders": "5000",
    "leechers": "12",
    "size": "20000000000",
    "added": "1700000000",
    "category": "207",
    "username": "iemand",
}


def test_rows_maakt_magnets_en_slaat_geen_resultaat_over():
    assert tpb.rows(NO_RESULTS) == []
    [row] = tpb.rows([HIT, {"id": "9", "name": "kapot", "info_hash": "xyz"}])
    assert row["title"] == "Inception 2010 2160p"
    assert row["seeders"] == 5000 and row["size"] == 20_000_000_000
    assert row["categories"] == [{"name": "HD-films"}]
    assert row["magnetUrl"].startswith(f"magnet:?xt=urn:btih:{HASH.upper()}&dn=Inception%202010")
    assert "&tr=udp%3A%2F%2Ftracker.opentrackr.org" in row["magnetUrl"]
    with pytest.raises(tpb.TpbError):
        tpb.rows({"error": "x"})


@pytest.fixture
def bay(world, monkeypatch):  # noqa: F811
    """apibay.org (en een spiegel) naast Prowlarr en qBittorrent."""
    seen: list[httpx.URL] = []
    state = {"answer": [HIT], "status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/q.php":
            seen.append(request.url)
            return httpx.Response(state["status"], text=json.dumps(state["answer"]))
        return world(request)

    monkeypatch.setattr(
        arr_settings,
        "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    world.bay = seen
    world.bay_state = state
    return world


async def test_zoekt_ook_op_tpb_en_downloadt_de_magnet(client, admin, settings, bay):
    headers, _ = admin
    lib = await make_library(client, headers, settings, "movies", "Films")
    status = (await client.get(BASE, headers=headers)).json()
    assert {"id": -1, "name": "The Pirate Bay"} in status["sites"]

    r = await client.get(f"{BASE}/zoek", params={"q": "inception", "kind": "movie"},
                         headers=headers)  # fmt: skip
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert [h["indexer"] for h in results][0] == "The Pirate Bay"  # meeste seeders eerst
    assert len(results) == 3  # twee van Prowlarr, één van TPB
    assert bay.bay[0].host == "apibay.org"
    assert bay.bay[0].params["q"] == "inception" and bay.bay[0].params["cat"] == "201,202,207,209"
    assert HASH.upper() not in r.text  # de magnet blijft op de server

    r = await client.post(f"{BASE}/downloads", headers=headers,
                          json={"token": r.json()["token"], "n": 0, "library_id": lib})  # fmt: skip
    assert r.status_code == 201, r.text
    assert bay.qbit.added[0]["urls"].startswith(f"magnet:?xt=urn:btih:{HASH.upper()}")

    # Alleen TPB gekozen: Prowlarr wordt niet gevraagd
    before = len(bay.searches)
    r = await client.get(f"{BASE}/zoek", params={"q": "inception", "site": -1}, headers=headers)
    assert [h["indexer"] for h in r.json()["results"]] == ["The Pirate Bay"]
    assert len(bay.searches) == before and "cat" not in bay.bay[-1].params


async def test_tpb_fout_laat_prowlarr_staan_en_spiegel_instelbaar(client, admin, bay):
    headers, _ = admin
    bay.bay_state["status"] = 403  # geblokkeerd
    r = await client.get(f"{BASE}/zoek", params={"q": "inception"}, headers=headers)
    assert r.status_code == 200
    assert {h["indexer"] for h in r.json()["results"]} <= {"Site", ""}

    # Alleen TPB, en die faalt: een nette fout
    r = await client.get(f"{BASE}/zoek", params={"q": "inception", "site": -1}, headers=headers)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "arr_link_unreachable"

    # Een spiegel instellen in Beheer → Plugins
    r = await client.put("/api/v1/admin/plugins/tpb/options", headers=headers,
                         json={"values": {"url": "https://spiegel.example/"}})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["options"][0]["value"] == "https://spiegel.example"
    bay.bay_state["status"] = 200
    await client.get(f"{BASE}/zoek", params={"q": "x y", "site": -1}, headers=headers)
    assert bay.bay[-1].host == "spiegel.example"
    r = await client.put("/api/v1/admin/plugins/tpb/options", headers=headers,
                         json={"values": {"url": "ftp://nee"}})  # fmt: skip
    assert r.status_code == 422


async def test_zonder_prowlarr_werkt_tpb_alleen_en_uit_is_weg(client, admin, settings, bay):
    headers, _ = admin
    async with maker(settings)() as session:
        await arr_settings.forget(session, "prowlarr")
    status = (await client.get(BASE, headers=headers)).json()
    assert status["ready"] is True and status["sites"] == [{"id": -1, "name": "The Pirate Bay"}]
    r = await client.get(f"{BASE}/zoek", params={"q": "inception"}, headers=headers)
    assert [h["indexer"] for h in r.json()["results"]] == ["The Pirate Bay"]

    r = await client.post("/api/v1/admin/plugins/tpb/disable", headers=headers)
    assert r.status_code == 200
    status = (await client.get(BASE, headers=headers)).json()
    assert status["ready"] is False and status["sites"] == []
    r = await client.get(f"{BASE}/zoek", params={"q": "inception"}, headers=headers)
    assert r.status_code == 409
