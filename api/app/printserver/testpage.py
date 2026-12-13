"""Een testpagina als PDF (A4), zonder bibliotheek: CUPS zet PDF voor elke printer om."""

from __future__ import annotations


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def pdf(title: str, lines: list[str]) -> bytes:
    content = bytearray(b"BT /F1 28 Tf 56 760 Td (" + _escape(title) + b") Tj ET\n")
    y = 720
    for line in lines:
        content += b"BT /F1 12 Tf 56 %d Td (" % y + _escape(line) + b") Tj ET\n"
        y -= 20
    # Kaders en grijswaarden: zie je of de hele pagina en de randen geprint worden
    content += b"0.5 w 28 28 539 786 re S\n"
    for i, grey in enumerate((0.0, 0.25, 0.5, 0.75)):
        content += b"%.2f g %d 120 100 60 re f\n" % (grey, 56 + i * 120)
    content += b"0 g\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R"
        b" >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n" % len(content) + bytes(content) + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)
