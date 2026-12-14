"""Plugin nas-smb (docs/nas-protocollen.md): de eigen SMB2-server tegen smbprotocol, een echte
SMB-client (NTLMv2 via SPNEGO, ondertekend)."""

from __future__ import annotations

import uuid

import anyio.to_thread
import pytest

from app.nas import ntlm, smb
from app.plugins import catalog
from tests.test_nas_sftp import ACCESS, free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio

smbclient = pytest.importorskip("smbclient")


async def give(client, headers, level: str) -> dict:
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    r = await client.put(f"{ACCESS}/{me['id']}", headers=headers,
                         json={"protocol": "smb", "level": level})  # fmt: skip
    assert r.status_code == 200, r.text
    return me


async def smb_on(client, headers) -> None:
    # De taak van de plugin luistert dan op een vrije poort, niet op 445
    r = await client.put("/api/v1/admin/plugins/nas-smb/options", headers=headers,
                         json={"values": {"port": free_port()}})  # fmt: skip
    assert r.status_code == 200, r.text
    for plugin in ("nas", "nas-smb"):
        r = await client.post(f"/api/v1/admin/plugins/{plugin}/enable", headers=headers)
        assert r.status_code == 200, r.text


async def app_password(client, headers) -> tuple[str, str]:
    r = await client.post("/api/v1/account/app-passwords", json={"name": "smb"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["login"], r.json()["password"]


def test_md4_en_nt_hash():
    assert ntlm.md4(b"abc").hex() == "a448017aaf21d8525fc10ae87aa6729d"
    assert ntlm.nt_hash("password").hex() == "8846f7eaee8fb117ad06bdd830b7586c"
    assert ntlm.Rc4(b"Key")(b"Plaintext").hex() == "bbf316e8d940af0ad3"


def test_de_haak_staat_in_de_catalogus():
    plugin = catalog.by_id()["nas-smb"]
    assert ("app_password_created", "app.nas.smb:remember") in plugin.hooks
    assert plugin.off_by_default and plugin.requires == ("nas",)


async def test_share_lezen_schrijven_en_rechten(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    # Een app-wachtwoord van vóór het aanzetten heeft geen NT-hash: werkt niet voor SMB
    old_login, old_password = await app_password(client, headers)
    await smb_on(client, headers)
    login, password = await app_password(client, headers)
    body = (await client.get(ACCESS, headers=headers)).json()
    proto = next(p for p in body["protocols"] if p["id"] == "smb")
    assert proto["on"] is True and proto["port"] != 445

    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")
    share = r"\\127.0.0.1\platform"
    name = f"t{uuid.uuid4().hex[:6]}"

    def connect(user: str, pw: str) -> None:
        smbclient.reset_connection_cache()
        smbclient.register_session("127.0.0.1", username=user, password=pw, port=port,
                                   auth_protocol="ntlm", require_signing=True)  # fmt: skip

    def denied(user: str, pw: str) -> str:
        try:
            connect(user, pw)
        except Exception as e:
            return type(e).__name__
        return "ingelogd"

    try:
        # Geen recht in NAS-toegang: inloggen faalt
        assert await anyio.to_thread.run_sync(denied, login, password) != "ingelogd"
        await give(client, headers, "write")
        assert await anyio.to_thread.run_sync(denied, old_login, old_password) != "ingelogd"
        assert await anyio.to_thread.run_sync(denied, login, "fout") != "ingelogd"

        def session() -> dict:
            connect(login, password)
            out: dict = {}
            base = rf"{share}\{name}"
            smbclient.mkdir(base, port=port)
            with smbclient.open_file(rf"{base}\lied.txt", mode="w", port=port) as f:
                f.write("la la la")
            with smbclient.open_file(rf"{base}\lied.txt", mode="r", port=port) as f:
                out["inhoud"] = f.read()
            out["stat"] = smbclient.stat(rf"{base}\lied.txt", port=port).st_size
            out["lijst"] = sorted(smbclient.listdir(base, port=port))
            # Hoofdletters maken niet uit, zoals in Windows
            out["LIED"] = smbclient.stat(rf"{base}\LIED.TXT", port=port).st_size
            # Overschrijven: oude inhoud wordt een versie
            with smbclient.open_file(rf"{base}\lied.txt", mode="w", port=port) as f:
                f.write("nieuw")
            smbclient.rename(rf"{base}\lied.txt", rf"{base}\liedje.txt", port=port)
            out["na"] = sorted(smbclient.listdir(base, port=port))
            # Groot bestand: meerdere WRITE's en READ's van 1 MB
            big = bytes(range(256)) * 4096 * 5
            with smbclient.open_file(rf"{base}\groot.bin", mode="wb", port=port) as f:
                f.write(big)
            with smbclient.open_file(rf"{base}\groot.bin", mode="rb", port=port) as f:
                out["groot"] = f.read() == big
            smbclient.remove(rf"{base}\liedje.txt", port=port)
            smbclient.remove(rf"{base}\groot.bin", port=port)
            out["leeg"] = smbclient.listdir(base, port=port)
            smbclient.rmdir(base, port=port)
            out["weg"] = name not in smbclient.listdir(share, port=port)
            return out

        out = await anyio.to_thread.run_sync(session)
        assert out["inhoud"] == "la la la" and out["stat"] == 8 and out["LIED"] == 8
        assert out["lijst"] == ["lied.txt"] and out["na"] == ["liedje.txt"]
        assert out["groot"] is True
        assert out["leeg"] == [] and out["weg"] is True
        trash = (await client.get("/api/v1/trash", headers=headers)).json()
        assert "liedje.txt" in [i["name"] for i in trash]

        # Alleen lezen: schrijven geweigerd, lezen mag
        await give(client, headers, "read")

        def read_only() -> str:
            connect(login, password)
            smbclient.listdir(share, port=port)
            try:
                smbclient.mkdir(rf"{share}\nee", port=port)
            except Exception as e:
                return type(e).__name__
            return "gemaakt"

        assert await anyio.to_thread.run_sync(read_only) != "gemaakt"
    finally:
        await anyio.to_thread.run_sync(smbclient.reset_connection_cache)
        await smb.stop(listener, server)


async def test_inloggen_met_naam_en_gewoon_wachtwoord(client, admin, settings, rt):  # noqa: F811
    """Bug 5 van 6/12: "Jonas" (of het e-mailadres) met het gewone wachtwoord werkt na één keer
    aanmelden op de website met SMB aan; een nieuw wachtwoord maakt het oude ongeldig."""
    from tests.conftest import ADMIN

    headers, _ = admin
    await smb_on(client, headers)
    await give(client, headers, "write")
    # Aanmelden op de website: de haak bewaart de NT-hash
    r = await client.post(
        "/api/v1/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]}
    )
    assert r.status_code == 200, r.text
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")

    def attempt(user: str, pw: str) -> str:
        smbclient.reset_connection_cache()
        try:
            smbclient.register_session("127.0.0.1", username=user, password=pw, port=port,
                                       auth_protocol="ntlm", require_signing=True)  # fmt: skip
            smbclient.listdir(r"\\127.0.0.1\platform", port=port)
        except Exception as e:
            return type(e).__name__
        return "ingelogd"

    try:
        for user in ("Jonas", "jonas", ADMIN["email"], "jonas@example.nl".upper()):
            assert await anyio.to_thread.run_sync(attempt, user, ADMIN["password"]) == "ingelogd"
        assert await anyio.to_thread.run_sync(attempt, "Jonas", "fout") != "ingelogd"
        assert await anyio.to_thread.run_sync(attempt, "Iemand", ADMIN["password"]) != "ingelogd"
        # Nieuw wachtwoord: het oude werkt niet meer, het nieuwe wel (de wijziging zelf telt)
        r = await client.post(
            "/api/v1/auth/password",
            headers=headers,
            json={"current_password": ADMIN["password"], "new_password": "nog-langer-456!"},
        )
        assert r.status_code in (200, 204), r.text
        assert await anyio.to_thread.run_sync(attempt, "Jonas", ADMIN["password"]) != "ingelogd"
        assert await anyio.to_thread.run_sync(attempt, "Jonas", "nog-langer-456!") == "ingelogd"
    finally:
        await anyio.to_thread.run_sync(smbclient.reset_connection_cache)
        await smb.stop(listener, server)
