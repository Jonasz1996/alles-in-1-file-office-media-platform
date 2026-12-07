"""Omzetten en bewerken van afbeeldingen (fase 10, eerste stuk), in een eigen proces zoals de
PDF-tools: een kapotte of kwaadaardige afbeelding laat hooguit dit proces vallen.

    python -m app.convert.work < verzoek.json > antwoord.json

Verzoek: {"source", "out" (map), "opts", "max_pixels", "memory_mb"}.
Antwoord: {"path", "ext"} of {"error": code}.

opts (alles optioneel):
- format: jpg | png | webp | avif | gif | bmp | tiff | ico | pdf | heic | jp2 | tga | qoi | ppm |
  icns | "" (hetzelfde als de bron); jxl doet de route (PNG hier, dan de mediaworker);
- quality: 1..100 (jpg, webp, avif); max_side: px (verkleinen, nooit vergroten); percent: 1..100;
- target_kb: hooguit zoveel KB (jpg, webp, avif): de kwaliteit zoekt zichzelf, zo nodig kleiner;
- rotate: 0 | 90 | 180 | 270 (rechtsom); flip: "" | "h" | "v";
- sepia: true (bruine oude-foto-tint), invert: true (kleuren omkeren, negatief);
- round: true (rond bijsnijden: het midden als cirkel, erbuiten doorzichtig);
- border: {size: 1..25 (% van de korte kant), color: #rrggbb} (een kader, na de tekst erop);
- logo: {position, size: 5..80 (% van de breedte), opacity: 5..100} met het beeld in het verzoek
  als "logo" (een pad): een logo erop, na de tekst en vóór het kader;
- strip: "" | "all" | "gps" (alle metadata weg, of alleen de plaats);
- shift_date: minuten (+ of -, hooguit 100 jaar): de opnamedatums in EXIF verschuiven, voor een
  camera die op de verkeerde tijd stond.

De richting uit EXIF wordt altijd toegepast (het beeld staat daarna recht, zonder EXIF-draaiing).
Alleen Pillow en pillow-heif (al in de app).
"""

from __future__ import annotations

import json
import math
import re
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
    "heic": ("HEIF", "heic"),  # pillow-heif schrijft HEIC
    "jp2": ("JPEG2000", "jp2"),
    "tga": ("TGA", "tga"),
    "qoi": ("QOI", "qoi"),
    "ppm": ("PPM", "ppm"),
    "icns": ("ICNS", "icns"),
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
    "HEIF": "heic",
    "JPEG2000": "jp2",
    "TGA": "tga",
    "QOI": "qoi",
    "PPM": "ppm",
    "ICNS": "icns",
}
GPS_TAG = 0x8825
EXIF_IFD = 0x8769
# DateTime (IFD0), DateTimeOriginal en DateTimeDigitized (Exif-IFD)
DATE_TAGS = (0x0132,)
EXIF_DATE_TAGS = (0x9003, 0x9004)
MAX_SHIFT_MINUTES = 100 * 366 * 24 * 60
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


ASPECTS = {
    "1:1": (1, 1),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "3:2": (3, 2),
    "2:3": (2, 3),
    "16:9": (16, 9),
    "9:16": (9, 16),
}


