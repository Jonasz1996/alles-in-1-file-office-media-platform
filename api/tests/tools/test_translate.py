"""Vertalen: de vorm van bestanden blijft, en de routes met een nep-LibreTranslate."""

from __future__ import annotations

import httpx
import pytest

from app.translate import engine, files

pytestmark = pytest.mark.anyio

SRT = """1
00:00:01,000 --> 00:00:02,000
Hallo wereld
tweede regel

2
00:00:03,000 --> 00:00:04,000
Tot ziens
"""


def test_srt_vorm():
    parts, template = files.segments("srt", SRT)
    assert parts == ["Hallo wereld\ntweede regel", "Tot ziens"]
    assert files.rebuild(template, [p.upper() for p in parts]) == SRT.replace(
        "Hallo wereld\ntweede regel", "HALLO WERELD\nTWEEDE REGEL"
    ).replace("Tot ziens", "TOT ZIENS")


def test_md_codeblok_blijft():
    text = "# Titel\n\nEen zin.\n\n```\ncode hier\n```\n"
    parts, template = files.segments("md", text)
    assert parts == ["# Titel", "Een zin."]
    assert "code hier" in files.rebuild(template, parts)


def fake(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/languages":
        return httpx.Response(200, json=[{"code": "nl", "name": "Dutch", "targets": ["en"]}])
    import json

    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "translatedText": [f"[{body['target']}]{q}" for q in body["q"]],
            "detectedLanguage": [{"language": "nl", "confidence": 90}],
        },
    )


async def test_motor_batches():
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    lib = engine.Libre(engine.Conf(url="http://lt", key=None), client)
    out, detected = await lib.translate(["a" * 3000, "b" * 3000, "c"], "auto", "en")
    assert [o[:5] for o in out] == ["[en]a", "[en]b", "[en]c"] and detected == "nl"
    await client.aclose()


