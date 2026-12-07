"""Opslag per bestand (plugin blobinfo, app/blobinfo.py): de blobs van een bestand en een map,
met grootte, plek en kopieën; ref_count alleen voor beheerders; uit = geen route."""

from __future__ import annotations

import hashlib

import pytest

from app import plugins
from app.main import app
from app.plugins import catalog, runtime
from app.storage import BlobStore
from tests.factories import maker
from tests.test_files import mkdir, new_user, put, root
from tests.test_versions import replace

pytestmark = pytest.mark.anyio
API = "/api/v1/blobinfo"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
async def rt(settings):
    plugins.reset_cache()
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins
    plugins.reset_cache()


def test_manifest():
    p = catalog.by_id()["blobinfo"]
    assert p.builtin and p.default_on and not p.migrations and not p.tasks


async def test_bestand_map_en_kopieen(client, admin, settings, rt):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    folder = await mkdir(client, headers, top, "Map")
    a = (await put(client, headers, folder, "a.txt", b"een")).json()
    await replace(client, headers, folder, "a.txt", b"twee!")
    await put(client, headers, folder, "b.txt", b"twee!")  # dezelfde inhoud: één blob
    await put(client, headers, folder, "c.txt", b"ander")

    r = await client.get(f"{API}/{a['id']}", headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["kind"] == "file" and out["split"] is False and out["default_copies"] is None
    assert [(b["role"], b["sha256"], b["size"]) for b in out["blobs"]] == [
        ("current", sha(b"twee!"), 5),
        ("version", sha(b"een"), 3),
    ]
    cur = out["blobs"][0]
    assert cur["place"] == "blobs" and cur["copies"] is None and not cur["nas"]
    assert cur["refs"] == 2  # a.txt en b.txt; de beheerder ziet het
    assert out["totals"] == {"files": 2, "logical": 8, "unique": 8, "stored": None}

    m = (await client.get(f"{API}/{folder}", headers=headers)).json()
    assert m["kind"] == "dir" and not m["more"]
    assert {(b["sha256"], b["files"]) for b in m["blobs"]} == {
        (sha(b"twee!"), 2),
        (sha(b"ander"), 1),
    }
    assert (
        m["totals"]["files"] == 3 and m["totals"]["logical"] == 15 and m["totals"]["unique"] == 10
    )

    # Met PLATFORM_BLOB_SPLIT: blobs/ = de standaard, blobs-r2/ = 2 kopieën
    settings.blob_split, settings.blob_default_copies = True, 3
    try:
        store = BlobStore(settings.blob_dir)
        src = store.main_path(sha(b"ander"))
        dst = store.copies_path(sha(b"ander"), 2)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        m = (await client.get(f"{API}/{folder}", headers=headers)).json()
        by = {b["sha256"]: b for b in m["blobs"]}
        assert by[sha(b"ander")]["place"] == "blobs-r2" and by[sha(b"ander")]["copies"] == 2
        assert by[sha(b"twee!")]["copies"] == 3 and m["default_copies"] == 3
        assert m["totals"]["stored"] == 5 * 3 + 5 * 2
        f = (await client.get(f"{API}/{a['id']}", headers=headers)).json()
        assert f["blobs"][0]["target"] == 3
    finally:
        settings.blob_split = False

    # Een andere gebruiker: niet zichtbaar = 404; met eigen bestand geen refs
    bas = await new_user(client, headers, "bas@example.nl")
    assert (await client.get(f"{API}/{a['id']}", headers=bas)).status_code == 404
    btop = (await root(client, bas))["folder"]["id"]
    own = (await put(client, bas, btop, "x.txt", b"twee!")).json()
    mine = (await client.get(f"{API}/{own['id']}", headers=bas)).json()
    assert mine["blobs"][0]["refs"] is None


async def test_uit_geen_route(client, admin, settings, rt):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    async with maker(settings)() as s:
        await plugins.store(s, "blobinfo", installed=True, enabled=False)
    await rt.refresh()
    r = await client.get(f"{API}/{top}", headers=headers)
    assert r.status_code == 404
