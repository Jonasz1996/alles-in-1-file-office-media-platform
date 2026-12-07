"""MAC-fabrikant (IT-Tools): de lijsten van de IEEE, hier zonder internet."""

from __future__ import annotations

import pytest

from app.routers import mac_vendor as M

pytestmark = pytest.mark.anyio

OUI = (
    "Registry,Assignment,Organization Name,Organization Address\n"
    'MA-L,001A2B,Ayecom Technology,"Taipei, TW"\n'
    "MA-L,70B3D5,IEEE Registration Authority,Piscataway US\n"
)
OUI36 = (
    "Registry,Assignment,Organization Name,Organization Address\n"
    "MA-S,70B3D5123,Klein Bedrijf,Gent BE\n"
)


async def test_fabrikant(client, admin, monkeypatch, tmp_path):
    jonas, _ = admin
    asked = []

    async def fake(url):
        asked.append(url)
        if url.endswith("oui.csv"):
            return OUI
        if url.endswith("oui36.csv"):
            return OUI36
        raise M.httpx.ConnectError("geen net")

    M._reset()
    monkeypatch.setattr(M, "_download", fake)
    r = await client.get(
        "/api/v1/tools/mac/vendor", params={"mac": "00:1a:2b:aa:bb:cc"}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert r.json()["vendor"] == "Ayecom Technology" and r.json()["block"] == "MA-L"
    r = await client.get(
        "/api/v1/tools/mac/vendor", params={"mac": "70-B3-D5-12-34-56"}, headers=jonas
    )
    assert r.json()["vendor"] == "Klein Bedrijf"
    r = await client.get(
        "/api/v1/tools/mac/vendor", params={"mac": "02:00:00:00:00:01"}, headers=jonas
    )
    assert r.json()["vendor"] is None and r.json()["local"] is True
    assert len(asked) == 3  # één keer ophalen, daarna uit het geheugen
    r = await client.get("/api/v1/tools/mac/vendor", params={"mac": "geen mac"}, headers=jonas)
    assert r.status_code == 422

    async def down(url):
        raise M.httpx.ConnectError("geen net")

    M._reset()
    monkeypatch.setattr(M, "_download", down)
    monkeypatch.setattr(M, "MAX_AGE_S", -1)  # de bestanden op schijf zijn "oud": opnieuw halen
    r = await client.get("/api/v1/tools/mac/vendor", params={"mac": "001A2B000000"}, headers=jonas)
    assert r.json()["vendor"] == "Ayecom Technology"  # de oude lijst blijft gelden
    M._reset()
