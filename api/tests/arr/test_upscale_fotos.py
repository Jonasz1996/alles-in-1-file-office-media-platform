"""AI-upscaling van foto's en video's voor iedereen (Jonas, 1-12): /api/v1/upscale, de foto in het
formaat van het origineel met zijn EXIF, de presets en de grens per gebruiker (migratie 0038)."""

from __future__ import annotations

import io
import uuid

import pytest
from PIL import Image

from app.models import ArrUpscale, Node
from app.routers import arr_upscale
from tests.arr.test_subs import maker
from tests.arr.test_upscale import open_window  # noqa: F401
from tests.test_files import mkdir, new_user, put, root

pytestmark = pytest.mark.anyio
USER = "/api/v1/upscale"


def a_jpeg(w: int = 40, h: int = 30) -> bytes:
    img = Image.new("RGB", (w, h), (200, 80, 40))
    exif = Image.Exif()
    exif[0x010F] = "Merk"  # Make
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def a_png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


async def worker_on(client, headers) -> dict:
    token = (await client.post("/api/v1/admin/arr/upscale/token", headers=headers)).json()["token"]
    body = {"enabled": True, "start": 20, "end": 35, "vram_mb": 4096}
    assert (await client.put("/api/v1/admin/arr/upscale", json=body, headers=headers)).is_success
    return {"Authorization": f"Bearer {token}"}


def test_namen_en_soort():
    assert arr_upscale.result_name("Vakantie.JPG", "image", 4) == "Vakantie - AI 4x.JPG"
    assert arr_upscale.result_name("scan.tiff", "image", 2) == "scan - AI 2x.png"
    assert arr_upscale.result_name("logo.png", "image", 2) == "logo - AI 2x.png"
    assert arr_upscale.result_name("Film.mp4") == "Film - AI 4K.mkv"
    n = Node(name="a.webp", kind="file", mime="image/webp")
    assert arr_upscale.kind_of(n) == "image"
    assert arr_upscale.kind_of(Node(name="clip.MOV", kind="file")) == "video"
    assert arr_upscale.kind_of(Node(name="x", kind="file", mime="video/mp4")) == "video"
    assert arr_upscale.kind_of(Node(name="foto.heic", kind="file", mime="image/heic")) is None
    assert arr_upscale.kind_of(Node(name="tekst.txt", kind="file")) is None


async def test_foto_van_een_gebruiker(client, admin, settings, open_window):  # noqa: F811
    headers, _ = admin
    w = await worker_on(client, headers)
    eva = await new_user(client, headers, "eva@example.org")
    home = (await root(client, eva))["folder"]["id"]
    map_ = await mkdir(client, eva, home, "Vakantie")
    foto = (await put(client, eva, map_, "strand.jpg", a_jpeg())).json()

    assert (await client.get(f"{USER}/status", headers=eva)).json() == {
        "enabled": True,
        "start": 20,
        "end": 35,
    }
    r = await client.post(USER, json={"node_id": foto["id"], "scale": 4}, headers=eva)
    assert r.status_code == 201, r.text
    job = r.json()
    assert (job["kind"], job["preset"], job["scale"]) == ("image", "natuurlijk", 4)
    assert (await client.post(USER, json={"node_id": foto["id"]}, headers=eva)).status_code == 409

    # Een ander ziet en annuleert hem niet
    bram = await new_user(client, headers, "bram@example.org")
    assert (await client.get(USER, headers=bram)).json() == []
    assert (await client.delete(f"{USER}/{job['id']}", headers=bram)).status_code == 404
    # ... en mag andermans foto niet in de rij zetten
    r = await client.post(USER, json={"node_id": foto["id"]}, headers=bram)
    assert r.status_code == 404

    claim = (await client.post("/api/v1/upscaler/claim", headers=w)).json()
    assert (claim["kind"], claim["preset"], claim["scale"]) == ("image", "natuurlijk", 4)
    r = await client.put(
        f"/api/v1/upscaler/jobs/{job['id']}/result", content=a_png(160, 120), headers=w
    )
    assert r.status_code == 204, r.text

    [row] = (await client.get(USER, headers=eva)).json()
    assert row["state"] == "done"
    async with maker(settings)() as session:
        result = await session.get(Node, uuid.UUID(row["result_node_id"]))
        assert result.name == "strand - AI 4x.jpg" and str(result.parent_id) == map_
    data = (await client.get(f"/api/v1/files/{row['result_node_id']}/content", headers=eva)).content
    with Image.open(io.BytesIO(data)) as img:
        assert img.format == "JPEG" and img.size == (160, 120)
        assert img.getexif()[0x010F] == "Merk"  # de EXIF van het origineel
    [note] = (await client.get("/api/v1/notifications", headers=eva)).json()["items"]
    assert note["params"]["state"] == "done" and note["link"] == f"/map/{map_}"


async def test_video_presets_en_fouten(client, admin, settings, open_window):  # noqa: F811
    headers, _ = admin
    w = await worker_on(client, headers)
    eva = await new_user(client, headers, "eva@example.org")
    home = (await root(client, eva))["folder"]["id"]
    clip = (await put(client, eva, home, "clip.mp4", b"\0" * 1000)).json()
    txt = (await put(client, eva, home, "a.txt", b"hoi")).json()

    r = await client.post(USER, json={"node_id": clip["id"], "scale": 4}, headers=eva)
    assert r.status_code == 422 and r.json()["detail"]["params"]["field"] == "scale"
    r = await client.post(USER, json={"node_id": txt["id"]}, headers=eva)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "arr_upscale_kind"

    body = {"node_id": clip["id"], "preset": "natuurlijk"}
    job = (await client.post(USER, json=body, headers=eva)).json()
    assert (job["kind"], job["preset"]) == ("video", "natuurlijk")

    # Mislukt: de melding wijst naar de map, want Eva ziet /beheer niet
    assert (await client.post("/api/v1/upscaler/claim", headers=w)).status_code == 200
    r = await client.post(
        f"/api/v1/upscaler/jobs/{job['id']}/fail", json={"reason": "kapot"}, headers=w
    )
    assert r.status_code == 204
    [note] = (await client.get("/api/v1/notifications", headers=eva)).json()["items"]
    assert note["link"] == f"/map/{home}"

    # Uit: dan kan niemand iets in de rij zetten
    body = {"enabled": False, "start": 20, "end": 35, "vram_mb": 4096}
    await client.put("/api/v1/admin/arr/upscale", json=body, headers=headers)
    r = await client.post(USER, json={"node_id": clip["id"]}, headers=eva)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "arr_upscale_off"


async def test_grens_per_gebruiker(client, admin, settings, monkeypatch):
    headers, _ = admin
    await worker_on(client, headers)
    monkeypatch.setattr(arr_upscale, "MAX_PER_USER", 2)
    eva = await new_user(client, headers, "eva@example.org")
    home = (await root(client, eva))["folder"]["id"]
    ids = [(await put(client, eva, home, f"{i}.png", a_png(4, 4))).json()["id"] for i in range(3)]
    for i in ids[:2]:
        assert (await client.post(USER, json={"node_id": i}, headers=eva)).status_code == 201
    r = await client.post(USER, json={"node_id": ids[2]}, headers=eva)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "arr_upscale_full"
    # Een beheerder heeft geen grens
    r = await client.post("/api/v1/arr/upscale", json={"node_id": ids[2]}, headers=headers)
    assert r.status_code == 201
    async with maker(settings)() as session:
        from sqlalchemy import func, select

        assert await session.scalar(select(func.count()).select_from(ArrUpscale)) == 3
