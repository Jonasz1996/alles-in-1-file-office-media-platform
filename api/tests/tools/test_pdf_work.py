"""PDF-tools: de bewerkingen zelf (app/pdftools/work.py), zonder de server."""

from __future__ import annotations

import io
from pathlib import Path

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
    assert work.parse_spec("even", 5) == [1, 3]
    assert work.parse_spec("Oneven", 5) == [0, 2, 4]
    assert work.parse_spec("odd, 2", 3) == [0, 2, 1]
    with pytest.raises(work.Fail):
        work.parse_spec("even", 1)  # geen even pagina's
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


def ink_box(path, index=0, scale=0.2):
    """Waar het donkere zit op een gerenderde pagina (in pixels), of None."""
    doc = pdfium.PdfDocument(str(path))
    try:
        img = doc[index].render(scale=scale).to_pil().convert("L")
        return img.size, img.point(lambda v: 255 if v < 128 else 0).getbbox()
    finally:
        doc.close()


def test_extra_bewerkingen(tmp_path):
    """Deel 8: wat Stirling PDF nog meer kon."""
    a = make_pdf(tmp_path / "a.pdf", 4)  # 200 x 280 pt per pagina
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (0, 0, 0, 255)).save(logo)

    # Bijsnijden: 10 mm boven eraf, alleen pagina 1
    r = run("crop", [a], tmp_path, top=10, spec="1")
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert round(doc.get_page_size(0)[1]) == round(280 - 10 * 72 / 25.4)
    assert round(doc.get_page_size(1)[1]) == 280
    doc.close()
    assert run("crop", [a], tmp_path, left=100)["error"] == "pdf_pages"  # niets meer over

    # 2 per vel: liggend A4; 4 per vel: staand A4
    r = run("nup", [a], tmp_path, n=2)
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert len(doc) == 2 and doc.get_page_size(0)[0] > doc.get_page_size(0)[1]
    doc.close()
    r = run("nup", [a], tmp_path, n=4)
    assert pages_of(r["files"][0]["path"]) == 1 and r["files"][0]["suffix"] == "4 per vel"
    assert run("nup", [a], tmp_path, n=3)["error"] == "invalid_input"

    # Schalen naar A4, ook een gedraaide pagina (die wordt liggend)
    rot = tmp_path / "rot.pdf"
    doc = pdfium.PdfDocument(str(a))
    doc[1].set_rotation(90)
    doc.save(str(rot))
    doc.close()
    r = run("scale", [rot], tmp_path, size="a4")
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    w0, h0 = doc.get_page_size(0)
    w1, h1 = doc.get_page_size(1)
    assert (round(w0), round(h0)) == (595, 842) and (round(w1), round(h1)) == (842, 595)
    doc.close()
    size, box = ink_box(r["files"][0]["path"])
    assert box is not None and box[3] - box[1] > size[1] * 0.9  # de pagina vult de hoogte

    # Lege pagina's weg
    blank = tmp_path / "leeg.pdf"
    buf = io.BytesIO()
    page = Image.new("RGB", (200, 280), (90, 90, 90))
    white = Image.new("RGB", (200, 280), "white")
    page.save(buf, "PDF", save_all=True, append_images=[white, page, white], resolution=72.0)
    blank.write_bytes(buf.getvalue())
    r = run("blank", [blank], tmp_path)
    assert pages_of(r["files"][0]["path"]) == 2 and r["files"][0]["suffix"] == "2 weg"

    # De afbeeldingen eruit: per pagina één (Pillow schrijft ze als JPEG)
    r = run("extract_images", [a], tmp_path, spec="2-3")
    assert [f["suffix"] for f in r["files"]] == ["p2-1", "p3-1"]
    assert all(f["path"].endswith(".jpg") for f in r["files"])
    assert run("extract_images", [_text_pdf(tmp_path)], tmp_path) == {"error": "pdf_no_images"}

    # Een logo erop: rechtsonder, 40 mm breed; de afbeelding mag ook eerst komen
    page = white_pdf(tmp_path)
    r = run("add_image", [logo, page], tmp_path, position="bottom-right", width=40, margin=10)
    size, box = ink_box(r["files"][0]["path"], scale=1)
    mm = 72 / 25.4
    assert box is not None
    assert abs(box[2] - (595 - 10 * mm)) < 2 and abs(box[0] - (595 - 50 * mm)) < 2
    assert abs(box[3] - (842 - 10 * mm)) < 2
    assert run("add_image", [a, a], tmp_path)["error"] == "invalid_input"