def _crop_box(size: tuple[int, int], crop, aspect) -> tuple[int, int, int, int] | None:
    """Het vak om bij te snijden in pixels, of None (niets doen). Fout invoer: ValueError."""
    w, h = size
    if crop:
        if not isinstance(crop, dict):
            raise ValueError("crop")
        try:
            x, y, cw, ch = (float(crop[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            raise ValueError("crop") from None
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < cw <= 1 and 0 < ch <= 1):
            raise ValueError("crop")
        left, top = round(x * w), round(y * h)
        right, bottom = min(w, round((x + cw) * w)), min(h, round((y + ch) * h))
        if right - left < 1 or bottom - top < 1:
            raise ValueError("crop")
        return None if (left, top, right, bottom) == (0, 0, w, h) else (left, top, right, bottom)
    if aspect:
        if aspect not in ASPECTS:
            raise ValueError("aspect")
        a, b = ASPECTS[aspect]
        cw, ch = (w, max(1, round(w * b / a))) if w * b <= h * a else (max(1, round(h * a / b)), h)
        left, top = (w - cw) // 2, (h - ch) // 2
        return None if (cw, ch) == (w, h) else (left, top, left + cw, top + ch)
    return None


# Onzichtbare tekens die tekst anders laten lijken dan hij is (richting omkeren, nulbreedte,
# zachte afbreking) en stuurtekens: weg uit tekst die we op een beeld zetten (punt 138)
HIDDEN = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"
)


def clean_text(text: str) -> str:
    """Tekst voor op een beeld: zonder onzichtbare en stuurtekens, regeleinden en tabs worden een
    spatie, en zonder spaties aan de randen."""
    return HIDDEN.sub("", text.replace("\t", " ").replace("\r\n", " ").replace("\n", " ")).strip()


MAX_STRAIGHTEN = 45


def _inner_box(w: int, h: int, degrees: float) -> tuple[float, float]:
    """Het grootste rechte vak binnen een beeld van w x h dat over degrees gedraaid is."""
    a = math.radians(abs(degrees))
    sin_a, cos_a = abs(math.sin(a)), abs(math.cos(a))
    long_side, short_side = (w, h) if w >= h else (h, w)
    if short_side <= 2 * sin_a * cos_a * long_side or abs(sin_a - cos_a) < 1e-10:
        half = short_side / 2
        return (half / sin_a, half / cos_a) if w >= h else (half / cos_a, half / sin_a)
    cos_2a = cos_a * cos_a - sin_a * sin_a
    return (w * cos_a - h * sin_a) / cos_2a, (h * cos_a - w * sin_a) / cos_2a


def _straighten(img, degrees):
    """Een scheve foto rechtzetten (backlog-tools punt 126): -45 tot 45 graden, positief = met
    de klok mee; daarna het grootste rechte vak eruit, zodat er geen lege hoeken zijn."""
    from PIL import Image

    angle = float(degrees)
    if not -MAX_STRAIGHTEN <= angle <= MAX_STRAIGHTEN or math.isnan(angle):
        raise ValueError("rechtzetten")
    if not angle:
        return img
    if img.mode not in ("RGB", "RGBA", "L", "LA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    w, h = img.size
    turned = img.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    bw, bh = _inner_box(w, h, angle)
    bw, bh = max(1, int(bw)), max(1, int(bh))
    left, top = (turned.width - bw) // 2, (turned.height - bh) // 2
    return turned.crop((left, top, left + bw, top + bh))


def _warmth(rgb, warmth):
    """Kleurtemperatuur (punt 135): -100 (kouder, blauwer) tot 100 (warmer, geler); rood en
    blauw schuiven tegengesteld, tot 20 % bij de uitersten."""
    from PIL import Image

    value = float(warmth)
    if not -100 <= value <= 100 or math.isnan(value):
        raise ValueError("warmth")
    k = value / 100 * 0.2
    r, g, b = rgb.split()
    r = r.point(lambda v: min(255, round(v * (1 + k))))
    b = b.point(lambda v: min(255, round(v * (1 - k))))
    return Image.merge("RGB", (r, g, b))


def _adjust(img, opts: dict):
    from PIL import ImageEnhance, ImageOps

    # Automatisch verbeteren: per kleur het bereik oprekken (1% aan beide kanten mag wegvallen);
    # zo gaan een flets contrast en een kleurzweem samen weg (backlog-tools punt 116)
    if opts.get("auto"):
        img = _keep_alpha(img, lambda rgb: ImageOps.autocontrast(rgb, cutoff=AUTO_CUTOFF))
    if opts.get("denoise"):
        img = _keep_alpha(img, lambda rgb: _denoise(rgb, opts["denoise"]))
    if opts.get("warmth"):
        img = _keep_alpha(img, lambda rgb: _warmth(rgb, opts["warmth"]))
    for key in ("brightness", "contrast", "sharpness", "saturation"):
        if key not in opts or opts[key] in (None, ""):
            continue
        level = int(opts[key])
        if not 0 <= level <= 300:
            raise ValueError(key)
        if level == 100:
            continue
        if img.mode not in ("RGB", "RGBA", "L", "LA"):
            img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
        enhancer = {
            "brightness": ImageEnhance.Brightness,
            "contrast": ImageEnhance.Contrast,
            "sharpness": ImageEnhance.Sharpness,
            "saturation": ImageEnhance.Color,
        }[key]
        if img.mode in ("RGBA", "LA"):  # de doorzichtigheid blijft zoals ze was
            alpha = img.getchannel("A")
            img = enhancer(img.convert(img.mode[:-1])).enhance(level / 100)
            img.putalpha(alpha)
        else:
            img = enhancer(img).enhance(level / 100)
    if opts.get("gamma") not in (None, "", 100):
        img = _keep_alpha(img, lambda rgb: _gamma(rgb, opts["gamma"]))
    if opts.get("keep_color"):
        img = _keep_alpha(img, lambda rgb: _keep_color(rgb, opts["keep_color"]))
    if opts.get("effect"):
        img = _keep_alpha(img, lambda rgb: _effect(rgb, opts["effect"]))
    if opts.get("posterize"):
        img = _keep_alpha(img, lambda rgb: _posterize(rgb, opts["posterize"]))
    if opts.get("vignette"):
        img = _keep_alpha(img, lambda rgb: _vignette(rgb, opts["vignette"]))
    if opts.get("gray"):
        if "A" in img.getbands() or img.mode == "P":
            rgba = img.convert("RGBA")
            img = ImageOps.grayscale(rgba)
            img.putalpha(rgba.getchannel("A"))
        else:
            img = ImageOps.grayscale(img)
    if opts.get("sepia"):
        img = _keep_alpha(
            img, lambda rgb: ImageOps.colorize(ImageOps.grayscale(rgb), SEPIA_DARK, SEPIA_LIGHT)
        )
    if opts.get("invert"):
        img = _keep_alpha(img, ImageOps.invert)
    return _blur(img, opts)


def _denoise(rgb, level):
    """Ruis verminderen (`denoise`, 1 tot 3): een mediaanfilter van 3, 5 of 7 pixels. Haalt
    korrel en losse puntjes weg en houdt randen scherper dan vervagen (backlog-tools punt 146)."""
    from PIL import ImageFilter

    level = int(level)
    if not 0 <= level <= 3:
        raise ValueError("denoise")
    return rgb.filter(ImageFilter.MedianFilter(1 + 2 * level)) if level else rgb


VIGNETTE_MAX = 0.85
EFFECTS = ("emboss", "contour", "edges", "sketch")


def _gamma(rgb, gamma):
    """Gamma (`gamma`, 20 tot 500 %, 100 = gelijk): hoger maakt de schaduwen lichter zonder het
    wit te laten uitbijten, lager maakt ze donkerder (backlog-tools punt 155)."""
    value = float(gamma)
    if not 20 <= value <= 500:
        raise ValueError("gamma")
    inv = 100 / value
    table = [round(255 * (i / 255) ** inv) for i in range(256)]
    return rgb.point(table * len(rgb.getbands()))


def _posterize(rgb, bits):
    """Posteriseren (`posterize`, 1 tot 7 bits per kleur): vlakke kleuren zoals een affiche
    (backlog-tools punt 154). 0 of 8 = niets."""
    from PIL import ImageOps

    level = int(bits)
    if not 0 <= level <= 8:
        raise ValueError("posterize")
    return ImageOps.posterize(rgb, level) if 0 < level < 8 else rgb


def _effect(rgb, effect):
    """Een effect (`effect`, punt 156): reliëf (emboss), contour, randen (edges, wit op zwart)
    of een potloodschets (sketch: grijs, randen donker op wit)."""
    from PIL import ImageChops, ImageFilter, ImageOps

    if effect not in EFFECTS:
        raise ValueError("effect")
    if effect == "emboss":
        return rgb.filter(ImageFilter.EMBOSS)
    if effect == "contour":
        return rgb.filter(ImageFilter.CONTOUR)
    gray = ImageOps.grayscale(rgb)
    edges = gray.filter(ImageFilter.FIND_EDGES)
    if effect == "edges":
        return edges.convert(rgb.mode)
    # Schets: de randen (wat versterkt) omgekeerd, over een lichte versie van het beeld
    soft = ImageOps.invert(edges.point(lambda v: min(255, v * 3)))
    light = gray.point(lambda v: 160 + v * 95 // 255)
    return ImageChops.multiply(soft, light).convert(rgb.mode)


def _keep_color(rgb, spec):
    """Eén kleur behouden (`keep_color {color, tolerance}`, punt 161): de rest wordt grijs. De
    tint telt (rond de kleurcirkel), met `tolerance` 1 tot 90 graden; grijze pixels nooit."""
    from PIL import Image, ImageOps

    if not isinstance(spec, dict):
        raise ValueError("keep_color")
    tolerance = float(spec.get("tolerance") or 30)
    if not 1 <= tolerance <= 90:
        raise ValueError("keep_color")
    r, g, b = _hex_color(spec.get("color"), "#ff0000")
    hue = Image.new("RGB", (1, 1), (r, g, b)).convert("HSV").getpixel((0, 0))[0]
    width = round(tolerance * 256 / 360)
    h, s, _v = rgb.convert("HSV").split()
    # Afstand op de cirkel (0..255 rond), en een minimale verzadiging zodat grijs niet meedoet
    near = h.point(lambda x: 255 if min((x - hue) % 256, (hue - x) % 256) <= width else 0)
    sat = s.point(lambda x: 255 if x >= 40 else 0)
    mask = Image.composite(near, Image.new("L", rgb.size, 0), sat)
    return Image.composite(rgb, ImageOps.grayscale(rgb).convert(rgb.mode), mask)


def _vignette(rgb, strength):
    """Vignet (`vignette`, 0 tot 100): de hoeken donkerder, het midden blijft zoals het was. Bij
    100 worden de uiterste hoeken VIGNETTE_MAX donkerder (backlog-tools punt 144)."""
    from PIL import Image

    value = float(strength)
    if not 0 <= value <= 100:
        raise ValueError("vignette")
    if not value:
        return rgb
    # radial_gradient: 0 in het midden, 255 vanaf de rand van de ingeschreven cirkel (en hoeken);
    # alleen de buitenste helft telt, zodat het midden onaangeroerd blijft
    grad = Image.radial_gradient("L").resize(rgb.size, Image.Resampling.BILINEAR)
    k = value / 100 * VIGNETTE_MAX
    mask = grad.point(lambda v: round(255 * k * min(1.0, max(0.0, (v - 128) / 127)) ** 2))
    return Image.composite(Image.new(rgb.mode, rgb.size, 0), rgb, mask)


def _blur(img, opts: dict):
    """Vervagen (`blur`, 0 tot 10) en pixeleren (`pixelate`, 0 tot 20), in procent van de korte
    kant, zodat het er bij elke maat even sterk uitziet (backlog-tools punt 104)."""
    from PIL import Image, ImageFilter

    blur = float(opts.get("blur") or 0)
    pixelate = float(opts.get("pixelate") or 0)
    if not (0 <= blur <= 10 and 0 <= pixelate <= 20):
        raise ValueError("blur")
    short = min(img.size)
    if img.mode not in ("RGB", "RGBA", "L", "LA") and (blur or pixelate):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    if pixelate:
        block = max(2, round(short * pixelate / 100))
        small = (max(1, round(img.width / block)), max(1, round(img.height / block)))
        img = img.resize(small, Image.Resampling.BOX).resize(img.size, Image.Resampling.NEAREST)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(max(0.5, short * blur / 100)))
    return img


AUTO_CUTOFF = 1


def _transparent(img, spec):
    """Eén kleur doorzichtig (een witte achtergrond weg, backlog-tools punt 115): color #rrggbb,
    tolerance 0 tot 100 (% verschil per kleurkanaal dat nog meetelt). Alleen PNG, WebP, AVIF en
    GIF houden het; JPG krijgt weer wit."""
    from PIL import Image, ImageChops

    if not isinstance(spec, dict):
        raise ValueError("doorzichtig")
    tolerance = float(spec.get("tolerance") or 0)
    if not 0 <= tolerance <= 100:
        raise ValueError("doorzichtig")
    rgb = _hex_color(spec.get("color"), "#ffffff")
    img = img.convert("RGBA")
    diff = ImageChops.difference(img.convert("RGB"), Image.new("RGB", img.size, rgb))
    r, g, b = diff.split()
    furthest = ImageChops.lighter(ImageChops.lighter(r, g), b)
    limit = round(tolerance * 255 / 100)
    keep = furthest.point(lambda v: 0 if v <= limit else 255)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), keep))
    return img


