"""Archieven op /tools: uitpakken (veilig) en inpakken als bestand in Bestanden."""

from __future__ import annotations

import io
import tarfile
import zipfile

import pytest

from app.routers import archive_tools
from app.routers.archive_tools import Fail, safe_parts, unpack

pytestmark = pytest.mark.anyio


def a_zip(items: dict[str, bytes], **kw) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in items.items():
            zf.writestr(name, data, **kw)
    return buf.getvalue()


def test_veilige_namen():
    assert safe_parts("map/sub/a.txt") == ("map", "sub", "a.txt")
    assert safe_parts("./map//a.txt") == ("map", "a.txt")
    assert safe_parts("map\\win.txt") == ("map", "win.txt")
    assert safe_parts("../../etc/passwd") is None
    assert safe_parts("map/../x") is None
    assert safe_parts("/abs/a.txt") == ("abs", "a.txt")
    assert safe_parts("") is None
    assert safe_parts("a\x01b.txt") == ("ab.txt",)


def test_uitpakken_zip_en_tar(tmp_path):
    src = tmp_path / "a.zip"
    src.write_bytes(a_zip({"map/a.txt": b"aaa", "../weg.txt": b"x", "b.txt": b"bb"}))
    out = tmp_path / "out"
    out.mkdir()
    found = unpack(src, out, 10_000)
    assert [m.parts for m in found] == [("map", "a.txt"), ("b.txt",)]
    assert found[0].tmp.read_bytes() == b"aaa" and found[0].tmp.parent == out

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in (("d/c.txt", b"ccc"),):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("d/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tf.addfile(link)
    src = tmp_path / "a.tar.gz"
    src.write_bytes(buf.getvalue())
    out2 = tmp_path / "out2"
    out2.mkdir()
    found = unpack(src, out2, 10_000)
    assert [m.parts for m in found] == [("d", "c.txt")]  # de link valt weg


def test_grenzen(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    src = tmp_path / "bom.zip"
    src.write_bytes(a_zip({"nullen.bin": b"\0" * 1_000_000}))
    with pytest.raises(Fail) as e:
        unpack(src, out, 10_000)
    assert e.value.code == "archive_too_big"

    monkeypatch.setattr(archive_tools, "MAX_MEMBERS", 3)
    src.write_bytes(a_zip({f"{i}.txt": b"x" for i in range(5)}))
    with pytest.raises(Fail) as e:
        unpack(src, out, 10_000)
    assert e.value.code == "archive_too_many"

    src.write_bytes(b"geen archief")
    with pytest.raises(Fail) as e:
        unpack(src, out, 10_000)
    assert e.value.code == "archive_unreadable"


async def test_routes(client, admin):
    from tests.test_files import put, root

    jonas, _ = admin
    home = (await root(client, jonas))["folder"]["id"]
    data = a_zip({"Reis/dag 1.txt": b"strand", "Reis/dag 2.txt": b"bergen", "lees.txt": b"hoi"})
    node = (await put(client, jonas, home, "vakantie.zip", data)).json()

    r = await client.post("/api/v1/tools/archive/extract", json={"id": node["id"]}, headers=jonas)
    assert r.status_code == 201, r.text
    folder = r.json()
    assert folder["name"] == "vakantie" and folder["kind"] == "dir"
    kids = await client.get(f"/api/v1/files/{folder['id']}/children", headers=jonas)
    names = sorted(i["name"] for i in kids.json()["children"])
    assert names == ["Reis", "lees.txt"]

    # Nog eens: een nieuwe map ernaast
    r = await client.post("/api/v1/tools/archive/extract", json={"id": node["id"]}, headers=jonas)
    assert r.status_code == 201 and r.json()["name"] == "vakantie (1)"

    txt = (await put(client, jonas, home, "x.txt", b"geen zip")).json()
    r = await client.post("/api/v1/tools/archive/extract", json={"id": txt["id"]}, headers=jonas)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "archive_unreadable"

    # Inpakken: de map als zip en als tar.gz naast de map
    r = await client.post("/api/v1/tools/archive/pack", json={"ids": [folder["id"]]}, headers=jonas)
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "vakantie (1).zip"  # vakantie.zip staat er al
    packed = await client.get(f"/api/v1/files/{r.json()['id']}/content", headers=jonas)
    with zipfile.ZipFile(io.BytesIO(packed.content)) as zf:
        assert sorted(zf.namelist()) == [
            "vakantie/",
            "vakantie/Reis/",
            "vakantie/Reis/dag 1.txt",
            "vakantie/Reis/dag 2.txt",
            "vakantie/lees.txt",
        ]
        assert zf.read("vakantie/Reis/dag 1.txt") == b"strand"

    r = await client.post(
        "/api/v1/tools/archive/pack",
        json={"ids": [folder["id"], txt["id"]], "name": "alles", "format": "tar.gz"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "alles.tar.gz"


async def test_volle_schijf(client, admin, monkeypatch):
    """Is de schijf van de server bijna vol, dan stopt uitpakken en inpakken netjes (413)."""
    from tests.test_files import put, root

    jonas, _ = admin
    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "groot.zip", a_zip({"a.bin": b"x" * 5000}))).json()
    monkeypatch.setattr(archive_tools, "free_space", lambda _path: 2000)
    r = await client.post("/api/v1/tools/archive/extract", json={"id": node["id"]}, headers=jonas)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "archive_too_big"
    monkeypatch.setattr(archive_tools, "free_space", lambda _path: 20)  # minder dan de zip
    r = await client.post("/api/v1/tools/archive/pack", json={"ids": [node["id"]]}, headers=jonas)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "archive_too_big"
    kids = await client.get(f"/api/v1/files/{home}/children", headers=jonas)
    assert [i["name"] for i in kids.json()["children"]] == ["groot.zip"]  # geen halve map