def white_pdf(tmp_path):
    path = tmp_path / "wit.pdf"
    buf = io.BytesIO()
    Image.new("RGB", (595, 842), "white").save(buf, "PDF", resolution=72.0)
    path.write_bytes(buf.getvalue())
    return path


def _text_pdf(tmp_path):
    """Een PDF zonder afbeeldingen: alleen tekst (via de stempel op een nieuwe pagina)."""
    doc = pdfium.PdfDocument.new()
    doc.new_page(200, 200).close()
    path = tmp_path / "tekst.pdf"
    doc.save(str(path))
    doc.close()
    return path


def test_ocr_tekstlaag(tmp_path):
    """De tekstlaag van OCR (de woorden komen van de mediaworker; hier vast): onzichtbaar, op de
    plek van het vak, ook op een gedraaide pagina."""
    a = make_pdf(tmp_path / "scan.pdf", 2)  # 200 x 280 pt
    doc = pdfium.PdfDocument(str(a))
    doc[1].set_rotation(90)
    doc.save(str(tmp_path / "scan2.pdf"))
    doc.close()
    words = [["Factuur", 0.1, 0.1, 0.4, 0.05], ["2026", 0.55, 0.1, 0.2, 0.05]]
    r = run("ocr", [tmp_path / "scan2.pdf"], tmp_path, layers={"0": words, "1": words})
    assert r["files"][0]["suffix"] == "OCR"
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    for i in range(2):
        page = doc[i]
        tp = page.get_textpage()
        assert "Factuur" in tp.get_text_bounded() and "2026" in tp.get_text_bounded()
        # Waar staat "Factuur", zoals je de pagina ziet? Linksboven (10 % van links en boven)
        vw, vh = page.get_size()
        hits = tp.search("Factuur")
        first = hits.get_next()
        assert first is not None
        left, bottom, right, top = tp.get_charbox(first[0])  # coördinaten van de pagina zelf
        cx, cy = (left + right) / 2, (bottom + top) / 2
        if page.get_rotation() == 90:  # naar hoe je hem ziet (90° met de klok mee)
            cx, cy = cy, 200 - cx
        assert 0.1 <= cx / vw <= 0.2, (i, cx / vw)
        assert 0.08 <= 1 - cy / vh <= 0.17, (i, 1 - cy / vh)
        tp.close()
    doc.close()
    # Het beeld blijft hetzelfde: de tekstlaag is onzichtbaar
    assert ink_box(tmp_path / "scan2.pdf", 0) == ink_box(r["files"][0]["path"], 0)
    assert run("ocr", [a], tmp_path, layers={"9": words})["error"] == "pdf_pages"
    assert run("ocr", [a], tmp_path)["error"] == "invalid_input"


def test_flatten(tmp_path):
    """Een opmerking (vierkant) wordt deel van de pagina: geen annotatie meer, wel nog te zien."""
    import ctypes

    import pypdfium2.raw as c

    doc = pdfium.PdfDocument.new()
    page = doc.new_page(200, 200)
    annot = c.FPDFPage_CreateAnnot(page.raw, c.FPDF_ANNOT_SQUARE)
    rect = c.FS_RECTF(20, 180, 180, 20)
    c.FPDFAnnot_SetRect(annot, ctypes.byref(rect))
    c.FPDFAnnot_SetColor(annot, c.FPDFANNOT_COLORTYPE_InteriorColor, 0, 0, 0, 255)
    c.FPDFAnnot_SetColor(annot, c.FPDFANNOT_COLORTYPE_Color, 0, 0, 0, 255)
    # Met een eigen uiterlijk (zoals echte opmerkingen dat hebben): een zwart vlak
    ap = "0 0 0 rg 20 20 160 160 re f\x00".encode("utf-16-le")
    wide = ctypes.cast(ctypes.c_char_p(ap), ctypes.POINTER(c.FPDF_WCHAR))
    assert c.FPDFAnnot_SetAP(annot, c.FPDF_ANNOT_APPEARANCEMODE_NORMAL, wide)
    c.FPDFPage_CloseAnnot(annot)
    page.close()
    src = tmp_path / "opmerking.pdf"
    doc.save(str(src))
    doc.close()

    r = run("flatten", [src], tmp_path)
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert c.FPDFPage_GetAnnotCount(doc[0].raw) == 0
    doc.close()
    _size, box = ink_box(r["files"][0]["path"], scale=1)
    assert box is not None


