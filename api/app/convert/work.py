"""Omzetten en bewerken van afbeeldingen (fase 10, eerste stuk), in een eigen proces zoals de
PDF-tools: een kapotte of kwaadaardige afbeelding laat hooguit dit proces vallen.

    python -m app.convert.work < verzoek.json > antwoord.json

Verzoek: {"source", "out" (map), "opts", "max_pixels", "memory_mb"}.
Antwoord: {"path", "ext"} of {"error": code}.

opts (alles optioneel):
- format: jpg | png | webp | avif | gif | bmp | tiff | ico | pdf | "" (hetzelfde als de bron);
- quality: 1..100 (jpg, webp, avif); max_side: px (verkleinen, nooit vergroten); percent: 1..100;
- rotate: 0 | 90 | 180 | 270 (rechtsom); flip: "" | "h" | "v";
- strip: "" | "all" | "gps" (alle metadata weg, of alleen de plaats).

De richting uit EXIF wordt altijd toegepast (het beeld staat daarna recht, zonder EXIF-draaiing).
Alleen Pillow en pillow-heif (al in de app).
"""

from __future__ import annotations

import json
import resource
import sys
import warnings
from pathlib import Path

FORMATS = {
    "jpg": ("JPEG", "jpg"),
    "png": ("PNG", "png"),
    "webp": ("WEBP", "webp"),
    "avif": ("AVIF", "avif"),
    "gif": ("GIF", "gif"),
    "bmp": ("BMP", "bmp"),
    "tiff": ("TIFF", "tiff"),
    "ico": ("ICO", "ico"),
    "pdf": ("PDF", "pdf"),
}
# Van het formaat dat Pillow las naar onze naam (voor "hetzelfde als de bron")
READ_AS = {
    "JPEG": "jpg",
    "MPO": "jpg",
    "PNG": "png",
    "WEBP": "webp",
    "AVIF": "avif",
    "GIF": "gif",
    "BMP": "bmp",
    "TIFF": "tiff",
    "ICO": "ico",
    "HEIF": "jpg",  # HEIC terugschrijven kan niet: dan JPG
}
GPS_TAG = 0x8825
ORIENTATION = 0x0112


class Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _pillow(max_pixels: int):
    from PIL import Image

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    Image.MAX_IMAGE_PIXELS = max_pixels
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    return Image


def convert(source: Path, out: Path, opts: dict, max_pixels: int = 100_000_000) -> tuple[Path, str]:
    Image = _pillow(max_pixels)
    from PIL import ImageOps

    try:
        img = Image.open(source)
        read_as = img.format or ""
        exif = img.getexif()
        icc = img.info.get("icc_profile")
        img = ImageOps.exif_transpose(img)
        img.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Fail("convert_too_big") from None
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("convert_unreadable") from None

    fmt = str(opts.get("format") or READ_AS.get(read_as, "png"))
    if fmt not in FORMATS:
        raise ValueError("formaat")
    pil_format, ext = FORMATS[fmt]

    # Formaat van het beeld
    w, h = img.size
    scale = 1.0
    if opts.get("percent"):
        scale = max(0.01, min(1.0, int(opts["percent"]) / 100))
    if opts.get("max_side"):
        side = max(16, int(opts["max_side"]))
        scale = min(scale, side / max(w, h))
    if scale < 1.0:
        img = img.resize(
            (max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS
        )

    rotate = int(opts.get("rotate") or 0)
    if rotate not in (0, 90, 180, 270):
        raise ValueError("draaien")
    if rotate:
        img = img.rotate(-rotate, expand=True)
    flip = opts.get("flip") or ""
    if flip == "h":
        img = ImageOps.mirror(img)
    elif flip == "v":
        img = ImageOps.flip(img)

    # Metadata: de richting is al toegepast; GPS of alles weg naar keuze
    strip = opts.get("strip") or ""
    if strip not in ("", "all", "gps"):
        raise ValueError("strip")
    if ORIENTATION in exif:
        del exif[ORIENTATION]
    if strip == "gps" and GPS_TAG in exif:
        del exif[GPS_TAG]

    # Kleurmodus per doel
    if pil_format in ("JPEG", "BMP", "PDF") and img.mode not in ("RGB", "L", "CMYK"):
        if "A" in img.getbands() or img.mode == "P":
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", img.size, "white")
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
    if pil_format == "GIF" and img.mode not in ("P", "L"):
        img = (
            img.convert("RGBA").quantize(256)
            if "A" in img.getbands()
            else img.convert("P", palette=Image.Palette.ADAPTIVE)
        )
    if pil_format == "ICO":
        img.thumbnail((256, 256))

    params: dict = {}
    quality = int(opts.get("quality") or 0)
    if pil_format in ("JPEG", "WEBP", "AVIF"):
        params["quality"] = max(1, min(100, quality or (85 if pil_format == "JPEG" else 80)))
    if pil_format == "JPEG":
        params.update(optimize=True, progressive=True)
    if pil_format == "PNG":
        params["optimize"] = True
    if pil_format in ("JPEG", "WEBP", "AVIF", "PNG", "TIFF") and strip != "all":
        if len(exif):
            params["exif"] = exif.tobytes()
        if icc:
            params["icc_profile"] = icc
    elif icc and pil_format in ("JPEG", "WEBP", "AVIF", "PNG", "TIFF"):
        params["icc_profile"] = icc  # het kleurprofiel is geen privé-informatie
    if pil_format == "PDF":
        params["resolution"] = 72.0

    target = out / f"out.{ext}"
    try:
        img.save(target, pil_format, **params)
    except (OSError, ValueError):
        raise Fail("convert_failed") from None
    return target, ext


def run(request: dict) -> dict:
    try:
        path, ext = convert(
            Path(request["source"]),
            Path(request["out"]),
            request.get("opts") or {},
            int(request.get("max_pixels") or 100_000_000),
        )
    except Fail as e:
        return {"error": e.code}
    except (ValueError, KeyError, TypeError):
        return {"error": "invalid_input"}
    return {"path": str(path), "ext": ext}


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
