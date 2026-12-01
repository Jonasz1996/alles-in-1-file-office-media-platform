"""Tekst uit een afbeelding (app/routers/ocr_tools.py): de mediaworker is hier vervangen."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.anyio


@pytest.fixture
def worker(monkeypatch):
    from app.media import client
    from app.ocr import step

    state = {"ocr": True, "summary": {"state": "done"}, "seen": []}

    async def caps(**_):
        return SimpleNamespace(ocr=state["ocr"])

    async def ocr(settings, path, kind, page):
        state["seen"].append((kind, page, path.read_bytes()))
        words = [["Hallo", 1, 1, 1, 1, 0], ["wereld", 1, 1, 1, 1, 0], ["tweede", 1, 1, 1, 1, 1]]
        return state["summary"], words

    monkeypatch.setattr(client, "caps", caps)
    monkeypatch.setattr(step, "_ocr", ocr)
    return state


async def test_tekst_uit_een_afbeelding(client, admin, worker):
    from tests.test_files import put, root

    jonas, _ = admin
    r = await client.post(
        "/api/v1/tools/ocr", files={"file": ("scan.png", b"beeld", "image/png")}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Hallo wereld\ntweede", "words": 3}
    assert worker["seen"] == [("image", 1, b"beeld")]

    # Uit Bestanden
    home = (await root(client, jonas))["folder"]["id"]
    r = await put(client, jonas, home, "bon.jpg", b"jpeg")
    assert r.status_code == 201, r.text
    node = r.json()
    r = await client.post("/api/v1/tools/ocr", data={"id": node["id"]}, headers=jonas)
    assert r.status_code == 200 and worker["seen"][-1] == ("image", 1, b"jpeg")

    # Geen tekst: leeg, geen fout
    worker["summary"] = {"state": "none"}
    r = await client.post(
        "/api/v1/tools/ocr", files={"file": ("x.png", b"x", "image/png")}, headers=jonas
    )
    assert r.json() == {"text": "", "words": 0}


async def test_fouten(client, admin, worker):
    jonas, _ = admin
    upload = {"file": ("x.png", b"x", "image/png")}
    assert (await client.post("/api/v1/tools/ocr", files=upload)).status_code == 401
    r = await client.post("/api/v1/tools/ocr", headers=jonas)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_input"
    worker["summary"] = {"state": "failed", "code": "ocr_bad_image"}
    r = await client.post("/api/v1/tools/ocr", files=upload, headers=jonas)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_image"
    worker["ocr"] = False
    r = await client.post("/api/v1/tools/ocr", files=upload, headers=jonas)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_ocr"
