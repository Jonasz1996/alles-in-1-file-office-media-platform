"""Het werk van de PDF-tools (Stirling-achtig), in een eigen proces: een kapotte of kwaadaardige
PDF kan zo hooguit dit proces laten crashen, niet de server (zoals render.py).

    python -m app.pdftools.work < verzoek.json > antwoord.json

Verzoek: {"op", "sources": [pad, ...], "out": map, "opts": {...}, "memory_mb"}.
Antwoord: {"files": [{"path", "suffix"}]} of {"error": code} met een code uit ERRORS. Een
onverwachte fout eindigt met een exitcode en de melding op stderr.

Alleen pypdfium2 en Pillow (allebei al in de app voor de previews); geen ghostscript of qpdf. Dit
proces start zelf geen programma's (ook niet voor OCR: dat doet alleen de mediaworker).

Bewerkingen (opts tussen haakjes):
- merge: alle bronnen achter elkaar (PDF's en afbeeldingen door elkaar mag);
- pages (spec): alleen deze pagina's in deze volgorde, bijv. "3,1-2,5-" (ook om pagina's weg te
  halen of te herschikken; "-" achteraan = tot het einde; "r" = omgekeerd);
- remove (spec): deze pagina's weg;
- split (mode "each" | "ranges" | "every" | "bookmarks", spec, n, level): een PDF per pagina,
  per bereik, per n of per bladwijzer;
- rotate (angle 90/180/270, spec of leeg = alle);
- images (size "a4" | "letter" | "fit", margin mm, landscape): afbeeldingen naar één PDF;
- to_images (format "png" | "jpg", dpi, spec): elke pagina als afbeelding;
- compress (dpi, quality): elke pagina als JPEG opnieuw (tekst wordt beeld, niet meer te
  selecteren; groot verschil bij scans en foto's);
- unlock (password): het wachtwoord eraf;
- stamp (kind "numbers" | "text", text, position, size, opacity, start, spec): paginanummers
  ("{n}" en "{total}" in de tekst) of een watermerk;
- text: de tekst eruit als .txt;
- crop (top, right, bottom, left in mm, spec): marges eraf (snijden);
- nup (n 2 | 4, size): 2 of 4 pagina's per vel;
- scale (size "a4" | "letter", landscape): elke pagina geschaald naar dat formaat;
- blank (level %): (bijna) lege pagina's weg, bijv. de achterkanten van een scan;
- add_blank (spec, count 1..10): na deze pagina's (leeg = na elke) zoveel lege pagina's, even
  groot als de pagina ervoor;
- ocr (layers): een onzichtbare tekstlaag over gescande pagina's, zodat je kunt zoeken en
  kopiëren; het beeld blijft zoals het was. De woorden komen van de mediaworker (de router);
- extract_images: de afbeeldingen eruit (JPEG blijft JPEG);
- flatten: formuliervelden en opmerkingen vast in de pagina (niet meer te wijzigen);
- strip_meta: de metadata eraf (titel, auteur, programma, datums, XMP);
- redact (find, match_case, boxes, dpi): weglakken; de pagina's met iets zwarts worden een beeld,
  zodat de tekst eronder echt weg is;
- add_image (position, width mm, margin mm, opacity, spec): een afbeelding (logo, handtekening)
  op de pagina's; de tweede bron is de afbeelding (welke PDF is, ziet het werk zelf);
- info: aantal pagina's en of er een wachtwoord op zit (voor de web-app);
- protect, metadata, repair, sanitize, remove_annots, overlay, single_page, split_size: met
  pikepdf, zie pike.py;
- inspect: alles over de PDF als JSON (metadata, versie, pagina's en maten, lettertypen,
  beveiliging, formulier, handtekeningen, bijlagen, inhoudsopgave), zonder bestand.
"""

from __future__ import annotations

import json
import math
import resource
import sys
import time
from pathlib import Path

MAX_PAGES = 2000
MAX_DPI = 300
ERRORS = (
    "pdf_unreadable",
    "pdf_password",
    "pdf_pages",
    "pdf_too_many",
    "pdf_image",
    "pdf_ocr",
    "pdf_no_images",
    "pdf_no_bookmarks",
    "pdf_no_attachments",
    "pdf_no_text",
    "pdf_redact_none",
    "pdf_redact_many",
)
MM = 72 / 25.4
A4 = (595.28, 841.89)
LETTER = (612.0, 792.0)


class Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- paginabereiken ---


def parse_spec(spec: str | None, count: int) -> list[int]:
    """ "1-3,5,7-" (vanaf 1, volgorde blijft, dubbel mag) naar indexen vanaf 0. Leeg = alle.
    "r" of "-r" achter een bereik keert het om ("5-1" kan ook). "even" en "oneven" (of "odd")
    zijn de even of oneven pagina's. Buiten het document: Fail."""
    spec = (spec or "").replace(" ", "")
    if not spec:
        return list(range(count))
    out: list[int] = []
    for part in spec.split(","):
        if not part:
            continue
        if part in ("r", "rev"):
            out.extend(reversed(range(count)))
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if part.lower() == "even":
            out.extend(range(1, count, 2))  # pagina 2, 4, ... (vanaf 0: 1, 3, ...)
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if part.lower() in ("oneven", "odd"):
            out.extend(range(0, count, 2))
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else count
            step = 1 if end >= start else -1
            pages = range(start, end + step, step)
        else:
            pages = range(int(part), int(part) + 1)
        if not (1 <= pages[0] <= count and 1 <= pages[-1] <= count):
            raise Fail("pdf_pages")
        out.extend(p - 1 for p in pages)
        # Na elk stuk: "r,r,r,..." of "1-2000,1-2000,..." mag het geheugen niet vullen
        if len(out) > MAX_PAGES:
            raise Fail("pdf_pages")
    if not out or len(out) > MAX_PAGES:
        raise Fail("pdf_pages")
    return out


