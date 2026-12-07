"""Externe opslag: de eigen SMB-client tegen een echte Samba (SMB 2.1 en 3.0.2, ondertekend en
versleuteld). Alleen als smbd er is en we root zijn (de sandbox); CI slaat hem over."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time

import pytest

from app.extern.base import ExternError
from app.extern.smb import SmbBackend
from tests.test_nas_sftp import free_port

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not shutil.which("smbd") or os.geteuid() != 0, reason="geen smbd"),
]

CONF = """[global]
  server role = standalone server
  smb ports = {port}
  private dir = {d}/priv
  lock directory = {d}/lock
  state directory = {d}/state
  cache directory = {d}/cache
  pid directory = {d}/lock
  ncalrpc dir = {d}/ncalrpc
  log file = {d}/log
  passdb backend = tdbsam:{d}/priv/passdb.tdb
  server min protocol = {low}
  server max protocol = {high}
  server signing = mandatory
  smb encrypt = {encrypt}
  disable spoolss = yes
  load printers = no
[data]
  path = {share}
  read only = no
[media]
  path = {share}
  read only = no
[geheim$]
  path = {share}
"""


@pytest.fixture(params=[("SMB2_02", "SMB2_10", "off"), ("SMB3_00", "SMB3_02", "required")])
def samba(tmp_path, request):
    low, high, encrypt = request.param
    port = free_port()
    for sub in ("priv", "lock", "state", "cache", "ncalrpc"):
        (tmp_path / sub).mkdir()
    # De gebruiker van Samba moet erbij kunnen: niet onder de tmp_path van pytest (0700)
    share = tempfile.mkdtemp(prefix="extern-samba-")
    os.chmod(share, 0o777)
    conf = tmp_path / "smb.conf"
    conf.write_text(
        CONF.format(port=port, d=tmp_path, share=share, low=low, high=high, encrypt=encrypt)
    )
    subprocess.run(["useradd", "-M", "exttest"], capture_output=True)
    subprocess.run(["smbpasswd", "-c", str(conf), "-s", "-a", "exttest"], input=b"geheim\ngeheim\n",
                   check=True, capture_output=True)  # fmt: skip
    # Een eigen sessie: smbd stopt bij het afsluiten zijn hele procesgroep
    proc = subprocess.Popen(
        ["smbd", "-s", str(conf), "-F", "--no-process-group"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.5)
    yield port, high
    proc.terminate()
    proc.wait(10)
    shutil.rmtree(share, ignore_errors=True)


async def test_samba(samba, tmp_path):
    port, high = samba
    bad = SmbBackend("127.0.0.1", port, "data", "exttest", "fout")
    with pytest.raises(ExternError) as e:
        await bad.connect()
    assert e.value.code == "auth"
    b = SmbBackend("127.0.0.1", port, "data", "exttest", "geheim")
    await b.connect()
    try:
        assert b.sign and (b.encrypt == (high == "SMB3_02"))
        await b.mkdir("/d")
        src = tmp_path / "f.bin"
        src.write_bytes(os.urandom(2_500_000))
        await b.write("/d/f.bin", src)
        assert [(e.name, e.size) for e in await b.list("/d")] == [("f.bin", 2_500_000)]
        got = b"".join([c async for c in b.read("/d/f.bin")])
        assert got == src.read_bytes()
        await b.rename("/d/f.bin", "/d/g.bin")
        with pytest.raises(ExternError) as e:
            await b.remove("/d", True)
        assert e.value.code == "not_empty"
        await b.remove_tree("/d")
        assert await b.list("/") == []
    finally:
        await b.close()


async def test_samba_hele_server(samba, tmp_path):
    """Share leeg (Jonas 7-12): "/" toont de shares, daaronder gewoon werken."""
    port, _ = samba
    wrong = SmbBackend("127.0.0.1", port, "NAS", "exttest", "geheim")
    with pytest.raises(ExternError) as e:
        await wrong.connect()
    assert e.value.code == "no_share"
    b = SmbBackend("127.0.0.1", port, "", "exttest", "geheim")
    await b.connect()
    try:
        assert [x.name for x in await b.list("/")] == ["data", "media"]
        assert (await b.stat("/")).is_dir and (await b.stat("/media")).is_dir
        src = tmp_path / "f.txt"
        src.write_bytes(b"hallo")
        await b.mkdir("/media/d")
        await b.write("/media/d/f.txt", src)
        assert [x.name for x in await b.list("/data/d")] == ["f.txt"]  # zelfde map op schijf
        assert b"".join([c async for c in b.read("/data/d/f.txt")]) == b"hallo"
        for bad in (b.mkdir("/x"), b.remove("/media", True)):
            with pytest.raises(ExternError) as e:
                await bad
            assert e.value.code == "denied"
        await b.remove_tree("/media/d")
    finally:
        await b.close()
