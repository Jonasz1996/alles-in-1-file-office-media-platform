"""Plugin sync (docs/synchroniseren.md) tegen een echte Syncthing: koppelen, een map delen,
bestanden in twee richtingen, wijzigen, verwijderen, hernoemen en een conflict. Wordt
overgeslagen zonder syncthing (apt install syncthing; of SYNCTHING_BIN=/pad/naar/syncthing voor
een andere versie)."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.db import get_engine
from app.main import app
from app.plugins import catalog, runtime
from app.storage import BlobStore
from app.sync import ident
from app.sync.engine import Engine
from app.sync.fs import Fs
from tests.syncthing_helper import BINARY, Syncthing, free_port, until

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not BINARY, reason="syncthing is niet geïnstalleerd"),
]
API = "/api/v1/sync"


@pytest.fixture
async def platform(settings, client, admin):
    port = free_port()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        await plugins.store(
            session, "sync", installed=True, enabled=True,
            options={"port": port, "local_discovery": False, "device_name": "Testplatform"},
        )  # fmt: skip
    rt = runtime.Runtime(app, settings)
    rt._mount(catalog.by_id()["sync"])
    engine = Engine(settings, ident.load(settings))
    task = asyncio.create_task(engine.run())
    headers = admin[0]
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    try:
        yield SimpleNamespace(port=port, engine=engine, headers=headers, me=me)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        rt._unmount("sync")


async def tree(settings, user_id: str, root: str) -> dict[str, tuple[bool, bytes | None, str]]:
    """pad → (map?, inhoud, node-id) van de map in het platform."""
    fs = Fs(settings, uuid.UUID(user_id))
    items = await fs.tree(uuid.UUID(root))
    blobs = BlobStore(settings.blob_dir)
    paths = {uuid.UUID(root): ""}
    out = {}
    for it in items:
        if str(it.id) == root:
            continue
        base = paths.get(it.parent_id)
        if base is None:
            continue
        path = f"{base}/{it.name}" if base else it.name
        paths[it.id] = path
        data = None
        if not it.is_dir:
            data = blobs.path(it.blob).read_bytes() if it.blob and it.size else b""
        out[path] = (it.is_dir, data, str(it.id))
    return out


def local(root: Path) -> dict[str, bytes | None]:
    out = {}
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".stfolder") or ".syncthing." in rel or rel.startswith(".stversions"):
            continue
        out[rel] = None if p.is_dir() else p.read_bytes()
    return out


async def upload(client, headers, folder: str, name: str, data: bytes) -> dict:
    r = await client.put(f"/api/v1/files/{folder}/upload", headers=headers,
                         params={"name": name, "conflict": "replace"}, content=data)  # fmt: skip
    assert r.status_code == 201, r.text
    return r.json()


async def test_syncthing_twee_richtingen(platform, client, settings, tmp_path):
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        ov = (await client.get(API, headers=h)).json()
        pid = ov["device_id"]
        assert ov["running"] is False or ov["running"] is True
        r = await client.post(f"{API}/devices", headers=h, json={
            "device_id": st.id, "name": "laptop", "addresses": [f"tcp://127.0.0.1:{st.port}"],
        })  # fmt: skip
        assert r.status_code == 201, r.text
        await st.add_device(pid, f"tcp://127.0.0.1:{platform.port}")
        r = await client.post(
            f"{API}/folders",
            headers=h,
            json={"label": "Gedeeld", "devices": [st.id], "rescan_s": 10},
        )
        assert r.status_code == 201, r.text
        fid = r.json()["folder_id"]

        async def connected() -> bool:
            c = (await st.connections()).get(pid) or {}
            return bool(c.get("connected"))

        await until(connected, 30, what="verbonden")
        # Syncthing ziet de map die het platform aanbiedt
        await until(lambda: _offered(st, fid), 30, what="map aangeboden")

        data_dir = tmp_path / "stdata"
        data_dir.mkdir()
        (data_dir / "a.txt").write_text("hallo van syncthing")
        (data_dir / "sub").mkdir()
        big = os.urandom(3 * 1024 * 1024 + 123)
        (data_dir / "sub" / "groot.bin").write_bytes(big)
        await st.add_folder(fid, data_dir, [pid])

        ov = (await client.get(API, headers=h)).json()
        root = ov["folders"][0]["node_id"]
        await upload(client, h, root, "c.txt", b"van het platform")
        user_id = platform.me["id"]

        async def platform_has(path: str, data: bytes) -> bool:
            t = await tree(settings, user_id, root)
            return path in t and t[path][1] == data

        await until(lambda: platform_has("a.txt", b"hallo van syncthing"), 60, what="a.txt")
        await until(lambda: platform_has("sub/groot.bin", big), 60, what="groot.bin")
        await until(lambda: (data_dir / "c.txt").exists()
                    and (data_dir / "c.txt").read_bytes() == b"van het platform",
                    60, what="c.txt bij syncthing")  # fmt: skip

        async def in_sync() -> bool:
            done = (await st.completion(fid, pid)).get("completion")
            status = await st.status(fid)
            return done == 100 and status.get("needTotalItems") == 0

        await until(in_sync, 60, what="syncthing klaar")

        # Wijzigen bij Syncthing: de oude inhoud blijft als versie in het platform
        (data_dir / "a.txt").write_text("gewijzigd")
        await st.scan(fid)
        await until(lambda: platform_has("a.txt", b"gewijzigd"), 60, what="a.txt gewijzigd")
        node = (await tree(settings, user_id, root))["a.txt"][2]
        versions = (await client.get(f"/api/v1/files/{node}/versions", headers=h)).json()
        assert len(versions) >= 1

        # Wijzigen in het platform
        await upload(client, h, root, "c.txt", b"nieuw van het platform")
        await until(lambda: (data_dir / "c.txt").read_bytes() == b"nieuw van het platform",
                    60, what="c.txt gewijzigd bij syncthing")  # fmt: skip

        # Hernoemen in het platform: bij Syncthing ook (zonder opnieuw te versturen)
        groot = (await tree(settings, user_id, root))["sub/groot.bin"][2]
        r = await client.patch(f"/api/v1/files/{groot}", headers=h, json={"name": "groot2.bin"})
        assert r.status_code == 200, r.text
        sub = data_dir / "sub"
        await until(lambda: (sub / "groot2.bin").exists() and not (sub / "groot.bin").exists(),
                    60, what="hernoemd")  # fmt: skip
        assert (data_dir / "sub" / "groot2.bin").read_bytes() == big

        # Verwijderen in het platform (naar de prullenbak): bij Syncthing weg
        c_node = (await tree(settings, user_id, root))["c.txt"][2]
        r = await client.delete(f"/api/v1/files/{c_node}", headers=h)
        assert r.status_code == 204, r.text
        await until(lambda: not (data_dir / "c.txt").exists(), 60, what="c.txt weg")

        # Verwijderen bij Syncthing: in het platform naar de prullenbak
        (data_dir / "sub" / "groot2.bin").unlink()
        await st.scan(fid)

        async def gone() -> bool:
            return "sub/groot2.bin" not in await tree(settings, user_id, root)

        await until(gone, 60, what="groot2.bin weg in het platform")

        # Een conflict: beide kanten wijzigen a.txt terwijl ze niet verbonden zijn
        await st.pause_device(pid, True)
        await until(lambda: _not_connected(st, pid), 30, what="gepauzeerd")
        (data_dir / "a.txt").write_text("versie van syncthing")
        await st.scan(fid)
        await asyncio.sleep(1.5)
        await upload(client, h, root, "a.txt", b"versie van het platform, later")
        await asyncio.sleep(2)
        await st.pause_device(pid, False)

        async def conflict_settled() -> bool:
            t = await tree(settings, user_id, root)
            mine = {k for k in t if k.startswith("a.sync-conflict-")}
            theirs = {k for k in local(data_dir) if k.startswith("a.sync-conflict-")}
            return (
                bool(mine)
                and mine == theirs
                and (t["a.txt"][1] == (data_dir / "a.txt").read_bytes())
            )

        await until(conflict_settled, 90, what="conflict aan beide kanten")
        t = await tree(settings, user_id, root)
        # De nieuwste wijziging (het platform) wint; die van Syncthing staat in de kopie
        assert t["a.txt"][1] == b"versie van het platform, later"
        copy = next(k for k in t if k.startswith("a.sync-conflict-"))
        assert t[copy][1] == b"versie van syncthing"

        # De kopie staat in Bestanden net voordat ze in de index staat (twee transacties): de
        # lijst met conflicten volgt een tel later
        async def conflicts_listed() -> bool:
            conflicts = (await client.get(f"{API}/conflicts", headers=h)).json()
            return [c["name"] for c in conflicts] == [copy]

        await until(conflicts_listed, 30, what="conflict in de lijst")

        async def overview_done() -> dict | None:
            ov = (await client.get(API, headers=h)).json()
            dev = ov["devices"][0]
            status = ov["folders"][0]["status"] or {}
            if (
                ov["running"]
                and dev["connection"]
                and dev["completion"].get(fid) == 100
                and status["summary"]["need"]["items"] == 0
            ):
                return ov
            print("overzicht", dev["completion"], status.get("summary"), status.get("errors"))
            return None

        ov = await until(overview_done, 30, step=1, what="overzicht bij")
        changes = (await client.get(f"{API}/folders/{ov['folders'][0]['id']}/changes",
                                    headers=h)).json()  # fmt: skip
        assert changes and {"name", "by", "deleted"} <= set(changes[0])
    except BaseException:
        print(st.log()[-6000:])
        raise
    finally:
        await st.stop()


async def _offered(st: Syncthing, folder_id: str) -> bool:
    pending = await st.pending_folders()
    return folder_id in pending


async def _not_connected(st: Syncthing, device_id: str) -> bool:
    c = (await st.connections()).get(device_id) or {}
    return not c.get("connected")