def _ranges(spec: str, count: int) -> list[list[int]]:
    groups = [parse_spec(part, count) for part in spec.replace(" ", "").split(",") if part]
    if not groups:
        raise Fail("pdf_pages")
    return groups


# --- openen en bewaren ---


def _open(path: str, password: str | None = None):
    import pypdfium2 as pdfium

    if password and not isinstance(password, str):
        raise ValueError("password")  # een getal of lijst liet pdfium vallen (punt 85)
    try:
        doc = pdfium.PdfDocument(path, password=password or None)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise Fail("pdf_password") from None
        raise Fail("pdf_unreadable") from None
    if len(doc) > MAX_PAGES:
        doc.close()
        raise Fail("pdf_too_many")
    return doc


MAX_RENDER_PIXELS = 60_000_000  # A1 op 300 dpi; groter wordt kleiner getekend
MAX_RENDER_SIDE = 20_000


def _scale_for(page, scale: float) -> float:
    """De schaal, verkleind zodat de tekening onder MAX_RENDER_PIXELS en MAX_RENDER_SIDE blijft
    (een PDF kan een pagina van 5 m breed of 1 pt hoog hebben: dan niet de werker laten vallen)."""
    w, h = page.get_size()
    w, h = max(w, 1.0), max(h, 1.0)
    limit = min((MAX_RENDER_PIXELS / (w * h)) ** 0.5, MAX_RENDER_SIDE / max(w, h))
    return max(min(scale, limit), 1e-3)


def _render(page, scale: float, **kw):
    """page.render met de pixelgrens; geeft (bitmap, de echte schaal)."""
    real = _scale_for(page, scale)
    return page.render(scale=real, **kw), real


def _is_pdf(path: str) -> bool:
    with open(path, "rb") as f:
        return b"%PDF-" in f.read(1024)


def _save(doc, out: Path, flags: int = 0) -> None:
    with open(out, "wb") as f:
        doc.save(f, flags=flags)


def _new():
    import pypdfium2 as pdfium

    return pdfium.PdfDocument.new()


