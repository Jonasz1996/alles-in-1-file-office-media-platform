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


def test_bijsnijden(tmp_path):
    src = tmp_path / "foto.png"
    Image.new("RGB", (400, 200), "blue").save(src)
    path, _ = work.convert(src, tmp_path, {"crop": {"x": 0.25, "y": 0, "w": 0.5, "h": 0.5}})
    assert Image.open(path).size == (200, 100)
    path, _ = work.convert(src, tmp_path, {"aspect": "1:1", "max_side": 100})
    assert Image.open(path).size == (100, 100)
    path, _ = work.convert(src, tmp_path, {"aspect": "9:16"})
    assert Image.open(path).size == (112, 200)
    # Na de richting: de gedraaide JPEG (EXIF 6) is 200 x 400, de bovenste helft is 200 x 200
    jpg = tmp_path / "gps.jpg"
    jpg.write_bytes(jpeg_met_gps())
    path, _ = work.convert(jpg, tmp_path, {"crop": {"x": 0, "y": 0, "w": 1, "h": 0.5}})
    assert Image.open(path).size == (200, 200)
    for bad in ({"crop": {"x": 1, "y": 0, "w": 1, "h": 1}}, {"crop": "x"}, {"aspect": "5:1"}):
        assert work.run({"source": str(src), "out": str(tmp_path), "opts": bad}) == {
            "error": "invalid_input"
        }


def test_bewerken(tmp_path):
    src = tmp_path / "foto.png"
    Image.new("RGBA", (40, 20), (200, 100, 50, 128)).save(src)
    path, _ = work.convert(src, tmp_path, {"gray": True})
    img = Image.open(path)
    assert img.mode == "LA" and img.getpixel((0, 0))[1] == 128  # grijs, doorzichtigheid blijft
    path, _ = work.convert(src, tmp_path, {"brightness": 50, "contrast": 120, "sharpness": 200})
    r, g, b, a = Image.open(path).getpixel((0, 0))
    assert a == 128 and r < 200
    opaque = tmp_path / "vol.png"
    Image.new("RGB", (40, 20), (200, 100, 50)).save(opaque)
    path, _ = work.convert(opaque, tmp_path, {"format": "jpg", "brightness": 0})
    assert Image.open(path).getpixel((0, 0)) == (0, 0, 0)
    bad = {"brightness": 400}
    assert work.run({"source": str(src), "out": str(tmp_path), "opts": bad}) == {
        "error": "invalid_input"
    }


def test_exact_formaat(tmp_path):
    src = tmp_path / "foto.png"
    Image.new("RGB", (400, 200), (0, 0, 255)).save(src)
    for fit in ("crop", "pad", "stretch"):
        path, _ = work.convert(src, tmp_path, {"size": {"w": 100, "h": 100, "fit": fit}})
        img = Image.open(path)
        assert img.size == (100, 100)
        top = img.getpixel((50, 2))
        assert top == ((255, 255, 255) if fit == "pad" else (0, 0, 255))  # opvullen: wit erboven
    for bad in ({"w": 0, "h": 10}, {"w": 10, "h": 10, "fit": "x"}, "100x100"):
        assert work.run({"source": str(src), "out": str(tmp_path), "opts": {"size": bad}}) == {
            "error": "invalid_input"
        }


