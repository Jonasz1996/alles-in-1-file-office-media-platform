"""Overdracht via SFTP, FTP, SMB en NFS (app/overdracht_nas.py, 13-12): een eigen login per
overdracht, alleen die map, alleen lezen, en elke download telt mee voor het maximum en het log.
Plus de geavanceerde opties van NAS-shares (vervaldatum, alleen lezen, IP-adressen)."""

from __future__ import annotations

import ftplib
import io
import uuid
from datetime import UTC, datetime, timedelta

import anyio.to_thread
import asyncssh
import pytest

from app import overdracht_nas
from app.models import Node, Transfer
from app.nas import ftp, sftp, shares
from app.nas.vfs import VfsError
from tests.factories import maker
from tests.test_files import mkdir, root
from tests.test_nas_sftp import connect, free_port, rt  # noqa: F401
from tests.test_overdracht import API, upload

pytestmark = pytest.mark.anyio


async def send_with_nas(client, headers, max_downloads=2, **extra) -> dict:
    body = {"title": "Via NAS", "max_downloads": max_downloads, "delete_files": False, **extra}
    t = (await client.post(API, json=body, headers=headers)).json()
    await upload(client, headers, f"{API}/{t['id']}/tus", "a.txt", b"inhoud a")
    await upload(client, headers, f"{API}/{t['id']}/tus", "b.txt", b"inhoud b", path="sub")
    r = await client.post(f"{API}/{t['id']}/nas", headers=headers)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["nas"]["login"].startswith("o-") and len(out["nas"]["password"]) == 20
    return out


