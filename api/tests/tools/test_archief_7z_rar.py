"""Archieven: 7z en rar uitpakken (libarchive via ctypes), inpakken als 7z en tar, en
"Uitpakken naar..." een gekozen map.

De rar-voorbeelden komen uit de testbestanden van rarfile 4.2 (test/files, ISC-licentie,
Copyright (c) 2005-2024 Marko Kreen): rar5-subdirs, rar3-comment-psw en rar3-symlink-unix.
"""

from __future__ import annotations

import base64
import io
import tarfile
import zipfile

import pytest

from app import libarchive
from app.routers.archive_tools import Fail, unpack

# Geen skip zonder libarchive: het image (api/Dockerfile) en de CI hebben het altijd
pytestmark = pytest.mark.anyio

RAR5_SUBDIRS = base64.b64decode(
    "UmFyIRoHAQDz4YLrCwEFBwAGAQGAgIAAWyrxsjACAwuGAASGAKSDAsekBMmAAAESc3ViL2RpcjIvZmlsZTIudHh0"
    "CgMTCNwVX4XkBhNmaWxlMgokNHkgOAIDC4gABIgApIMCfSS3cYAAARpzdWIvd2l0aCBzcGFjZS9sb25nIGZuLnR4"
    "dAoDEyncFV9mv8sdbG9uZyBmbgoOjzxzOAIDC4UABIUApIMCwYnsL4AAARpzdWIvw7zItcSpw7bhuIvDqC9maWxl"
    "LnR4dAoDE0TdFV+dEHMIZmlsZQqvrxG4MAIDC4YABIYApIMCBPcp4oAAARJzdWIvZGlyMS9maWxlMS50eHQKAxP9"
    "2xVfHJEnNGZpbGUxCtVl6Z4kAgMLAAUA7YMBAAAAAIAAAQhzdWIvZGlyMgoDEwjcFV/ICfsT1nxQqSoCAwsABQDt"
    "gwEAAAAAgAABDnN1Yi93aXRoIHNwYWNlCgMTKdwVX1vbgh6UOOweJQIDCwAFAO2DAQAAAACAAAEJc3ViL2VtcHR5"
    "CgMT5dsVX/bv4ArIG6fPLQIDCwAFAO2DAQAAAACAAAERc3ViL8O8yLXEqcO24biLw6gKAxNE3RVfmSwqCYEdQEkk"
    "AgMLAAUA7YMBAAAAAIAAAQhzdWIvZGlyMQoDE/3bFV8Nrd40msCgER8CAwsABQDtgwEAAAAAgAABA3N1YgoDEzLd"
    "FV+8OWMOHXdWUQMFBAA="
)
RAR3_WACHTWOORD = base64.b64decode(
    "UmFyIRoHAM+QcwAADQAAAAAAAADSmXoAgCMAFgAAAAsAAAADvFDsdQAAAAAdMwMAAAAAAENNVAwAi+zL9lbBSCmP"
    "AOW/5v/w0Gtqdnpt1nQklDMAEAAAAAAAAAADAAAAAGxQYj0dMwkApIEAAGZpbGUxLnR4dLMOLwEQH2W9AMDh8N4n"
    "MZ14bG1Nam0XgBynQZl6EIAjABYAAAALAAAAA0g/bxAAAAAAHTMDAAAAAIBDTVQMAIvsy/Y2kFYseA8mb83/7NSL"
    "l8K9FLx0JJQzABAAAAAAAAAAAwAAAABsUGI9HTMJAKSBAABmaWxlMi50eHSzDi8BEB9lvQDA4fDeJzGdeGxtTWpt"
    "F4Acp3ygehCAIwAWAAAACwAAAAOmkNoCAAAAAB0zAwAAAACAQ01UEBDL7Inkc0FIsM/ZJxfi/uuBj1cq9MQ9ewBA"
    "BwA="
)
RAR3_LINKS = base64.b64decode(
    "UmFyIRoHAM+QcwAADQAAAAAAAAAmGHTAkC4ACAAAAAgAAAADCXk4i725+lAUMAkA/6EAAGRhdGFfbGluawCwgyQT"
    "ZGF0YS50eHTWnHTAkC0ABQAAAAUAAAADgsXB5rC5+lAdMAgAtIEAAGRhdGEudHh0APC4t1ZkYXRhClRjdMCQMAAM"
    "AAAADAAAAAMFdrbPBLz6UBQwCwD/oQAAcmFuZG9tX2xpbmsAsH7OiC4uL3JhbmRvbTEyM8Q9ewBABwA="
)