def _image_page(dest, path: str, size: str = "fit", margin_mm: float = 0, landscape: bool = False):
    """Eén afbeelding als pagina achteraan in dest. fit: de pagina is de afbeelding (72 dpi);
    a4/letter: de afbeelding gecentreerd binnen de marge, staand of liggend."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
        img.load()
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("pdf_image") from None
    if img.mode not in ("RGB", "L"):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", img.size, "white")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    if size == "fit":
        _pil_page(dest, img, 72.0, 90)
        return
    pw, ph = A4 if size == "a4" else LETTER
    if landscape:
        pw, ph = ph, pw
    w, h = img.size
    m = margin_mm * 72 / 25.4
    # Zoveel dpi dat de afbeelding net binnen de marge past; dan op een wit canvas van de pagina
    dpi = max(w / max(1.0, (pw - 2 * m)) * 72, h / max(1.0, (ph - 2 * m)) * 72)
    cw, ch = round(pw / 72 * dpi), round(ph / 72 * dpi)
    canvas = Image.new("RGB", (cw, ch), "white")
    canvas.paste(img.convert("RGB"), ((cw - w) // 2, (ch - h) // 2))
    _pil_page(dest, canvas, dpi, 90)


# --- de bewerkingen ---


def op_merge(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    if opts.get("interleave"):
        return _interleave(sources, out, opts)
    dest = _new()
    for path in sources:
        if _is_pdf(path):
            src = _open(path, opts.get("password"))
            dest.import_pages(src)
            src.close()
        else:
            _image_page(dest, path)
        if len(dest) > MAX_PAGES:
            raise Fail("pdf_too_many")
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def _interleave(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Dubbelzijdig gescand: de eerste PDF heeft de voorkanten, de tweede de achterkanten
    (`reverse`, standaard aan: van achter naar voor gescand). Om en om; wat over is, komt
    achteraan."""
    reverse = opts.get("reverse", True)
    if len(sources) != 2 or not isinstance(reverse, bool) or not all(map(_is_pdf, sources)):
        raise ValueError("interleave")
    fronts = _open(sources[0], opts.get("password"))
    backs = _open(sources[1], opts.get("password"))
    if len(fronts) + len(backs) > MAX_PAGES:
        raise Fail("pdf_too_many")
    back_order = list(range(len(backs)))
    if reverse:
        back_order.reverse()
    dest = _new()
    for i in range(max(len(fronts), len(backs))):
        if i < len(fronts):
            dest.import_pages(fronts, [i])
        if i < len(back_order):
            dest.import_pages(backs, [back_order[i]])
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_add_blank(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    multiple = opts.get("to_multiple")
    if multiple is not None:
        # Achteraan aanvullen tot een veelvoud van 2 of 4 (dubbelzijdig, boekje; punt 169)
        if multiple not in (2, 4) or type(multiple) is not int:
            raise ValueError("to_multiple")
        extra = -len(src) % multiple
        dest = _new()
        dest.import_pages(src)
        width, height = src[len(src) - 1].get_size()
        for _ in range(extra):
            dest.new_page(width, height)
        target = out / "out.pdf"
        _save(dest, target)
        return [(target, f"+{extra}")]
    count = opts.get("count", 1)
    if type(count) is not int or not 1 <= count <= 10:
        raise ValueError("count")
    after = set(parse_spec(opts.get("spec"), len(src)))
    if len(src) + len(after) * count > MAX_PAGES:
        raise Fail("pdf_too_many")
    dest = _new()
    for i in range(len(src)):
        dest.import_pages(src, [i])
        if i in after:
            width, height = src[i].get_size()
            for _ in range(count):
                dest.new_page(width, height)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_insert(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """De pagina's van de tweede PDF (spec, leeg = alle) in de eerste, na pagina `after` (0 =
    vooraan; groter dan het document = achteraan). Een wachtwoord geldt voor de eerste."""
    if len(sources) != 2 or not all(_is_pdf(p) for p in sources):
        raise ValueError("bronnen")
    dest = _open(sources[0], opts.get("password"))
    src = _open(sources[1])
    after = max(0, min(len(dest), int(opts.get("after", len(dest)))))
    pages = parse_spec(opts.get("spec"), len(src))
    if len(dest) + len(pages) > MAX_PAGES:
        raise Fail("pdf_too_many")
    dest.import_pages(src, pages, after)
    src.close()
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_pages(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    order = parse_spec(opts.get("spec"), len(src))
    dest = _new()
    dest.import_pages(src, order)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_remove(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    gone = set(parse_spec(opts.get("spec") or "0", len(src)) if opts.get("spec") else [])
    keep = [i for i in range(len(src)) if i not in gone]
    if not keep:
        raise Fail("pdf_pages")
    for i in sorted(gone, reverse=True):
        src.del_page(i)
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_TITLE = 80


def _title(text: str) -> str:
    """Een bladwijzer als stuk van een bestandsnaam: zonder stuurtekens en / \\ : * ? " < > |."""
    text = "".join(" " if ord(c) < 32 or c in '/\\:*?"<>|' else c for c in text)
    return " ".join(text.split())[:MAX_TITLE].strip()


def bookmark_groups(src, level: int = 1) -> list[tuple[list[int], str]]:
    """Per bladwijzer op `level` (1 = bovenste) de pagina's tot de volgende, met de titel.
    Pagina's vóór de eerste bladwijzer vormen een eigen deel zonder titel. Bladwijzers zonder
    geldige pagina tellen niet; twee op dezelfde pagina: de eerste wint."""
    count = len(src)
    marks: dict[int, str] = {}
    for bm in src.get_toc(max_depth=level):
        if bm.level != level - 1:
            continue
        dest = bm.get_dest()
        index = dest.get_index() if dest is not None else None
        if index is None or not 0 <= index < count or index in marks:
            continue
        marks[index] = _title(bm.get_title() or "")
    if not marks:
        raise Fail("pdf_no_bookmarks")
    starts = sorted(marks)
    if starts[0] > 0:
        starts.insert(0, 0)
        marks[0] = ""
    ends = [*starts[1:], count]
    return [(list(range(a, b)), marks[a]) for a, b in zip(starts, ends, strict=True)]


def op_split(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    count = len(src)
    mode = opts.get("mode", "each")
    titles: list[str] = []
    if mode == "bookmarks":
        level = int(opts.get("level", 1))
        if not 1 <= level <= 3:
            raise ValueError("level")
        parts = bookmark_groups(src, level)
        groups = [g for g, _ in parts]
        titles = [t for _, t in parts]
    elif mode == "ranges":
        groups = _ranges(opts.get("spec", ""), count)
    else:
        n = 1 if mode == "each" else max(1, int(opts.get("n", 1)))
        groups = [list(range(i, min(i + n, count))) for i in range(0, count, n)]
    files = []
    for k, group in enumerate(groups, 1):
        dest = _new()
        dest.import_pages(src, group)
        target = out / f"deel-{k}.pdf"
        _save(dest, target)
        dest.close()
        first, last = group[0] + 1, group[-1] + 1
        pages = f"p{first}" if first == last else f"p{first}-{last}"
        title = titles[k - 1] if titles else ""
        files.append((target, f"{k:02d} {title}" if title else pages))
    return files


def op_rotate(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Draaien: `angle` voor de pagina's in `spec`, of per pagina met `pages` ({"3": 90, ...},
    paginanummers vanaf 1; 0 laat een pagina staan)."""
    src = _open(sources[0], opts.get("password"))
    per_page = opts.get("pages")
    if per_page is not None:
        if not isinstance(per_page, dict) or len(per_page) > MAX_PAGES:
            raise ValueError("pages")
        turns = {}
        for key, value in per_page.items():
            i, angle = int(key) - 1, int(value)
            if not 0 <= i < len(src) or angle not in (0, 90, 180, 270):
                raise ValueError("pagina")
            if angle:
                turns[i] = angle
        if not turns:
            raise ValueError("niets")
    else:
        angle = int(opts.get("angle", 90))
        if angle not in (90, 180, 270):
            raise ValueError("hoek")
        turns = {i: angle for i in set(parse_spec(opts.get("spec"), len(src)))}
    for i, angle in sorted(turns.items()):
        page = src[i]
        page.set_rotation((page.get_rotation() + angle) % 360)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def op_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    dest = _new()
    size = opts.get("size", "a4")
    if size not in ("a4", "letter", "fit"):
        raise ValueError("formaat")
    margin = max(0.0, min(50.0, float(opts.get("margin", 10))))
    for path in sources:
        _image_page(dest, path, size, margin, bool(opts.get("landscape")))
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_to_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    fmt = "jpg" if opts.get("format") == "jpg" else "png"
    dpi = max(36, min(MAX_DPI, int(opts.get("dpi", 150))))
    src = _open(sources[0], opts.get("password"))
    files = []
    for i in parse_spec(opts.get("spec"), len(src))[:500]:
        page = src[i]
        img = _render(page, dpi / 72)[0].to_pil()
        page.close()
        target = out / f"p{i + 1}.{fmt}"
        if fmt == "jpg":
            img.convert("RGB").save(target, "JPEG", quality=88, optimize=True)
        else:
            img.save(target, "PNG", optimize=True)
        files.append((target, f"p{i + 1}"))
    return files


def op_compress(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    dpi = max(50, min(MAX_DPI, int(opts.get("dpi", 120))))
    quality = max(20, min(95, int(opts.get("quality", 70))))
    gray = opts.get("gray") is True
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        # Grijs (punt 117): één kanaal in plaats van drie, voor scans van tekst nog kleiner
        img = bitmap.to_pil().convert("L" if gray else "RGB")
        page.close()
        _pil_page(dest, img, scale * 72, quality)
    target = out / "out.pdf"
    _save(dest, target)
    if target.stat().st_size >= Path(sources[0]).stat().st_size:
        # Niet kleiner geworden (al een kleine tekst-PDF): het origineel teruggeven
        target.write_bytes(Path(sources[0]).read_bytes())
    return [(target, "")]


def op_recolor(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Kleuren aanpassen (Stirling "kleuren vervangen"): mode invert (negatief, bv. donker
    lezen), gray (grijs), bw (zwart-wit met drempel), sepia of contrast (hoog contrast). De
    pagina's worden beelden (dpi), zoals bij Stirling; tekst selecteren kan daarna niet meer."""
    from PIL import ImageOps

    mode = opts.get("mode", "invert")
    if mode not in ("invert", "gray", "bw", "sepia", "contrast"):
        raise ValueError("mode")
    dpi = max(50, min(MAX_DPI, int(opts.get("dpi", 150))))
    threshold = max(1, min(254, int(opts.get("threshold", 160))))
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB")
        page.close()
        if mode == "invert":
            img = ImageOps.invert(img)
        elif mode == "gray":
            img = img.convert("L")
        elif mode == "bw":
            img = img.convert("L").point(lambda v: 255 if v >= threshold else 0)
        elif mode == "sepia":
            img = ImageOps.colorize(img.convert("L"), "#2b1d0e", "#f5e6c8")
        else:
            img = ImageOps.autocontrast(img.convert("L"), cutoff=2)
        _pil_page(dest, img, scale * 72, 85)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_scan(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Laat de PDF eruitzien als een scan (Stirling "fake scan"): grijs of kleur, licht scheef,
    wat korrel en vervaging, een grijzige achtergrond. Willekeur met een vaste seed per pagina."""
    import random

    from PIL import Image, ImageFilter

    color = opts.get("color") is True
    dpi = max(72, min(MAX_DPI, int(opts.get("dpi", 150))))
    strength = opts.get("strength", "normaal")
    if strength not in ("licht", "normaal", "sterk"):
        raise ValueError("strength")
    k = {"licht": 0.5, "normaal": 1.0, "sterk": 2.0}[strength]
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        rnd = random.Random(i + 1)
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB" if color else "L")
        page.close()
        angle = rnd.uniform(-0.8, 0.8) * k
        fill = (245, 243, 238) if color else 242
        img = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=fill)
        img = img.filter(ImageFilter.GaussianBlur(0.4 * k))
        noise = Image.effect_noise(img.size, 12 * k).convert(img.mode)
        img = Image.blend(img, noise, 0.06 * k)
        # Een iets grijzige, ongelijke achtergrond: de bovenkant iets lichter dan de onderkant
        shade = Image.linear_gradient("L").resize(img.size).point(lambda v: 255 - int(v / (12 / k)))
        if img.mode == "RGB":
            shade = shade.convert("RGB")
        img = Image.composite(img, Image.new(img.mode, img.size, 0), shade.convert("L"))
        _pil_page(dest, img, scale * 72, 70)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def _pil_page(dest, img, dpi: float, quality: int | None = None) -> None:
    """Eén Pillow-beeld als pagina achteraan in dest: Pillow schrijft een PDF van één pagina
    (RGB als JPEG/DCT), die pdfium overneemt. Paginagrootte = pixels / dpi * 72."""
    import io

    import pypdfium2 as pdfium

    buf = io.BytesIO()
    params = {"resolution": float(dpi)}
    if quality is not None:
        params["quality"] = quality
    img.save(buf, "PDF", **params)
    src = pdfium.PdfDocument(buf.getvalue())
    dest.import_pages(src)
    src.close()


def op_unlock(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    target = out / "out.pdf"
    _save(src, target, flags=c.FPDF_REMOVE_SECURITY)
    return [(target, "")]


POSITIONS = (
    "bottom-center",
    "bottom-right",
    "bottom-left",
    "top-center",
    "top-right",
    "top-left",
    "center",
)


def op_stamp(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import ctypes

    import pypdfium2.raw as c

    kind = opts.get("kind", "numbers")
    template = str(opts.get("text") or ("{n}" if kind == "numbers" else ""))[:200]
    if not template.strip():
        raise ValueError("tekst")
    position = opts.get("position") or ("bottom-center" if kind == "numbers" else "center")
    if position not in POSITIONS:
        raise ValueError("positie")
    size = max(6.0, min(200.0, float(opts.get("size", 11 if kind == "numbers" else 60))))
    opacity = max(0.05, min(1.0, float(opts.get("opacity", 1 if kind == "numbers" else 0.25))))
    start = int(opts.get("start", 1))
    src = _open(sources[0], opts.get("password"))
    total = len(src)
    which = set(parse_spec(opts.get("spec"), total))
    font = c.FPDFText_LoadStandardFont(src.raw, b"Helvetica")
    alpha = round(opacity * 255)
    # {date}: de datum van vandaag, dd-mm-jjjj (punt 164)
    today = time.strftime("%d-%m-%Y")
    for i in range(total):
        if i not in which:
            continue
        page = src[i]
        w, h = page.get_size()
        text = (
            template.replace("{n}", str(i + start))
            .replace("{total}", str(total + start - 1))
            .replace("{date}", today)
        )
        obj = c.FPDFPageObj_CreateTextObj(src.raw, font, ctypes.c_float(size))
        wide = (text + "\x00").encode("utf-16-le")
        c.FPDFText_SetText(obj, ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR)))
        c.FPDFPageObj_SetFillColor(obj, 90, 90, 90, alpha)
        # Breedte: ruwe schatting (Helvetica gemiddeld ~0,55 em); exact via de bounds
        left, bottom, right, top = (ctypes.c_float() for _ in range(4))
        c.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in (left, bottom, right, top)))
        tw = (right.value - left.value) or len(text) * size * 0.55
        th = (top.value - bottom.value) or size
        m = 28.0
        if position == "center":
            angle = math.atan2(h, w) if kind == "text" else 0.0
            cos, sin = math.cos(angle), math.sin(angle)
            cx, cy = w / 2, h / 2
            x = cx - (tw / 2) * cos + (th / 2) * sin
            y = cy - (tw / 2) * sin - (th / 2) * cos
            c.FPDFPageObj_Transform(obj, cos, sin, -sin, cos, x, y)
        else:
            vert, horiz = position.split("-")
            x = {"left": m, "center": (w - tw) / 2, "right": w - m - tw}[horiz]
            y = m if vert == "bottom" else h - m - th
            c.FPDFPageObj_Transform(obj, 1, 0, 0, 1, x, y)
        c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def op_text(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    parts = []
    for i in range(len(src)):
        page = src[i]
        tp = page.get_textpage()
        parts.append(tp.get_text_bounded().replace("\r\n", "\n"))
        tp.close()
        page.close()
    target = out / "out.txt"
    target.write_text("\n\f\n".join(parts), encoding="utf-8")
    return [(target, "")]


def op_crop(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    sides = ("top", "right", "bottom", "left")
    top, right, bottom, left = (max(0.0, min(500.0, float(opts.get(k, 0)))) * MM for k in sides)
    src = _open(sources[0], opts.get("password"))
    for i in sorted(set(parse_spec(opts.get("spec"), len(src)))):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        # De marges gelden zoals je de pagina ziet: bij een gedraaide pagina schuiven ze mee
        rot = page.get_rotation()
        t_, r_, b_, l_ = {
            0: (top, right, bottom, left),
            90: (right, bottom, left, top),
            180: (bottom, left, top, right),
            270: (left, top, right, bottom),
        }[rot]
        box = (x0 + l_, y0 + b_, x1 - r_, y1 - t_)
        if box[2] - box[0] < 10 or box[3] - box[1] < 10:
            raise Fail("pdf_pages")  # er blijft (bijna) niets over
        page.set_mediabox(*box)
        page.set_cropbox(*box)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def _paper(opts: dict, default_landscape: bool = False) -> tuple[float, float]:
    size = opts.get("size", "a4")
    if size not in ("a4", "letter"):
        raise ValueError("formaat")
    w, h = A4 if size == "a4" else LETTER
    landscape = opts.get("landscape")
    if landscape is None:
        landscape = default_landscape
    return (h, w) if landscape else (w, h)


def _n_to_one(src, w: float, h: float, nx: int, ny: int):
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    raw = c.FPDF_ImportNPagesToOne(src.raw, w, h, nx, ny)
    if not raw:
        raise Fail("pdf_unreadable")
    return pdfium.PdfDocument(raw)


NUP_GRID = {2: (2, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3)}


def booklet_order(count: int) -> list[int | None]:
    """Volgorde voor een geniet boekje (punt 162): aangevuld tot een viervoud met lege pagina's
    (None), per vel voorkant [laatste, eerste] en achterkant [tweede, voorlaatste]. Dubbelzijdig
    afdrukken (korte kant), dubbelvouwen en nieten geeft dan de juiste volgorde."""
    total = -(-count // 4) * 4
    order: list[int | None] = []
    for i in range(total // 4):
        for page in (total - 1 - 2 * i, 2 * i, 2 * i + 1, total - 2 - 2 * i):
            order.append(page if page < count else None)
    return order


def op_nup(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """2, 4, 6 of 9 pagina's per vel (punt 163), of een boekje (`booklet`, 2 per vel, punt 162).
    Bij 2 en 6 standaard liggend, bij 4 en 9 staand."""
    n = int(opts.get("n", 2))
    if n not in NUP_GRID:
        raise ValueError("n")
    booklet = opts.get("booklet", False)
    if not isinstance(booklet, bool) or (booklet and n != 2):
        raise ValueError("booklet")
    w, h = _paper(opts, default_landscape=n in (2, 6))
    cols, rows = NUP_GRID[n]
    nx, ny = (cols, rows) if w > h else (rows, cols)
    src = _open(sources[0], opts.get("password"))
    if booklet:
        if len(src) + 3 > MAX_PAGES:
            raise Fail("pdf_too_many")
        width, height = src[0].get_size()
        ordered = _new()
        for page in booklet_order(len(src)):
            if page is None:
                ordered.new_page(width, height)
            else:
                ordered.import_pages(src, [page])
        src = ordered
    dest = _n_to_one(src, w, h, nx, ny)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "boekje" if booklet else f"{n} per vel")]


def op_scale(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Elke pagina als geheel (vector, niets wordt beeld) passend en gecentreerd op het nieuwe
    formaat. pdfium's ImportNPagesToOne kopieert bij 1x1 alleen, dus zelf via een XObject."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    pw, ph = _paper(opts)
    auto = opts.get("landscape") is None
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        rot = page.get_rotation()
        x0, y0, x1, y1 = page.get_cropbox()
        w, h = x1 - x0, y1 - y0
        vw, vh = (w, h) if rot in (0, 180) else (h, w)
        # Zonder keuze volgt elk vel de stand van de pagina (liggend blijft liggend)
        tw, th = (pw, ph) if not auto or (vw > vh) == (pw > ph) else (ph, pw)
        k = min(tw / vw, th / vh)
        # Het XObject van pdfium staat al zoals je de pagina ziet: gedraaid en vanaf (0, 0)
        m = pdfium.PdfMatrix().scale(k, k).translate((tw - vw * k) / 2, (th - vh * k) / 2)
        new = dest.new_page(tw, th)
        xobj = c.FPDF_NewXObjectFromPage(dest.raw, src.raw, i)
        form = c.FPDF_NewFormObjectFromXObject(xobj)
        c.FPDFPageObj_Transform(form, *m.get())
        c.FPDFPage_InsertObject(new.raw, form)
        c.FPDF_CloseXObject(xobj)
        new.gen_content()
        new.close()
        page.close()
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, str(opts.get("size", "a4")).upper())]


def ink(img) -> float:
    """Het deel van de pixels (0..1) dat duidelijk niet wit is."""
    hist = img.convert("L").histogram()
    total = sum(hist) or 1
    return sum(hist[:200]) / total


def op_blank(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    level = max(0.0, min(10.0, float(opts.get("level", 0.5)))) / 100
    src = _open(sources[0], opts.get("password"))
    gone = []
    for i in range(len(src)):
        page = src[i]
        # Klein renderen is genoeg (en snel): een stofje of een vouw telt dan nauwelijks mee
        img = _render(page, 40 / 72, may_draw_forms=True)[0].to_pil()
        page.close()
        if ink(img) <= level:
            gone.append(i)
    if len(gone) == len(src):
        raise Fail("pdf_pages")
    for i in reversed(gone):
        src.del_page(i)
    target = out / "out.pdf"
    _save(src, target)
    return [(target, f"{len(gone)} weg")]


def _view_to_page(rot: int, vw: float, vh: float, x0: float, y0: float):
    """Van hoe je de pagina ziet (vanaf linksonder, met de draaiing) naar de coördinaten van de
    pagina zelf; zoals bij add_image."""
    import pypdfium2 as pdfium

    m = pdfium.PdfMatrix()
    if rot == 90:
        m = m.rotate(90, ccw=True).translate(vh, 0)
    elif rot == 180:
        m = m.rotate(180).translate(vw, vh)
    elif rot == 270:
        m = m.rotate(90).translate(0, vw)
    return m.translate(x0, y0)


def op_ocr(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """De tekstlaag over de pagina's. De herkenning zelf deed de mediaworker al (Op.OCR, via de
    router): opts["layers"] is per pagina (index vanaf 0, als tekst) de lijst [tekst, x, y, w, h],
    deel van de pagina zoals je hem ziet (y vanaf boven; app/ocr/store.placed). Elk woord wordt
    een onzichtbaar tekstobject over zijn vak: zoeken en kopiëren werkt, het beeld blijft."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    layers = opts.get("layers")
    if not isinstance(layers, dict):
        raise ValueError("layers")
    src = _open(sources[0], opts.get("password"))
    font = c.FPDFText_LoadStandardFont(src.raw, b"Helvetica")
    for key, words in layers.items():
        i = int(key)
        if not 0 <= i < len(src) or not isinstance(words, list):
            raise Fail("pdf_pages")
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation() % 360
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        to_page = _view_to_page(rot, vw, vh, x0, y0)
        for word in words[:20_000]:
            text, x, y, w, h = str(word[0])[:200], *(float(v) for v in word[1:5])
            if not text.strip() or w <= 0 or h <= 0:
                continue
            bw, bh = w * vw, h * vh
            size = max(1.0, bh)
            obj = c.FPDFPageObj_CreateTextObj(src.raw, font, ctypes.c_float(size))
            wide = (text + "\x00").encode("utf-16-le")
            chars = ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR))
            c.FPDFText_SetText(obj, chars)
            c.FPDFTextObj_SetTextRenderMode(obj, c.FPDF_TEXTRENDERMODE_INVISIBLE)
            left, bottom, right, top = (ctypes.c_float() for _ in range(4))
            c.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in (left, bottom, right, top)))
            natural = (right.value - left.value) or len(text) * size * 0.55
            m = (
                pdfium.PdfMatrix()
                .scale(bw / natural, 1)
                .translate(x * vw, vh - (y + h) * vh + bh * 0.2)
                .multiply(to_page)
            )
            c.FPDFPageObj_Transform(obj, *m.get())
            c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "OCR")]


