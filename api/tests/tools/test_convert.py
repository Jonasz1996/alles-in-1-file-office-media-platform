"""Omzetten van afbeeldingen: de bewerking zelf en de route (download, kopie, vervangen)."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from app.convert import work

pytestmark = pytest.mark.anyio


def jpeg_met_gps(size=(400, 200)) -> bytes:
    img = Image.new("RGB", size, (200, 30, 30))
    exif = Image.Exif()
    exif[0x010F] = "Merk"  # Make
    exif[0x0112] = 6  # 90° gedraaid
    exif[0x8825] = {1: "N", 2: (50.0, 51.0, 0.0)}
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_omzetten(tmp_path):
    src = tmp_path / "foto.jpg"
    src.write_bytes(jpeg_met_gps())
    path, ext = work.convert(src, tmp_path, {"format": "webp", "max_side": 100, "strip": "gps"})
    img = Image.open(path)
    assert ext == "webp" and img.size == (50, 100)  # rechtgezet (EXIF 6) en verkleind
    exif = img.getexif()
    assert 0x8825 not in exif and exif.get(0x010F) == "Merk" and 0x0112 not in exif

    path, ext = work.convert(src, tmp_path, {"strip": "all", "rotate": 90, "flip": "h"})
    assert ext == "jpg" and len(Image.open(path).getexif()) == 0

    for fmt in ("png", "avif", "gif", "bmp", "tiff", "ico", "pdf"):
        assert work.convert(src, tmp_path, {"format": fmt})[1] == fmt

    bad = tmp_path / "x.jpg"
    bad.write_bytes(b"geen beeld")
    assert work.run({"source": str(bad), "out": str(tmp_path)}) == {"error": "convert_unreadable"}


async def test_route(client, admin):
    from tests.test_files import put, root

    jonas, _ = admin
    data = jpeg_met_gps()
    r = await client.post(
        "/api/v1/tools/convert/image",
        files={"file": ("foto.jpg", data, "image/jpeg")},
        data={"opts": json.dumps({"format": "png"})},
        headers=jonas,
    )
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"

    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "foto.jpg", data)).json()
    r = await client.post(
        "/api/v1/tools/convert/image",
        data={"id": node["id"], "opts": json.dumps({"format": "webp"}), "mode": "copy"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "foto.webp"

    r = await client.post(
        "/api/v1/tools/convert/image",
        data={"id": node["id"], "opts": json.dumps({"format": "png"}), "mode": "replace"},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_ext"

    r = await client.post(
        "/api/v1/tools/convert/image",
        data={"id": node["id"], "opts": json.dumps({"strip": "gps"}), "mode": "replace"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["id"] == node["id"] and r.json()["name"] == "foto.jpg"
    r = await client.get(f"/api/v1/files/{node['id']}/versions", headers=jonas)
    assert r.status_code == 200 and len(r.json()) >= 1


async def test_foto_informatie(client, admin):
    """Formaat, maat en EXIF met de plek in graden; geen afbeelding: convert_unreadable."""
    from PIL import ExifTags

    jonas, _ = admin
    ex = Image.Exif()
    ex[0x010F] = "Canon"
    ex[ExifTags.IFD.GPSInfo] = {1: "S", 2: (33.0, 52.0, 4.0), 3: "E", 4: (151.0, 12.0, 36.0)}
    ex.get_ifd(ExifTags.IFD.Exif)[0x9003] = "2026:11:30 10:00:00"
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buf, "JPEG", exif=ex)
    r = await client.post(
        "/api/v1/tools/convert/info",
        files={"file": ("foto.jpg", buf.getvalue(), "image/jpeg")},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["format"], body["width"], body["height"]) == ("JPEG", 40, 30)
    assert body["exif"]["Make"] == "Canon"
    assert body["exif"]["DateTimeOriginal"] == "2026:11:30 10:00:00"
    assert body["place"] == {"lat": -33.867778, "lon": 151.21}

    r = await client.post(
        "/api/v1/tools/convert/info",
        files={"file": ("x.jpg", b"geen beeld", "image/jpeg")},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_unreadable"