def a_7z(tmp_path, items: dict[str, bytes]):
    """Een 7z gemaakt met onze eigen schrijver (libarchive.write_7z)."""
    src = []
    for i, (name, data) in enumerate(items.items()):
        f = tmp_path / f"bron{i}"
        f.write_bytes(data)
        src.append(libarchive.WriteItem(name, False, f, 1_700_000_000))
    target = tmp_path / "a.7z"
    libarchive.write_7z(target, src)
    return target


def names(found) -> list[tuple[str, ...]]:
    return sorted(m.parts for m in found if not m.is_dir)


def test_rar5_met_mappen_en_unicode(tmp_path):
    src = tmp_path / "a.rar"
    src.write_bytes(RAR5_SUBDIRS)
    out = tmp_path / "out"
    out.mkdir()
    found = unpack(src, out, 10_000)
    assert names(found) == [
        ("sub", "dir1", "file1.txt"),
        ("sub", "dir2", "file2.txt"),
        ("sub", "with space", "long fn.txt"),
        ("sub", "üȵĩöḋè", "file.txt"),
    ]
    assert ("sub", "empty") in [m.parts for m in found if m.is_dir]  # een lege map blijft
    first = next(m for m in found if m.parts == ("sub", "dir1", "file1.txt"))
    assert first.tmp.read_bytes() == b"file1\n" and first.tmp.parent == out
    assert first.mtime is not None and first.mtime.year == 2020


