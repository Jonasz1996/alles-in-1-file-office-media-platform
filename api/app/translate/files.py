"""Bestanden vertalen met behoud van de vorm. Alleen de tekst gaat naar de motor:

- txt, md: per alinea (lege regels blijven staan; in md blijven codeblokken onvertaald);
- srt, vtt: alleen de tekstregels van elke ondertitel; nummers, tijden en lege regels blijven;
- docx, odt: per alinea in de XML van het document (Document.parts/rebuild): de opmaak van de
  alinea blijft, opmaak binnen een alinea (vet, een link) gaat op in die van het eerste stuk;
- pdf: de tekstlaag, anders wat de OCR al las, anders tekstherkenning nu (zie de router); per
  alinea (pdf_pages), het resultaat is een docx (docx_of).

Elke functie splitst in stukken (`segments`) en zet de vertaling terug (`rebuild`), zodat de
motor alles in een paar verzoeken krijgt.
"""

from __future__ import annotations

import re

KINDS = ("txt", "md", "srt", "vtt")
# Kantoordocumenten: in hun eigen vorm terug
DOCS = ("docx", "odt")
PDF = "pdf"
TIMING = re.compile(r"^\s*\d{1,2}:\d{2}(:\d{2})?[.,]\d{3}\s*-->")


def kind_of(name: str) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext if ext in KINDS or ext in DOCS or ext == PDF else None


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def segments(kind: str, text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """(de te vertalen stukken, het sjabloon): per regel van het resultaat ofwel (-1, vaste
    tekst) ofwel (index, voorvoegsel) waar de vertaling van stuk index komt."""
    lines = text.replace("\r\n", "\n").split("\n")
    parts: list[str] = []
    template: list[tuple[int, str]] = []
    if kind in ("srt", "vtt"):
        i = 0
        while i < len(lines):
            line = lines[i]
            if TIMING.match(line):
                template.append((-1, line))
                block = []
                i += 1
                while i < len(lines) and lines[i].strip():
                    block.append(lines[i])
                    i += 1
                if block:
                    parts.append("\n".join(block))
                    template.append((len(parts) - 1, ""))
                continue
            template.append((-1, line))
            i += 1
        return parts, template
    # txt en md: per alinea (opeenvolgende niet-lege regels), codeblokken in md niet
    fence = False
    block: list[str] = []

    def flush() -> None:
        if block:
            parts.append("\n".join(block))
            template.append((len(parts) - 1, ""))
            block.clear()

    for line in lines:
        if kind == "md" and line.lstrip().startswith("```"):
            flush()
            fence = not fence
            template.append((-1, line))
            continue
        if fence or not line.strip():
            flush()
            template.append((-1, line))
            continue
        block.append(line)
    flush()
    return parts, template


def rebuild(template: list[tuple[int, str]], translated: list[str]) -> str:
    out = []
    for index, fixed in template:
        out.append(fixed if index < 0 else fixed + translated[index])
    return "\n".join(out)


# --- docx en odt ---------------------------------------------------------------------------

# Per soort: de XML-onderdelen met tekst, en een alinea (de binnenste: een tekstvak in een
# alinea heeft zijn eigen alinea's)
_PARTS = {
    "docx": re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$"),
    "odt": re.compile(r"^(content|styles)\.xml$"),
}
_PARA = {
    "docx": re.compile(rb"<w:p[ >](?:(?!<w:p[ >]).)*?</w:p>", re.S),
    "odt": re.compile(rb"<text:([ph])[ >](?:(?!<text:[ph][ >]).)*?</text:\1>", re.S),
}
_W_T = re.compile(rb"(<w:t(?: [^>]*)?>)(.*?)(</w:t>)", re.S)
_TAG = re.compile(rb"<[^>]+>")
# Een onderdeel uitgepakt: hooguit zoveel (een zip-bom stopt hier)
MAX_PART = 50 * 1024 * 1024


class DocError(Exception):
    """Geen leesbaar kantoordocument."""


def _unescape(raw: bytes) -> str:
    import html

    return html.unescape(raw.decode("utf-8", "replace"))


def _escape(text: str) -> bytes:
    from xml.sax.saxutils import escape

    return escape(text).encode("utf-8")


def _odt_text(inner: bytes) -> str:
    inner = re.sub(rb"<text:s(?: [^>]*)?/>", b" ", inner)
    inner = re.sub(rb"<text:tab(?: [^>]*)?/>", b"\t", inner)
    inner = re.sub(rb"<text:line-break(?: [^>]*)?/>", b"\n", inner)
    return _unescape(_TAG.sub(b"", inner))


class Document:
    """Een docx of odt: parts() geeft de alinea's met tekst, rebuild() het nieuwe bestand."""

    def __init__(self, kind: str, data: bytes):
        import io
        import zipfile

        self.kind = kind
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
            self.infos = self.zip.infolist()
        except (zipfile.BadZipFile, ValueError) as e:
            raise DocError(str(e)) from e
        self.xml: dict[str, bytes] = {}
        for info in self.infos:
            if _PARTS[kind].match(info.filename):
                if info.file_size > MAX_PART:
                    raise DocError("te groot uitgepakt")
                raw = self.zip.read(info)
                if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                    raise DocError("DOCTYPE of entiteit")
                self.xml[info.filename] = raw
        if not self.xml:
            raise DocError("geen tekst gevonden")
        # (onderdeel, begin, eind, tekst) per alinea met tekst
        self.spots: list[tuple[str, int, int, str]] = []
        for name, raw in self.xml.items():
            for m in _PARA[kind].finditer(raw):
                text = self._text(m.group(0))
                if text.strip():
                    self.spots.append((name, m.start(), m.end(), text))

    def _text(self, para: bytes) -> str:
        if self.kind == "docx":
            return "".join(_unescape(m.group(2)) for m in _W_T.finditer(para))
        start = para.index(b">") + 1
        end = para.rindex(b"</")
        return _odt_text(para[start:end])

    def parts(self) -> list[str]:
        return [text for *_, text in self.spots]

    def _replace(self, para: bytes, text: str) -> bytes:
        if self.kind == "docx":
            first = True

            def put(m: re.Match[bytes]) -> bytes:
                nonlocal first
                body = _escape(text) if first else b""
                first = False
                open_tag = m.group(1)
                if b"xml:space" not in open_tag:
                    open_tag = open_tag[:-1] + b' xml:space="preserve">'
                return open_tag + body + m.group(3)

            return _W_T.sub(put, para)
        start = para.index(b">") + 1
        end = para.rindex(b"</")
        lines = [_escape(line) for line in text.split("\n")]
        return para[:start] + b"<text:line-break/>".join(lines) + para[end:]

    def rebuild(self, translated: list[str]) -> bytes:
        import io
        import zipfile

        new = dict(self.xml)
        # Van achter naar voor per onderdeel: de plekken ervoor blijven kloppen
        for (name, start, end, _), text in sorted(
            zip(self.spots, translated, strict=True), key=lambda x: (x[0][0], -x[0][1])
        ):
            raw = new[name]
            new[name] = raw[:start] + self._replace(raw[start:end], text) + raw[end:]
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for info in self.infos:
                data = new.get(info.filename)
                z.writestr(info, data if data is not None else self.zip.read(info))
        return out.getvalue()


# --- pdf -----------------------------------------------------------------------------------

# Een regel die een alinea afsluit, of een opsomming die een nieuwe begint
_END = re.compile(r"[.!?:;\"'”’)]\s*$")
_ITEM = re.compile(r"^\s*([-•*·▪–]|\d{1,3}[.)]|[a-z][.)])\s+")


def pdf_pages(text: str) -> list[list[str]]:
    """De tekst van een PDF (tekstlaag of tekstherkenning) als pagina's (gescheiden door een
    form feed) met alinea's: regels van één alinea gaan samen (met een spatie, een afgebroken
    woord weer heel), want een PDF breekt elke regel af. Een lege regel, een regel die met een
    punt eindigt of een opsomming begint een nieuwe alinea."""
    pages: list[list[str]] = []
    for page in text.replace("\r\n", "\n").split("\f"):
        paras: list[str] = []
        current = ""
        for raw in page.split("\n"):
            line = " ".join(raw.split())
            if not line:
                if current:
                    paras.append(current)
                current = ""
                continue
            if current and _ITEM.match(line):
                paras.append(current)
                current = ""
            if not current:
                current = line
            elif current.endswith("-") and line[:1].islower():
                current = current[:-1] + line
            else:
                current = f"{current} {line}"
            if _END.search(line) and len(line) < 60:
                paras.append(current)
                current = ""
        if current:
            paras.append(current)
        if paras:
            pages.append(paras)
    return pages


_DOCX_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
    'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_DOCX_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)


def docx_of(pages: list[list[str]]) -> bytes:
    """Een eenvoudig docx (te openen en verder te bewerken in Office): per alinea een alinea,
    tussen de pagina's een paginaeinde."""
    import io
    import zipfile

    body: list[bytes] = []
    for n, paras in enumerate(pages):
        for i, text in enumerate(paras):
            brk = b'<w:r><w:br w:type="page"/></w:r>' if n and not i else b""
            run = b'<w:r><w:t xml:space="preserve">' + _escape(text) + b"</w:t></w:r>"
            body.append(b"<w:p>" + brk + run + b"</w:p>")
    document = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body>" + b"".join(body) + b"<w:sectPr/></w:body></w:document>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _DOCX_TYPES)
        z.writestr("_rels/.rels", _DOCX_RELS)
        z.writestr("word/document.xml", document)
    return out.getvalue()