def test_tekst_erop(tmp_path):
    src = tmp_path / "foto.png"
    Image.new("RGB", (400, 200), (0, 0, 255)).save(src)
    mark = {"text": "© Jonas", "position": "bottom-right", "size": 10, "opacity": 100}
    path, _ = work.convert(src, tmp_path, {"mark": mark})
    img = Image.open(path)
    assert img.mode == "RGB" and img.size == (400, 200)
    corner = img.crop((200, 100, 400, 200)).getcolors(100_000)
    assert any(c[1] != (0, 0, 255) for c in corner)  # rechtsonder staat iets
    assert img.crop((0, 0, 200, 100)).getcolors(10) == [(20000, (0, 0, 255))]  # linksboven niet
    for bad in ({"text": ""}, {"text": "x", "position": "elders"}, {"text": "x", "size": 90}):
        assert work.run({"source": str(src), "out": str(tmp_path), "opts": {"mark": bad}}) == {
            "error": "invalid_input"
        }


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
    assert body["bits"] == 8 and body["alpha"] is False  # punt 120

    buf = io.BytesIO()
    Image.new("LA", (4, 4)).save(buf, "PNG")
    r = await client.post(
        "/api/v1/tools/convert/info",
        files={"file": ("grijs.png", buf.getvalue(), "image/png")},
        headers=jonas,
    )
    assert (r.json()["bits"], r.json()["alpha"]) == (8, True)

    r = await client.post(
        "/api/v1/tools/convert/info",
        files={"file": ("x.jpg", b"geen beeld", "image/jpeg")},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_unreadable"


def test_favicon_pakket(tmp_path):
    """Alle maten, een ico met drie maten, apple-touch-icon zonder doorzichtigheid, manifest."""
    import zipfile

    src = tmp_path / "logo.png"
    Image.new("RGBA", (300, 150), (0, 128, 255, 255)).save(src)
    out = tmp_path / "out"
    out.mkdir()
    path = work.favicon(src, out, {"background": "#112233", "name": "Mijn site"})
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        assert {"favicon.ico", "apple-touch-icon.png", "site.webmanifest", "favicon.html"} <= names
        big = Image.open(io.BytesIO(z.read("android-chrome-512x512.png")))
        assert big.size == (512, 512)
        # Aangevuld tot een vierkant: boven en onder doorzichtig, het midden blauw
        assert big.getpixel((256, 10))[3] == 0 and big.getpixel((256, 256))[:3] == (0, 128, 255)
        touch = Image.open(io.BytesIO(z.read("apple-touch-icon.png")))
        assert touch.mode == "RGB" and touch.getpixel((90, 5)) == (0x11, 0x22, 0x33)
        ico = Image.open(io.BytesIO(z.read("favicon.ico")))
        assert {(16, 16), (32, 32), (48, 48)} <= set(ico.info["sizes"])
        manifest = json.loads(z.read("site.webmanifest"))
        assert manifest["name"] == "Mijn site" and manifest["theme_color"] == "#112233"
        # Maskable (punt 125): achtergrond tot in de hoeken, het logo klein in het midden
        mask = Image.open(io.BytesIO(z.read("maskable-512x512.png")))
        assert mask.mode == "RGB" and mask.getpixel((5, 5)) == (0x11, 0x22, 0x33)
        assert mask.getpixel((256, 256)) == (0, 128, 255)
        assert mask.getpixel((256, 100)) == (0x11, 0x22, 0x33)  # buiten de veilige zone
        purposes = [i.get("purpose") for i in manifest["icons"]]
        assert purposes.count("maskable") == 1

    out2 = tmp_path / "out2"
    out2.mkdir()
    with zipfile.ZipFile(work.favicon(src, out2, {"fit": "crop"})) as z:
        small = Image.open(io.BytesIO(z.read("favicon-32x32.png")))
        assert small.getpixel((16, 1))[3] == 255  # bijgesneden: geen rand

    (tmp_path / "kapot.png").write_bytes(b"geen beeld")
    with pytest.raises(work.Fail):
        work.favicon(tmp_path / "kapot.png", out2, {})


async def test_favicon_route(client, admin):
    jonas, _ = admin
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(buf, "PNG")
    r = await client.post(
        "/api/v1/tools/convert/favicon",
        files={"file": ("logo.png", buf.getvalue(), "image/png")},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip" and r.content[:2] == b"PK"
    r = await client.post(
        "/api/v1/tools/convert/favicon",
        files={"file": ("x.png", b"geen beeld", "image/png")},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_unreadable"


def test_collage(tmp_path):
    """Naast elkaar: zelfde hoogte en tussenruimte; raster: vakjes; te weinig: ValueError."""
    paths = []
    for n, (size, color) in enumerate((((200, 100), (255, 0, 0)), ((100, 100), (0, 0, 255)))):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", size, color).save(p)
        paths.append(p)
    path, ext = work.collage(
        paths, tmp_path, {"layout": "row", "size": 100, "gap": 10, "format": "png"}
    )
    img = Image.open(path)
    assert ext == "png" and img.size == (200 + 100 + 30, 120)
    assert img.getpixel((5, 5))[:3] == (255, 255, 255)
    assert img.getpixel((50, 50))[:3] == (255, 0, 0) and img.getpixel((260, 50))[:3] == (0, 0, 255)

    path, _ = work.collage(paths, tmp_path, {"layout": "column", "size": 100, "format": "png"})
    assert Image.open(path).size == (100, 50 + 100)

    path, _ = work.collage(
        paths * 2,
        tmp_path,
        {"layout": "grid", "size": 50, "background": "#000000", "format": "png"},
    )
    grid = Image.open(path)
    assert grid.size == (100, 100)
    assert grid.getpixel((25, 2))[:3] == (0, 0, 0)  # liggend beeld in een vierkant vakje: rand
    assert grid.getpixel((75, 25))[:3] == (0, 0, 255)

    with pytest.raises(ValueError):
        work.collage(paths[:1], tmp_path, {})


async def test_collage_route(client, admin):
    jonas, _ = admin

    def png(color):
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), color).save(buf, "PNG")
        return buf.getvalue()

    r = await client.post(
        "/api/v1/tools/convert/collage",
        files=[
            ("files", ("a.png", png("red"), "image/png")),
            ("files", ("b.png", png("blue"), "image/png")),
        ],
        data={"opts": json.dumps({"size": 50})},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (100, 50)
    # Volgorde omdraaien: blauw links
    r = await client.post(
        "/api/v1/tools/convert/collage",
        files=[
            ("files", ("a.png", png("red"), "image/png")),
            ("files", ("b.png", png("blue"), "image/png")),
        ],
        data={"opts": json.dumps({"size": 50, "format": "png", "order": [1, 0]})},
        headers=jonas,
    )
    assert Image.open(io.BytesIO(r.content)).getpixel((10, 25))[:3] == (0, 0, 255)
    for bad in ([0, 0], [0], [0, 1, 2], "10", [0, "1"]):
        r = await client.post(
            "/api/v1/tools/convert/collage",
            files=[
                ("files", ("a.png", png("red"), "image/png")),
                ("files", ("b.png", png("blue"), "image/png")),
            ],
            data={"opts": json.dumps({"order": bad})},
            headers=jonas,
        )
        assert r.status_code == 422, bad
    r = await client.post(
        "/api/v1/tools/convert/collage",
        files=[("files", ("a.png", png("red"), "image/png"))],
        headers=jonas,
    )
    assert r.status_code == 422


def test_animatie(tmp_path):
    """Elk beeld een frame in een vak van `size`, `delay` ms per frame, herhalen standaard aan."""
    paths = []
    for n, (size, color) in enumerate((((200, 100), (255, 0, 0)), ((100, 100), (0, 0, 255)))):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", size, color).save(p)
        paths.append(p)
    path, ext = work.animate(paths, tmp_path, {"size": 100, "delay": 250})
    img = Image.open(path)
    assert ext == "gif" and img.size == (100, 100) and img.n_frames == 2
    assert img.info["duration"] == 250 and img.info.get("loop") == 0
    # Liggend beeld gecentreerd op wit
    frame = img.convert("RGB")
    assert frame.getpixel((50, 5)) == (255, 255, 255) and frame.getpixel((50, 50)) == (255, 0, 0)
    img.seek(1)
    assert img.convert("RGB").getpixel((50, 50)) == (0, 0, 255)

    path, ext = work.animate(paths * 2, tmp_path, {"format": "webp", "loop": False})
    img = Image.open(path)
    assert ext == "webp" and img.n_frames == 4

    for bad in ({"format": "png"}, {"loop": "ja"}):
        with pytest.raises(ValueError):
            work.animate(paths, tmp_path, bad)
    with pytest.raises(ValueError):
        work.animate(paths[:1], tmp_path, {})


def test_animatie_pixelgrens(tmp_path, monkeypatch):
    """Alle beelden samen boven ANIMATE_MAX_PIXELS: convert_too_big, en geen bestand."""
    paths = []
    for n in range(3):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", (100, 100), "red").save(p)
        paths.append(p)
    monkeypatch.setattr(work, "ANIMATE_MAX_PIXELS", 100 * 100 * 3 - 1)
    with pytest.raises(work.Fail) as fail:
        work.animate(paths, tmp_path, {"size": 100})
    assert fail.value.args[0] == "convert_too_big"
    assert not (tmp_path / "animatie.gif").exists()
    monkeypatch.setattr(work, "ANIMATE_MAX_PIXELS", 100 * 100 * 3)
    assert work.animate(paths, tmp_path, {"size": 100})[1] == "gif"


async def test_animatie_route(client, admin):
    jonas, _ = admin

    def png(color):
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), color).save(buf, "PNG")
        return buf.getvalue()

    files = [
        ("files", ("a.png", png("red"), "image/png")),
        ("files", ("b.png", png("blue"), "image/png")),
    ]
    r = await client.post(
        "/api/v1/tools/convert/animate",
        files=files,
        data={"opts": json.dumps({"size": 50, "order": [1, 0]})},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/gif"
    assert "animatie.gif" in r.headers["content-disposition"]
    img = Image.open(io.BytesIO(r.content))
    assert img.n_frames == 2 and img.convert("RGB").getpixel((25, 25)) == (0, 0, 255)

    r = await client.post("/api/v1/tools/convert/animate", files=files[:1], data={}, headers=jonas)
    assert r.status_code == 422


async def test_collage_en_favicon_opslaan(client, admin):
    """Met save komen collage en favicon-pakket naast het origineel; zonder ids kan dat niet."""
    from tests.test_files import put, root

    jonas, _ = admin
    home = (await root(client, jonas))["folder"]["id"]
    ids = []
    for name, color in (("a.png", "red"), ("b.png", "blue")):
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), color).save(buf, "PNG")
        ids.append((await put(client, jonas, home, name, buf.getvalue())).json()["id"])

    r = await client.post(
        "/api/v1/tools/convert/collage",
        data={
            "ids": ",".join(ids),
            "opts": json.dumps({"size": 50, "format": "png"}),
            "save": "true",
        },
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "collage.png" and r.json()["parent_id"] == home

    r = await client.post(
        "/api/v1/tools/convert/favicon",
        data={"id": ids[0], "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "a favicon.zip"

    r = await client.post(
        "/api/v1/tools/convert/favicon",
        files={"file": ("a.png", b"x", "image/png")},
        data={"save": "true"},
        headers=jonas,
    )
    assert r.status_code == 422


def test_doelgrootte(tmp_path):
    """target_kb: het resultaat past, en een ruime grens houdt de gekozen kwaliteit."""
    import random

    rnd = random.Random(1)
    img = Image.new("RGB", (800, 600))
    img.putdata(
        [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(800 * 600)]
    )
    src = tmp_path / "ruis.png"
    img.save(src)
    for kb in (40, 150):
        out = tmp_path / str(kb)
        out.mkdir()
        path, ext = work.convert(src, out, {"format": "jpg", "target_kb": kb})
        assert ext == "jpg" and path.stat().st_size <= kb * 1024
    # Zo klein dat het beeld zelf kleiner moet
    out = tmp_path / "klein"
    out.mkdir()
    path, _ = work.convert(src, out, {"format": "webp", "target_kb": 10})
    assert path.stat().st_size <= 10 * 1024 and Image.open(path).width < 800
    # Ruim: dezelfde grootte als zonder doel
    out = tmp_path / "ruim"
    out.mkdir()
    a, _ = work.convert(src, out, {"format": "jpg", "quality": 60, "target_kb": 100_000})
    b, _ = work.convert(src, tmp_path, {"format": "jpg", "quality": 60})
    assert a.stat().st_size == b.stat().st_size


def test_heic_in_favicon_en_collage(tmp_path):
    """Een HEIC van een iPhone (gemaakt met pillow-heif) werkt in favicon en collage."""
    import zipfile

    pillow_heif = pytest.importorskip("pillow_heif")
    heic = tmp_path / "foto.heic"
    pillow_heif.from_pillow(Image.new("RGB", (120, 80), (0, 160, 0))).save(heic, quality=90)

    out = tmp_path / "fav"
    out.mkdir()
    with zipfile.ZipFile(work.favicon(heic, out, {"fit": "crop"})) as z:
        icon = Image.open(io.BytesIO(z.read("favicon-32x32.png"))).convert("RGB")
        r, g, b = icon.getpixel((16, 16))
        assert g > 120 and r < 60 and b < 60

    png = tmp_path / "rood.png"
    Image.new("RGB", (80, 80), "red").save(png)
    path, _ = work.collage([heic, png], tmp_path, {"layout": "row", "size": 80, "format": "png"})
    assert Image.open(path).size == (120 + 80, 80)


def test_kader(tmp_path):
    """Een kader van 10% van de korte kant, in de gekozen kleur; onzin is ValueError."""
    src = tmp_path / "blauw.png"
    Image.new("RGB", (200, 100), (0, 0, 255)).save(src)
    path, _ = work.convert(
        src, tmp_path, {"format": "png", "border": {"size": 10, "color": "#ff0000"}}
    )
    img = Image.open(path).convert("RGB")
    assert img.size == (220, 120)
    assert img.getpixel((2, 2)) == (255, 0, 0) and img.getpixel((110, 60)) == (0, 0, 255)
    gray = tmp_path / "grijs.png"
    Image.new("L", (50, 50), 0).save(gray)
    (tmp_path / "g").mkdir()
    path, _ = work.convert(gray, tmp_path / "g", {"border": {"size": 10, "color": "#ffffff"}})
    assert Image.open(path).getpixel((0, 0)) == 255
    for bad in ({"size": 0}, {"size": 30}, "rood", {"size": "x"}):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"border": bad})


def test_rond(tmp_path):
    """Rond: een vierkant met doorzichtige hoeken; als JPG worden de hoeken wit."""
    src = tmp_path / "groen.jpg"
    Image.new("RGB", (300, 200), (0, 200, 0)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "round": True})
    img = Image.open(path)
    assert img.size == (200, 200) and img.mode == "RGBA"
    assert img.getpixel((2, 2))[3] == 0 and img.getpixel((100, 100))[3] == 255
    (tmp_path / "j").mkdir()
    path, _ = work.convert(src, tmp_path / "j", {"format": "jpg", "round": True})
    corner = Image.open(path).convert("RGB").getpixel((2, 2))
    assert min(corner) > 240


