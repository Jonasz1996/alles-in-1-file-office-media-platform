"""Externe opslag: de eigen SMB-client tegen een echte Samba (SMB 2.1, 3.0.2 en 3.1.1,
ondertekend en versleuteld). Alleen als smbd er is en we root zijn (de sandbox); CI slaat hem
over."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import time

import pytest

from app.extern.base import ExternError
from app.extern.smb import SmbBackend
from tests.test_nas_sftp import free_port, rt  # noqa: F401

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


def start_samba(tmp_path, low, high, encrypt, extra=""):
    """smbd met deze instellingen op een vrije poort; geeft (port, proces, map van de share)."""
    port = free_port()
    for sub in ("priv", "lock", "state", "cache", "ncalrpc"):
        (tmp_path / sub).mkdir()
    # De gebruiker van Samba moet erbij kunnen: niet onder de tmp_path van pytest (0700)
    share = tempfile.mkdtemp(prefix="extern-samba-")
    os.chmod(share, 0o777)
    conf = tmp_path / "smb.conf"
    text = CONF.format(port=port, d=tmp_path, share=share, low=low, high=high, encrypt=encrypt)
    conf.write_text(text.replace("[global]\n", "[global]\n" + extra, 1))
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
    return port, proc, share


def deny_ipc(tmp_path, proc) -> None:
    """Weiger IPC$ voor 127.0.0.1 en laat smbd zijn instellingen opnieuw lezen."""
    conf = tmp_path / "smb.conf"
    conf.write_text(conf.read_text() + "[IPC$]\n  hosts deny = 127.0.0.1\n")
    cmd = ["smbcontrol", "-s", str(conf), str(proc.pid), "reload-config"]
    subprocess.run(cmd, capture_output=True, check=False)
    time.sleep(1)


def stop_samba(proc, share) -> None:
    proc.terminate()
    proc.wait(10)
    shutil.rmtree(share, ignore_errors=True)


# 3.1.1 (bugfixronde 1 van 8/12): TrueNAS met minimaal protocol "SMB3" wil alleen 3.1.1
SAMBAS = [
    ("SMB2_02", "SMB2_10", "off"),
    ("SMB3_00", "SMB3_02", "required"),
    ("SMB3_11", "SMB3_11", "required"),
    ("SMB2_10", "SMB3_11", "off"),
]


@pytest.fixture(params=SAMBAS, ids=lambda p: f"{p[0]}-{p[1]}-{p[2]}")
def samba(tmp_path, request):
    low, high, encrypt = request.param
    port, proc, share = start_samba(tmp_path, low, high, encrypt)
    yield port, high, encrypt
    stop_samba(proc, share)


DIALECT = {"SMB2_10": 0x0210, "SMB3_02": 0x0302, "SMB3_11": 0x0311}


async def test_samba(samba, tmp_path):
    port, high, encrypt = samba
    bad = SmbBackend("127.0.0.1", port, "data", "exttest", "fout")
    with pytest.raises(ExternError) as e:
        await bad.connect()
    # De naam van de NT-status en de stap gaan mee naar de web-app
    assert (e.value.code, e.value.status, e.value.step) == ("auth", "STATUS_LOGON_FAILURE", "login")
    b = SmbBackend("127.0.0.1", port, "data", "exttest", "geheim")
    await b.connect()
    try:
        assert b.dialect == DIALECT[high]
        assert b.sign and (b.encrypt == (encrypt == "required"))
        if b.encrypt and b.dialect == 0x0311:
            assert b.cipher == 0x0002  # AES-128-GCM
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
    port, _, _ = samba
    wrong = SmbBackend("127.0.0.1", port, "NAS", "exttest", "geheim")
    with pytest.raises(ExternError) as e:
        await wrong.connect()
    assert (e.value.code, e.value.status, e.value.step) == (
        "no_share", "STATUS_BAD_NETWORK_NAME", "share",
    )  # fmt: skip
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


async def test_samba_weigert_het_adres(tmp_path):
    """TrueNAS of Samba met "hosts allow" zonder het platform: smbd stuurt een negatieve
    NetBIOS-sessie en sluit, nog voor het kennismaken (code closed, niet "login")."""
    port, proc, share = start_samba(
        tmp_path, "SMB2_10", "SMB3_11", "off", extra="  hosts deny = 127.0.0.1\n"
    )
    try:
        b = SmbBackend("127.0.0.1", port, "", "exttest", "geheim")
        with pytest.raises(ExternError) as e:
            await b.connect()
        assert (e.value.code, e.value.step) == ("closed", "negotiate")
    finally:
        stop_samba(proc, share)


async def test_samba_geeft_geen_lijst_met_shares(tmp_path):
    """IPC$ geweigerd: de lijst met shares lukt niet (code no_share_list, met de NT-status);
    met de naam van de share werkt het wel."""
    port, proc, share = start_samba(tmp_path, "SMB2_10", "SMB3_11", "off")
    await asyncio.to_thread(deny_ipc, tmp_path, proc)
    try:
        b = SmbBackend("127.0.0.1", port, "", "exttest", "geheim")
        with pytest.raises(ExternError) as e:
            await b.connect()
        assert (e.value.code, e.value.step) == ("no_share_list", "shares")
        assert e.value.status == "STATUS_ACCESS_DENIED"
        ok = SmbBackend("127.0.0.1", port, "data", "exttest", "geheim")
        await ok.connect()
        await ok.close()
    finally:
        stop_samba(proc, share)


async def test_shares_ophalen_in_het_formulier(client, admin, rt, tmp_path):  # noqa: F811
    """POST /api/v1/extern/shares: zoals Dolphin met smb://gebruiker@server/ (TrueNAS met
    minimaal SMB3 = 3.1.1 en versleuteling verplicht). Verborgen shares (geheim$) niet."""
    headers, _ = admin
    port, proc, share = start_samba(tmp_path, "SMB3_11", "SMB3_11", "required")
    try:
        conn = {"kind": "smb", "host": "127.0.0.1", "port": port, "username": "exttest"}
        r = await client.post("/api/v1/extern/shares", headers=headers,
                              json={**conn, "password": "geheim", "share": "data"})  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json() == {"shares": ["data", "media"]}
        r = await client.post("/api/v1/extern/shares", headers=headers,
                              json={**conn, "password": "fout"})  # fmt: skip
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["params"] == {
            "nt_status": "STATUS_LOGON_FAILURE",
            "step": "login",
        }
        # Een share die niet bestaat: de NT-status erbij (STATUS_BAD_NETWORK_NAME)
        r = await client.post("/api/v1/extern/test", headers=headers,
                              json={**conn, "password": "geheim", "share": "fout"})  # fmt: skip
        assert r.status_code == 404, r.text
        assert r.json()["detail"]["code"] == "extern_no_share"
        assert r.json()["detail"]["params"]["nt_status"] == "STATUS_BAD_NETWORK_NAME"
    finally:
        stop_samba(proc, share)
