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