SEPIA_DARK = (40, 26, 13)
SEPIA_LIGHT = (255, 240, 205)


def _keep_alpha(img, fn):
    """fn op de kleuren (RGB), de doorzichtigheid blijft zoals ze was."""
    if "A" in img.getbands() or img.mode == "P":
        rgba = img.convert("RGBA")
        out = fn(rgba.convert("RGB")).convert("RGBA")
        out.putalpha(rgba.getchannel("A"))
        return out
    return fn(img.convert("RGB"))


MARK_POSITIONS = (
    "top-left",
    "top-center",
    "top-right",
    "center",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)


def _round(img):
    """Het vierkant in het midden, met een zachte cirkel als alfa (4x groter getekend en dan
    verkleind, zodat de rand niet trapt)."""
    from PIL import Image, ImageChops, ImageDraw

    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).convert("RGBA")
    big = Image.new("L", (side * 4, side * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, side * 4 - 1, side * 4 - 1), fill=255)
    mask = big.resize((side, side), Image.Resampling.LANCZOS)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
    return img


def _border(img, border):
    """Een effen kader: size 1 tot 25 (% van de korte kant), color #rrggbb."""
    from PIL import ImageOps

    if not isinstance(border, dict):
        raise ValueError("kader")
    size = float(border.get("size") or 0)
    if not 0 < size <= 25:
        raise ValueError("kader")
    px = max(1, round(min(img.size) * size / 100))
    rgb = _hex_color(border.get("color"), "#ffffff")
    if img.mode in ("P", "1", "I", "F", "I;16"):
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    fill = (*rgb, 255) if img.mode in ("RGBA", "LA") else rgb
    if img.mode == "L":
        fill = round(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2])
    elif img.mode == "LA":
        fill = (round(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]), 255)
    elif img.mode == "CMYK":
        img = img.convert("RGB")
        fill = rgb
    return ImageOps.expand(img, border=px, fill=fill)


