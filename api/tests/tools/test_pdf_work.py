"""PDF-tools: de bewerkingen zelf (app/pdftools/work.py), zonder de server."""

from __future__ import annotations

import io

import pypdfium2 as pdfium
import pytest
from PIL import Image

from app.pdftools import work


def make_pdf(path, pages=5):
    """Een PDF met pages pagina's, elk met een eigen grijswaarde en zijn nummer in de tekst."""
    imgs = [Image.new("RGB", (200, 280), (i * 40 % 255, 100, 150)) for i in range(pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:], resolution=72.0)
    path.write_bytes(buf.getvalue())
    return path


def pages_of(path):
    doc = pdfium.PdfDocument(str(path))
    try:
        return len(doc)
    finally:
        doc.close()


def run(op, sources, tmp_path, **opts):
    out = tmp_path / f"out-{op}"
    out.mkdir(exist_ok=True)
    return work.run({"op": op, "sources": [str(s) for s in sources], "out": str(out), "opts": opts})


def test_spec():
    assert work.parse_spec("", 3) == [0, 1, 2]
    assert work.parse_spec("3,1-2", 5) == [2, 0, 1]
    assert work.parse_spec("4-", 5) == [3, 4]
    assert work.parse_spec("3-1", 5) == [2, 1, 0]
    assert work.parse_spec("r", 3) == [2, 1, 0]
    with pytest.raises(work.Fail):
        work.parse_spec("9", 5)


def test_bewerkingen(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 5)
    b = make_pdf(tmp_path / "b.pdf", 2)
    img = tmp_path / "foto.png"
    Image.new("RGBA", (300, 100), (255, 0, 0, 128)).save(img)

    r = run("merge", [a, b, img], tmp_path)
    assert pages_of(r["files"][0]["path"]) == 8

    r = run("pages", [a], tmp_path, spec="5,1")
    assert pages_of(r["files"][0]["path"]) == 2

    r = run("remove", [a], tmp_path, spec="2-3")
    assert pages_of(r["files"][0]["path"]) == 3

    r = run("split", [a], tmp_path, mode="ranges", spec="1-2,3-5")
    assert [f["suffix"] for f in r["files"]] == ["p1-2", "p3-5"]
    r = run("split", [a], tmp_path, mode="every", n=2)
    assert len(r["files"]) == 3

    r = run("rotate", [a], tmp_path, angle=90, spec="1")
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert doc[0].get_rotation() == 90 and doc[1].get_rotation() == 0
    doc.close()

    r = run("images", [img, img], tmp_path, size="a4", margin=10)
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert len(doc) == 2 and abs(doc.get_page_size(0)[0] - 595.28) < 2
    doc.close()

    r = run("to_images", [a], tmp_path, format="jpg", dpi=72, spec="1-2")
    assert [f["suffix"] for f in r["files"]] == ["p1", "p2"]

    r = run("compress", [a], tmp_path, dpi=72, quality=50)
    assert pages_of(r["files"][0]["path"]) == 5

    r = run("stamp", [a], tmp_path, kind="numbers", text="{n} / {total}")
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert doc[1].get_textpage().get_text_bounded().strip() == "2 / 5"
    doc.close()
    r = run("stamp", [a], tmp_path, kind="text", text="CONCEPT", position="center")
    assert "files" in r

    r = run("text", [a], tmp_path)
    assert r["files"][0]["path"].endswith(".txt")

    assert run("pages", [a], tmp_path, spec="99") == {"error": "pdf_pages"}
    junk = tmp_path / "x.pdf"
    junk.write_bytes(b"%PDF-1.4 kapot")
    assert run("pages", [junk], tmp_path)["error"] == "pdf_unreadable"
    assert work.run({"op": "info", "sources": [str(a)], "opts": {}}) == {"pages": 5}
