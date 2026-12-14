"""Opties van het verkeerde type geven een nette 4xx (invalid_input of een eigen code), nooit 500
(backlog-tools punt 53)."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

pytestmark = pytest.mark.anyio

WEIRD = ["tekst", -5, 1e308, [], [1, 2], {"a": 1}, None, True]


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (30, 20), "red").save(buf, "PNG")
    return buf.getvalue()


def _pdf() -> bytes:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    doc.new_page(200, 200)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


CONVERT_KEYS = [
    "format",
    "quality",
    "max_side",
    "percent",
    "size",
    "rotate",
    "flip",
    "crop",
    "aspect",
    "gray",
    "brightness",
    "contrast",
    "sharpness",
    "mark",
    "strip",
    "target_kb",
    "round",
    "border",
    "shift_date",
    "logo",
    "sepia",
    "invert",
    "blur",
    "pixelate",
    "auto",
    "transparent",
    "straighten",
    "warmth",
    "saturation",
    "denoise",
    "vignette",
    "gamma",
    "posterize",
    "effect",
    "keep_color",
]
PDF_CASES = {
    "rotate": ["angle", "spec"],
    "split": ["mode", "spec", "n", "level"],
    "stamp": ["kind", "text", "position", "size", "opacity", "start"],
    "to_images": ["format", "dpi", "spec"],
    "compress": ["dpi", "quality", "gray"],
    "crop": ["top", "right", "bottom", "left", "spec"],
    "nup": ["n", "size", "booklet"],
    "redact": ["find", "boxes", "dpi"],
    "pages": ["spec", "password"],
    "add_blank": ["spec", "count", "to_multiple"],
    "merge": ["interleave", "reverse", "password"],
    "thumbs": ["height", "password", "start", "count"],
}


# Een geldige afbeelding of PDF met rare opties is geen kapot bestand: dat mag de werker niet
# zeggen (dan is hij gecrasht op de opties in plaats van ze te weigeren)
CRASH_CODES = {"convert_unreadable", "pdf_unreadable"}


async def _check(r, label: str) -> None:
    assert r.status_code < 500, (label, r.text)
    if r.status_code >= 400:
        code = r.json()["detail"]["code"]
        assert code not in CRASH_CODES, (label, code)


async def test_omzetten(client, admin):
    jonas, _ = admin
    data = _png()
    for key in CONVERT_KEYS:
        for value in WEIRD:
            r = await client.post(
                "/api/v1/tools/convert/image",
                files={"file": ("a.png", data, "image/png")},
                data={"opts": json.dumps({key: value})},
                headers=jonas,
            )
            await _check(r, f"{r.request.url.path} {key}={value!r}")


async def test_favicon_collage_en_animatie(client, admin):
    jonas, _ = admin
    data = _png()
    for key in ["fit", "background", "name"]:
        for value in WEIRD:
            r = await client.post(
                "/api/v1/tools/convert/favicon",
                files={"file": ("a.png", data, "image/png")},
                data={"opts": json.dumps({key: value})},
                headers=jonas,
            )
            await _check(r, f"{r.request.url.path} {key}={value!r}")
    for path, keys in (
        (
            "collage",
            ["layout", "size", "gap", "cols", "background", "format", "order", "radius", "caption"],
        ),
        (
            "animate",
            ["size", "delay", "loop", "background", "format", "order", "direction", "colors"],
        ),
    ):
        for key, value in ((k, v) for k in keys for v in WEIRD):
            r = await client.post(
                f"/api/v1/tools/convert/{path}",
                files=[
                    ("files", ("a.png", data, "image/png")),
                    ("files", ("b.png", data, "image/png")),
                ],
                data={"opts": json.dumps({key: value})},
                headers=jonas,
            )
            await _check(r, f"{r.request.url.path} {key}={value!r}")


async def test_pdf(client, admin):
    jonas, _ = admin
    data = _pdf()
    for op, keys in PDF_CASES.items():
        for key in keys:
            for value in WEIRD:
                r = await client.post(
                    f"/api/v1/tools/pdf/{op}",
                    files={"files": ("a.pdf", data, "application/pdf")},
                    data={"opts": json.dumps({key: value})},
                    headers=jonas,
                )
                await _check(r, f"{op} {key}={value!r}")


async def test_pdf_dubbelzijdig(client, admin):
    """Om en om samenvoegen met twee PDF's en rare waarden voor reverse."""
    jonas, _ = admin
    data = _pdf()
    for value in WEIRD:
        r = await client.post(
            "/api/v1/tools/pdf/merge",
            files=[
                ("files", ("a.pdf", data, "application/pdf")),
                ("files", ("b.pdf", data, "application/pdf")),
            ],
            data={"opts": json.dumps({"interleave": True, "reverse": value})},
            headers=jonas,
        )
        await _check(r, f"merge reverse={value!r}")