def test_inspect(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3)
    doc = pdfium.PdfDocument(str(a))
    page = doc[0]
    import ctypes

    import pypdfium2.raw as c

    font = c.FPDFText_LoadStandardFont(doc.raw, b"Helvetica")
    obj = c.FPDFPageObj_CreateTextObj(doc.raw, font, ctypes.c_float(12))
    wide = "Hallo\x00".encode("utf-16-le")
    c.FPDFText_SetText(obj, ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR)))
    c.FPDFPage_InsertObject(page.raw, obj)
    page.gen_content()
    page.close()
    doc.save(str(tmp_path / "b.pdf"))
    doc.close()

    got = work.run({"op": "inspect", "sources": [str(tmp_path / "b.pdf")], "opts": {}})
    assert got["pages"] == 3 and got["version"] >= 13
    assert got["page_sizes"] == [{"size": "71 × 99 mm", "count": 3}]
    assert got["fonts"] == [{"name": "Helvetica", "embedded": False}]
    assert got["encrypted"] is False and got["permissions"] is None
    assert got["form"] is None and got["signatures"] == 0 and got["attachments"] == 0
    assert isinstance(got["toc"], list)
    junk = tmp_path / "x.pdf"
    junk.write_bytes(b"%PDF-1.4 kapot")
    assert work.run({"op": "inspect", "sources": [str(junk)], "opts": {}}) == {
        "error": "pdf_unreadable"
    }


def test_insert(tmp_path):
    """Pagina's van de tweede PDF in de eerste, na een gekozen pagina."""
    main = make_pdf(tmp_path / "main.pdf", 3)
    extra = tmp_path / "extra.pdf"
    doc = pdfium.PdfDocument.new()
    for w in (100, 110, 120):
        doc.new_page(w, 100)
    doc.save(extra)

    def widths(answer):
        out = pdfium.PdfDocument(answer["files"][0]["path"])
        try:
            return [round(out[i].get_size()[0]) for i in range(len(out))]
        finally:
            out.close()

    assert widths(run("insert", [main, extra], tmp_path, after=1, spec="3,1")) == [
        200, 120, 100, 200, 200,
    ]  # fmt: skip
    assert widths(run("insert", [main, extra], tmp_path, after=0, spec="2"))[0] == 110
    assert widths(run("insert", [main, extra], tmp_path, after=99))[3:] == [100, 110, 120]
    assert run("insert", [main, extra], tmp_path, spec="9") == {"error": "pdf_pages"}


def _stamped_pdf(tmp_path, text="GEHEIM 1234", rotate=0):
    """Een PDF met echte tekst (via stamp), eventueel met een gedraaide pagina."""
    src = make_pdf(tmp_path / "leeg.pdf", 2)
    r = run("stamp", [src], tmp_path, kind="text", text=text, position="center", size=30)
    path = Path(r["files"][0]["path"])
    if rotate:
        doc = pdfium.PdfDocument(str(path))
        doc[0].set_rotation(rotate)
        target = tmp_path / f"rot{rotate}.pdf"
        doc.save(str(target))
        doc.close()
        path = target
    return path


def _text_of(path, i):
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[i]
        return page.get_textpage().get_text_bounded()
    finally:
        doc.close()