async def test_sftp_alleen_lezen_en_telt(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    t = await send_with_nas(client, headers)
    login, password = t["nas"]["login"], t["nas"]["password"]
    # Het wachtwoord zie je daarna niet meer
    again = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert again["nas"]["login"] == login and again["nas"]["password"] is None
    port = free_port()
    server = await sftp.start(settings, port, "127.0.0.1")
    try:
        with pytest.raises(asyncssh.PermissionDenied):
            async with connect(port, login, "fout"):
                pass
        async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
            names = sorted(n for n in await c.listdir("/") if n not in (".", ".."))
            assert names == ["a.txt", "sub"]
            async with c.open("/a.txt", "rb") as f:
                assert await f.read() == b"inhoud a"
            # Opnieuw hetzelfde bestand binnen 10 minuten: telt niet opnieuw
            async with c.open("/a.txt", "rb") as f:
                await f.read()
            async with c.open("/sub/b.txt", "rb") as f:
                assert await f.read() == b"inhoud b"
            with pytest.raises(asyncssh.SFTPError):
                await c.mkdir("/nieuw")
        detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
        assert detail["downloads"] == 2 and detail["state"] == "used_up"
        vias = [e["via"] for e in detail["log"] if e["event"] == "download"]
        assert vias == ["sftp", "sftp"]
        # Op: inloggen lukt niet meer
        with pytest.raises(asyncssh.PermissionDenied):
            async with connect(port, login, password):
                pass
    finally:
        server.close()
        overdracht_nas._seen.clear()


async def test_ftp_en_login_intrekken(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    t = await send_with_nas(client, headers, max_downloads=None)
    login, password = t["nas"]["login"], t["nas"]["password"]
    port, lo = free_port(), free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=False)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:

        def fetch() -> bytes:
            c = ftplib.FTP(timeout=10)
            c.connect("127.0.0.1", port)
            try:
                c.login(login, password)
                buf = io.BytesIO()
                c.retrbinary("RETR a.txt", buf.write)
                try:
                    c.mkd("nee")
                except ftplib.error_perm:
                    pass
                else:
                    raise AssertionError("schrijven had niet mogen lukken")
                return buf.getvalue()
            finally:
                c.close()

        assert await anyio.to_thread.run_sync(fetch) == b"inhoud a"
        detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
        assert [e["via"] for e in detail["log"] if e["event"] == "download"] == ["ftp"]
        # Intrekken: de login werkt niet meer
        assert (await client.delete(f"{API}/{t['id']}/nas", headers=headers)).status_code == 204
        with pytest.raises(ftplib.error_perm):
            await anyio.to_thread.run_sync(fetch)
    finally:
        listener.close()
        overdracht_nas._seen.clear()


async def test_id_vfs_alleen_binnen_de_map_en_nfs_per_ip(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    t = await send_with_nas(client, headers, max_downloads=1)
    async with maker(settings)() as session:
        row = await session.get(Transfer, uuid.UUID(t["id"]))
        folder = await session.get(Node, row.folder_id)
        outside = await session.get(Node, folder.parent_id)  # Overdrachten
    # NFS: zonder IP-lijst nooit; met de lijst alleen vanaf die adressen
    assert not overdracht_nas.nfs_allowed(row, "127.0.0.1")
    await client.patch(f"{API}/{t['id']}", json={"allowed_ips": "127.0.0.0/8"}, headers=headers)
    async with maker(settings)() as session:
        row = await session.get(Transfer, uuid.UUID(t["id"]))
    assert overdracht_nas.nfs_allowed(row, "127.0.0.1")
    assert not overdracht_nas.nfs_allowed(row, "10.1.2.3")
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert set(detail["nas"]["paths"]) <= {"smb", "sftp", "ftp", "nfs"}

    vfs = overdracht_nas.TransferIdVfs(settings, row, "127.0.0.1", "nfs")
    root = await vfs.root()
    assert root.id == row.folder_id
    names = {e.name: e for e in await vfs.children(root.id)}
    assert set(names) == {"a.txt", "sub"}
    # Een vervalst handle buiten de map bestaat niet
    with pytest.raises(VfsError):
        await vfs.entry(outside.id)
    # ".." vanaf de wortel blijft de wortel
    assert (await vfs.lookup(root.id, "..")).id == root.id
    _, size = await vfs.content_of(names["a.txt"].id)
    assert size == 8
    # Verder lezen (NFS: elke READ) telt niet opnieuw; een ander bestand is "op"
    await vfs.content_of(names["a.txt"].id)
    b = (await vfs.children(names["sub"].id))[0]
    with pytest.raises(VfsError):
        await vfs.content_of(b.id)
    overdracht_nas._seen.clear()


async def test_e2e_of_ontvangen_kan_niet_via_nas(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    t = (await client.post(API, json={"title": "x", "e2e": True}, headers=headers)).json()
    assert (await client.post(f"{API}/{t['id']}/nas", headers=headers)).status_code == 422
    t = (await client.post(API, json={"title": "y", "kind": "receive"}, headers=headers)).json()
    assert (await client.post(f"{API}/{t['id']}/nas", headers=headers)).status_code == 422


def test_share_opties():
    share = {"expires_at": None, "allowed_ips": "192.168.1.0/24"}
    assert shares.usable(share, "192.168.1.20") and not shares.usable(share, "10.0.0.1")
    assert shares.usable(share, "")  # geen IP bekend: niet controleren
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    assert shares.expired({"expires_at": past}) and not shares.usable({"expires_at": past}, "")
    assert shares.clean_networks("10.0.0.5, 192.168.1.0/24") == "10.0.0.5/32\n192.168.1.0/24"
    with pytest.raises(shares.ShareError):
        shares.clean_networks("geen-ip")


async def test_share_aanpassen_via_api(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    for plugin in ("nas", "nas-shares"):
        r = await client.post(f"/api/v1/admin/plugins/{plugin}/enable", headers=headers)
        assert r.status_code == 200, r.text
    top = (await root(client, headers))["folder"]["id"]
    folder = await mkdir(client, headers, top, "Deel")
    r = await client.post("/api/v1/nas/shares", json={"node_id": folder}, headers=headers)
    assert r.status_code == 201, r.text
    share = r.json()
    later = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await client.patch(
        f"/api/v1/nas/shares/{share['id']}",
        json={"expires_at": later, "read_only": True, "allowed_ips": "192.168.1.0/24"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["read_only"] is True and out["allowed_ips"] == "192.168.1.0/24"
    assert out["expires_at"] and out["expired"] is False
    r = await client.patch(
        f"/api/v1/nas/shares/{share['id']}", json={"allowed_ips": "x"}, headers=headers
    )
    assert r.status_code == 422


async def test_smb_met_de_login_van_een_overdracht(client, admin, settings, rt):  # noqa: F811
    smbclient = pytest.importorskip("smbclient")
    from app.nas import smb
    from tests.test_nas_smb import smb_on

    headers, _ = admin
    await smb_on(client, headers)
    t = await send_with_nas(client, headers, max_downloads=1)
    login, password = t["nas"]["login"], t["nas"]["password"]
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")
    share = r"\\127.0.0.1\overdracht"

    def session() -> dict:
        smbclient.reset_connection_cache()
        smbclient.register_session("127.0.0.1", username=login, password=password, port=port,
                                   auth_protocol="ntlm", require_signing=True)  # fmt: skip
        out: dict = {"lijst": sorted(smbclient.listdir(share, port=port))}
        with smbclient.open_file(rf"{share}\a.txt", mode="rb", port=port) as f:
            out["a"] = f.read()
        try:
            smbclient.mkdir(rf"{share}\nee", port=port)
            out["schrijven"] = "gelukt"
        except Exception as e:
            out["schrijven"] = type(e).__name__
        try:
            with smbclient.open_file(rf"{share}\sub\b.txt", mode="rb", port=port) as f:
                out["b"] = f.read()
        except Exception as e:
            out["b"] = type(e).__name__
        return out

    try:
        out = await anyio.to_thread.run_sync(session)
        assert out["lijst"] == ["a.txt", "sub"] and out["a"] == b"inhoud a"
        assert out["schrijven"] != "gelukt"
        assert out["b"] != b"inhoud b"  # maximum 1: het tweede bestand is op
        detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
        assert [e["via"] for e in detail["log"] if e["event"] == "download"] == ["smb"]
    finally:
        await anyio.to_thread.run_sync(smbclient.reset_connection_cache)
        await smb.stop(listener, server)
        overdracht_nas._seen.clear()
