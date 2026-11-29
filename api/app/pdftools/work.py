"""Het werk van de PDF-tools (Stirling-achtig), in een eigen proces: een kapotte of kwaadaardige
PDF kan zo hooguit dit proces laten crashen, niet de server (zoals render.py).

    python -m app.pdftools.work < verzoek.json > antwoord.json

Verzoek: {"op", "sources": [pad, ...], "out": map, "opts": {...}, "memory_mb"}.
Antwoord: {"files": [{"path", "suffix"}]} of {"error": code} met een code uit ERRORS. Een
onverwachte fout eindigt met een exitcode en de melding op stderr.

Alleen pypdfium2 en Pillow (allebei al in de app voor de previews); geen ghostscript of qpdf.

Bewerkingen (opts tussen haakjes):
- merge: alle bronnen achter elkaar (PDF's en afbeeldingen door elkaar mag);
- pages (spec): alleen deze pagina's in deze volgorde, bijv. "3,1-2,5-" (ook om pagina's weg te
  halen of te herschikken; "-" achteraan = tot het einde; "r" = omgekeerd);
- remove (spec): deze pagina's weg;
- split (mode "each" | "ranges" | "every", spec, n): een PDF per pagina, per bereik of per n;
- rotate (angle 90/180/270, spec of leeg = alle);
- images (size "a4" | "letter" | "fit", margin mm, landscape): afbeeldingen naar één PDF;
- to_images (format "png" | "jpg", dpi, spec): elke pagina als afbeelding;
- compress (dpi, quality): elke pagina als JPEG opnieuw (tekst wordt beeld, niet meer te
  selecteren; groot verschil bij scans en foto's);
- unlock (password): het wachtwoord eraf;
- stamp (kind "numbers" | "text", text, position, size, opacity, start, spec): paginanummers
  ("{n}" en "{total}" in de tekst) of een watermerk;
- text: de tekst eruit als .txt;
- info: aantal pagina's en of er een wachtwoord op zit (voor de web-app).
"""

from __future__ import annotations

import json
import math
import resource
import sys
from pathlib import Path

MAX_PAGES = 2000
MAX_DPI = 300
ERRORS = ("pdf_unreadable", "pdf_password", "pdf_pages", "pdf_too_many", "pdf_image")
A4 = (595.28, 841.89)
LETTER = (612.0, 792.0)


class Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- paginabereiken ---


def parse_spec(spec: str | None, count: int) -> list[int]:
    """ "1-3,5,7-" (vanaf 1, volgorde blijft, dubbel mag) naar indexen vanaf 0. Leeg = alle.
    "r" of "-r" achter een bereik keert het om ("5-1" kan ook). Buiten het document: Fail."""
    spec = (spec or "").replace(" ", "")
    if not spec:
        return list(range(count))
    out: list[int] = []
    for part in spec.split(","):
        if not part:
            continue
        if part in ("r", "rev"):
            out.extend(reversed(range(count)))
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else count
            step = 1 if end >= start else -1
            pages = range(start, end + step, step)
        else:
            pages = [int(part)]
        for p in pages:
            if not 1 <= p <= count:
                raise Fail("pdf_pages")
            out.append(p - 1)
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


def op_split(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    count = len(src)
    mode = opts.get("mode", "each")
    if mode == "ranges":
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
        files.append((target, f"p{first}" if first == last else f"p{first}-{last}"))
    return files


def op_rotate(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    angle = int(opts.get("angle", 90))
    if angle not in (90, 180, 270):
        raise ValueError("hoek")
    src = _open(sources[0], opts.get("password"))
    for i in sorted(set(parse_spec(opts.get("spec"), len(src)))):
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
        img = page.render(scale=dpi / 72).to_pil()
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
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        img = page.render(scale=dpi / 72).to_pil().convert("RGB")
        page.close()
        _pil_page(dest, img, dpi, quality)
    target = out / "out.pdf"
    _save(dest, target)
    if target.stat().st_size >= Path(sources[0]).stat().st_size:
        # Niet kleiner geworden (al een kleine tekst-PDF): het origineel teruggeven
        target.write_bytes(Path(sources[0]).read_bytes())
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
    for i in range(total):
        if i not in which:
            continue
        page = src[i]
        w, h = page.get_size()
        text = template.replace("{n}", str(i + start)).replace("{total}", str(total + start - 1))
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


def info(sources: list[str], opts: dict) -> dict:
    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    return {"pages": len(src)}


OPS = {
    "merge": op_merge,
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
}


def run(request: dict) -> dict:
    op = request["op"]
    sources = [str(s) for s in request["sources"]]
    opts = request.get("opts") or {}
    if op == "info":
        return info(sources, opts)
    fn = OPS[op]
    out = Path(request["out"])
    try:
        files = fn(sources, out, opts)
    except Fail as e:
        return {"error": e.code}
    except (ValueError, KeyError, TypeError):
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
