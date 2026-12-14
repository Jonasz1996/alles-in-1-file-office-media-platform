"""Plugins nas en nas-sftp (docs/nas-protocollen.md): rechten in Beheer → NAS-toegang, en de
SFTP-server tegen een echte asyncssh-client op 127.0.0.1."""

from __future__ import annotations

import socket

import asyncssh
import pytest

from app.main import app
from app.nas import sftp
from app.plugins import runtime

pytestmark = pytest.mark.anyio

ACCESS = "/api/v1/admin/nas-access"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def app_password(client, headers) -> tuple[str, str]:
    r = await client.post("/api/v1/account/app-passwords", json={"name": "sftp"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["login"], r.json()["password"]


def connect(port: int, login: str, password: str):
    return asyncssh.connect(
        "127.0.0.1",
        port,
        username=login,
        password=password,
        known_hosts=None,
        client_keys=None,
        preferred_auth="password",
    )


async def set_level(client, headers, user_id: str, level: str) -> dict:
    r = await client.put(f"{ACCESS}/{user_id}", headers=headers,
                         json={"protocol": "sftp", "level": level})  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


async def test_rechten_lezen_schrijven_en_prullenbak(client, admin, settings, rt):
    headers, _ = admin
    body = (await client.get(ACCESS, headers=headers)).json()
    proto = next(p for p in body["protocols"] if p["id"] == "sftp")
    assert proto["id"] == "sftp" and proto["on"] is False and proto["port"] == 2222
    me = body["users"][0]
    assert me["levels"]["sftp"] == "off"
    login, password = await app_password(client, headers)

    port = free_port()
    server = await sftp.start(settings, port, "127.0.0.1")
    try:
        # Geen toegang gegeven: inloggen faalt, ook met het juiste app-wachtwoord
        with pytest.raises(asyncssh.PermissionDenied):
            async with connect(port, login, password):
                pass

        await set_level(client, headers, me["id"], "read")
        async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
            assert await c.listdir("/") == [".", ".."] or "." in await c.listdir("/")
            with pytest.raises(asyncssh.SFTPPermissionDenied):
                async with c.open("/x.txt", "w") as f:
                    await f.write("nee")
            # Geen shell
            with pytest.raises(asyncssh.ChannelOpenError):
                await conn.run("ls", check=True)

            protos = (await client.get(ACCESS, headers=headers)).json()["protocols"]
        assert next(p for p in protos if p["id"] == "sftp")["fingerprint"]
        await set_level(client, headers, me["id"], "write")
        async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
            await c.mkdir("/Documenten")
            async with c.open("/Documenten/a.txt", "w") as f:
                await f.write("hallo")
            async with c.open("/Documenten/a.txt", "r") as f:
                assert await f.read() == "hallo"
            # Vervangen: de oude inhoud wordt een versie
            async with c.open("/Documenten/a.txt", "w") as f:
                await f.write("hallo wereld")
            attrs = await c.stat("/Documenten/a.txt")
            assert attrs.size == len("hallo wereld")
            names = sorted(n for n in await c.listdir("/Documenten") if n not in (".", ".."))
            assert names == ["a.txt"]
            await c.rename("/Documenten/a.txt", "/Documenten/b.txt")
            with pytest.raises(asyncssh.SFTPError):
                await c.rmdir("/Documenten")  # niet leeg
            await c.remove("/Documenten/b.txt")
            await c.rmdir("/Documenten")
            assert [n for n in await c.listdir("/") if n not in (".", "..")] == []
            with pytest.raises(asyncssh.SFTPNoSuchFile):
                await c.stat("/../etc/passwd")

        # Wat via SFTP gebeurde, staat in de prullenbak (niets is echt weg)
        trash = (await client.get("/api/v1/trash", headers=headers)).json()
        names = [n["name"] for n in (trash["items"] if isinstance(trash, dict) else trash)]
        assert "Documenten" in names or "b.txt" in names
    finally:
        server.close()


async def test_plugin_aan_opent_de_poort_uit_sluit_hem(client, admin, settings, rt):
    headers, _ = admin
    port = free_port()
    r = await client.put("/api/v1/admin/plugins/nas-sftp/options", headers=headers,
                         json={"values": {"port": port}})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is False  # standaard uit
    r = await client.post("/api/v1/admin/plugins/nas-sftp/enable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is True
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    await set_level(client, headers, me["id"], "read")
    login, password = await app_password(client, headers)
    for _ in range(50):
        try:
            async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
                await c.listdir("/")
            break
        except OSError:
            import asyncio

            await asyncio.sleep(0.1)
    else:
        pytest.fail("SFTP luistert niet")

    await client.post("/api/v1/admin/plugins/nas-sftp/disable", headers=headers)
    with pytest.raises(OSError):
        async with connect(port, login, password):
            pass
    # Zonder plugin nas ook geen beheerpagina
    await client.post("/api/v1/admin/plugins/nas/disable", headers=headers)
    assert (await client.get(ACCESS, headers=headers)).status_code == 404