def test_weglakken(tmp_path):
    for rotate in (0, 90):
        src = _stamped_pdf(tmp_path, rotate=rotate)
        assert "GEHEIM" in _text_of(src, 0)
        r = run("redact", [src], tmp_path, find=["geheim"])
        out = Path(r["files"][0]["path"])
        assert pages_of(out) == 2
        assert "GEHEIM" not in _text_of(out, 0) and "GEHEIM" not in _text_of(out, 1)
        # Het beeld is echt zwart waar de tekst stond (midden van de pagina zoals je hem ziet)
        doc = pdfium.PdfDocument(str(out))
        img = doc[0].render(scale=1).to_pil().convert("L")
        w, h = img.size
        assert min(img.getpixel((w // 2 + dx, h // 2)) for dx in range(-5, 6)) < 20
        doc.close()
    # Een vak zonder zoekwoord: alleen die pagina wordt een beeld, de andere blijft tekst
    src = _stamped_pdf(tmp_path)
    r = run("redact", [src], tmp_path, boxes=[{"page": 2, "x": 0, "y": 0, "w": 0.5, "h": 0.5}])
    out = Path(r["files"][0]["path"])
    assert "GEHEIM" in _text_of(out, 0) and "GEHEIM" not in _text_of(out, 1)
    assert run("redact", [src], tmp_path, find=["nergens"]) == {"error": "pdf_redact_none"}
    bad = [{"page": 3, "x": 0, "y": 0, "w": 1, "h": 1}]
    assert run("redact", [src], tmp_path, boxes=bad) == {"error": "invalid_input"}


def test_metadata_eraf(tmp_path):
    src = tmp_path / "meta.pdf"
    imgs = [Image.new("RGB", (200, 280), "white") for _ in range(3)]
    imgs[0].save(
        src, "PDF", save_all=True, append_images=imgs[1:], author="Jonas Geheim", title="Intern"
    )
    assert work.inspect([str(src)], {})["metadata"]["Author"] == "Jonas Geheim"
    r = run("strip_meta", [src], tmp_path)
    out = r["files"][0]["path"]
    assert pages_of(out) == 3
    meta = work.inspect([out], {})["metadata"]
    assert "Jonas" not in str(meta) and "Intern" not in str(meta)


def test_paginavoorbeelden(tmp_path):
    """thumbs: per pagina een kleine JPEG als data-URL, met de gevraagde hoogte."""
    import base64
    import io

    import pypdfium2 as pdfium
    from PIL import Image

    doc = pdfium.PdfDocument.new()
    doc.new_page(200, 400)
    doc.new_page(400, 200)
    src = tmp_path / "twee.pdf"
    doc.save(src)
    answer = work.run({"op": "thumbs", "sources": [str(src)], "opts": {"height": 80}})
    assert answer["pages"] == 2 and len(answer["thumbs"]) == 2
    sizes = []
    for url in answer["thumbs"]:
        assert url.startswith("data:image/jpeg;base64,")
        sizes.append(Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).size)
    assert sizes == [(40, 80), (160, 80)]
    assert work.run({"op": "thumbs", "sources": [str(src)], "opts": {"height": "x"}}) == {
        "error": "invalid_input"
    }
    # In stukken: vanaf de tweede pagina, één stuk
    opts = {"height": 80, "start": 1, "count": 1}
    part = work.run({"op": "thumbs", "sources": [str(src)], "opts": opts})
    assert part == {"pages": 2, "start": 1, "thumbs": answer["thumbs"][1:]}
    first = work.run({"op": "thumbs", "sources": [str(src)], "opts": {"height": 80, "count": 1}})
    assert first["start"] == 0 and first["thumbs"] == answer["thumbs"][:1]
    past = work.run({"op": "thumbs", "sources": [str(src)], "opts": {"start": 5}})
    assert past["thumbs"] == [] and past["pages"] == 2


def test_pixelgrens_bij_tekenen(tmp_path, monkeypatch):
    """Een reuzenpagina wordt kleiner getekend (niet de werker laten vallen), en bij kleiner maken
    blijft de paginamaat gelijk."""
    import pypdfium2 as pdfium
    from PIL import Image

    monkeypatch.setattr(work, "MAX_RENDER_PIXELS", 1_000_000)
    monkeypatch.setattr(work, "MAX_RENDER_SIDE", 2000)
    doc = pdfium.PdfDocument.new()
    doc.new_page(3000, 3000)  # ruim 1 m: op 300 dpi 12500 px breed
    doc.new_page(3000, 2)  # lang en smal
    src = tmp_path / "groot.pdf"
    doc.save(src)

    out = tmp_path / "beelden"
    out.mkdir()
    answer = work.run(
        {"op": "to_images", "sources": [str(src)], "out": str(out), "opts": {"dpi": 300}}
    )
    sizes = [Image.open(f["path"]).size for f in answer["files"]]
    assert sizes[0] == (1000, 1000)
    assert sizes[1][0] == 2000

    out2 = tmp_path / "klein"
    out2.mkdir()
    answer = work.run(
        {"op": "compress", "sources": [str(src)], "out": str(out2), "opts": {"dpi": 300}}
    )
    small = pdfium.PdfDocument(answer["files"][0]["path"])
    assert [round(x) for x in small.get_page_size(0)] == [3000, 3000]


def test_draaien_per_pagina(tmp_path):
    """pages: elke pagina een eigen hoek; 0 laat staan; onzin is invalid_input."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for _ in range(3):
        doc.new_page(200, 300)
    src = tmp_path / "drie.pdf"
    doc.save(src)
    out = tmp_path / "uit"
    out.mkdir()
    answer = work.run(
        {
            "op": "rotate",
            "sources": [str(src)],
            "out": str(out),
            "opts": {"pages": {"1": 90, "2": 0, "3": 180}},
        }
    )
    done = pdfium.PdfDocument(answer["files"][0]["path"])
    assert [done[i].get_rotation() for i in range(3)] == [90, 0, 180]
    for bad in ({"4": 90}, {"1": 45}, {"1": 0}, [1], {"x": 90}):
        assert work.run(
            {"op": "rotate", "sources": [str(src)], "out": str(out), "opts": {"pages": bad}}
        ) == {"error": "invalid_input"}


def _widths_pdf(path, widths):
    doc = pdfium.PdfDocument.new()
    for w in widths:
        doc.new_page(w, 300)
    doc.save(str(path))
    return path


def _widths(answer):
    doc = pdfium.PdfDocument(answer["files"][0]["path"])
    try:
        return [round(doc[i].get_width()) for i in range(len(doc))]
    finally:
        doc.close()


def test_dubbelzijdig_samenvoegen(tmp_path):
    """Voorkanten 1-3, achterkanten van achter naar voor gescand: 1, 1b, 2, 2b, 3, 3b."""
    fronts = _widths_pdf(tmp_path / "voor.pdf", [101, 102, 103])
    backs = _widths_pdf(tmp_path / "achter.pdf", [203, 202, 201])
    assert _widths(run("merge", [fronts, backs], tmp_path, interleave=True)) == [
        101,
        201,
        102,
        202,
        103,
        203,
    ]
    in_order = _widths_pdf(tmp_path / "achter2.pdf", [201, 202])
    assert _widths(run("merge", [fronts, in_order], tmp_path, interleave=True, reverse=False)) == [
        101,
        201,
        102,
        202,
        103,
    ]
    for bad in ({"reverse": "ja"},):
        assert run("merge", [fronts, backs], tmp_path, interleave=True, **bad) == {
            "error": "invalid_input"
        }
    assert run("merge", [fronts], tmp_path, interleave=True) == {"error": "invalid_input"}


def test_lege_paginas_invoegen(tmp_path):
    """Na pagina 1 en 3 een lege pagina, even groot als die ervoor; leeg bereik = na elke."""
    src = _widths_pdf(tmp_path / "drie.pdf", [101, 102, 103])
    assert _widths(run("add_blank", [src], tmp_path, spec="1,3")) == [101, 101, 102, 103, 103]
    assert _widths(run("add_blank", [src], tmp_path, count=2, spec="2")) == [
        101,
        102,
        102,
        102,
        103,
    ]
    assert len(_widths(run("add_blank", [src], tmp_path))) == 6
    doc = pdfium.PdfDocument(run("add_blank", [src], tmp_path, spec="1")["files"][0]["path"])
    assert doc[1].get_textpage().get_text_range() == ""
    doc.close()
    for bad in ({"count": 0}, {"count": 11}, {"count": "2"}, {"count": True}):
        assert run("add_blank", [src], tmp_path, **bad) == {"error": "invalid_input"}


def bookmarked_pdf(path: Path, pages: int, marks: list[tuple[str, int, list]]) -> Path:
    """Een PDF met bladwijzers, met de hand geschreven (pdfium schrijft geen bladwijzers).
    `marks`: (titel, pagina vanaf 0, kinderen in dezelfde vorm)."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    def ref(n: int) -> bytes:
        return f"{n} 0 R".encode()

    catalog = add(b"")
    tree = add(b"")
    outlines = add(b"")
    page_ids = [
        add(b"<< /Type /Page /Parent " + ref(tree) + b" /MediaBox [0 0 200 200] >>")
        for _ in range(pages)
    ]

    def items(parent: int, entries: list) -> tuple[int, int]:
        ids = [add(b"") for _ in entries]
        for k, (title, page, children) in enumerate(entries):
            body = b"<< /Title (" + title.encode("latin-1") + b") /Parent " + ref(parent)
            body += b" /Dest [" + ref(page_ids[page]) + b" /Fit]"
            if k > 0:
                body += b" /Prev " + ref(ids[k - 1])
            if k < len(ids) - 1:
                body += b" /Next " + ref(ids[k + 1])
            if children:
                first, last = items(ids[k], children)
                body += b" /First " + ref(first) + b" /Last " + ref(last)
                body += f" /Count {len(children)}".encode()
            objects[ids[k] - 1] = body + b" >>"
        return ids[0], ids[-1]

    first, last = items(outlines, marks)
    objects[catalog - 1] = (
        b"<< /Type /Catalog /Pages " + ref(tree) + b" /Outlines " + ref(outlines) + b" >>"
    )
    kids = b" ".join(ref(i) for i in page_ids)
    objects[tree - 1] = b"<< /Type /Pages /Kids [" + kids + f"] /Count {pages} >>".encode()
    objects[outlines - 1] = (
        b"<< /Type /Outlines /First " + ref(first) + b" /Last " + ref(last) + b" >>"
    )
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\n".encode()
    out += f"startxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def test_splitsen_per_bladwijzer(tmp_path):
    """Splitsen per bladwijzer (backlog-tools punt 94): een deel per bladwijzer op het gekozen
    niveau, met de titel in de naam; de pagina's ervoor vormen een eigen deel."""
    src = bookmarked_pdf(
        tmp_path / "boek.pdf",
        5,
        [("Inleiding", 1, []), ("Deel A/B", 2, [("Sectie 1", 3, [])]), ("Bijlage", 4, [])],
    )
    doc = pdfium.PdfDocument(str(src))
    assert work.bookmark_groups(doc, 1) == [
        ([0], ""),
        ([1], "Inleiding"),
        ([2, 3], "Deel A B"),
        ([4], "Bijlage"),
    ]
    assert work.bookmark_groups(doc, 2) == [([0, 1, 2], ""), ([3, 4], "Sectie 1")]
    with pytest.raises(work.Fail):
        work.bookmark_groups(doc, 3)
    doc.close()

    answer = run("split", [src], tmp_path, mode="bookmarks")
    assert [f["suffix"] for f in answer["files"]] == [
        "p1",
        "02 Inleiding",
        "03 Deel A B",
        "04 Bijlage",
    ]
    assert [len(pdfium.PdfDocument(f["path"])) for f in answer["files"]] == [1, 1, 2, 1]
    assert run("split", [src], tmp_path, mode="bookmarks", level=3) == {"error": "pdf_no_bookmarks"}
    assert run("split", [src], tmp_path, mode="bookmarks", level=9) == {"error": "invalid_input"}


def test_bladwijzer_als_naam():
    assert work._title('a/b\\c:d*e?f"g<h>i|j\nk') == "a b c d e f g h i j k"
    assert len(work._title("x" * 500)) == work.MAX_TITLE


def test_bereik_fuzz():
    """parse_spec met willekeurige invoer (backlog-tools punt 108): het antwoord is een lijst
    geldige indexen (hooguit MAX_PAGES), of Fail of ValueError; nooit iets anders."""
    import random

    rnd = random.Random(108)
    pieces = ["1", "2", "3", "10", "0", "-", ",", "r", "rev", "even", "oneven", "odd", " ", "x"]
    pieces += ["99999", "١", "--", "-1", "2000", "4" * 30]
    for _ in range(20_000):
        spec = "".join(rnd.choice(pieces) for _ in range(rnd.randint(0, 8)))
        count = rnd.randint(0, 12)
        try:
            out = work.parse_spec(spec, count)
        except (work.Fail, ValueError):
            continue
        assert 0 < len(out) <= work.MAX_PAGES or (not spec.strip() and len(out) == count)
        assert all(0 <= i < count for i in out), (spec, count, out)


def test_bereik_vult_het_geheugen_niet():
    """Een lang bereik dat steeds alles herhaalt, stopt bij MAX_PAGES (en snel)."""
    import time

    for spec in ("r," * 200_000, "1-2000," * 50_000, "even," * 200_000):
        started = time.monotonic()
        with pytest.raises(work.Fail):
            work.parse_spec(spec, 2000)
        assert time.monotonic() - started < 1


def test_kleiner_in_grijs(tmp_path):
    """Grijs (punt 117): de pagina's worden grijs en het bestand kleiner dan in kleur."""
    import random

    rnd = random.Random(117)
    img = Image.new("RGB", (600, 800))
    img.putdata(
        [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(600 * 800)]
    )
    photo = tmp_path / "foto.png"
    img.save(photo)
    src = run("images", [photo], tmp_path, size="fit")["files"][0]["path"]
    color = run("compress", [src], tmp_path, dpi=100, quality=70)["files"][0]["path"]
    color_size = Path(color).stat().st_size
    gray = run("compress", [src], tmp_path, dpi=100, quality=70, gray=True)["files"][0]["path"]
    assert Path(gray).stat().st_size < color_size
    doc = pdfium.PdfDocument(gray)
    page = doc[0].render(scale=0.2).to_pil().convert("RGB")
    r, g, b = page.getpixel((page.width // 2, page.height // 2))
    assert abs(r - g) < 4 and abs(g - b) < 4
    doc.close()


def test_boekje_en_6_of_9_per_vel(tmp_path):
    """Boekje: aangevuld tot een viervoud, per vel [laatste, eerste] en [tweede, voorlaatste]
    (punt 162); 6 en 9 per vel (punt 163)."""
    assert work.booklet_order(4) == [3, 0, 1, 2]
    assert work.booklet_order(5) == [None, 0, 1, None, None, 2, 3, 4]
    assert work.booklet_order(8) == [7, 0, 1, 6, 5, 2, 3, 4]

    src = make_pdf(tmp_path / "vijf.pdf", pages=5)
    r = run("stamp", [src], tmp_path, kind="numbers", size=40, position="center")
    numbered = Path(r["files"][0]["path"])
    r = run("nup", [numbered], tmp_path, n=2, booklet=True)
    assert r["files"][0]["suffix"] == "boekje"
    path = r["files"][0]["path"]
    assert pages_of(path) == 4
    texts = [" ".join(_text_of(path, i).split()) for i in range(4)]
    assert texts == ["1", "2", "3", "4 5"]
    doc = pdfium.PdfDocument(path)
    assert doc.get_page_size(0)[0] > doc.get_page_size(0)[1]  # liggend
    doc.close()

    nine = make_pdf(tmp_path / "negen.pdf", pages=9)
    r = run("nup", [nine], tmp_path, n=9)
    assert pages_of(r["files"][0]["path"]) == 1 and r["files"][0]["suffix"] == "9 per vel"
    r = run("nup", [nine], tmp_path, n=6)
    doc = pdfium.PdfDocument(r["files"][0]["path"])
    assert len(doc) == 2 and doc.get_page_size(0)[0] > doc.get_page_size(0)[1]
    doc.close()
    for bad in ({"n": 4, "booklet": True}, {"booklet": "ja"}):
        assert run("nup", [nine], tmp_path, **bad) == {"error": "invalid_input"}


def test_aanvullen_tot_veelvoud_en_datum(tmp_path):
    """to_multiple 4 vult achteraan aan (punt 169); {date} in een stempel (punt 164)."""
    import time

    src = _widths_pdf(tmp_path / "vijf.pdf", [101, 102, 103, 104, 105])
    assert _widths(run("add_blank", [src], tmp_path, to_multiple=4)) == [
        101,
        102,
        103,
        104,
        105,
        105,
        105,
        105,
    ]
    r = run("add_blank", [src], tmp_path, to_multiple=2)
    assert len(_widths(r)) == 6 and r["files"][0]["suffix"] == "+1"
    four = _widths_pdf(tmp_path / "vier.pdf", [101, 102, 103, 104])
    assert len(_widths(run("add_blank", [four], tmp_path, to_multiple=4))) == 4
    for bad in (3, "4", True):
        assert run("add_blank", [src], tmp_path, to_multiple=bad) == {"error": "invalid_input"}

    one = make_pdf(tmp_path / "een.pdf", pages=1)
    r = run(
        "stamp", [one], tmp_path, kind="text", text="Gezien {date}", position="top-left", size=12
    )
    assert time.strftime("%d-%m-%Y") in _text_of(r["files"][0]["path"], 0)
