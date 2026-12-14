"""De PDF-bewerkingen met pikepdf (pdftools/pike.py, Stirling-achtig 7-12)."""

from __future__ import annotations

import io
import os

import pikepdf
import pytest
from PIL import Image

from app.pdftools import work
from tests.tools.test_pdf_work import make_pdf, pages_of


def run(op, sources, out, opts=None):
    out.mkdir(exist_ok=True)
    return work.run(
        {"op": op, "sources": [str(s) for s in sources], "out": str(out), "opts": opts or {}}
    )


def one(answer):
    assert "files" in answer, answer
    return answer["files"][0]["path"]


def test_wachtwoord_en_rechten(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2)
    path = one(run("protect", [src], tmp_path / "o", {"user_password": "geheim", "print": False}))
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(path)
    with pikepdf.open(path, password="geheim") as pdf:
        assert pdf.is_encrypted and not pdf.allow.print_highres and pdf.allow.extract
    # Er weer af met unlock (pdfium)
    assert one(run("unlock", [path], tmp_path / "u", {"password": "geheim"}))
    # Alleen rechten, zonder wachtwoord om te openen
    path = one(run("protect", [src], tmp_path / "r", {"owner_password": "baas", "copy": False}))
    with pikepdf.open(path) as pdf:
        assert not pdf.allow.extract
    assert run("protect", [src], tmp_path / "x", {}) == {"error": "invalid_input"}


def test_metadata(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    path = one(
        run(
            "metadata",
            [src],
            tmp_path / "o",
            {"title": "Offerte", "author": "Jonas", "producer": ""},
        )
    )
    with pikepdf.open(path) as pdf:
        assert str(pdf.docinfo["/Title"]) == "Offerte" and str(pdf.docinfo["/Author"]) == "Jonas"
        assert "/Producer" not in pdf.docinfo


def test_herstellen(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3)
    data = src.read_bytes()
    broken = tmp_path / "kapot.pdf"
    # De xref kapot: herstellen moet hem opnieuw opbouwen
    broken.write_bytes(data.replace(b"startxref", b"startxrof"))
    path = one(run("repair", [broken], tmp_path / "o"))
    assert pages_of(path) == 3


def test_opschonen_en_opmerkingen(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        js = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)"))
        pdf.Root.OpenAction = pdf.make_indirect(js)
        link = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[0, 0, 10, 10]
        )
        note = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[0, 0, 10, 10]
        )
        pdf.pages[0].obj.Annots = pikepdf.Array([pdf.make_indirect(link), pdf.make_indirect(note)])
        pdf.save(src)
    path = one(run("sanitize", [src], tmp_path / "o", {"links": True}))
    with pikepdf.open(path) as pdf:
        assert "/OpenAction" not in pdf.Root
        assert [str(a.Subtype) for a in pdf.pages[0].Annots] == ["/Text"]
    path = one(run("remove_annots", [src], tmp_path / "r"))
    with pikepdf.open(path) as pdf:
        assert "/Annots" not in pdf.pages[0].obj