def test_exif_datum_verschuiven(tmp_path):
    """shift_date verschuift DateTime, DateTimeOriginal en DateTimeDigitized; de rest blijft."""
    src = tmp_path / "in.jpg"
    exif = Image.Exif()
    exif[0x0132] = "2024:12:31 23:30:00"
    exif[0x010F] = "Camera BV"
    exif.get_ifd(work.EXIF_IFD).update(
        {0x9003: "2024:12:31 23:30:00", 0x9004: "0000:00:00 00:00:00"}
    )
    Image.new("RGB", (40, 30), "red").save(src, "JPEG", exif=exif.tobytes())

    path, _ = work.convert(src, tmp_path, {"format": "jpg", "shift_date": 90})
    out = Image.open(path).getexif()
    assert out[0x0132] == "2025:01:01 01:00:00" and out[0x010F] == "Camera BV"
    inner = out.get_ifd(work.EXIF_IFD)
    assert inner[0x9003] == "2025:01:01 01:00:00"
    assert inner[0x9004] == "0000:00:00 00:00:00"  # onleesbaar: blijft

    path, _ = work.convert(src, tmp_path, {"format": "jpg", "shift_date": -60 * 24 * 365})
    assert Image.open(path).getexif()[0x0132] == "2024:01:01 23:30:00"

    # Een foto zonder datums: gewoon omgezet
    bare = tmp_path / "kaal.png"
    Image.new("RGB", (10, 10)).save(bare)
    path, _ = work.convert(bare, tmp_path, {"format": "jpg", "shift_date": 5})
    assert Image.open(path).size == (10, 10)

    for bad in (True, "60", 1.5, work.MAX_SHIFT_MINUTES + 1):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"shift_date": bad})


