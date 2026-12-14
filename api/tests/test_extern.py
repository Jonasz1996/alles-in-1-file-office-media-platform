"""Plugin extern (docs/externe-opslag.md): Externe opslag. De clients (eigen SMB2/3, eigen NFSv3,
asyncssh, ftplib) tegen de eigen NAS-servers van het platform (plugins nas-*), via de API."""

from __future__ import annotations

import copy
import hashlib
import hmac
import ipaddress
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import extern
from app.db import get_engine
from app.extern import base
from app.extern import ftp as ftpc
from app.extern import smb as smbc
from app.nas import ftp, nfs, ntlm, sftp, smb
from app.plugins import catalog
from tests.test_nas_sftp import ACCESS, app_password, free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio
API = "/api/v1/extern"


# -- los -------------------------------------------------------------------------------------------


def test_paden():
    assert base.clean("") == "/"
    assert base.clean("a//b/./c/") == "/a/b/c"
    assert base.join("/Data", "/x/y") == "/Data/x/y"
    assert base.join("/", "x") == "/x"
    with pytest.raises(base.ExternError):
        base.clean("/a/../../etc")


def test_list_regels():
    now = datetime(2026, 12, 7, tzinfo=UTC)
    e = ftpc.parse_list_line("-rw-r--r--    1 ftp      ftp         1234 Mar 03 10:15 lied.mp3", now)
    assert e and e.name == "lied.mp3" and e.size == 1234 and not e.is_dir
    assert e.mtime and e.mtime.year == 2026
    e = ftpc.parse_list_line("drwxr-xr-x 2 jonas users 4096 Jan 1 2024 Mijn map", now)
    assert e and e.is_dir and e.name == "Mijn map" and e.mtime and e.mtime.year == 2024
    e = ftpc.parse_list_line("12-25-24  08:30PM       <DIR>          Foto's", now)
    assert e and e.is_dir and e.name == "Foto's" and e.mtime and e.mtime.hour == 20
    assert ftpc.parse_list_line("total 12", now) is None


def test_ntlm_client_tegen_de_server():
    neg = smbc.ntlm_negotiate()
    ch = ntlm.challenge(neg, "NAS")
    msg, key = smbc.ntlm_authenticate(ch.message, "jonas@x.be", "geheim", "")
    auth = ntlm.parse_authenticate(msg)
    assert auth.user == "jonas@x.be"
    assert ntlm.verify(auth, ch.server_challenge, ntlm.nt_hash("geheim")) == key
    assert ntlm.verify(auth, ch.server_challenge, ntlm.nt_hash("fout")) is None


def test_kdf_smb3():
    # MS-SMB2 en de test-vectoren van smbprotocol: SP800-108 met HMAC-SHA256, 128 bit
    key = bytes(range(16))
    out = smbc._kdf(key, b"SMB2AESCMAC\0", b"SmbSign\0")
    fixed = b"SMB2AESCMAC\0" + b"\0" + b"SmbSign\0" + (128).to_bytes(4, "big")
    want = hmac.new(key, (1).to_bytes(4, "big") + fixed, hashlib.sha256).digest()[:16]
    assert out == want


def test_in_de_catalogus():
    p = catalog.by_id()["extern"]
    assert p.builtin and p.default_on and p.routers == ("app.routers.extern:router",)


# -- tegen de eigen servers -----------------------------------------------------------------------


async def give(client, headers, protocol: str) -> dict:
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    r = await client.put(f"{ACCESS}/{me['id']}", headers=headers,
                         json={"protocol": protocol, "level": "write"})  # fmt: skip
    assert r.status_code == 200, r.text
    return me


