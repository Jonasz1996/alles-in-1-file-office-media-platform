"""Plugin nas-nfs (docs/nas-protocollen.md): de eigen NFSv3-server, met een kleine RPC-client
hier en met libnfs (nfs-ls, nfs-cp, nfs-cat) als echte client als die er is."""

from __future__ import annotations

import asyncio
import ipaddress
import shutil
import struct
import subprocess

import anyio.to_thread
import pytest

from app.nas import nfs
from app.nas.nfs import Reader, Writer
from tests.test_nas_sftp import ACCESS, free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio


async def give(client, headers, level: str) -> dict:
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    r = await client.put(f"{ACCESS}/{me['id']}", headers=headers,
                         json={"protocol": "nfs", "level": level})  # fmt: skip
    assert r.status_code == 200, r.text
    return me


class Rpc:
    """Genoeg ONC RPC over TCP om de server te testen (AUTH_UNIX zoals een echte client)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer, self.xid = reader, writer, 0

    async def call(self, prog: int, proc: int, args: bytes = b"") -> Reader:
        self.xid += 1
        cred = Writer().u32(0).string("test").u32(1000).u32(1000).u32(0).bytes()
        msg = (
            Writer().u32(self.xid).u32(0).u32(2).u32(prog).u32(3).u32(proc)
            .u32(1).opaque(cred).u32(0).opaque(b"").raw(args).bytes()
        )  # fmt: skip
        self.writer.write(struct.pack(">I", 0x80000000 | len(msg)) + msg)
        await self.writer.drain()
        size = struct.unpack(">I", await self.reader.readexactly(4))[0] & 0x7FFFFFFF
        r = Reader(await self.reader.readexactly(size))
        assert r.u32() == self.xid and r.u32() == 1  # REPLY
        assert r.u32() == 0  # MSG_ACCEPTED
        r.u32()
        r.opaque()
        assert r.u32() == 0  # SUCCESS
        return r

    async def nfs(self, proc: int, args: Writer) -> tuple[int, Reader]:
        r = await self.call(nfs.NFS_PROG, proc, args.bytes())
        return r.u32(), r


def skip_attr(r: Reader) -> int | None:
    """post_op_attr; geeft de grootte terug."""
    if not r.boolean():
        return None
    r.u32(), r.u32(), r.u32(), r.u32(), r.u32()
    size = r.u64()
    r.u64(), r.u32(), r.u32(), r.u64(), r.u64()
    for _ in range(6):
        r.u32()
    return size


def skip_wcc(r: Reader) -> None:
    if r.boolean():
        r.u64(), r.u32(), r.u32(), r.u32(), r.u32()
    skip_attr(r)


def new_fh(r: Reader) -> bytes:
    assert r.boolean()
    fh = r.opaque()
    skip_attr(r)
    skip_wcc(r)
    return fh


async def names(c: Rpc, fh: bytes) -> list[str]:
    status, r = await c.nfs(16, Writer().opaque(fh).u64(0).fixed(b"\0" * 8).u32(8192))
    assert status == nfs.OK
    skip_attr(r)
    r.fixed(8)
    out = []
    while r.boolean():
        r.u64()
        out.append(r.string())
        r.u64()
    assert r.boolean()  # eof
    return out


async def test_koppelen_lezen_schrijven_en_rechten(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    body = (await client.get(ACCESS, headers=headers)).json()
    proto = next(p for p in body["protocols"] if p["id"] == "nfs")
    assert proto["on"] is False and proto["port"] == 2049
    email = body["users"][0]["email"]
    port = free_port()
    clients = [nfs.Client(ipaddress.ip_network("127.0.0.1/32"), email.lower())]
    listener, server = await nfs.start(settings, port, clients, "127.0.0.1")
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    c = Rpc(reader, writer)
    try:
        # Zonder recht in NAS-toegang: koppelen geweigerd
        r = await c.call(nfs.MOUNT_PROG, 1, Writer().string("/" + email).bytes())
        assert r.u32() == nfs.ACCES
        await give(client, headers, "write")

        # EXPORT toont de export; "/" is de enige gebruiker van deze client
        r = await c.call(nfs.MOUNT_PROG, 5)
        assert r.boolean() and r.string() == "/" + email.lower()
        r = await c.call(nfs.MOUNT_PROG, 1, Writer().string("/").bytes())
        assert r.u32() == nfs.OK
        root = r.opaque()
        assert len(root) == 32

        # Map maken, bestand maken, schrijven (onstabiel), lezen uit wat nog wacht, COMMIT
        status, r = await c.nfs(9, Writer().opaque(root).string("Muziek").u32(0).u32(0).u32(0)
                                .u32(0).u32(0).u32(0))  # fmt: skip
        assert status == nfs.OK
        folder = new_fh(r)
        status, r = await c.nfs(8, Writer().opaque(folder).string("lied.txt").u32(1)
                                .u32(0).u32(0).u32(0).u32(0).u32(0).u32(0))  # fmt: skip
        assert status == nfs.OK
        fh = new_fh(r)
        status, r = await c.nfs(7, Writer().opaque(fh).u64(0).u32(5).u32(0).opaque(b"la la"))
        assert status == nfs.OK
        status, r = await c.nfs(7, Writer().opaque(fh).u64(5).u32(3).u32(0).opaque(b" la"))
        assert status == nfs.OK
        status, r = await c.nfs(6, Writer().opaque(fh).u64(0).u32(100))
        assert status == nfs.OK
        skip_attr(r)
        assert r.u32() == 8 and r.boolean() and r.opaque() == b"la la la"
        status, r = await c.nfs(21, Writer().opaque(fh).u64(0).u32(0))
        assert status == nfs.OK and not server.pending

        # Het staat nu echt in Bestanden
        listing = (await client.get("/api/v1/files/root", headers=headers)).json()
        muziek = next(i for i in listing["children"] if i["name"] == "Muziek")
        inside = (await client.get(f"/api/v1/files/{muziek['id']}/children",
                                   headers=headers)).json()  # fmt: skip
        assert [(i["name"], i["size"]) for i in inside["children"]] == [("lied.txt", 8)]

        # Overschrijven via SETATTR size=0 + WRITE + COMMIT: de oude inhoud wordt een versie
        args = Writer().opaque(fh).u32(0).u32(0).u32(0).u32(1).u64(0).u32(0).u32(0).u32(0)
        status, r = await c.nfs(2, args)
        assert status == nfs.OK
        await c.nfs(7, Writer().opaque(fh).u64(0).u32(3).u32(2).opaque(b"new"))
        status, _ = await c.nfs(21, Writer().opaque(fh).u64(0).u32(0))
        assert status == nfs.OK
        node_id = inside["children"][0]["id"]
        versions = (await client.get(f"/api/v1/files/{node_id}/versions",
                                     headers=headers)).json()  # fmt: skip
        assert [v["size"] for v in versions] == [8]

        # Hernoemen en verwijderen (naar de prullenbak)
        status, _ = await c.nfs(14, Writer().opaque(folder).string("lied.txt")
                                .opaque(folder).string("liedje.txt"))  # fmt: skip
        assert status == nfs.OK
        assert set(await names(c, folder)) == {".", "..", "liedje.txt"}
        status, _ = await c.nfs(12, Writer().opaque(folder).string("liedje.txt"))
        assert status == nfs.OK
        assert set(await names(c, folder)) == {".", ".."}
        trash = (await client.get("/api/v1/trash", headers=headers)).json()
        assert "liedje.txt" in [i["name"] for i in trash]

        # Alleen lezen: schrijven geeft ROFS; een andere client krijgt niets
        await give(client, headers, "read")
        server._users.clear()
        status, _ = await c.nfs(9, Writer().opaque(root).string("X").u32(0).u32(0).u32(0)
                                .u32(0).u32(0).u32(0))  # fmt: skip
        assert status == nfs.ROFS
        server.clients = [nfs.Client(ipaddress.ip_network("10.0.0.0/8"), email.lower())]
        status, _ = await c.nfs(1, Writer().opaque(root))
        assert status == nfs.ACCES
    finally:
        writer.close()
        await nfs.stop(listener, server)


@pytest.mark.skipif(shutil.which("nfs-cp") is None, reason="libnfs-utils niet geïnstalleerd")
async def test_libnfs_als_echte_client(client, admin, settings, rt, tmp_path):  # noqa: F811
    headers, _ = admin
    me = await give(client, headers, "write")
    port = free_port()
    clients = [nfs.Client(ipaddress.ip_network("127.0.0.1/32"), me["email"].lower())]
    listener, server = await nfs.start(settings, port, clients, "127.0.0.1")
    # auto-traverse-mounts=0: libnfs maakt van de export "/" anders een lege naam (de kernel niet)
    url = f"nfs://127.0.0.1/?version=3&nfsport={port}&mountport={port}&auto-traverse-mounts=0"
    try:
        src = tmp_path / "groot.bin"
        data = bytes(range(256)) * 4096 * 3  # 3 MB: meerdere WRITE's
        src.write_bytes(data)

        def run(*args: str) -> bytes:
            done = subprocess.run(args, capture_output=True, timeout=60)
            assert done.returncode == 0, done.stderr.decode()
            return done.stdout

        url_file = url.replace("/?", "/groot.bin?")
        await anyio.to_thread.run_sync(run, "nfs-cp", str(src), url_file)
        listing = (await anyio.to_thread.run_sync(run, "nfs-ls", url)).decode()
        assert "groot.bin" in listing
        assert await anyio.to_thread.run_sync(run, "nfs-cat", url_file) == data
    finally:
        await nfs.stop(listener, server)
    items = (await client.get("/api/v1/files/root", headers=headers)).json()["children"]
    assert [(i["name"], i["size"]) for i in items if i["name"] == "groot.bin"] == [
        ("groot.bin", len(data))
    ]