def test_logo_erop(tmp_path):
    """Een rood logo (doorzichtige rand) rechtsonder, 25 % van de breedte, met de marge."""
    src = tmp_path / "foto.png"
    Image.new("RGB", (400, 200), "white").save(src)
    logo = tmp_path / "logo.png"
    mark = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    mark.paste((255, 0, 0, 255), (5, 5, 35, 15))
    mark.save(logo)
    path, _ = work.convert(src, tmp_path, {"format": "png", "logo": {"size": 25}}, logo=logo)
    img = Image.open(path).convert("RGB")
    margin = 6  # 3 % van 200
    # Het logo wordt 100 x 50 px, rechtsonder op 6 px van de rand
    assert img.getpixel((400 - margin - 50, 200 - margin - 25)) == (255, 0, 0)
    assert img.getpixel((400 - margin - 98, 200 - margin - 48)) == (255, 255, 255)  # doorzichtig
    assert img.getpixel((10, 10)) == (255, 255, 255)

    path, _ = work.convert(
        src,
        tmp_path,
        {"format": "png", "logo": {"position": "top-left", "size": 25, "opacity": 50}},
        logo=logo,
    )
    r, g, _b = Image.open(path).convert("RGB").getpixel((margin + 50, margin + 25))
    assert r == 255 and 120 <= g <= 135  # half doorzichtig rood op wit

    for bad in ({"size": 2}, {"opacity": 0}, {"position": "ergens"}, {"size": "20"}, "ja"):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"logo": bad}, logo=logo)
    with pytest.raises(ValueError):
        work.convert(src, tmp_path, {"logo": {"size": 20}})  # geen logo meegestuurd
    kapot = tmp_path / "kapot.png"
    kapot.write_bytes(b"geen afbeelding")
    with pytest.raises(work.Fail):
        work.convert(src, tmp_path, {"logo": {"size": 20}}, logo=kapot)


