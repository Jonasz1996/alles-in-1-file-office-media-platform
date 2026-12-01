"""Tools: de snelkoppelingen (alleen beheerders wijzigen) en de QR-code."""

from __future__ import annotations

import pytest

from tests.test_shares import person

pytestmark = pytest.mark.anyio


async def test_snelkoppelingen(client, admin):
    jonas, _ = admin
    r = await client.get("/api/v1/tools/shortcuts", headers=jonas)
    assert r.status_code == 200
    assert r.json() == {"items": [], "can_edit": True}

    items = [{"name": " IT-Tools ", "url": "http://192.168.10.50:8080", "description": ""}]
    r = await client.put("/api/v1/tools/shortcuts", json={"items": items}, headers=jonas)
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["name"] == "IT-Tools"

    bad = [{"name": "x", "url": "javascript:alert(1)"}]
    r = await client.put("/api/v1/tools/shortcuts", json={"items": bad}, headers=jonas)
    assert r.status_code == 422

    eva, _ = await person(client, jonas, "eva@example.org")
    r = await client.get("/api/v1/tools/shortcuts", headers=eva)
    assert r.json()["can_edit"] is False and len(r.json()["items"]) == 1
    r = await client.put("/api/v1/tools/shortcuts", json={"items": []}, headers=eva)
    assert r.status_code == 403


async def test_qr(client, admin):
    jonas, _ = admin
    r = await client.post("/api/v1/tools/qr", json={"text": "https://example.org"}, headers=jonas)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in r.content
    r = await client.post("/api/v1/tools/qr", json={"text": ""}, headers=jonas)
    assert r.status_code == 422
