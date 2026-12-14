"""Plugin nas-shares (docs/nas-protocollen.md "Shares"): een map als eigen SMB-share, met het
verbindingspad; "Alleen shares" sluit de hele boom af."""

from __future__ import annotations

import anyio.to_thread
import pytest

from app.nas import shares, smb
from app.plugins import catalog
from tests.test_files import mkdir, put, root
from tests.test_nas_sftp import free_port, rt  # noqa: F401
from tests.test_nas_smb import app_password, give, smb_on

pytestmark = pytest.mark.anyio
API = "/api/v1/nas/shares"

smbclient = pytest.importorskip("smbclient")


def test_manifest_en_namen():
    p = catalog.by_id()["nas-shares"]
    assert p.requires == ("nas",) and not p.migrations and p.options[0].key == "only_shares"
    assert shares.slug("Mijn films (4K)") == "Mijn-films-4K"
    assert shares.NAME.match("Films_2.0") and not shares.NAME.match("-x")
    assert shares.by_name([{"name": "Films"}], "films") == {"name": "Films"}


async def test_share_via_smb_en_alleen_shares(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await smb_on(client, headers)
    r = await client.post("/api/v1/admin/plugins/nas-shares/enable", headers=headers)
    assert r.status_code == 200, r.text
    login, password = await app_password(client, headers)
    await give(client, headers, "write")

    top = (await root(client, headers))["folder"]["id"]
    media = await mkdir(client, headers, top, "Media")
    films = await mkdir(client, headers, media, "Mijn films")
    r = await put(client, headers, films, "film.txt", b"beeld")
    assert r.status_code == 201, r.text

    # Je hoofdmap kan geen share zijn; een map wel, met een vrije naam
    r = await client.post(API, headers=headers, json={"node_id": top})
    assert r.status_code == 422
    r = await client.post(API, headers=headers, json={"node_id": films})
    assert r.status_code == 201, r.text
    share = r.json()
    assert share["name"] == "Mijn-films" and share["folder"] == "/Media/Mijn films"
    assert share["paths"]["smb"].endswith("\\Mijn-films") and share["rights"]["smb"] == "write"
    assert (await client.post(API, headers=headers, json={"node_id": films})).status_code == 409
    r = await client.post(API, headers=headers, json={"node_id": media, "name": "mijn-films"})
    assert r.status_code == 409
    assert (await client.get(f"{API}/for/{films}", headers=headers)).json()["id"] == share["id"]

    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")

    def connect() -> None:
        smbclient.reset_connection_cache()
        smbclient.register_session("127.0.0.1", username=login, password=password, port=port,
                                   auth_protocol="ntlm", require_signing=True)  # fmt: skip

    def listing(name: str) -> list[str] | str:
        connect()
        try:
            return sorted(smbclient.listdir(rf"\\127.0.0.1\{name}", port=port))
        except Exception as e:
            return type(e).__name__

    def write_in_share() -> list[str]:
        connect()
        with smbclient.open_file(r"\\127.0.0.1\Mijn-films\nieuw.txt", mode="w", port=port) as f:
            f.write("x")
        return sorted(smbclient.listdir(r"\\127.0.0.1\Mijn-films", port=port))

    try:
        assert await anyio.to_thread.run_sync(listing, "Mijn-films") == ["film.txt"]
        assert await anyio.to_thread.run_sync(write_in_share) == ["film.txt", "nieuw.txt"]
        assert "Media" in await anyio.to_thread.run_sync(listing, "platform")
        # Alleen shares: de hele boom niet meer
        r = await client.put("/api/v1/admin/plugins/nas-shares/options", headers=headers,
                             json={"values": {"only_shares": True}})  # fmt: skip
        assert r.status_code == 200, r.text
        await rt.refresh()
        assert isinstance(await anyio.to_thread.run_sync(listing, "platform"), str)
        assert await anyio.to_thread.run_sync(listing, "Mijn-films") == ["film.txt", "nieuw.txt"]
        # Share weg: niet meer te koppelen, de map blijft
        r = await client.delete(f"{API}/{share['id']}", headers=headers)
        assert r.status_code == 204
        assert isinstance(await anyio.to_thread.run_sync(listing, "Mijn-films"), str)
        assert (await client.get(API, headers=headers)).json() == []
    finally:
        await anyio.to_thread.run_sync(smbclient.reset_connection_cache)
        await smb.stop(listener, server)


async def test_share_via_nfs(client, admin, settings, rt):  # noqa: F811
    import asyncio
    import ipaddress

    from app.nas import nfs
    from app.nas.nfs import Writer
    from tests.test_nas_nfs import Rpc, names
    from tests.test_nas_nfs import give as give_nfs

    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/nas/enable", headers=headers)
    assert r.status_code == 200, r.text
    r = await client.post("/api/v1/admin/plugins/nas-shares/enable", headers=headers)
    assert r.status_code == 200, r.text
    me = await give_nfs(client, headers, "read")
    top = (await root(client, headers))["folder"]["id"]
    games = await mkdir(client, headers, top, "Games")
    await put(client, headers, games, "zelda.iso", b"z")
    r = await client.post(API, headers=headers, json={"node_id": games, "name": "spellen"})
    assert r.status_code == 201, r.text

    port = free_port()
    clients = [nfs.Client(ipaddress.ip_network("127.0.0.1/32"), me["email"].lower())]
    listener, server = await nfs.start(settings, port, clients, "127.0.0.1")
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    c = Rpc(reader, writer)
    try:
        r = await c.call(nfs.MOUNT_PROG, 5)
        exports = []
        while r.boolean():
            exports.append(r.string())
            r.u32()
        assert "/spellen" in exports
        r = await c.call(nfs.MOUNT_PROG, 1, Writer().string("/Spellen").bytes())
        assert r.u32() == nfs.OK
        fh = r.opaque()
        assert set(await names(c, fh)) == {".", "..", "zelda.iso"}
        r = await c.call(nfs.MOUNT_PROG, 1, Writer().string("/bestaat-niet").bytes())
        assert r.u32() == nfs.ACCES
    finally:
        writer.close()
        await nfs.stop(listener, server)