async def test_logo_route(client, admin):
    jonas, _ = admin

    def png(size, color, mode="RGB"):
        buf = io.BytesIO()
        Image.new(mode, size, color).save(buf, "PNG")
        return buf.getvalue()

    r = await client.post(
        "/api/v1/tools/convert/image",
        files={
            "file": ("foto.png", png((200, 200), "white"), "image/png"),
            "logo": ("logo.png", png((20, 20), "blue"), "image/png"),
        },
        data={"opts": json.dumps({"format": "png", "logo": {"position": "center", "size": 50}})},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert Image.open(io.BytesIO(r.content)).convert("RGB").getpixel((100, 100)) == (0, 0, 255)
    r = await client.post(
        "/api/v1/tools/convert/image",
        files={
            "file": ("foto.png", png((200, 200), "white"), "image/png"),
            "logo": ("logo.png", b"kapot", "image/png"),
        },
        data={"opts": json.dumps({"logo": {"size": 50}})},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_logo"


def test_sepia_en_omkeren(tmp_path):
    """Sepia: wit wordt crème, zwart donkerbruin; omkeren: rood wordt cyaan; alpha blijft."""
    src = tmp_path / "in.png"
    img = Image.new("RGBA", (20, 10), (255, 255, 255, 255))
    img.paste((0, 0, 0, 255), (0, 0, 10, 10))
    img.putpixel((19, 9), (255, 0, 0, 0))
    img.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "sepia": True})
    out = Image.open(path).convert("RGBA")
    assert (
        out.getpixel((15, 5))[:3] == work.SEPIA_LIGHT
        and out.getpixel((5, 5))[:3] == work.SEPIA_DARK
    )
    assert out.getpixel((19, 9))[3] == 0

    rood = tmp_path / "rood.jpg"
    Image.new("RGB", (10, 10), (255, 0, 0)).save(rood, quality=100)
    path, _ = work.convert(rood, tmp_path, {"format": "png", "invert": True})
    r, g, b = Image.open(path).convert("RGB").getpixel((5, 5))
    assert r < 10 and g > 245 and b > 245


def test_vervagen_en_pixeleren(tmp_path):
    """Pixeleren maakt blokken van gelijke kleur; vervagen maakt de scherpe rand zacht; buiten
    de grenzen is het ongeldige invoer (backlog-tools punt 104)."""
    src = tmp_path / "in.png"
    img = Image.new("RGB", (100, 100), (0, 0, 0))
    for x in range(0, 100, 2):  # fijne strepen: na pixeleren grijs in blokken
        img.paste((255, 255, 255), (x, 0, x + 1, 100))
    img.paste((255, 0, 0), (50, 0, 100, 100))
    img.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "pixelate": 10})
    out = Image.open(path).convert("RGB")
    assert out.getpixel((0, 0)) == out.getpixel((9, 9))  # één blok van 10 px
    assert 100 < out.getpixel((5, 5))[0] < 160  # de strepen zijn gemiddeld

    half = tmp_path / "half.png"
    img = Image.new("RGB", (100, 100), (0, 0, 0))
    img.paste((255, 255, 255), (50, 0, 100, 100))
    img.save(half)
    path, _ = work.convert(half, tmp_path, {"format": "png", "blur": 5})
    out = Image.open(path).convert("L")
    assert 60 < out.getpixel((50, 50)) < 200  # de rand is zacht
    assert out.getpixel((2, 50)) < 10 and out.getpixel((97, 50)) > 245  # ver ervan niet

    for bad in ({"blur": 11}, {"pixelate": -1}, {"blur": "x"}):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"format": "png", **bad})


