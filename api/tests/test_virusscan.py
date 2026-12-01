"""Plugin virusscan (docs/virusscan.md): scannen via een nep-clamd, quarantaine en meldingen."""

from __future__ import annotations

import asyncio
import struct

import pytest
from sqlalchemy import select

from app import plugins, virusscan
from app.main import app
from app.models import Node, Notification, User
from app.plugins import catalog, runtime
from app.storage import BlobStore
from tests.factories import create_file, create_user, maker

pytestmark = pytest.mark.anyio

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@pytest.fixture(autouse=True)
def _cache():
    plugins.reset_cache()
    yield
    plugins.reset_cache()


@pytest.fixture
async def clamd():
    """Een nep-clamd: INSTREAM met EICAR erin = FOUND, anders OK; PING = PONG."""
    seen: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        cmd = (await reader.readuntil(b"\0")).rstrip(b"\0")
        if cmd == b"zPING":
            writer.write(b"PONG\0")
        else:
            data = b""
            while True:
                (n,) = struct.unpack("!L", await reader.readexactly(4))
                if not n:
                    break
                data += await reader.readexactly(n)
            seen.append(data)
            found = b"EICAR-STANDARD" in data
            writer.write(b"stream: Eicar-Test-Signature FOUND\0" if found else b"stream: OK\0")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield port, seen
    server.close()


async def _set(settings, **options) -> None:
    async with maker(settings)() as s:
        await plugins.store(s, "virusscan", installed=True, enabled=True, options=options)


async def test_standaard_uit_en_manifest():
    p = catalog.by_id()["virusscan"]
    assert p.off_by_default and not p.default_on
    assert "1 GB" in p.description
    assert plugins.is_on(plugins.effective({}), "virusscan") is False


async def test_uit_geen_route(client, admin):
    headers, _ = admin
    r = await client.get("/api/v1/admin/virusscan", headers=headers)
    assert r.status_code == 404


async def test_scan_quarantaine_en_melding(client, admin, settings, clamd):
    port, seen = clamd
    await _set(settings, host="127.0.0.1", port=port, existing=True)
    blobs = BlobStore(settings.blob_dir)
    async with maker(settings)() as s:
        eva = await create_user(s, "eva@example.nl", display_name="Eva")
        bad = await create_file(s, eva, name="virus.com", data=EICAR, blobs=blobs)
        good = await create_file(s, eva, name="ok.txt", data=b"gewoon tekst", blobs=blobs)
        await s.commit()
        bad_id, good_id, eva_id = bad.id, good.id, eva.id

    assert await virusscan.run_once(settings) == 2
    assert len(seen) == 2
    async with maker(settings)() as s:
        assert (await s.get(Node, bad_id)).deleted_at is not None
        assert (await s.get(Node, good_id)).deleted_at is None
        rows = (await s.scalars(select(Notification).where(Notification.kind == "virus"))).all()
        admin_id = (await s.scalars(select(User.id).where(User.role == "admin"))).first()
        assert {n.user_id for n in rows} == {eva_id, admin_id}
        assert rows[0].params["virus"] == "Eicar-Test-Signature"
        st = await virusscan.status(s)
    assert st["scanned"] == 2 and st["infected"] == 1 and st["clamd"] == "ok"
    assert st["found"][0]["files"][0]["name"] == "virus.com"

    # Een tweede ronde scant niets opnieuw
    assert await virusscan.run_once(settings) == 0
    assert len(seen) == 2

    # De route, als de plugin aan staat
    r = runtime.Runtime(app, settings)
    r._mount(catalog.by_id()["virusscan"])
    try:
        headers, _ = admin
        got = await client.get("/api/v1/admin/virusscan", headers=headers)
        assert got.status_code == 200 and got.json()["infected"] == 1
    finally:
        r._unmount("virusscan")


async def test_clamd_weg_cursor_blijft(settings, clamd):
    port, seen = clamd
    await _set(settings, host="127.0.0.1", port=1, existing=True)
    async with maker(settings)() as s:
        eva = await create_user(s, "eva@example.nl", display_name="Eva")
        await create_file(s, eva, name="a.txt", data=b"a", blobs=BlobStore(settings.blob_dir))
        await s.commit()
    assert await virusscan.run_once(settings) == 0
    async with maker(settings)() as s:
        assert (await virusscan.status(s))["clamd"] == "onbereikbaar"
    # clamd is terug: dezelfde inhoud wordt alsnog gescand
    await _set(settings, host="127.0.0.1", port=port, existing=True)
    assert await virusscan.run_once(settings) == 1
    assert seen == [b"a"]


