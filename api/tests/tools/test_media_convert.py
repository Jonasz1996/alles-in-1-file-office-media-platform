"""Audio en video omzetten (Tools → Converteren): de argv van Op.CONVERT en de route met de
echte worker (download en kopie naast het origineel)."""

from __future__ import annotations

import asyncio
import json
import subprocess

import pytest

from app.media import client
from app.media.worker import args as A
from app.media.worker.ops import convert as C
from app.media.worker.server import Config, Worker
from app.routers import media_convert
from tests.media import fixtures as F

KEY = "de-sleutel-van-omzetten-in-de-test-" * 2
CAPS = {"protocol": 1, "ffmpeg": "test", "ffprobe": "test", "mode": "local", "sandbox": "off"}


def test_argv_mp4():
    argv = C.argv(A.ConvertArgs(demuxer="matroska", target="mp4", height=720, quality="hoog"))
    assert argv[0] == "ffmpeg" and argv[-5:] == ["-f", "mp4", "-fd", "4", "fd:"]
    assert ["-map", "0:v:0"] == argv[argv.index("-map") : argv.index("-map") + 2]
    assert "0:a:0?" in argv and "-crf" in argv and argv[argv.index("-crf") + 1] == "18"
    assert any("min(720,ih)" in a for a in argv)


def test_argv_geluid_en_gif():
    argv = C.argv(A.ConvertArgs(demuxer="mov", target="mp3", video=False, audio_k=128, mono=True))
    assert "-vn" in argv and "0:a:0" in argv and "libmp3lame" in argv and "128k" in argv
    assert argv[argv.index("-ac") + 1] == "1"
    gif = C.argv(A.ConvertArgs(demuxer="mov", target="gif", end_s=3, start_s=1))
    assert "-an" in gif and "-filter_complex" in gif and gif[gif.index("-t") + 1] == "2"
    assert "-ss" in gif


def test_ongeldige_argumenten():
    for bad in (
        {"target": "mp3"},  # geluid met beeld
        {"target": "mp4", "video": False, "audio": False},
        {"target": "mp4", "start_s": 5, "end_s": 2},
        {"target": "exe"},
    ):
        with pytest.raises(ValueError):
            A.parse(A.Op.CONVERT, {"demuxer": "mov", **bad})


@pytest.fixture
async def worker(tmp_path):
    if not F.available():
        pytest.skip("ffmpeg ontbreekt")
    config = Config(socket=tmp_path / "w.sock", max_procs=3, max_transcodes=1, key=KEY)
    w = Worker(config, dict(CAPS))
    await w.start()
    client.bind(config.socket, KEY)
    media_convert._reset()
    try:
        yield w
    finally:
        media_convert._reset()
        await w.stop()
        client.bind(None)
        await asyncio.sleep(0)


def clip(tmp_path) -> bytes:
    path = tmp_path / "clip.mkv"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=2:s=320x240",
         "-f", "lavfi", "-i", "sine=d=2", "-shortest", "-c:v", "libx264", "-c:a", "aac",
         str(path)],
        check=True, timeout=60,
    )  # fmt: skip
    return path.read_bytes()


async def until_done(client_, headers) -> dict:
    for _ in range(300):
        r = await client_.get("/api/v1/tools/media/jobs", headers=headers)
        job = r.json()[0]
        if job["state"] in ("done", "failed"):
            return job
        await asyncio.sleep(0.1)
    raise AssertionError("niet klaar")


@pytest.mark.anyio
async def test_route(client, admin, worker, tmp_path):
    from tests.test_files import put, root

    jonas, _ = admin
    data = clip(tmp_path)
    r = await client.post(
        "/api/v1/tools/media/convert",
        files={"file": ("film.mkv", data, "video/x-matroska")},
        data={"opts": json.dumps({"target": "mp3", "video": False, "audio_k": 96})},
        headers=jonas,
    )
    assert r.status_code == 202, r.text
    assert r.json()["name"] == "film.mp3"
    job = await until_done(client, jonas)
    assert job["state"] == "done" and job["download"], job
    r = await client.get(f"/api/v1/tools/media/jobs/{job['id']}/download", headers=jonas)
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    assert len(r.content) > 1000
    r = await client.delete(f"/api/v1/tools/media/jobs/{job['id']}", headers=jonas)
    assert r.status_code == 204

    # Uit Bestanden, als kopie naast het origineel
    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "film.mkv", data)).json()
    r = await client.post(
        "/api/v1/tools/media/convert",
        data={"id": node["id"], "mode": "copy",
              "opts": json.dumps({"target": "webm", "height": 144, "quality": "klein"})},
        headers=jonas,
    )  # fmt: skip
    assert r.status_code == 202, r.text
    job = await until_done(client, jonas)
    assert job["state"] == "done" and job["result"]["name"] == "film.webm", job

    # Geen audio of video: meteen 422
    r = await client.post(
        "/api/v1/tools/media/convert",
        files={"file": ("x.mp4", b"geen video", "video/mp4")},
        data={"opts": json.dumps({"target": "mp4"})},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "convert_unreadable"
    r = await client.post(
        "/api/v1/tools/media/convert",
        files={"file": ("x.mp4", b"x", "video/mp4")},
        data={"opts": json.dumps({"target": "mp4", "kwaad": 1})},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_input"


def test_jpeg_xl_argv_en_richting():
    from app.media.worker.ops import image as I
    from app.routers.convert_tools import is_jxl, jxl_distance

    argv = I.argv(A.ImageArgs(demuxer="png_pipe", to="jxl", distance=1.0))
    assert argv[argv.index("-format_whitelist") + 1] == "png_pipe,jpegxl_pipe"
    assert argv[argv.index("-c:v") + 1] == "libjxl" and argv[argv.index("-distance") + 1] == "1"
    with pytest.raises(ValueError):
        A.parse(A.Op.IMAGE, {"demuxer": "png_pipe", "to": "png"})
    with pytest.raises(ValueError):
        A.parse(A.Op.IMAGE, {"demuxer": "matroska", "to": "png"})
    assert jxl_distance(100) == 0 and jxl_distance(90) == 1.0 and jxl_distance(None) == 1.0
    assert is_jxl(b"\xff\x0a...") and not is_jxl(b"\x89PNG")


@pytest.mark.anyio
async def test_jpeg_xl_heen_en_terug(client, admin, worker):
    import io

    from PIL import Image

    jonas, _ = admin
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (20, 120, 200)).save(buf, "PNG")
    r = await client.post(
        "/api/v1/tools/convert/image",
        files={"file": ("foto.png", buf.getvalue(), "image/png")},
        data={"opts": json.dumps({"format": "jxl", "quality": 90, "max_side": 32})},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jxl" and r.content[:2] == b"\xff\x0a"
    r = await client.post(
        "/api/v1/tools/convert/image",
        files={"file": ("foto.jxl", r.content, "image/jxl")},
        data={"opts": json.dumps({"format": "png"})},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert Image.open(io.BytesIO(r.content)).size == (32, 24)