def _mark(img, mark):
    """Een tekst op het beeld: wit met een donkere rand, zodat hij op elke achtergrond leesbaar
    is. size = hoogte van de letters in % van de korte zijde, opacity 5..100 %."""
    from PIL import Image, ImageDraw, ImageFont

    if not isinstance(mark, dict):
        raise ValueError("mark")
    text = clean_text(str(mark.get("text") or ""))
    position = mark.get("position") or "bottom-right"
    size = float(mark.get("size") or 5)
    opacity = float(mark.get("opacity") or 60)
    if not text or len(text) > 200 or position not in (*MARK_POSITIONS, "tile"):
        raise ValueError("mark")
    if not (1 <= size <= 50 and 5 <= opacity <= 100):
        raise ValueError("mark")
    base = img.convert("RGBA")
    w, h = base.size
    px = max(8, round(min(w, h) * size / 100))
    font = ImageFont.load_default(px)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    stroke = max(1, px // 16)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
    tw, th = right - left, bottom - top
    alpha = round(255 * opacity / 100)
    if position == "tile":
        layer = _tile(text, font, stroke, alpha, base.size, (left, top, tw, th))
        out = Image.alpha_composite(base, layer)
        return out if "A" in img.getbands() or img.mode == "P" else out.convert("RGB")
    margin = max(4, round(min(w, h) * 0.03))
    vert, _, horiz = position.partition("-") if position != "center" else ("center", "", "center")
    x = {"left": margin, "center": (w - tw) / 2, "right": w - margin - tw}[horiz]
    y = {"top": margin, "center": (h - th) / 2, "bottom": h - margin - th}[vert]
    draw.text(
        (x - left, y - top),
        text,
        font=font,
        fill=(255, 255, 255, alpha),
        stroke_width=stroke,
        stroke_fill=(0, 0, 0, alpha),
    )
    out = Image.alpha_composite(base, layer)
    return out if "A" in img.getbands() or img.mode == "P" else out.convert("RGB")


TILE_ANGLE = 30
TILE_MAX = 40  # hooguit zoveel keer per richting, hoe smal of groot de foto ook is


def _tile(text, font, stroke, alpha, size, box):
    """De tekst herhaald over het hele beeld, schuin (TILE_ANGLE graden), om de rij een halve
    stap verschoven (backlog-tools punt 105). Eén gedraaide stempel, die geplakt wordt: geen
    laag groter dan de foto zelf."""
    from PIL import Image, ImageDraw

    w, h = size
    left, top, tw, th = box
    pad = stroke + 2
    stamp = Image.new("RGBA", (tw + 2 * pad, th + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(stamp).text(
        (pad - left, pad - top),
        text,
        font=font,
        fill=(255, 255, 255, alpha),
        stroke_width=stroke,
        stroke_fill=(0, 0, 0, alpha),
    )
    stamp = stamp.rotate(TILE_ANGLE, resample=Image.Resampling.BICUBIC, expand=True)
    sw, sh = stamp.size
    step_x = max(round(sw * 1.3), -(-max(w, h) // TILE_MAX), 1)
    step_y = max(round(sh * 1.3), -(-max(w, h) // TILE_MAX), 1)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for row, y in enumerate(range(-sh // 2, h, step_y)):
        for x in range(-sw // 2 - (step_x // 2) * (row % 2), w, step_x):
            layer.paste(stamp, (x, y))  # de stappen zijn groter dan de stempel: geen overlap
    return layer


def _shift_dates(exif, minutes) -> int:
    """De opnamedatums ("JJJJ:MM:DD UU:MM:SS") `minutes` verschuiven; geeft het aantal terug.
    Een datum die niet te lezen is (of 0000:00:00) blijft zoals hij was."""
    from datetime import datetime, timedelta

    if type(minutes) is not int or abs(minutes) > MAX_SHIFT_MINUTES:
        raise ValueError("shift_date")
    done = 0
    for ifd, tags in ((exif, DATE_TAGS), (exif.get_ifd(EXIF_IFD), EXIF_DATE_TAGS)):
        for tag in tags:
            value = ifd.get(tag)
            if not isinstance(value, str):
                continue
            try:
                when = datetime.strptime(value.strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
                ifd[tag] = (when + timedelta(minutes=minutes)).strftime("%Y:%m:%d %H:%M:%S")
            except (ValueError, OverflowError):
                continue
            done += 1
    return done


def _logo(img, logo_path: Path | None, spec):
    """Een logo (met zijn doorzichtigheid) op het beeld: `size` % van de breedte, op `position`
    zoals bij de tekst, met dezelfde marge (3 % van de korte zijde)."""
    from PIL import Image, ImageOps

    if not isinstance(spec, dict) or logo_path is None:
        raise ValueError("logo")
    position = spec.get("position") or "bottom-right"
    size = spec.get("size", 20)
    opacity = spec.get("opacity", 100)
    if position not in MARK_POSITIONS:
        raise ValueError("logo")
    if type(size) not in (int, float) or type(opacity) not in (int, float):
        raise ValueError("logo")
    if not (5 <= size <= 80 and 5 <= opacity <= 100):
        raise ValueError("logo")
    try:
        mark = Image.open(logo_path)
        mark.draft("RGBA", (4000, 4000))
        mark = ImageOps.exif_transpose(mark).convert("RGBA")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Fail("convert_too_big") from None
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("convert_logo") from None
    base = img.convert("RGBA")
    w, h = base.size
    lw = max(1, round(w * size / 100))
    lh = max(1, round(mark.height * lw / mark.width))
    margin = max(4, round(min(w, h) * 0.03))
    if lh > h - 2 * margin:  # een hoog logo past niet: dan op de hoogte passen
        lh = max(1, h - 2 * margin)
        lw = max(1, round(mark.width * lh / mark.height))
    mark = mark.resize((lw, lh), Image.Resampling.LANCZOS)
    if opacity < 100:
        alpha = mark.getchannel("A").point(lambda a: round(a * opacity / 100))
        mark.putalpha(alpha)
    vert, _, horiz = position.partition("-") if position != "center" else ("center", "", "center")
    x = {"left": margin, "center": (w - lw) // 2, "right": w - margin - lw}[horiz]
    y = {"top": margin, "center": (h - lh) // 2, "bottom": h - margin - lh}[vert]
    base.alpha_composite(mark, (int(x), int(y)))
    return base if "A" in img.getbands() or img.mode == "P" else base.convert("RGB")


def convert(
    source: Path,
    out: Path,
    opts: dict,
    max_pixels: int = 100_000_000,
    logo: Path | None = None,
) -> tuple[Path, str]:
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

    # Bijsnijden (na de richting, voor het kleiner maken): een vak in delen van 0 tot 1, of een
    # verhouding in het midden
    box = _crop_box(img.size, opts.get("crop"), opts.get("aspect"))
    if box:
        img = img.crop(box)

    # Exact formaat (breedte x hoogte): passend bijsnijden, opvullen (wit) of uitrekken
    size = opts.get("size")
    if size:
        if not isinstance(size, dict):
            raise ValueError("size")
        sw, sh, fit = int(size.get("w") or 0), int(size.get("h") or 0), size.get("fit") or "crop"
        if not (1 <= sw <= 20000 and 1 <= sh <= 20000) or fit not in ("crop", "pad", "stretch"):
            raise ValueError("size")
        if fit == "crop":
            img = ImageOps.fit(img, (sw, sh), Image.Resampling.LANCZOS)
        elif fit == "stretch":
            img = img.resize((sw, sh), Image.Resampling.LANCZOS)
        else:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
            fill = (255, 255, 255, 0) if img.mode == "RGBA" else (255, 255, 255)
            img = ImageOps.pad(img, (sw, sh), Image.Resampling.LANCZOS, color=fill)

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
    if opts.get("straighten"):
        img = _straighten(img, opts["straighten"])

    # Bewerken: zwart-wit en helderheid, contrast, scherpte in procenten (100 = zoals het is)
    img = _adjust(img, opts)

    # Een kleur doorzichtig (na de kleuren, zodat zwart-wit en dergelijke al meetellen)
    if opts.get("transparent"):
        img = _transparent(img, opts["transparent"])

    # Rond (profielfoto): het midden als vierkant, buiten de cirkel doorzichtig (of wit bij JPG)
    if opts.get("round"):
        img = _round(img)

    # Tekst erop (watermerk), na alle bewerkingen
    if opts.get("mark"):
        img = _mark(img, opts["mark"])
    if opts.get("logo"):
        img = _logo(img, logo, opts["logo"])

    # Een kader eromheen (in procent van de korte kant, zodat een reeks foto's gelijk oogt)
    if opts.get("border"):
        img = _border(img, opts["border"])

    # Metadata: de richting is al toegepast; GPS of alles weg naar keuze
    strip = opts.get("strip") or ""
    if strip not in ("", "all", "gps"):
        raise ValueError("strip")
    if ORIENTATION in exif:
        del exif[ORIENTATION]
    if strip == "gps" and GPS_TAG in exif:
        del exif[GPS_TAG]
    if opts.get("shift_date"):
        _shift_dates(exif, opts["shift_date"])

    # Kleurmodus per doel
    if pil_format in ("JPEG", "BMP", "PDF", "PPM") and img.mode not in ("RGB", "L", "CMYK"):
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
    if pil_format == "ICNS":
        img.thumbnail((1024, 1024))
    if pil_format in ("HEIF", "JPEG2000", "TGA", "QOI", "ICNS") and img.mode not in (
        "RGB",
        "RGBA",
    ):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")

    params: dict = {}
    quality = int(opts.get("quality") or 0)
    if pil_format == "HEIF":
        params["quality"] = max(1, min(100, quality or 80))
    if pil_format == "JPEG2000":
        params.update(quality_mode="rates", quality_layers=[max(1.0, (101 - (quality or 80)) / 2)])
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
        target_kb = int(opts.get("target_kb") or 0)
        if target_kb and pil_format in ("JPEG", "WEBP", "AVIF"):
            _save_under(img, target, pil_format, params, max(10, min(100_000, target_kb)) * 1024)
        else:
            img.save(target, pil_format, **params)
    except (OSError, ValueError):
        raise Fail("convert_failed") from None
    return target, ext


def _save_under(img, target: Path, pil_format: str, params: dict, limit: int) -> None:
    """Opslaan onder `limit` bytes: eerst de hoogste kwaliteit (tot de gekozen) die past, door te
    halveren tussen 20 en die kwaliteit; past het op 20 nog niet, dan het beeld telkens 80% en
    opnieuw. Lukt het niet (een beeld van 1 px past altijd), dan het kleinste resultaat."""
    import io

    def size_at(image, q: int) -> bytes:
        buf = io.BytesIO()
        image.save(buf, pil_format, **{**params, "quality": q})
        return buf.getvalue()

    top = int(params.get("quality", 85))
    for _ in range(12):
        data = size_at(img, 20)
        if len(data) <= limit:
            lo, hi, best = 20, top, data
            while lo < hi:  # de hoogste kwaliteit die nog past
                mid = (lo + hi + 1) // 2
                attempt = size_at(img, mid)
                if len(attempt) <= limit:
                    lo, best = mid, attempt
                else:
                    hi = mid - 1
            target.write_bytes(best)
            return
        if min(img.size) <= 16:
            break
        img = img.resize((max(1, round(img.width * 0.8)), max(1, round(img.height * 0.8))))
    target.write_bytes(data)


MAX_TAGS = 300


def _value(v):
    """Een EXIF-waarde als JSON: getallen, tekst (zonder nullen), lijsten; bytes als lengte."""
    from PIL.TiffImagePlugin import IFDRational

    if isinstance(v, IFDRational):
        return None if v.denominator == 0 else round(float(v), 6)
    if isinstance(v, bytes):
        text = v.rstrip(b"\x00")
        if text and all(32 <= c < 127 for c in text):
            return text.decode()[:200]
        return f"({len(v)} bytes)"
    if isinstance(v, str):
        return v.replace("\x00", "").strip()[:200]
    if isinstance(v, int | float):
        return v
    if isinstance(v, tuple | list):
        return [_value(x) for x in v[:20]]
    return str(v)[:200]


def _degrees(dms, ref) -> float | None:
    try:
        d, m, s = (float(x) for x in dms)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    value = d + m / 60 + s / 3600
    return round(-value if str(ref).upper() in ("S", "W") else value, 6)


def _dpi(value) -> int | None:
    """De resolutie uit het bestand (punt 141), afgerond; niets als die ontbreekt of onzin is."""
    try:
        dpi = round(float(value[0]))
    except (TypeError, ValueError, IndexError):
        return None
    return dpi if 1 <= dpi <= 100_000 else None


def _bits(mode: str) -> int:
    """Bits per kanaal bij een Pillow-modus (1, 8, 16 of 32)."""
    if mode == "1":
        return 1
    if mode.startswith("I;16"):
        return 16
    if mode in ("I", "F"):
        return 32
    return 8


def _icc_name(raw) -> str | None:
    """De naam van het kleurprofiel (sRGB, Display P3, Adobe RGB ...), hooguit 100 tekens, zonder
    stuurtekens (backlog-tools punt 149). Een kapot profiel: None."""
    if not raw or not isinstance(raw, bytes) or len(raw) > ICC_MAX_BYTES:
        return None
    try:
        import io

        from PIL import ImageCms

        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(raw)))
    except Exception:  # noqa: BLE001 - een kapot of vreemd profiel: geen naam
        return None
    return clean_text(name)[:100] or None


ICC_MAX_BYTES = 4_000_000


def info(source: Path, max_pixels: int = 100_000_000) -> dict:
    """Wat er in een afbeelding staat, zonder de pixels te decoderen: formaat, maat en de EXIF
    (ook de Exif- en GPS-IFD), met de plek als graden."""
    Image = _pillow(max_pixels)
    from PIL import ExifTags

    try:
        img = Image.open(source)
        exif = img.getexif()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Fail("convert_too_big") from None
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("convert_unreadable") from None
    tags: dict[str, object] = {}
    gps: dict[str, object] = {}
    try:
        groups = [(exif, ExifTags.TAGS), (exif.get_ifd(ExifTags.IFD.Exif), ExifTags.TAGS)]
        for ifd, names in groups:
            for k, v in ifd.items():
                if len(tags) >= MAX_TAGS or k in (ExifTags.IFD.Exif, ExifTags.IFD.GPSInfo):
                    continue
                if k in (0x927C, 0x02BC, 0x8773):  # MakerNote, XMP, ICC: groot en onleesbaar
                    continue
                tags[names.get(k, f"0x{k:04x}")] = _value(v)
        raw_gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        for k, v in raw_gps.items():
            gps[ExifTags.GPSTAGS.get(k, f"0x{k:04x}")] = _value(v)
    except Exception:  # noqa: BLE001 - een kapotte EXIF: dan zonder
        pass
    place = None
    if "GPSLatitude" in gps and "GPSLongitude" in gps:
        lat = _degrees(gps["GPSLatitude"], gps.get("GPSLatitudeRef", "N"))
        lon = _degrees(gps["GPSLongitude"], gps.get("GPSLongitudeRef", "E"))
        if lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180:
            place = {"lat": lat, "lon": lon}
    return {
        "format": img.format or "",
        "width": img.width,
        "height": img.height,
        "mode": img.mode,
        "frames": int(getattr(img, "n_frames", 1) or 1),
        "icc": bool(img.info.get("icc_profile")),
        "icc_name": _icc_name(img.info.get("icc_profile")),
        # Kleurdiepte per kanaal en doorzichtigheid (punt 120), zonder de pixels te lezen
        "bits": _bits(img.mode),
        "alpha": "A" in img.getbands() or "transparency" in img.info,
        "dpi": _dpi(img.info.get("dpi")),
        "exif": tags,
        "gps": gps,
        "place": place,
    }


COLLAGE_MAX_PIXELS = 40_000_000
COLLAGE_MAX_IMAGES = 20


def collage(
    sources: list[Path], out: Path, opts: dict, max_pixels: int = 100_000_000
) -> tuple[Path, str]:
    """Afbeeldingen naast elkaar (row: zelfde hoogte), onder elkaar (column: zelfde breedte) of in
    een raster (grid: vakjes van gelijke maat, elke afbeelding past erin). Met een tussenruimte en
    achtergrond; het geheel blijft onder COLLAGE_MAX_PIXELS."""
    Image = _pillow(max_pixels)
    from PIL import ImageOps

    if not 2 <= len(sources) <= COLLAGE_MAX_IMAGES:
        raise ValueError("aantal")
    layout = opts.get("layout") or "row"
    if layout not in ("row", "column", "grid"):
        raise ValueError("layout")
    size = max(50, min(4000, int(opts.get("size") or 1000)))
    gap = max(0, min(200, int(opts.get("gap") or 0)))
    fmt = opts.get("format") or "jpg"
    if fmt not in ("jpg", "png", "webp"):
        raise ValueError("formaat")
    background = _hex_color(opts.get("background"), "#ffffff")
    radius = float(opts.get("radius") or 0)
    if not 0 <= radius <= 50:
        raise ValueError("radius")
    caption = clean_text(str(opts.get("caption") or ""))
    if len(caption) > COLLAGE_MAX_CAPTION:
        raise ValueError("caption")

    images = []
    for source in sources:
        try:
            img = Image.open(source)
            img.draft("RGB", (size * 2, size * 2))  # JPEG: meteen kleiner inlezen
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGBA")
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise Fail("convert_too_big") from None
        except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
            raise Fail("convert_unreadable") from None
        images.append(img)

    def scaled(img, w: int, h: int):
        return img.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)

    if layout == "row":
        parts = [scaled(i, round(i.width * size / i.height), size) for i in images]
        width = sum(p.width for p in parts) + gap * (len(parts) + 1)
        height = size + 2 * gap
        spots = []
        x = gap
        for p in parts:
            spots.append((x, gap))
            x += p.width + gap
    elif layout == "column":
        parts = [scaled(i, size, round(i.height * size / i.width)) for i in images]
        width = size + 2 * gap
        height = sum(p.height for p in parts) + gap * (len(parts) + 1)
        spots = []
        y = gap
        for p in parts:
            spots.append((gap, y))
            y += p.height + gap
    else:
        cols = int(opts.get("cols") or 0) or math.ceil(math.sqrt(len(images)))
        cols = max(1, min(len(images), cols))
        rows = math.ceil(len(images) / cols)
        parts, spots = [], []
        for n, i in enumerate(images):
            k = min(size / i.width, size / i.height)
            p = scaled(i, round(i.width * k), round(i.height * k))
            col, row = n % cols, n // cols
            spots.append(
                (
                    gap + col * (size + gap) + (size - p.width) // 2,
                    gap + row * (size + gap) + (size - p.height) // 2,
                )
            )
            parts.append(p)
        width = cols * size + gap * (cols + 1)
        height = rows * size + gap * (rows + 1)

    if radius:
        parts = [_rounded(p, radius) for p in parts]
    strip = 0
    if caption:
        strip = max(24, round(min(size, 1000) * 0.1)) + gap
    sheet = Image.new("RGBA", (width, height + strip), (*background, 255))
    for p, spot in zip(parts, spots, strict=True):
        sheet.alpha_composite(p, spot)
    if caption:
        _caption(sheet, caption, (0, height, width, height + strip - gap), background)
    height += strip
    if width * height > COLLAGE_MAX_PIXELS:
        k = math.sqrt(COLLAGE_MAX_PIXELS / (width * height))
        sheet = scaled(sheet, int(width * k), int(height * k))
    path = out / f"collage.{fmt}"
    if fmt == "jpg":
        sheet.convert("RGB").save(path, "JPEG", quality=90)
    elif fmt == "webp":  # punt 136: veel kleiner dan PNG, scherper dan JPG
        sheet.save(path, "WEBP", quality=85, method=4)
    else:
        sheet.save(path, "PNG", optimize=True)
    return path, fmt


COLLAGE_MAX_CAPTION = 200


def _rounded(img, radius: float):
    """Afgeronde hoeken (backlog-tools punt 124): radius in % van de korte kant (50 = een
    cirkel of pil), 4x groter getekend en verkleind voor een zachte rand."""
    from PIL import Image, ImageChops, ImageDraw

    r = min(img.size) * radius / 100
    big = Image.new("L", (img.width * 4, img.height * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, big.width - 1, big.height - 1), radius=round(r * 4), fill=255
    )
    mask = big.resize(img.size, Image.Resampling.LANCZOS)
    img = img.convert("RGBA")
    img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
    return img


def _caption(sheet, text: str, box: tuple[int, int, int, int], background) -> None:
    """Een onderschrift in het midden van box (punt 127), in zwart of wit naar de achtergrond;
    te lang: kleiner tot het past."""
    from PIL import ImageDraw, ImageFont

    left, top, right, bottom = box
    light = sum(background) / 3 > 140
    fill = (20, 20, 20, 255) if light else (245, 245, 245, 255)
    px = max(10, round((bottom - top) * 0.6))
    draw = ImageDraw.Draw(sheet)
    while True:
        font = ImageFont.load_default(px)
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
        if x1 - x0 <= (right - left) * 0.94 or px <= 8:
            break
        px = max(8, int(px * 0.85))
    x = left + (right - left - (x1 - x0)) // 2 - x0
    y = top + (bottom - top - (y1 - y0)) // 2 - y0
    draw.text((x, y), text, font=font, fill=fill)


ANIMATE_MAX_IMAGES = 100
# Alle beelden samen (breedte x hoogte x aantal): zo blijft de werker ruim onder zijn 2 GB
ANIMATE_MAX_PIXELS = 40_000_000
ANIMATE_MAX_FADE = 5


def animate(
    sources: list[Path], out: Path, opts: dict, max_pixels: int = 100_000_000
) -> tuple[Path, str]:
    """Een animatie (GIF of WebP) van 2 tot ANIMATE_MAX_IMAGES beelden, in deze volgorde: elk
    beeld past in een vak van `size` px (het grootste wordt de maat, de rest gecentreerd op de
    achtergrond), `delay` ms per beeld, `loop` (standaard aan)."""
    Image = _pillow(max_pixels)
    from PIL import ImageOps

    if not 2 <= len(sources) <= ANIMATE_MAX_IMAGES:
        raise ValueError("aantal")
    size = max(50, min(1000, int(opts.get("size") or 480)))
    delay = max(20, min(10_000, int(opts.get("delay") or 500)))
    fmt = opts.get("format") or "gif"
    if fmt not in ("gif", "webp"):
        raise ValueError("formaat")
    loop = opts.get("loop", True)
    if not isinstance(loop, bool):
        raise ValueError("loop")
    background = _hex_color(opts.get("background"), "#ffffff")
    direction = opts.get("direction") or "forward"
    if direction not in ("forward", "reverse", "bounce"):
        raise ValueError("direction")
    colors = int(opts.get("colors") or 256)
    if not 2 <= colors <= 256:
        raise ValueError("colors")
    fade = int(opts.get("fade") or 0)
    if not 0 <= fade <= ANIMATE_MAX_FADE:
        raise ValueError("fade")

    frames: list = []
    for source in sources:
        try:
            img = Image.open(source)
            img.draft("RGB", (size * 2, size * 2))
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGBA")
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise Fail("convert_too_big") from None
        except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
            raise Fail("convert_unreadable") from None
        img.thumbnail((size, size), Image.Resampling.LANCZOS)
        frames.append(img)
    width = max(f.width for f in frames)
    height = max(f.height for f in frames)
    if width * height * len(frames) > ANIMATE_MAX_PIXELS:
        raise Fail("convert_too_big")
    sheets = []
    for i, f in enumerate(frames):
        sheet = Image.new("RGBA", (width, height), (*background, 255))
        sheet.alpha_composite(f, ((width - f.width) // 2, (height - f.height) // 2))
        sheets.append(sheet.convert("RGB"))
        frames[i] = None  # het RGBA-beeld is niet meer nodig
    # Achteruit, of heen en terug (boomerang): de eerste en de laatste niet dubbel
    if direction == "reverse":
        sheets.reverse()
    elif direction == "bounce":
        sheets += sheets[-2:0:-1]
    # Overvloeien (punt 150): `fade` tussenbeelden tussen elk paar, ook terug naar het eerste
    # als de animatie herhaalt; de tussenbeelden duren samen even lang als één beeld
    durations: int | list[int] = delay
    if fade:
        if width * height * len(sheets) * (fade + 1) > ANIMATE_MAX_PIXELS:
            raise Fail("convert_too_big")
        step = max(20, delay // (fade + 1))
        pairs = list(zip(sheets, sheets[1:] + (sheets[:1] if loop else []), strict=False))
        mixed, durations = [], []
        for a, b in pairs:
            mixed.append(a)
            durations.append(delay)
            for n in range(1, fade + 1):
                mixed.append(Image.blend(a, b, n / (fade + 1)))
                durations.append(step)
        if not loop:
            mixed.append(sheets[-1])
            durations.append(delay)
        sheets = mixed
    path = out / f"animatie.{fmt}"
    params: dict = {"save_all": True, "append_images": sheets[1:], "duration": durations}
    if loop:
        params["loop"] = 0
    if fmt == "gif":
        params["optimize"] = True
        if colors < 256:  # punt 134: minder kleuren, kleiner bestand (één palet voor alles)
            palette = sheets[0].quantize(colors)
            sheets = [s.quantize(palette=palette, dither=Image.Dither.NONE) for s in sheets]
            params["append_images"] = sheets[1:]
        sheets[0].save(path, "GIF", **params)
    else:
        sheets[0].save(path, "WEBP", quality=80, **params)
    return path, fmt


FAVICON_PNGS = (
    ("favicon-16x16.png", 16),
    ("favicon-32x32.png", 32),
    ("favicon-48x48.png", 48),
    ("android-chrome-192x192.png", 192),
    ("android-chrome-512x512.png", 512),
)
FAVICON_HTML = """<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
"""


def _hex_color(value: object, default: str) -> tuple[int, int, int]:
    text = str(value or default).lstrip("#")
    if len(text) != 6 or any(c not in "0123456789abcdefABCDEF" for c in text):
        text = default.lstrip("#")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


# Het vierkant binnen de veilige cirkel (80 % van de breedte): 0,8 / wortel 2
FAVICON_SAFE = 0.56


def favicon(source: Path, out: Path, opts: dict, max_pixels: int = 100_000_000) -> Path:
    """Eén afbeelding naar een favicon-pakket (zip): favicon.ico (16, 32, 48), PNG's tot 512,
    apple-touch-icon (180, zonder doorzichtigheid), site.webmanifest en de HTML-regels.
    Niet-vierkant: midden eruit (fit crop) of aanvullen tot een vierkant (fit pad)."""
    import io
    import zipfile

    Image = _pillow(max_pixels)
    from PIL import ImageOps

    try:
        img = Image.open(source)
        img = ImageOps.exif_transpose(img)
        img.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Fail("convert_too_big") from None
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("convert_unreadable") from None
    img = img.convert("RGBA")
    side = min(img.size) if opts.get("fit") == "crop" else max(img.size)
    if opts.get("fit") == "crop":
        left, top = (img.width - side) // 2, (img.height - side) // 2
        img = img.crop((left, top, left + side, top + side))
    elif img.width != img.height:
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        img = square
    big = img.resize((512, 512), Image.Resampling.LANCZOS) if side > 512 else img
    background = _hex_color(opts.get("background"), "#ffffff")
    name = str(opts.get("name") or "")[:60].strip() or "Site"

    def sized(px: int):
        return big.resize((px, px), Image.Resampling.LANCZOS)

    zip_path = out / "favicon.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:

        def put(filename: str, image, fmt: str = "PNG", **kw) -> None:
            buf = io.BytesIO()  # ICO en PNG willen kunnen terugspringen; een zip-stroom niet
            image.save(buf, fmt, **kw)
            z.writestr(filename, buf.getvalue())

        for filename, px in FAVICON_PNGS:
            put(filename, sized(px))
        touch = Image.new("RGB", (180, 180), background)
        icon = sized(180)
        touch.paste(icon, (0, 0), icon)
        put("apple-touch-icon.png", touch)
        # Maskable (punt 125): Android knipt het icoon in een cirkel of druppel; alles binnen de
        # veilige zone (een cirkel van 80 %) blijft staan, dus het beeld als vierkant daarbinnen
        mask = Image.new("RGB", (512, 512), background)
        inner = round(512 * FAVICON_SAFE)
        logo = big.resize((inner, inner), Image.Resampling.LANCZOS)
        mask.paste(logo, ((512 - inner) // 2, (512 - inner) // 2), logo)
        put("maskable-512x512.png", mask)
        put("favicon.ico", sized(48), "ICO", sizes=[(16, 16), (32, 32), (48, 48)])
        manifest = {
            "name": name,
            "short_name": name[:12],
            "icons": [
                {"src": "/android-chrome-192x192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/android-chrome-512x512.png", "sizes": "512x512", "type": "image/png"},
                {
                    "src": "/maskable-512x512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
            "theme_color": "#{:02x}{:02x}{:02x}".format(*background),
            "background_color": "#{:02x}{:02x}{:02x}".format(*background),
            "display": "standalone",
        }
        z.writestr("site.webmanifest", json.dumps(manifest, indent=2, ensure_ascii=False))
        z.writestr("favicon.html", FAVICON_HTML)
    return zip_path


def run(request: dict) -> dict:
    if request.get("op") == "animate":
        try:
            path, ext = animate(
                [Path(p) for p in request["sources"]],
                Path(request["out"]),
                request.get("opts") or {},
                int(request.get("max_pixels") or 100_000_000),
            )
        except Fail as e:
            return {"error": e.code}
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            return {"error": "invalid_input"}
        return {"path": str(path), "ext": ext}
    if request.get("op") == "collage":
        try:
            path, ext = collage(
                [Path(p) for p in request["sources"]],
                Path(request["out"]),
                request.get("opts") or {},
                int(request.get("max_pixels") or 100_000_000),
            )
        except Fail as e:
            return {"error": e.code}
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            return {"error": "invalid_input"}
        return {"path": str(path), "ext": ext}
    if request.get("op") == "favicon":
        try:
            path = favicon(
                Path(request["source"]),
                Path(request["out"]),
                request.get("opts") or {},
                int(request.get("max_pixels") or 100_000_000),
            )
        except Fail as e:
            return {"error": e.code}
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            return {"error": "invalid_input"}
        return {"path": str(path), "ext": "zip"}
    if request.get("op") == "info":
        try:
            return info(Path(request["source"]), int(request.get("max_pixels") or 100_000_000))
        except Fail as e:
            return {"error": e.code}
    try:
        path, ext = convert(
            Path(request["source"]),
            Path(request["out"]),
            request.get("opts") or {},
            int(request.get("max_pixels") or 100_000_000),
            Path(request["logo"]) if request.get("logo") else None,
        )
    except Fail as e:
        return {"error": e.code}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        # Opties van het verkeerde type (een getal waar tekst hoort): de invoer, niet het bestand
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