def test_herhaald_watermerk(tmp_path):
    """position "tile": de tekst staat over het hele beeld, niet op één plek (punt 105)."""
    src = tmp_path / "in.png"
    Image.new("RGB", (400, 300), (0, 0, 120)).save(src)
    path, _ = work.convert(
        src, tmp_path, {"format": "png", "mark": {"text": "VOORBEELD", "position": "tile"}}
    )
    out = Image.open(path).convert("RGB")
    hits = set()
    for x in range(0, 400, 4):
        for y in range(0, 300, 4):
            if out.getpixel((x, y))[0] > 150:  # wit van de tekst
                hits.add((x * 4 // 400, y * 3 // 300))
    assert len(hits) == 12  # in elk vak van een raster 4 bij 3


def test_herhaald_watermerk_grens():
    """Hoe smal de foto ook is: hooguit TILE_MAX stempels per richting."""
    from PIL import ImageFont

    font = ImageFont.load_default(8)
    layer = work._tile("x", font, 1, 255, (5000, 10), (0, 0, 4, 6))
    assert layer.size == (5000, 10)


def test_animatie_achteruit_en_heen_en_terug(tmp_path):
    """direction: reverse draait de volgorde om, bounce gaat heen en terug (1 2 3 2), punt 106."""
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    paths = []
    for n, color in enumerate(colors):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", (60, 60), color).save(p)
        paths.append(p)

    def order(direction):
        path, _ = work.animate(paths, tmp_path, {"size": 60, "direction": direction})
        img = Image.open(path)
        out = []
        for i in range(img.n_frames):
            img.seek(i)
            r, g, b = img.convert("RGB").getpixel((30, 30))
            out.append(max(range(3), key=lambda k: (r, g, b)[k]))
        return out

    assert order("forward") == [0, 1, 2]
    assert order("reverse") == [2, 1, 0]
    assert order("bounce") == [0, 1, 2, 1]
    with pytest.raises(ValueError):
        work.animate(paths, tmp_path, {"direction": "zijwaarts"})


def test_een_kleur_doorzichtig(tmp_path):
    """Wit wordt doorzichtig, ook bijna-wit binnen de marge; de rest blijft (punt 115)."""
    src = tmp_path / "in.png"
    img = Image.new("RGB", (40, 20), (255, 255, 255))
    img.paste((250, 250, 248), (10, 0, 20, 20))
    img.paste((200, 30, 30), (20, 0, 40, 20))
    img.save(src)
    path, _ = work.convert(
        src, tmp_path, {"format": "png", "transparent": {"color": "#ffffff", "tolerance": 5}}
    )
    out = Image.open(path).convert("RGBA")
    assert out.getpixel((2, 5))[3] == 0  # wit
    assert out.getpixel((15, 5))[3] == 0  # bijna wit, binnen 5%
    assert out.getpixel((30, 5)) == (200, 30, 30, 255)  # rood blijft

    path, _ = work.convert(
        src, tmp_path, {"format": "png", "transparent": {"color": "#ffffff", "tolerance": 0}}
    )
    out = Image.open(path).convert("RGBA")
    assert out.getpixel((2, 5))[3] == 0 and out.getpixel((15, 5))[3] == 255  # precies

    for bad in ({"tolerance": 101}, {"tolerance": -1}, "wit"):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"format": "png", "transparent": bad})


def test_automatisch_verbeteren(tmp_path):
    """Een flets beeld (grijs 100 tot 150) wordt opgerekt tot (bijna) zwart en wit (punt 116)."""
    src = tmp_path / "in.png"
    img = Image.new("RGB", (100, 10), (100, 100, 100))
    img.paste((150, 150, 150), (50, 0, 100, 10))
    img.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "auto": True})
    out = Image.open(path).convert("L")
    assert out.getpixel((10, 5)) < 10 and out.getpixel((90, 5)) > 245


def test_rechtzetten(tmp_path):
    """Rechtzetten draait en snijdt bij: geen lege (zwarte) hoeken, kleiner dan het origineel;
    buiten -45 tot 45 is ongeldig (punt 126)."""
    src = tmp_path / "in.png"
    Image.new("RGB", (300, 200), (250, 250, 250)).save(src)
    for angle in (10, -30, 45):
        path, _ = work.convert(src, tmp_path, {"format": "png", "straighten": angle})
        out = Image.open(path).convert("RGB")
        assert out.width < 300 and out.height < 200
        for corner in (
            (0, 0),
            (out.width - 1, 0),
            (0, out.height - 1),
            (out.width - 1, out.height - 1),
        ):
            assert min(out.getpixel(corner)) > 200, (angle, corner)
    for bad in (46, -90, "nan"):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"format": "png", "straighten": bad})