async def scenario(client, headers, conn: dict) -> None:
    """Alles wat het tabblad doet, op één verbinding."""
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    # Fout wachtwoord: geweigerd, niets bewaard
    if conn["kind"] != "nfs":
        r = await client.post(f"{API}/connections", headers=headers,
                              json={**conn, "password": "fout"})  # fmt: skip
        assert r.status_code in (422, 502), r.text
        assert r.json()["detail"]["code"] in ("extern_auth", "extern_unreachable")
    r = await client.post(f"{API}/connections", headers=headers, json=conn)
    assert r.status_code == 201, r.text
    c = r.json()
    assert "password" not in c and c["has_password"] == bool(conn.get("password"))
    cid = c["id"]
    lst = (await client.get(f"{API}/connections", headers=headers)).json()
    assert [x["id"] for x in lst] == [cid]

    async def ls(path: str) -> dict[str, dict]:
        r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": path})
        assert r.status_code == 200, r.text
        return {e["name"]: e for e in r.json()["entries"]}

    # Map maken, uploaden, lezen
    r = await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/ext"})
    assert r.status_code == 204, r.text
    r = await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/ext"})
    assert r.status_code == 409, r.text
    big = bytes(range(256)) * 4096 * 3  # 3 MB: meerdere stukken
    r = await client.put(f"{API}/{cid}/file", headers=headers, params={"path": "/ext/groot.bin"},
                         content=big)  # fmt: skip
    assert r.status_code == 204, r.text
    r = await client.put(f"{API}/{cid}/file", headers=headers, params={"path": "/ext/a.txt"},
                         content=b"hallo")  # fmt: skip
    assert r.status_code == 204, r.text
    items = await ls("/ext")
    assert set(items) == {"groot.bin", "a.txt"}
    assert items["groot.bin"]["size"] == len(big) and not items["groot.bin"]["is_dir"]
    assert (await ls("/"))["ext"]["is_dir"]

    link = (await client.post(f"{API}/{cid}/link", headers=headers,
                              json={"path": "/ext/groot.bin"})).json()["url"]  # fmt: skip
    r = await client.get(link)  # zonder kop: het token in het adres
    assert r.status_code == 200 and r.content == big
    assert r.headers["content-security-policy"] == "sandbox"
    r = await client.get(link, headers={"Range": "bytes=1000000-"})
    assert r.status_code == 206 and r.content == big[1000000:]
    other = link.replace("groot.bin", "a.txt")
    assert (await client.get(other)).status_code == 401  # token hoort bij één pad

    # Bewerken (overschrijven) en hernoemen
    r = await client.put(f"{API}/{cid}/file", headers=headers, params={"path": "/ext/a.txt"},
                         content=b"hallo wereld")  # fmt: skip
    assert r.status_code == 204, r.text
    r = await client.post(f"{API}/{cid}/rename", headers=headers,
                          json={"path": "/ext/a.txt", "to": "/ext/b.txt"})  # fmt: skip
    assert r.status_code == 204, r.text
    items = await ls("/ext")
    assert set(items) == {"groot.bin", "b.txt"} and items["b.txt"]["size"] == 12

    # Naar Bestanden kopiëren (map met inhoud), en terug
    r = await client.post("/api/v1/files/" + me["root_id"] + "/folders", headers=headers,
                          json={"name": "Kopie"})  # fmt: skip
    assert r.status_code == 201, r.text
    kopie = r.json()["id"]
    r = await client.post(f"{API}/{cid}/to-files", headers=headers,
                          json={"paths": ["/ext"], "folder_id": kopie})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["copied"] == 2
    listing = (await client.get(f"/api/v1/files/{kopie}/children", headers=headers)).json()
    ext = next(n for n in listing["children"] if n["name"] == "ext")
    inner = (await client.get(f"/api/v1/files/{ext['id']}/children", headers=headers)).json()[
        "children"
    ]
    names = {n["name"]: n for n in inner}
    assert set(names) == {"groot.bin", "b.txt"} and names["groot.bin"]["size"] == len(big)

    send = {"node_ids": [names["b.txt"]["id"]], "path": "/ext/sub"}
    r = await client.post(f"{API}/{cid}/from-files", headers=headers, json=send)
    assert r.status_code in (404, 502, 409), r.text  # /ext/sub bestaat niet
    await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/ext/sub"})
    send = {"node_ids": [names["b.txt"]["id"]], "path": "/ext/sub"}
    r = await client.post(f"{API}/{cid}/from-files", headers=headers, json=send)
    assert r.status_code == 200, r.text
    assert (await ls("/ext/sub"))["b.txt"]["size"] == 12

    # Alleen lezen: elke wijziging geweigerd
    r = await client.put(f"{API}/connections/{cid}", headers=headers,
                         json={**conn, "password": "", "readonly": True})  # fmt: skip
    assert (
        r.status_code == 200
        and r.json()["readonly"]
        and r.json()["has_password"] == bool(conn.get("password"))
    )
    r = await client.post(f"{API}/{cid}/delete", headers=headers, json={"paths": ["/ext"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "extern_readonly"
    await client.put(f"{API}/connections/{cid}", headers=headers, json={**conn, "password": ""})

    # Verwijderen (ook een map met inhoud)
    r = await client.post(f"{API}/{cid}/delete", headers=headers, json={"paths": ["/ext"]})
    assert r.status_code == 204, r.text
    assert "ext" not in await ls("/")
    r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/ext"})
    assert r.status_code == 404, r.text
    r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/../x"})
    assert r.status_code == 422, r.text

    assert (await client.delete(f"{API}/connections/{cid}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/connections", headers=headers)).json() == []


async def test_sftp(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await give(client, headers, "sftp")
    login, password = await app_password(client, headers)
    port = free_port()
    server = await sftp.start(settings, port, "127.0.0.1")
    try:
        conn = {"kind": "sftp", "host": "127.0.0.1", "port": port, "username": login,
                "password": password}  # fmt: skip
        await scenario(client, headers, conn)
        # De sleutel van de server is onthouden: een andere wordt geweigerd
        r = await client.post(f"{API}/connections", headers=headers, json=conn)
        cid = r.json()["id"]
        assert r.json()["host_key"].startswith("ssh-")
        bad = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
        await client.put(f"{API}/connections/{cid}", headers=headers,
                         json={**conn, "password": ""})  # fmt: skip
        async with async_sessionmaker(get_engine(settings))() as s:
            row = await s.get(extern.Setting, extern.KEY)
            value = copy.deepcopy(row.value)
            for items in value.values():
                for item in items:
                    item["host_key"] = bad
            row.value = value
            await s.commit()
        extern.pool._idle.clear()
        r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "extern_host_key", r.text
    finally:
        server.close()


async def test_ftp(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await give(client, headers, "ftp")
    login, password = await app_password(client, headers)
    port, lo = free_port(), free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=False)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:
        await scenario(client, headers, {"kind": "ftp", "host": "127.0.0.1", "port": port,
                                         "username": login, "password": password})  # fmt: skip
        # FTPS: het certificaat wordt onthouden
        r = await client.post(f"{API}/connections", headers=headers,
                              json={"kind": "ftps", "host": "127.0.0.1", "port": port,
                                    "username": login, "password": password})  # fmt: skip
        assert r.status_code == 201, r.text
        assert len(r.json()["host_key"]) == 64
        cid = r.json()["id"]
        r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/"})
        assert r.status_code == 200, r.text
    finally:
        listener.close()


async def test_smb(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    r = await client.put("/api/v1/admin/plugins/nas-smb/options", headers=headers,
                         json={"values": {"port": free_port()}})  # fmt: skip
    for plugin in ("nas", "nas-smb"):
        r = await client.post(f"/api/v1/admin/plugins/{plugin}/enable", headers=headers)
        assert r.status_code == 200, r.text
    await give(client, headers, "smb")
    login, password = await app_password(client, headers)
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")
    try:
        await scenario(client, headers, {"kind": "smb", "host": "127.0.0.1", "port": port,
                                         "share": "platform", "username": login,
                                         "password": password})  # fmt: skip
        # Shares ophalen: de eigen server geeft geen lijst (geen srvsvc) → no_share_list, met
        # de stap; een fout wachtwoord → extern_auth met de NT-status en de stap login
        conn = {"kind": "smb", "host": "127.0.0.1", "port": port, "username": login}
        r = await client.post(f"{API}/shares", headers=headers, json={**conn, "password": password})
        assert r.status_code == 403, r.text
        detail = r.json()["detail"]
        assert detail["code"] == "extern_no_share_list"
        assert detail["params"]["step"] == "shares" and detail["params"]["nt_status"]
        r = await client.post(f"{API}/shares", headers=headers, json={**conn, "password": "fout"})
        assert r.status_code == 422, r.text
        detail = r.json()["detail"]
        assert detail["code"] == "extern_auth"
        assert detail["params"] == {"nt_status": "STATUS_LOGON_FAILURE", "step": "login"}
        # Een bewaarde verbinding: het bewaarde wachtwoord, ook al staat er een share in
        r = await client.post(f"{API}/connections", headers=headers,
                              json={**conn, "share": "platform", "password": password})  # fmt: skip
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        r = await client.post(f"{API}/shares", headers=headers, json={**conn, "id": cid})
        assert r.json()["detail"]["code"] == "extern_no_share_list", r.text
        await client.delete(f"{API}/connections/{cid}", headers=headers)
    finally:
        await smb.stop(listener, server)


async def test_nfs(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    me = await give(client, headers, "nfs")
    port = free_port()
    clients = [nfs.Client(ipaddress.ip_network("127.0.0.1/32"), me["email"].lower())]
    listener, server = await nfs.start(settings, port, clients, "127.0.0.1")
    try:
        await scenario(client, headers, {"kind": "nfs", "host": "127.0.0.1", "port": port,
                                         "share": "/"})  # fmt: skip
    finally:
        await nfs.stop(listener, server)


async def test_gast_en_onbereikbaar(client, admin, rt):  # noqa: F811
    headers, _ = admin
    r = await client.post(f"{API}/shares", headers=headers,
                          json={"kind": "sftp", "host": "127.0.0.1", "username": "x"})  # fmt: skip
    assert r.status_code == 422 and r.json()["detail"]["code"] == "extern_invalid"
    r = await client.post(f"{API}/shares", headers=headers,
                          json={"kind": "smb", "host": "127.0.0.1", "port": free_port(),
                                "username": "x", "password": "y"})  # fmt: skip
    assert r.status_code == 502, r.text
    assert r.json()["detail"]["code"] == "extern_unreachable"
    assert r.json()["detail"]["params"]["step"] == "connect"
    r = await client.post(f"{API}/test", headers=headers,
                          json={"kind": "sftp", "host": "127.0.0.1", "port": free_port(),
                                "username": "x", "password": "y"})  # fmt: skip
    assert r.status_code == 502 and r.json()["detail"]["code"] == "extern_unreachable"
    r = await client.post(f"{API}/connections", headers=headers,
                          json={"kind": "sftp", "host": "a b", "username": "x"})  # fmt: skip
    assert r.status_code == 422