async def test_routes(client, admin, monkeypatch):
    jonas, _ = admin
    monkeypatch.setattr(engine, "STATS", engine.Stats())
    r = await client.get("/api/v1/tools/translate/config", headers=jonas)
    assert r.json()["configured"] is False
    r = await client.post(
        "/api/v1/tools/translate", json={"text": "hallo", "target": "en"}, headers=jonas
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "translate_off"

    real = engine.Libre.__init__

    def init(self, conf, client=None):
        real(self, conf, httpx.AsyncClient(transport=httpx.MockTransport(fake)))

    monkeypatch.setattr(engine.Libre, "__init__", init)
    r = await client.put(
        "/api/v1/tools/translate/config", json={"url": "http://lt:5000"}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert r.json()["languages"][0]["code"] == "nl"

    r = await client.post(
        "/api/v1/tools/translate",
        json={"text": "hallo\n\nwereld", "target": "en"},
        headers=jonas,
    )
    assert r.json() == {"text": "[en]hallo\n\n[en]wereld", "detected": "nl"}
    # Tellers voor /metrics (punt 118): de fout van daarnet en nu de tekens van twee alinea's
    assert engine.STATS.failed == {("text", "translate_off"): 1}
    assert engine.STATS.requests == {"text": 1} and engine.STATS.chars == {"text": 11}

    r = await client.post(
        "/api/v1/tools/translate/file",
        files={"file": ("film.srt", SRT.encode(), "text/plain")},
        data={"target": "en"},
        headers=jonas,
    )
    assert r.status_code == 200
    assert "[en]Tot ziens" in r.text and "00:00:03,000 --> 00:00:04,000" in r.text
    assert "film.en.srt" in r.headers["content-disposition"]

    from tests.test_files import put, root

    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "notities.txt", b"hallo")).json()
    r = await client.post(
        "/api/v1/tools/translate/file",
        data={"id": node["id"], "target": "en", "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "notities.en.txt"


def _zip(parts: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


DOCX_XML = (
    b'<?xml version="1.0"?><w:document xmlns:w="w"><w:body>'
    b'<w:p><w:pPr><w:pStyle w:val="Kop1"/></w:pPr><w:r><w:t>Hallo </w:t></w:r>'
    b"<w:r><w:rPr><w:b/></w:rPr><w:t>wereld &amp; zo</w:t></w:r></w:p>"
    b"<w:p><w:r><w:t></w:t></w:r></w:p>"
    b"<w:p><w:r><w:t>Tot ziens</w:t></w:r></w:p>"
    b"</w:body></w:document>"
)
ODT_XML = (
    b'<?xml version="1.0"?><office:document-content xmlns:office="o" xmlns:text="t">'
    b'<office:body><office:text><text:h text:outline-level="1">Titel</text:h>'
    b'<text:p text:style-name="P1">Een<text:s/><text:span>zin</text:span></text:p>'
    b"</office:text></office:body></office:document-content>"
)


def test_docx_en_odt_per_alinea():
    import io
    import zipfile

    from app.translate import files

    data = _zip({"[Content_Types].xml": b"<x/>", "word/document.xml": DOCX_XML})
    doc = files.Document("docx", data)
    assert doc.parts() == ["Hallo wereld & zo", "Tot ziens"]
    out = doc.rebuild(["Hello world & so", "Goodbye"])
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml")
    # De stijl van de alinea blijft, de tekst komt in het eerste stuk
    assert b'<w:pStyle w:val="Kop1"/>' in xml
    assert b'<w:t xml:space="preserve">Hello world &amp; so</w:t>' in xml
    assert b"Goodbye" in xml and b"Tot ziens" not in xml
    assert zipfile.ZipFile(io.BytesIO(out)).read("[Content_Types].xml") == b"<x/>"

    data = _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": ODT_XML})
    doc = files.Document("odt", data)
    assert doc.parts() == ["Titel", "Een zin"]
    xml = zipfile.ZipFile(io.BytesIO(doc.rebuild(["Title", "A sentence"]))).read("content.xml")
    assert b'<text:h text:outline-level="1">Title</text:h>' in xml
    assert b'<text:p text:style-name="P1">A sentence</text:p>' in xml

    import pytest as _pytest

    with _pytest.raises(files.DocError):
        files.Document("docx", b"geen zip")


async def test_docx_vertalen_en_pdf_uit_de_index(client, admin, monkeypatch, settings):
    from app.translate import engine as eng

    jonas, _ = admin

    class Motor:
        async def translate(self, parts, source, target):
            return [f"[{target}]{p}" for p in parts], "nl"

    monkeypatch.setattr(eng, "pick", lambda settings, conf: Motor())
    docx = _zip({"word/document.xml": DOCX_XML})
    r = await client.post(
        "/api/v1/tools/translate/file",
        files={"file": ("brief.docx", docx, "application/octet-stream")},
        data={"target": "en"},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert "brief.en.docx" in r.headers["content-disposition"]
    assert r.headers["content-type"].startswith("application/vnd.openxml")

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine
    from app.models import BlobText, Node
    from tests.test_files import put, root

    home = (await root(client, jonas))["folder"]["id"]
    # Een docx uit Bestanden, opgeslagen ernaast
    brief = (await put(client, jonas, home, "brief.docx", docx)).json()
    r = await client.post(
        "/api/v1/tools/translate/file",
        data={"id": brief["id"], "target": "en", "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "brief.en.docx"
    pdf = (await put(client, jonas, home, "rapport.pdf", b"%PDF-1.4 nep")).json()
    from app.routers import translate as route

    async def geen_ocr(settings, user_id, path):
        return ""

    monkeypatch.setattr(route, "_pdf_ocr", geen_ocr)
    r = await client.post(
        "/api/v1/tools/translate/file", data={"id": pdf["id"], "target": "en"}, headers=jonas
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "translate_no_text"
    async with async_sessionmaker(get_engine(settings))() as db:
        import uuid

        node = await db.get(Node, uuid.UUID(pdf["id"]))
        db.add(BlobText(blob_sha=node.blob_id, body="Eerste alinea\n\nTweede"))
        await db.commit()
    r = await client.post(
        "/api/v1/tools/translate/file",
        data={"id": pdf["id"], "target": "en", "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "rapport.en.docx"
    # De tekstlaag van de PDF zelf gaat voor (via de worker)

    async def laag(path):
        return "Uit de tekstlaag"

    monkeypatch.setattr(route, "_pdf_text", laag)
    r = await client.post(
        "/api/v1/tools/translate/file", data={"id": pdf["id"], "target": "en"}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert "rapport.en.docx" in r.headers["content-disposition"]
    assert _docx_text(r.content) == ["[en]Uit de tekstlaag"]
    # Een scan zonder tekstlaag en zonder OCR in de index: nu herkennen; ook als upload

    async def niets(path):
        return ""

    async def herkend(settings, user_id, path):
        assert path.read_bytes() == b"%PDF-1.4 scan"
        return "Gescande regel die\ndoorloopt.\fPagina twee"

    monkeypatch.setattr(route, "_pdf_text", niets)
    monkeypatch.setattr(route, "_pdf_ocr", herkend)
    r = await client.post(
        "/api/v1/tools/translate/file",
        files={"file": ("scan.pdf", b"%PDF-1.4 scan", "application/pdf")},
        data={"target": "en"},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert "scan.en.docx" in r.headers["content-disposition"]
    assert _docx_text(r.content) == ["[en]Gescande regel die doorloopt.", "[en]Pagina twee"]
    assert b'w:type="page"' in _zip_read(r.content)


def _zip_read(data: bytes) -> bytes:
    import io
    import zipfile

    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")


def _docx_text(data: bytes) -> list[str]:
    from app.translate import files

    return files.Document("docx", data).parts()


def test_pdf_alineas():
    from app.translate import files

    text = (
        "Titel\n\nEen lange regel die verder-\ngaat op de volgende regel.\n"
        "- punt een\n- punt twee\fP2"
    )
    assert files.pdf_pages(text) == [
        [
            "Titel",
            "Een lange regel die verdergaat op de volgende regel.",
            "- punt een",
            "- punt twee",
        ],
        ["P2"],
    ]
