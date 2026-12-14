"""Content-Disposition van downloads (backlog-tools punt 101)."""

from __future__ import annotations

from app.disposition import MAX_NAME, attachment, clean_name


def test_gewone_en_utf8_namen():
    assert attachment("rapport.pdf") == (
        "attachment; filename=\"rapport.pdf\"; filename*=UTF-8''rapport.pdf"
    )
    header = attachment("café 1.jpg")
    assert 'filename="caf_ 1.jpg"' in header and "filename*=UTF-8''caf%C3%A9%201.jpg" in header


def test_gevaarlijke_tekens():
    header = attachment('a"b\\c?d\r\ne\x00.png')
    # Het pad (backslash) valt weg, net als stuurtekens; geen aanhalingsteken of regeleinde
    assert "\r" not in header and "\n" not in header and "\x00" not in header
    assert 'filename="c_de.png"' in header
    assert clean_name("../../etc/passwd") == "passwd"
    assert clean_name("\x01\x02", "leeg.txt") == "leeg.txt"


def test_lange_naam_houdt_de_extensie():
    name = clean_name("x" * 500 + ".pdf")
    assert len(name) == MAX_NAME and name.endswith(".pdf")
    assert len(clean_name("y" * 500)) == MAX_NAME