def test_collage_hoeken_en_onderschrift(tmp_path):
    """Afgeronde hoeken laten de achtergrond zien in de hoek; een onderschrift maakt de collage
    hoger, met donkere tekst op wit; ongeldige waarden zijn ValueError (punten 124 en 127)."""
    paths = []
    for n in range(2):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", (100, 100), (255, 0, 0)).save(p)
        paths.append(p)
    opts = {"layout": "row", "size": 100, "gap": 10, "format": "png", "radius": 30}
    path, _ = work.collage(paths, tmp_path, opts)
    img = Image.open(path).convert("RGB")
    assert img.size == (230, 120)
    assert img.getpixel((11, 11)) == (255, 255, 255)  # de hoek is rond: achtergrond
    assert img.getpixel((60, 60)) == (255, 0, 0)

    path, _ = work.collage(paths, tmp_path, {**opts, "radius": 0, "caption": "Zomer 2026"})
    img = Image.open(path).convert("L")
    assert img.width == 230 and img.height > 120
    strip = [img.getpixel((x, y)) for x in range(img.width) for y in range(120, img.height)]
    assert min(strip) < 80  # er staat tekst

    for bad in ({"radius": 51}, {"radius": -1}, {"caption": "x" * 201}):
        with pytest.raises(ValueError):
            work.collage(paths, tmp_path, {**opts, **bad})


def test_animatie_minder_kleuren(tmp_path):
    """colors maakt een GIF met hooguit zoveel kleuren, en kleiner (punt 134)."""
    import random

    rnd = random.Random(134)
    paths = []
    for n in range(3):
        img = Image.new("RGB", (80, 80))
        img.putdata(
            [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(6400)]
        )
        p = tmp_path / f"{n}.png"
        img.save(p)
        paths.append(p)
    full, _ = work.animate(paths, tmp_path, {"size": 80})
    full_size = full.stat().st_size
    few, _ = work.animate(paths, tmp_path, {"size": 80, "colors": 8})
    assert few.stat().st_size < full_size
    img = Image.open(few)
    for i in range(img.n_frames):
        img.seek(i)
        assert len(img.convert("RGB").getcolors(256) or []) <= 8
    for bad in (1, 257):
        with pytest.raises(ValueError):
            work.animate(paths, tmp_path, {"colors": bad})


def test_kleurtemperatuur(tmp_path):
    """warmth > 0: roder en minder blauw; < 0 andersom; buiten -100..100 ongeldig (punt 135)."""
    src = tmp_path / "in.png"
    Image.new("RGB", (10, 10), (128, 128, 128)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "warmth": 100})
    r, g, b = Image.open(path).convert("RGB").getpixel((5, 5))
    assert r > 140 and g == 128 and b < 116
    path, _ = work.convert(src, tmp_path, {"format": "png", "warmth": -50})
    r, g, b = Image.open(path).convert("RGB").getpixel((5, 5))
    assert r < 128 and b > 128
    with pytest.raises(ValueError):
        work.convert(src, tmp_path, {"format": "png", "warmth": 101})


def test_collage_als_webp(tmp_path):
    """format webp geeft een WebP (punt 136)."""
    paths = []
    for n in range(2):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", (50, 50), (0, 0, 255)).save(p)
        paths.append(p)
    path, ext = work.collage(paths, tmp_path, {"format": "webp", "size": 50})
    assert ext == "webp" and Image.open(path).format == "WEBP"


def test_tekst_zonder_onzichtbare_tekens():
    """Richting omkeren, nulbreedte, zachte afbreking en stuurtekens gaan eruit (punt 138)."""
    assert work.clean_text(" ‮abc‬ ") == "abc"
    assert work.clean_text("a​b­c﻿") == "abc"
    assert work.clean_text("regel 1\nregel 2\tx\x07") == "regel 1 regel 2 x"
    assert work.clean_text("© Jonas — 2026") == "© Jonas — 2026"


def test_foto_informatie_dpi(tmp_path):
    """De dpi uit het bestand (punt 141); zonder: None."""
    src = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(src, dpi=(300, 300))
    assert work.info(src)["dpi"] == 300
    plain = tmp_path / "b.png"
    Image.new("RGB", (10, 10)).save(plain)
    assert work.info(plain)["dpi"] is None


