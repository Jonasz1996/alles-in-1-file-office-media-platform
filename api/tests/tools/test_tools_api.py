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


async def test_pdf_tools(client, admin):
    from tests.test_files import put, root
    from tests.tools.test_pdf_work import make_pdf

    jonas, _ = admin
    import pathlib
    import tempfile

    tmp = pathlib.Path(tempfile.mkdtemp())
    data = make_pdf(tmp / "a.pdf", 4).read_bytes()

    # Van de computer: het resultaat als download
    r = await client.post(
        "/api/v1/tools/pdf/pages",
        files=[("files", ("rapport.pdf", data, "application/pdf"))],
        data={"opts": '{"spec": "4,1"}'},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    assert (
        "rapport (pagina" in r.headers["content-disposition"]
        or "rapport%20%28pagina" in (r.headers["content-disposition"])
    )

    # Splitsen: meerdere bestanden -> een zip
    r = await client.post(
        "/api/v1/tools/pdf/split",
        files=[("files", ("rapport.pdf", data, "application/pdf"))],
        data={"opts": '{"mode": "each"}'},
        headers=jonas,
    )
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"

    # Uit Bestanden en opslaan naast het origineel
    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "rapport.pdf", data)).json()
    r = await client.post(
        "/api/v1/tools/pdf/rotate",
        data={"ids": node["id"], "opts": '{"angle": 90}', "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    [made] = r.json()["nodes"]
    assert made["name"] == "rapport (gedraaid).pdf" and made["parent_id"] == home

    # Logo erop: de afbeelding (upload) komt eerst, het PDF uit Bestanden; de naam van de PDF
    import io

    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (40, 20), "red").save(png, "PNG")
    r = await client.post(
        "/api/v1/tools/pdf/add_image",
        files=[("files", ("logo.png", png.getvalue(), "image/png"))],
        data={"ids": node["id"], "opts": '{"position": "top-left"}', "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["nodes"][0]["name"] == "rapport (met afbeelding).pdf"

    r = await client.post("/api/v1/tools/pdf/info", data={"ids": node["id"]}, headers=jonas)
    assert r.json() == {"pages": 4}

    r = await client.post(
        "/api/v1/tools/pdf/pages",
        files=[("files", ("x.pdf", b"geen pdf", "application/pdf"))],
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_unreadable"
