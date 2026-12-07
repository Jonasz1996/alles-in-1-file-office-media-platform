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
        "/api/v1/tools/pdf/thumbs",
        data={"ids": node["id"], "opts": '{"height": 40}'},
        headers=jonas,
    )
    assert r.status_code == 200 and r.json()["pages"] == 4 and len(r.json()["thumbs"]) == 4

    r = await client.post(
        "/api/v1/tools/pdf/pages",
        files=[("files", ("x.pdf", b"geen pdf", "application/pdf"))],
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_unreadable"


async def test_pdf_ocr(client, admin, monkeypatch):
    """OCR: de router vraagt de mediaworker per pagina (hier vervangen), het werk legt de laag."""
    import pathlib
    import tempfile

    import pypdfium2 as pdfium

    from app.routers import pdf_tools
    from tests.tools.test_pdf_work import make_pdf

    jonas, _ = admin
    asked: list = []

    async def fake(settings, source, pages):
        asked.append(pages)
        return {str(i): [["Hallo", 0.1, 0.1, 0.3, 0.05]] for i in pages}

    monkeypatch.setattr(pdf_tools, "ocr_layers", fake)
    data = make_pdf(pathlib.Path(tempfile.mkdtemp()) / "a.pdf", 3).read_bytes()
    r = await client.post(
        "/api/v1/tools/pdf/ocr",
        files=[("files", ("scan.pdf", data, "application/pdf"))],
        data={"opts": '{"spec": "2-3"}'},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert asked == [[1, 2]]
    doc = pdfium.PdfDocument(r.content)
    assert "Hallo" not in doc[0].get_textpage().get_text_bounded()
    assert "Hallo" in doc[1].get_textpage().get_text_bounded()
    doc.close()

    # Met een wachtwoord: eerst eraf (de mediaworker opent de PDF zonder)
    r = await client.post(
        "/api/v1/tools/pdf/ocr",
        files=[("files", ("scan.pdf", data, "application/pdf"))],
        data={"opts": '{"password": "x"}'},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_ocr_locked"


async def test_pdf_inspect_en_geen_werkmap_achter(client, admin, settings):
    import pathlib
    import tempfile

    from app.storage import BlobStore
    from tests.tools.test_pdf_work import make_pdf

    jonas, _ = admin
    data = make_pdf(pathlib.Path(tempfile.mkdtemp()) / "a.pdf", 2).read_bytes()
    for op in ("inspect", "info"):
        r = await client.post(
            f"/api/v1/tools/pdf/{op}",
            files=[("files", ("a.pdf", data, "application/pdf"))],
            headers=jonas,
        )
        assert r.status_code == 200, r.text
    assert r.json() == {"pages": 2}
    tmp = BlobStore(settings.blob_dir).tmp
    assert not [p for p in tmp.iterdir() if p.is_dir()]  # info en inspect ruimen hun map op


async def test_zware_tools_een_per_gebruiker(client, admin):
    """Hooguit 1 zware tool per gebruiker en 2 op de server (pdf_tools.SLOTS): wie al iets laat
    rekenen, krijgt 429; een ander kan nog."""
    import pathlib
    import tempfile
    import uuid

    from app.routers import pdf_tools
    from tests.tools.test_pdf_work import make_pdf

    jonas, tokens = admin
    eva, _ = await person(client, jonas, "eva@example.org")
    data = make_pdf(pathlib.Path(tempfile.mkdtemp()) / "a.pdf", 2).read_bytes()

    async def rotate(headers):
        return await client.post(
            "/api/v1/tools/pdf/rotate",
            files=[("files", ("a.pdf", data, "application/pdf"))],
            data={"opts": '{"angle": 90}'},
            headers=headers,
        )

    slots = pdf_tools.SLOTS
    async with slots.hold(uuid.UUID(tokens["user"]["id"])):
        r = await rotate(jonas)
        assert r.status_code == 429 and r.json()["detail"]["code"] == "rate_limited"
        assert (await rotate(eva)).status_code == 200
        # Nog iemand bezig: de server is vol, ook voor Eva
        async with slots.hold(uuid.uuid4()):
            assert (await rotate(eva)).status_code == 429
    assert slots.users == {}
    assert (await rotate(jonas)).status_code == 200


def test_grenzen_uit_de_instellingen(monkeypatch):
    """PLATFORM_TOOLS_SLOTS_*: per gebruiker nooit meer dan op de node, minstens 1."""
    from app import toolslots
    from app.config import Settings

    slots = toolslots.ToolSlots()
    monkeypatch.setattr(toolslots, "SLOTS", slots)
    toolslots.configure_slots(Settings(tools_slots_total=4, tools_slots_per_user=2))
    assert (slots.total, slots.per_user) == (4, 2)
    toolslots.configure_slots(Settings(tools_slots_total=2, tools_slots_per_user=9))
    assert (slots.total, slots.per_user) == (2, 2)
    toolslots.configure_slots(Settings(tools_slots_total=0, tools_slots_per_user=0))
    assert (slots.total, slots.per_user) == (1, 1)


async def test_pdf_bijlagen_krijgen_hun_naam(client, admin):
    import io
    import pathlib
    import tempfile
    import zipfile

    import pikepdf

    from tests.tools.test_pdf_work import make_pdf

    jonas, _ = admin
    data = make_pdf(pathlib.Path(tempfile.mkdtemp()) / "a.pdf", 1).read_bytes()
    r = await client.post(
        "/api/v1/tools/pdf/attach",
        files=[
            ("files", ("offerte.pdf", data, "application/pdf")),
            ("files", ("prijzen.xlsx", b"PK\x03\x04", "application/octet-stream")),
            ("files", ("foto.jpg", b"\xff\xd8\xff", "image/jpeg")),
        ],
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert (
        "met bijlagen" in r.headers["content-disposition"]
        or "met%20bijlagen" in (r.headers["content-disposition"])
    )
    with pikepdf.open(io.BytesIO(r.content)) as pdf:
        assert sorted(pdf.attachments) == ["foto.jpg", "prijzen.xlsx"]
    r = await client.post(
        "/api/v1/tools/pdf/attachments",
        files=[("files", ("offerte.pdf", r.content, "application/pdf"))],
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    names = sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
    assert names == ["offerte (foto).jpg", "offerte (prijzen).xlsx"]
    r = await client.post(
        "/api/v1/tools/pdf/attachments",
        files=[("files", ("offerte.pdf", data, "application/pdf"))],
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_no_attachments"
