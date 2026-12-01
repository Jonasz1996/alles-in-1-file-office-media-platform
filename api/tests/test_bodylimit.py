"""De grens aan de body van de tools-routes, vóór multipart (app/bodylimit.py)."""

from __future__ import annotations

import pytest

from app import bodylimit
from app.bodylimit import MB, ToolsBodyLimit, limit_for

pytestmark = pytest.mark.anyio


def test_grenzen_per_route():
    assert limit_for("/api/v1/tools/pdf/merge") == 501 * MB
    assert limit_for("/api/v1/tools/convert/image") == 201 * MB
    assert limit_for("/api/v1/tools/ocr") == 51 * MB
    assert limit_for("/api/v1/tools/qr") == MB
    assert limit_for("/api/v1/files/root") is None  # Bestanden heeft zijn eigen grenzen


async def test_te_groot_meteen_weg(client, admin):
    jonas, _ = admin
    r = await client.post(
        "/api/v1/tools/qr",
        content=b'{"text": "' + b"a" * (2 * MB) + b'"}',
        headers={**jonas, "content-type": "application/json"},
    )
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_large"
    r = await client.post("/api/v1/tools/qr", json={"text": "klein"}, headers=jonas)
    assert r.status_code == 200


async def test_zonder_lengte_telt_ze_mee(monkeypatch):
    """Chunked: geen Content-Length; na de grens 413 en de route ziet een afgebroken upload."""
    monkeypatch.setattr(bodylimit, "DEFAULT", 10)
    seen: list = []

    async def route(scope, receive, send):
        while True:
            m = await receive()
            seen.append(m["type"])
            if m["type"] == "http.disconnect" or not m.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})

    chunks = iter(
        [
            {"type": "http.request", "body": b"123456", "more_body": True},
            {"type": "http.request", "body": b"789012", "more_body": True},
        ]
    )

    async def receive():
        return next(chunks)

    sent: list = []

    async def send(m):
        sent.append(m)

    scope = {"type": "http", "path": "/api/v1/tools/qr", "headers": []}
    await ToolsBodyLimit(route)(scope, receive, send)
    assert seen == ["http.request", "http.disconnect"]
    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [413]