def op_strip_meta(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Metadata eraf: de pagina's naar een nieuw, leeg document. Zo gaan titel, auteur,
    programma, datums en XMP niet mee (die staan in de catalogus en /Info, niet op de pagina's);
    ook de inhoudsopgave en bijlagen vallen weg."""
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    dest.import_pages(src)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_flatten(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    try:
        src.init_forms()  # bij een formulier: zodat de ingevulde velden er ook in komen
    except Exception:  # noqa: BLE001 - dan zonder; de opmerkingen gaan er nog steeds in
        pass
    for i in range(len(src)):
        page = src[i]
        # pypdfium2 wil voor page.flatten() een formulier; pdfium zelf niet
        c.FPDFPage_Flatten(page.raw, c.FLAT_NORMALDISPLAY)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_IMAGES = 500


def op_extract_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    files: list[tuple[Path, str]] = []
    for i in parse_spec(opts.get("spec"), len(src)):
        page = src[i]
        k = 0
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            w, h = obj.get_px_size()
            if w * h < 64:  # stipjes en lijntjes overslaan
                continue
            k += 1
            base = out / f"p{i + 1}-{k}"
            try:
                obj.extract(str(base), fb_format="png")
            except Exception:  # noqa: BLE001 - een afbeelding die pdfium niet kan lezen: overslaan
                continue
            made = next(out.glob(f"p{i + 1}-{k}.*"), None)
            if made is not None:
                files.append((made, f"p{i + 1}-{k}"))
            if len(files) >= MAX_IMAGES:
                break
        page.close()
        if len(files) >= MAX_IMAGES:
            break
    if not files:
        raise Fail("pdf_no_images")
    return files


def op_add_image(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2 as pdfium
    from PIL import Image, ImageOps

    pdfs = [s for s in sources if _is_pdf(s)]
    images = [s for s in sources if not _is_pdf(s)]
    if len(pdfs) != 1 or len(images) != 1:
        raise ValueError("bronnen")
    position = opts.get("position") or "bottom-right"
    if position not in POSITIONS:
        raise ValueError("positie")
    width = max(5.0, min(500.0, float(opts.get("width", 40)))) * MM
    margin = max(0.0, min(100.0, float(opts.get("margin", 10)))) * MM
    opacity = max(0.05, min(1.0, float(opts.get("opacity", 1))))
    try:
        img = ImageOps.exif_transpose(Image.open(images[0]))
        img.load()
    except Exception:  # noqa: BLE001
        raise Fail("pdf_image") from None
    img = img.convert("RGBA")
    if opacity < 1:
        alpha = img.split()[-1].point(lambda v: round(v * opacity))
        img.putalpha(alpha)
    height = width * img.height / img.width
    src = _open(pdfs[0], opts.get("password"))
    bitmap = pdfium.PdfBitmap.from_pil(img)
    for i in sorted(set(parse_spec(opts.get("spec"), len(src)))):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation()
        # Zoals je de pagina ziet: bij een gedraaide pagina rekenen we in de gedraaide maat
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        if position == "center":
            x, y = (vw - width) / 2, (vh - height) / 2
        else:
            vert, horiz = position.split("-")
            x = {"left": margin, "center": (vw - width) / 2, "right": vw - margin - width}[horiz]
            y = margin if vert == "bottom" else vh - margin - height
        obj = pdfium.PdfImage.new(src)
        obj.set_bitmap(bitmap)
        m = pdfium.PdfMatrix().scale(width, height).translate(x, y)
        obj.set_matrix(m.multiply(_view_to_page(rot % 360, vw, vh, x0, y0)))
        page.insert_obj(obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_FIND = 20
MAX_BOXES = 500


Rect = tuple[float, float, float, float]


def _find_rects(page, terms: list[str], match_case: bool) -> list[Rect]:
    """Waar de zoekwoorden op de pagina staan, in PDF-punten (links, onder, rechts, boven)."""
    text = page.get_textpage()
    found = []
    try:
        for term in terms:
            searcher = text.search(term, match_case=match_case)
            while hit := searcher.get_next():
                index, count = hit
                for r in range(text.count_rects(index, count)):
                    found.append(text.get_rect(r))
                if len(found) > MAX_BOXES:
                    raise Fail("pdf_redact_many")
            searcher.close()
    finally:
        text.close()
    return found


def _to_device(page, w: int, h: int, x: float, y: float) -> tuple[float, float]:
    import ctypes

    import pypdfium2.raw as c

    dx, dy = ctypes.c_int(), ctypes.c_int()
    c.FPDF_PageToDevice(page.raw, 0, 0, w, h, 0, x, y, ctypes.byref(dx), ctypes.byref(dy))
    return dx.value, dy.value


def op_redact(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Weglakken: op elke pagina met iets weg te lakken wordt de pagina een beeld met zwarte
    vakken, dus de tekst eronder is echt weg (niet alleen bedekt). Vakken komen van `boxes`
    ([{page (vanaf 1), x, y, w, h}] in delen van 0 tot 1 van de pagina zoals je ze ziet) en van
    `find` (woorden of zinnen; `match_case`). Andere pagina's blijven zoals ze waren."""
    from PIL import ImageDraw

    dpi = max(72, min(MAX_DPI, int(opts.get("dpi", 150))))
    terms = [str(t).strip() for t in (opts.get("find") or []) if str(t).strip()]
    boxes = opts.get("boxes") or []
    if len(terms) > MAX_FIND or len(boxes) > MAX_BOXES or not isinstance(boxes, list):
        raise ValueError("te veel")
    src = _open(sources[0], opts.get("password"))
    per_page: dict[int, list[tuple[float, float, float, float]]] = {}
    for b in boxes:
        i = int(b["page"]) - 1
        x, y, w, h = (float(b[k]) for k in ("x", "y", "w", "h"))
        if not (0 <= i < len(src) and 0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
            raise ValueError("vak")
        per_page.setdefault(i, []).append((x, y, min(1.0, x + w), min(1.0, y + h)))
    found = 0
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        rects = _find_rects(page, terms, bool(opts.get("match_case"))) if terms else []
        found += len(rects)
        if not rects and i not in per_page:
            page.close()
            dest.import_pages(src, [i])
            continue
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB")
        w, h = img.size
        draw = ImageDraw.Draw(img)
        pad = max(1, round(scale))
        for left, bottom, right, top in rects:
            ax, ay = _to_device(page, w, h, left, bottom)
            bx, by = _to_device(page, w, h, right, top)
            draw.rectangle(
                (min(ax, bx) - pad, min(ay, by) - pad, max(ax, bx) + pad, max(ay, by) + pad),
                fill="black",
            )
        for x0, y0, x1, y1 in per_page.get(i, []):
            draw.rectangle((x0 * w, y0 * h, x1 * w, y1 * h), fill="black")
        page.close()
        _pil_page(dest, img, scale * 72, 85)
    if terms and not found and not per_page:
        raise Fail("pdf_redact_none")
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def info(sources: list[str], opts: dict) -> dict:
    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    return {"pages": len(src)}


PERMISSIONS = {  # de bits van /P (PDF 1.7, tabel 22), vanaf 1
    "print": 3,
    "modify": 4,
    "copy": 5,
    "annotate": 6,
    "fill_forms": 9,
    "assemble": 11,
    "print_high": 12,
}
FONT_PAGES = 50
MAX_FONTS = 100


def _font_name(font, getter) -> str:
    import ctypes

    n = getter(font, None, 0)
    if n <= 0:
        return ""
    buf = ctypes.create_string_buffer(n)
    getter(font, buf, n)
    return buf.value.decode("utf-8", "replace")


def inspect(sources: list[str], opts: dict) -> dict:
    """Alles wat pdfium over het document zegt, als JSON (voor de tool PDF-info)."""
    import pypdfium2.raw as c

    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    meta = {k: v for k, v in src.get_metadata_dict(skip_empty=True).items() if v}
    sizes: dict[str, int] = {}
    for i in range(len(src)):
        w, h = src.get_page_size(i)
        key = f"{round(w * 25.4 / 72)} × {round(h * 25.4 / 72)} mm"
        sizes[key] = sizes.get(key, 0) + 1
    fonts: dict[str, bool] = {}
    for i in range(min(len(src), FONT_PAGES)):
        page = src[i]
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_TEXT], max_depth=4):
            font = c.FPDFTextObj_GetFont(obj.raw)
            if not font:
                continue
            name = _font_name(font, c.FPDFFont_GetBaseFontName) or _font_name(
                font, c.FPDFFont_GetFamilyName
            )
            if name and name not in fonts and len(fonts) < MAX_FONTS:
                fonts[name] = bool(c.FPDFFont_GetIsEmbedded(font))
        page.close()
    perms_raw = c.FPDF_GetDocPermissions(src.raw) & 0xFFFFFFFF
    encrypted = c.FPDF_GetSecurityHandlerRevision(src.raw) != -1
    formtype = src.get_formtype()
    toc = []
    # level telt vanaf 0 (pdfium); page vanaf 1, None zonder geldige bestemming
    for item in src.get_toc(max_depth=6):
        if len(toc) >= 1000:
            break
        dest = item.get_dest()
        index = dest.get_index() if dest is not None else None
        toc.append(
            {
                "title": str(item.get_title() or "")[:500],
                "level": item.level,
                "page": index + 1 if index is not None else None,
            }
        )
    return {
        "pages": len(src),
        "version": src.get_version(),
        "metadata": {k: str(v)[:500] for k, v in meta.items()},
        "page_sizes": [{"size": k, "count": n} for k, n in sizes.items()],
        "fonts": [{"name": k, "embedded": v} for k, v in sorted(fonts.items())],
        "fonts_partial": len(src) > FONT_PAGES,
        "encrypted": encrypted,
        "permissions": {k: bool(perms_raw & (1 << (bit - 1))) for k, bit in PERMISSIONS.items()}
        if encrypted
        else None,
        "form": {0: None, 1: "AcroForm", 2: "XFA", 3: "XFA"}.get(formtype),
        "signatures": c.FPDF_GetSignatureCount(src.raw),
        "attachments": src.count_attachments(),
        "tagged": bool(src.is_tagged()),
        "toc": toc,
    }


OPS = {
    "merge": op_merge,
    "insert": op_insert,
    "pages": op_pages,
    "remove": op_remove,
    "split": op_split,
    "rotate": op_rotate,
    "images": op_images,
    "to_images": op_to_images,
    "compress": op_compress,
    "unlock": op_unlock,
    "stamp": op_stamp,
    "text": op_text,
    "crop": op_crop,
    "nup": op_nup,
    "scale": op_scale,
    "blank": op_blank,
    "add_blank": op_add_blank,
    "ocr": op_ocr,
    "extract_images": op_extract_images,
    "add_image": op_add_image,
    "flatten": op_flatten,
    "redact": op_redact,
    "strip_meta": op_strip_meta,
    "recolor": op_recolor,
    "scan": op_scan,
}


def _pike(name: str):
    """Een bewerking uit pike.py (pikepdf), pas geïmporteerd als hij nodig is."""

    def run(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
        from app.pdftools import pike

        # Als eigen proces is dit bestand __main__: de Fail van pike (uit app.pdftools.work) is
        # dan een andere klasse; omzetten naar deze, anders wordt elke fout pdf_unreadable
        try:
            return pike.OPS[name](sources, out, opts)
        except Exception as e:
            if type(e).__name__ == "Fail" and not isinstance(e, Fail):
                raise Fail(e.code) from None
            raise

    return run


for _name in (
    "protect", "metadata", "repair", "sanitize", "remove_annots", "overlay", "single_page",
    "split_size", "attach", "attachments", "bookmarks", "remove_images", "javascript",
):  # fmt: skip
    OPS[_name] = _pike(_name)


def _export(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """PDF naar Word, Excel, CSV, HTML of Markdown (export.py), pas geïmporteerd als nodig."""
    from app.pdftools import export

    try:
        return export.op_export(sources, out, opts)
    except Exception as e:
        if type(e).__name__ == "Fail" and not isinstance(e, Fail):
            raise Fail(e.code) from None
        raise


OPS["export"] = _export


THUMB_PAGES = 300


def thumbs(sources: list[str], opts: dict) -> dict:
    """Kleine voorbeelden van de pagina's (hooguit THUMB_PAGES), als data-URL's (JPEG), voor het
    scherm "Pagina's kiezen of herschikken". `height` in pixels (40 tot 200, standaard 120).
    In stukken (backlog-tools punt 97): `start` (vanaf 0) en `count` (1 tot THUMB_PAGES); het
    antwoord zegt vanaf welke pagina (`start`)."""
    import base64
    import io

    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    try:
        height = max(40, min(200, int(opts.get("height") or 120)))
        start = max(0, min(THUMB_PAGES, int(opts.get("start") or 0)))
        count = max(1, min(THUMB_PAGES, int(opts.get("count") or THUMB_PAGES)))
    except (TypeError, ValueError):
        return {"error": "invalid_input"}
    out = []
    for i in range(start, min(len(src), THUMB_PAGES, start + count)):
        page = src[i]
        _w, h = page.get_size()
        img = _render(page, height / max(h, 1))[0].to_pil().convert("RGB")
        page.close()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=70)
        out.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode())
    return {"pages": len(src), "start": start, "thumbs": out}


def run(request: dict) -> dict:
    op = request["op"]
    sources = [str(s) for s in request["sources"]]
    opts = request.get("opts") or {}
    try:
        # Zonder bestand terug: het antwoord zelf (info, inspect, thumbs)
        if op in ("info", "inspect", "thumbs"):
            return {"info": info, "inspect": inspect, "thumbs": thumbs}[op](sources, opts)
        files = OPS[op](sources, Path(request["out"]), opts)
    except Fail as e:
        return {"error": e.code}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        # Opties van het verkeerde type (een getal waar tekst hoort): de invoer, niet het bestand
        return {"error": "invalid_input"}
    return {"files": [{"path": str(p), "suffix": s} for p, s in files]}


def main() -> None:
    request = json.loads(sys.stdin.read())
    memory = int(request.get("memory_mb", 2048)) * 1024 * 1024
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (memory, hard))
    except (ValueError, OSError):
        pass
    sys.stdout.write(json.dumps(run(request)))


if __name__ == "__main__":
    main()