async def test_te_groot_en_alleen_nieuw(settings, clamd):
    port, seen = clamd
    blobs = BlobStore(settings.blob_dir)
    async with maker(settings)() as s:
        eva = await create_user(s, "eva@example.nl", display_name="Eva")
        await create_file(s, eva, name="oud.txt", data=b"oud", blobs=blobs)
        await s.commit()
    # Zonder "bestaande": de cursor begint bij nu, het oude bestand blijft ongemoeid
    await _set(settings, host="127.0.0.1", port=port, max_mb=1)
    assert await virusscan.run_once(settings) == 0
    async with maker(settings)() as s:
        eva = (await s.scalars(select(User).where(User.email == "eva@example.nl"))).first()
        await create_file(s, eva, name="groot.bin", data=b"x" * (2 << 20), blobs=blobs)
        await s.commit()
    assert await virusscan.run_once(settings) == 1
    assert seen == []
    async with maker(settings)() as s:
        assert (await virusscan.status(s))["too_big"] == 1


async def test_status_per_bestand_en_scannen_op_aanvraag(client, admin, settings, clamd):
    """Rechtsklik, Virusscan: de uitslag per bestand (ook van de ronde), nu scannen, en een map
    als lijst van bestanden (één per inhoud) die de web-app een voor een scant."""
    from tests.test_files import mkdir, new_user, put, root

    port, _seen = clamd
    await _set(settings, host="127.0.0.1", port=port, quarantine=True)
    jonas, _ = admin
    eva = await new_user(client, jonas, "eva@example.nl")
    home = (await root(client, eva))["folder"]["id"]
    folder = await mkdir(client, eva, home, "Downloads")
    ok = (await put(client, eva, folder, "ok.txt", b"gewoon")).json()
    (await put(client, eva, folder, "kopie.txt", b"gewoon")).json()
    bad = (await put(client, eva, folder, "virus.com", EICAR)).json()

    r = runtime.Runtime(app, settings)
    r._mount(catalog.by_id()["virusscan"])
    try:
        got = await client.get(f"/api/v1/virusscan/files/{ok['id']}", headers=eva)
        assert got.json() == {"status": "niet_gescand", "signature": None, "scanned_at": None}
        got = await client.post(f"/api/v1/virusscan/files/{ok['id']}", headers=eva)
        assert got.status_code == 200 and got.json()["status"] == "schoon"
        assert got.json()["scanned_at"]
        # De map: één per inhoud (de kopie heeft dezelfde inhoud)
        lijst = (await client.get(f"/api/v1/virusscan/folders/{folder}", headers=eva)).json()
        assert sorted(f["name"] for f in lijst["files"]) == ["ok.txt", "virus.com"]
        assert lijst["more"] is False
        got = await client.post(f"/api/v1/virusscan/files/{bad['id']}", headers=eva)
        assert got.json()["status"] == "besmet"
        assert got.json()["signature"] == "Eicar-Test-Signature"
        # Quarantaine: in de prullenbak
        async with maker(settings)() as s:
            import uuid

            assert (await s.get(Node, uuid.UUID(bad["id"]))).deleted_at is not None
        # Een ander ziet het niet
        dirk = await new_user(client, jonas, "dirk@example.nl")
        nee = await client.get(f"/api/v1/virusscan/files/{ok['id']}", headers=dirk)
        assert nee.status_code == 404
        # clamd weg: 503
        await _set(settings, host="127.0.0.1", port=1)
        plugins.reset_cache()
        weg = await client.post(f"/api/v1/virusscan/files/{ok['id']}", headers=eva)
        assert weg.status_code == 503
        assert weg.json()["detail"]["code"] == "virusscan_unreachable"
        # Met de oorzaak: adres en poort
        assert "127.0.0.1:1" in weg.json()["detail"]["message"]
    finally:
        r._unmount("virusscan")
    # Uit: geen route
    assert (await client.get(f"/api/v1/virusscan/files/{ok['id']}", headers=eva)).status_code == 404