def test_rar_links_vallen_weg_en_wachtwoord_is_onleesbaar(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    src = tmp_path / "links.rar"
    src.write_bytes(RAR3_LINKS)
    assert names(unpack(src, out, 10_000)) == [("data.txt",)]

    src = tmp_path / "geheim.rar"
    src.write_bytes(RAR3_WACHTWOORD)
    with pytest.raises(Fail) as e:
        unpack(src, out, 10_000)
    assert e.value.code == "archive_unreadable"

    src.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\xff" * 200)  # kapot na de kop
    with pytest.raises(Fail) as e:
        unpack(src, out, 10_000)
    assert e.value.code == "archive_unreadable"


def test_7z_heen_en_terug_met_grenzen(tmp_path):
    src = a_7z(tmp_path, {"map/a.txt": b"aaa", "../weg.txt": b"x", "b.txt": "één".encode()})
    out = tmp_path / "out"
    out.mkdir()
    found = unpack(src, out, 10_000)
    assert names(found) == [("b.txt",), ("map", "a.txt")]
    assert next(m for m in found if m.parts == ("b.txt",)).tmp.read_bytes() == "één".encode()

    bom = a_7z(tmp_path, {"nullen.bin": b"\0" * 1_000_000})  # klein ingepakt, groot uitgepakt
    assert bom.stat().st_size < 10_000
    with pytest.raises(Fail) as e:
        unpack(bom, out, 10_000)
    assert e.value.code == "archive_too_big"


# Een tar met d/c.txt ("ccc"), met zstd ingepakt (gemaakt met het pakket zstandard)
TAR_ZST = base64.b64decode(
    "KLUv/WAAJx0CAOICChDA6wCV1hP+Swlhujd9v/kpRcTaVSgXq0GPyd13J+ajxf2Pmy0DihQJIFC3DvmFJ3OoAzjxJfwhOGBQAMtJxQE="
)


def test_tar_zst(tmp_path):
    src = tmp_path / "a.tar.zst"
    src.write_bytes(TAR_ZST)
    out = tmp_path / "out"
    out.mkdir()
    found = unpack(src, out, 10_000)
    assert names(found) == [("d", "c.txt")]
    assert found[0].tmp.read_bytes() == b"ccc"


async def test_routes_uitpakken_naar_en_inpakken(client, admin):
    from tests.test_files import put, root

    jonas, _ = admin
    home = (await root(client, jonas))["folder"]["id"]
    doel = (
        await client.post(f"/api/v1/files/{home}/folders", json={"name": "Doel"}, headers=jonas)
    ).json()["id"]
    rar = (await put(client, jonas, home, "oud.rar", RAR5_SUBDIRS)).json()

    # Naast het archief: een map "oud" met "sub" erin
    r = await client.post("/api/v1/tools/archive/extract", json={"id": rar["id"]}, headers=jonas)
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "oud"

    # Naar een gekozen map: één map bovenaan ("sub") komt er rechtstreeks in
    body = {"id": rar["id"], "folder_id": doel}
    r = await client.post("/api/v1/tools/archive/extract", json=body, headers=jonas)
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "sub" and r.json()["parent_id"] == doel
    r = await client.post("/api/v1/tools/archive/extract", json=body, headers=jonas)
    assert r.json()["name"] == "sub (1)"  # nog eens: ernaast, niets overschreven

    # Losse bestanden bovenaan: toch een map met de naam van het archief
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", b"a")
        zf.writestr("b.txt", b"b")
    z = (await put(client, jonas, home, "los.zip", buf.getvalue())).json()
    r = await client.post(
        "/api/v1/tools/archive/extract", json={"id": z["id"], "folder_id": doel}, headers=jonas
    )
    assert r.status_code == 201 and r.json()["name"] == "los"
    kids = await client.get(f"/api/v1/files/{doel}/children", headers=jonas)
    assert sorted(i["name"] for i in kids.json()["children"]) == ["los", "sub", "sub (1)"]

    # Eén bestand bovenaan: dat bestand komt rechtstreeks in de map
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("alleen.txt", b"x")
    z1 = (await put(client, jonas, home, "een.zip", buf.getvalue())).json()
    r = await client.post(
        "/api/v1/tools/archive/extract", json={"id": z1["id"], "folder_id": doel}, headers=jonas
    )
    assert r.json()["name"] == "alleen.txt" and r.json()["kind"] == "file"

    # Een map die er niet is, of een bestand als doel
    import uuid

    r = await client.post(
        "/api/v1/tools/archive/extract",
        json={"id": z["id"], "folder_id": str(uuid.uuid4())},
        headers=jonas,
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "folder_not_found"

    # Inpakken als 7z en als tar, en dat weer uitpakken
    r = await client.post(
        "/api/v1/tools/archive/pack",
        json={"ids": [doel], "name": "doel.7z", "format": "7z"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "doel.7z"
    body = {"id": r.json()["id"]}
    r = await client.post("/api/v1/tools/archive/extract", json=body, headers=jonas)
    assert r.status_code == 201, r.text
    uit = r.json()["id"]
    kids = await client.get(f"/api/v1/files/{uit}/children", headers=jonas)
    assert [i["name"] for i in kids.json()["children"]] == ["Doel"]

    r = await client.post(
        "/api/v1/tools/archive/pack", json={"ids": [z1["id"]], "format": "tar"}, headers=jonas
    )
    assert r.status_code == 201 and r.json()["name"] == "een.tar"
    packed = await client.get(f"/api/v1/files/{r.json()['id']}/content", headers=jonas)
    with tarfile.open(fileobj=io.BytesIO(packed.content)) as tf:
        assert tf.getnames() == ["een.zip"]
