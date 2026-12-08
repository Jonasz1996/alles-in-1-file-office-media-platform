"""Een Excel-bestand (xlsx) met één blad (plugin webscraper, docs/webscraper.md): de export van
de resultaten van een opdracht en van de snelle tabel. De kopregel is vet en blijft staan bij
het scrollen; elke waarde is tekst (een prijs als "€ 1.299,00" blijft zo). Alleen de
standaardbibliotheek (zipfile)."""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

MAX_CELL = 32767  # wat Excel in één cel toelaat
MAX_ROWS = 100_000
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def col_name(index: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    out = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        value = " | ".join(str(v) for v in value)
    return _BAD.sub("", str(value))[:MAX_CELL]


def _cell(ref: str, value: str, style: int = 0) -> str:
    s = f' s="{style}"' if style else ""
    if not value:
        return f'<c r="{ref}"{s}/>'
    space = ' xml:space="preserve"' if value != value.strip() or "\n" in value else ""
    return f'<c r="{ref}" t="inlineStr"{s}><is><t{space}>{escape(value)}</t></is></c>'


def sheet_name(name: str) -> str:
    clean = _SHEET_BAD.sub(" ", _BAD.sub("", name)).strip().strip("'")
    return (clean or "Blad1")[:31]


def workbook(columns: list[str], rows: list[list[object]], name: str = "Webscraper") -> bytes:
    """Het xlsx-bestand: de kolomnamen in rij 1, daaronder de rijen (hoogstens MAX_ROWS)."""
    head = [_text(c) for c in columns]
    body = [[_text(v) for v in row] for row in rows[:MAX_ROWS]]
    widths = [min(max(len(h), 8), 60) for h in head]
    for row in body[:500]:
        for i, v in enumerate(row[: len(widths)]):
            widths[i] = min(max(widths[i], len(v) + 2), 60)
    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<worksheet xmlns="{NS}" xmlns:r="{REL}">',
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
        'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>',
    ]
    if widths:
        out.append("<cols>")
        out += [
            f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
            for i, w in enumerate(widths, start=1)
        ]
        out.append("</cols>")
    out.append("<sheetData>")
    out.append(
        '<row r="1">'
        + "".join(_cell(f"{col_name(i)}1", h, 1) for i, h in enumerate(head))
        + "</row>"
    )
    for r, row in enumerate(body, start=2):
        out.append(
            f'<row r="{r}">'
            + "".join(_cell(f"{col_name(i)}{r}", v) for i, v in enumerate(row))
            + "</row>"
        )
    out.append("</sheetData>")
    if head:
        out.append(f'<autoFilter ref="A1:{col_name(len(head) - 1)}{len(body) + 1}"/>')
    out.append("</worksheet>")
    sheet = "".join(out)
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{NS}">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
        "</cellStyleXfs>"
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        "</cellXfs></styleSheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
        f'<sheet name="{escape(sheet_name(name))}" sheetId="1" r:id="rId1"/>'
        "</sheets></workbook>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{CT}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{CT}.worksheet+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{CT}.styles+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{PKG}">'
            f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        z.writestr("xl/workbook.xml", workbook_xml)
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{PKG}">'
            f'<Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/>'
            "</Relationships>",
        )
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/styles.xml", styles)
    return buf.getvalue()
