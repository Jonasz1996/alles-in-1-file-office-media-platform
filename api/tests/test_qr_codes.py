"""QR-codes (plugin qr-codes, routers/qr_codes.py): de modules van een QR-code; uit = 404."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
API = "/api/v1/qr-codes/matrix"


def test_manifest():
    p = catalog.by_id()["qr-codes"]
    assert p.builtin and p.default_on and not p.migrations
    assert p.routers == ("app.routers.qr_codes:router",)


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_modules_en_niveau(client, admin, rt):
    headers, _ = admin
    r = await client.post(API, json={"text": "https://media.jbogaert.be"}, headers=headers)
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["size"] == len(m["rows"]) == 17 + 4 * m["version"]
    assert all(len(row) == m["size"] and set(row) <= {"0", "1"} for row in m["rows"])
    # Het oog linksboven: een volle bovenrand van 7
    assert m["rows"][0][:7] == "1111111"
    # boost: segno kiest een hoger niveau als dat in dezelfde versie past
    assert m["ecc"] in ("m", "q", "h")
    r = await client.post(API, json={"text": "x", "ecc": "h", "boost": False}, headers=headers)
    assert r.json()["ecc"] == "h"


async def test_te_lang_en_leeg(client, admin, rt):
    headers, _ = admin
    r = await client.post(API, json={"text": "é" * 3000, "ecc": "h"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "qr_too_long"
    assert (await client.post(API, json={"text": ""}, headers=headers)).status_code == 422
    assert (await client.post(API, json={"text": "x"})).status_code == 401


async def test_uit_is_404(client, admin, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/qr-codes/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    r = await client.post(API, json={"text": "x"}, headers=headers)
    assert r.status_code in (404, 405)  # geen route meer: de catch-all van de web-app (GET)