def test_verzadiging_ruis_en_vignet(tmp_path):
    """saturation 0 = grijs, 200 = feller; denoise haalt een los puntje weg; vignette maakt de
    hoeken donkerder en laat het midden; buiten het bereik ongeldig (punten 144 tot 146)."""
    src = tmp_path / "in.png"
    Image.new("RGB", (40, 40), (200, 100, 50)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "saturation": 0})
    r, g, b = Image.open(path).convert("RGB").getpixel((5, 5))
    assert r == g == b
    path, _ = work.convert(src, tmp_path, {"format": "png", "saturation": 200})
    r, g, b = Image.open(path).convert("RGB").getpixel((5, 5))
    assert r > 200 and b < 50

    speck = Image.new("RGB", (40, 40), (100, 100, 100))
    speck.putpixel((20, 20), (255, 255, 255))
    speck.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "denoise": 1})
    assert Image.open(path).convert("RGB").getpixel((20, 20)) == (100, 100, 100)

    Image.new("RGB", (100, 100), (200, 200, 200)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "vignette": 100})
    out = Image.open(path).convert("RGB")
    assert out.getpixel((50, 50)) == (200, 200, 200)
    assert out.getpixel((0, 0))[0] < 60

    # Doorzichtigheid blijft
    Image.new("RGBA", (40, 40), (200, 100, 50, 80)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "vignette": 50, "denoise": 2})
    assert Image.open(path).getpixel((20, 20))[3] == 80

    for bad in ({"saturation": 301}, {"denoise": 4}, {"vignette": 101}):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"format": "png", **bad})


def test_naam_van_het_kleurprofiel(tmp_path):
    """info geeft de naam van het ICC-profiel; zonder of met een kapot profiel None (punt 149)."""
    from PIL import ImageCms

    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    src = tmp_path / "in.jpg"
    Image.new("RGB", (10, 10), "red").save(src, icc_profile=srgb)
    got = work.info(src)
    assert got["icc"] is True and got["icc_name"] == "sRGB built-in"
    Image.new("RGB", (10, 10), "red").save(src)
    assert work.info(src)["icc_name"] is None
    Image.new("RGB", (10, 10), "red").save(src, icc_profile=b"geen profiel")
    assert work.info(src)["icc_name"] is None


def test_animatie_overvloeien(tmp_path):
    """fade 2: tussen elk paar twee gemengde beelden, ook terug naar het eerste bij herhalen;
    zonder herhalen eindigt hij op het laatste; buiten 0..5 ongeldig (punt 150)."""
    paths = []
    for n, color in enumerate(((0, 0, 0), (255, 255, 255))):
        p = tmp_path / f"{n}.png"
        Image.new("RGB", (20, 20), color).save(p)
        paths.append(p)
    path, _ = work.animate(paths, tmp_path, {"fade": 2, "delay": 300})
    gif = Image.open(path)
    assert gif.n_frames == 6
    gif.seek(1)
    middle = gif.convert("RGB").getpixel((5, 5))[0]
    assert 40 < middle < 215
    path, _ = work.animate(paths, tmp_path, {"fade": 2, "loop": False, "format": "webp"})
    assert Image.open(path).n_frames == 4
    with pytest.raises(ValueError):
        work.animate(paths, tmp_path, {"fade": 6})


def test_gamma_posteriseren_effect_en_een_kleur(tmp_path):
    """gamma, posterize, effect en keep_color (punten 154 tot 161)."""
    src = tmp_path / "in.png"
    Image.new("RGB", (40, 40), (64, 64, 64)).save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "gamma": 200})
    assert Image.open(path).convert("RGB").getpixel((5, 5))[0] > 110  # schaduw lichter
    path, _ = work.convert(src, tmp_path, {"format": "png", "gamma": 50})
    assert Image.open(path).convert("RGB").getpixel((5, 5))[0] < 30

    grad = Image.linear_gradient("L").convert("RGB")
    grad.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "posterize": 1})
    assert len(Image.open(path).convert("RGB").getcolors(256)) == 2

    half = Image.new("RGB", (40, 40), (255, 255, 255))
    half.paste((0, 0, 0), (0, 0, 20, 40))
    half.save(src)
    for effect in ("emboss", "contour", "edges", "sketch"):
        path, _ = work.convert(src, tmp_path, {"format": "png", "effect": effect})
        assert Image.open(path).size == (40, 40)
    path, _ = work.convert(src, tmp_path, {"format": "png", "effect": "edges"})
    edges = Image.open(path).convert("L")
    assert edges.getpixel((20, 20)) > 200 and edges.getpixel((5, 20)) < 20
    path, _ = work.convert(src, tmp_path, {"format": "png", "effect": "sketch"})
    sketch = Image.open(path).convert("L")
    assert sketch.getpixel((20, 20)) < 60 and sketch.getpixel((35, 20)) > 200

    flag = Image.new("RGB", (40, 40), (255, 0, 0))
    flag.paste((0, 0, 255), (20, 0, 40, 40))
    flag.save(src)
    path, _ = work.convert(src, tmp_path, {"format": "png", "keep_color": {"color": "#ff2000"}})
    out = Image.open(path).convert("RGB")
    assert out.getpixel((5, 5)) == (255, 0, 0)
    r, g, b = out.getpixel((35, 5))
    assert r == g == b

    for bad in ({"gamma": 10}, {"posterize": 9}, {"effect": "kapot"}, {"keep_color": "rood"}):
        with pytest.raises(ValueError):
            work.convert(src, tmp_path, {"format": "png", **bad})
