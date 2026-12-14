"""QR-codes voor openbare links (BACKLOG punt 26, app/routers/qr.py)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.anyio


async def test_qr_als_svg(client, admin):
    headers, _ = admin
    r = await client.post(
        "/api/v1/qr", json={"text": "https://media.example/s/abc"}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["svg"].startswith("data:image/svg+xml")
    too_long = {"text": "x" * 1001}
    assert (await client.post("/api/v1/qr", json=too_long, headers=headers)).status_code == 422
    assert (await client.post("/api/v1/qr", json={"text": ""}, headers=headers)).status_code == 422
    assert (await client.post("/api/v1/qr", json={"text": "x"})).status_code == 401