def test_overlay_een_pagina_en_splitsen(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    layer = make_pdf(tmp_path / "b.pdf", 1)
    path = one(run("overlay", [src, layer], tmp_path / "o", {"mode": "under", "repeat": "cycle"}))
    assert pages_of(path) == 4
    path = one(run("single_page", [src], tmp_path / "s"))
    with pikepdf.open(path) as pdf:
        assert len(pdf.pages) == 1 and float(pdf.pages[0].mediabox[3]) == pytest.approx(4 * 280)
    answer = run("split_size", [src], tmp_path / "z", {"max_mb": 0.1})
    assert len(answer["files"]) == 1  # klein genoeg: één deel
    big = make_pdf(tmp_path / "groot.pdf", 6)

    imgs = [Image.frombytes("RGB", (300, 300), os.urandom(300 * 300 * 3)) for _ in range(6)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    big.write_bytes(buf.getvalue())
    assert big.stat().st_size > 300_000  # ruis comprimeert slecht
    answer = run("split_size", [big], tmp_path / "g", {"max_mb": 0.1})
    assert len(answer["files"]) >= 2
    assert sum(pages_of(f["path"]) for f in answer["files"]) == 6


def test_bijlagen_erin_en_eruit(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    (tmp_path / "in-1").write_text("datum;bedrag\n1;2\n")
    (tmp_path / "in-2").write_bytes(b"\x00\x01")
    answer = run(
        "attach",
        [src, tmp_path / "in-1", tmp_path / "in-2"],
        tmp_path / "o",
        {"names": ["a.pdf", "factuur.csv", "../factuur.csv"]},
    )
    path = one(answer)
    with pikepdf.open(path) as pdf:
        assert sorted(pdf.attachments) == ["factuur (2).csv", "factuur.csv"]
    files = run("attachments", [path], tmp_path / "x")["files"]
    assert sorted(f["suffix"] for f in files) == ["factuur", "factuur (2)"]
    data = {f["suffix"]: open(f["path"], "rb").read() for f in files}
    assert data["factuur"].startswith(b"datum;") and data["factuur (2)"] == b"\x00\x01"
    assert run("attachments", [src], tmp_path / "y") == {"error": "pdf_no_attachments"}
    assert run("attach", [src], tmp_path / "z", {"names": ["a.pdf"]}) == {"error": "invalid_input"}


def test_bladwijzers(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    toc = [
        {"title": "Inleiding", "level": 1, "page": 1},
        {"title": "Deel A", "level": 1, "page": 2},
        {"title": "A.1", "level": 2, "page": 3},
        {"title": "Slot", "level": 1, "page": 4},
    ]
    path = one(run("bookmarks", [src], tmp_path / "o", {"toc": toc}))
    found = run("inspect", [path], tmp_path / "i")["toc"]
    assert [(x["title"], x["level"], x["page"]) for x in found] == [
        ("Inleiding", 0, 1),
        ("Deel A", 0, 2),
        ("A.1", 1, 3),
        ("Slot", 0, 4),
    ]
    # Alles weg
    empty = one(run("bookmarks", [path], tmp_path / "e", {"toc": []}))
    assert run("inspect", [empty], tmp_path / "j")["toc"] == []
    bad = {"toc": [{"title": "X", "level": 1, "page": 9}]}
    assert run("bookmarks", [src], tmp_path / "b", bad) == {"error": "pdf_pages"}
    skip = {"toc": [{"title": "X", "level": 2, "page": 1}]}
    assert run("bookmarks", [src], tmp_path / "c", skip) == {"error": "invalid_input"}


def text_pdf(path, pages):
    """Een PDF met echte tekst (Helvetica): per pagina een lijst (maat, x, y, tekst)."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                           BaseFont=pikepdf.Name.Helvetica)
    )  # fmt: skip
    for items in pages:
        ops = "".join(f"BT /F1 {size} Tf {x} {y} Td ({text}) Tj ET\n" for size, x, y, text in items)
        page = pdf.add_blank_page(page_size=(595, 842))
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        page.Contents = pdf.make_stream(ops.encode("latin-1"))
    pdf.save(path)
    return path


def test_pdf_naar_word_excel_html_md(tmp_path):
    import csv
    import zipfile

    src = text_pdf(
        tmp_path / "f.pdf",
        [
            [
                (24, 50, 780, "Factuur 2026"),
                (11, 50, 740, "Omschrijving"),
                (11, 300, 740, "Bedrag"),
                (11, 50, 720, "Uren"),
                (11, 300, 720, "1.234,50"),
            ],
            [(11, 50, 780, "Bedankt voor uw vertrouwen.")],
        ],
    )
    docx = one(run("export", [src], tmp_path / "d", {"format": "docx"}))
    with zipfile.ZipFile(docx) as z:
        doc = z.read("word/document.xml").decode()
    assert "Factuur 2026" in doc and '<w:sz w:val="40"/>' in doc and "pageBreakBefore" in doc
    xlsx = one(run("export", [src], tmp_path / "x", {"format": "xlsx"}))
    with zipfile.ZipFile(xlsx) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        assert "xl/worksheets/sheet2.xml" in z.namelist()
    assert "<t>Omschrijving</t>" in sheet and "<t>Bedrag</t>" in sheet and "<v>1234.5</v>" in sheet
    rows = list(csv.reader(open(one(run("export", [src], tmp_path / "c", {"format": "csv"})),
                                encoding="utf-8-sig"), delimiter=";"))  # fmt: skip
    assert ["Uren", "1.234,50"] in rows
    html = open(one(run("export", [src], tmp_path / "h", {"format": "html"}))).read()
    assert "<h1>Factuur 2026</h1>" in html and '<hr class="pagina">' in html
    md = open(one(run("export", [src], tmp_path / "m", {"format": "md"}))).read()
    assert md.startswith("# Factuur 2026")
    empty = make_pdf(tmp_path / "scan.pdf", 1)
    assert run("export", [empty], tmp_path / "e", {"format": "docx"}) == {"error": "pdf_no_text"}
    assert run("export", [src], tmp_path / "z", {"format": "exe"}) == {"error": "invalid_input"}


def test_kleuren_scan_afbeeldingen_weg_en_javascript(tmp_path):
    import pypdfium2 as pdfium

    src = make_pdf(tmp_path / "a.pdf", 2)  # elke pagina één afbeelding
    for mode in ("invert", "gray", "bw", "sepia", "contrast"):
        path = one(run("recolor", [src], tmp_path / mode, {"mode": mode, "dpi": 72}))
        assert pages_of(path) == 2
    inv = pdfium.PdfDocument(one(run("recolor", [src], tmp_path / "i2", {"dpi": 72})))
    px = inv[0].render().to_pil().convert("RGB").getpixel((50, 50))
    assert px[1] > 140  # groen 100 omgekeerd = 155
    assert pages_of(one(run("scan", [src], tmp_path / "s", {"dpi": 72, "strength": "sterk"}))) == 2
    assert run("recolor", [src], tmp_path / "x", {"mode": "paars"}) == {"error": "invalid_input"}

    clean = one(run("remove_images", [src], tmp_path / "r"))
    with pikepdf.open(clean) as pdf:
        assert not pdf.pages[0].get_images()
    assert run("remove_images", [clean], tmp_path / "r2") == {"error": "pdf_no_images"}

    with pikepdf.open(src) as pdf:
        pdf.Root.OpenAction = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS="app.alert('hoi')")
        pdf.save(tmp_path / "js.pdf")
    text = open(one(run("javascript", [tmp_path / "js.pdf"], tmp_path / "j"))).read()
    assert "Bij openen" in text and "app.alert('hoi')" in text
    text = open(one(run("javascript", [src], tmp_path / "j2"))).read()
    assert text.startswith("Geen JavaScript")
