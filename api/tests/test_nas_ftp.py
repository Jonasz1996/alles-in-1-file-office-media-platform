"""Plugin nas-ftp (docs/nas-protocollen.md): FTPS en FTP tegen ftplib van Python."""

from __future__ import annotations

import ftplib
import io
import ssl

import anyio.to_thread
import pytest

from app.nas import ftp
from tests.test_nas_sftp import ACCESS, app_password, free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio


async def give(client, headers, level: str) -> None:
    me = (await client.get(ACCESS, headers=headers)).json()["users"][0]
    r = await client.put(f"{ACCESS}/{me['id']}", headers=headers,
                         json={"protocol": "ftp", "level": level})  # fmt: skip
    assert r.status_code == 200, r.text


def ftps(port: int) -> ftplib.FTP_TLS:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # zelf ondertekend in de test
    c = ftplib.FTP_TLS(context=context, timeout=10)
    c.connect("127.0.0.1", port)
    return c


async def test_ftps_lezen_schrijven_en_alleen_versleuteld(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    body = (await client.get(ACCESS, headers=headers)).json()
    assert {p["id"] for p in body["protocols"]} == {"sftp", "ftp", "nfs", "smb"}
    login, password = await app_password(client, headers)
    port = free_port()
    lo = free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=True)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:

        def plain_refused() -> str:
            c = ftplib.FTP(timeout=10)
            c.connect("127.0.0.1", port)
            try:
                c.login(login, password)
            except ftplib.error_perm as e:
                return str(e)
            finally:
                c.close()
            return "ingelogd"

        assert (await anyio.to_thread.run_sync(plain_refused)).startswith("530")

        def no_access() -> str:
            c = ftps(port)
            try:
                c.login(login, password)
            except ftplib.error_perm as e:
                return str(e)
            finally:
                c.close()
            return "ingelogd"

        assert (await anyio.to_thread.run_sync(no_access)).startswith("530")
        await give(client, headers, "write")

        def session() -> dict:
            c = ftps(port)
            c.login(login, password)
            c.prot_p()
            out: dict = {}
            c.mkd("Muziek")
            c.cwd("Muziek")
            out["pwd"] = c.pwd()
            c.storbinary("STOR lied.txt", io.BytesIO(b"la la la"))
            buf = io.BytesIO()
            c.retrbinary("RETR lied.txt", buf.write)
            out["inhoud"] = buf.getvalue()
            out["size"] = c.size("lied.txt")
            out["mlsd"] = [name for name, _ in c.mlsd()]
            lines: list[str] = []
            c.retrlines("LIST", lines.append)
            out["list"] = lines
            c.rename("lied.txt", "liedje.txt")
            out["nlst"] = c.nlst()
            c.delete("liedje.txt")
            c.cwd("/")
            c.rmd("Muziek")
            out["leeg"] = c.nlst()
            c.quit()
            return out

        out = await anyio.to_thread.run_sync(session)
        assert out["pwd"] == "/Muziek"
        assert out["inhoud"] == b"la la la" and out["size"] == 8
        assert out["mlsd"] == ["lied.txt"]
        assert out["list"][0].startswith("-rw-r--r--") and out["list"][0].endswith("lied.txt")
        assert out["nlst"] == ["liedje.txt"] and out["leeg"] == []

        await give(client, headers, "read")

        def read_only() -> str:
            c = ftps(port)
            c.login(login, password)
            c.prot_p()
            try:
                c.storbinary("STOR x.txt", io.BytesIO(b"x"))
            except ftplib.error_perm as e:
                return str(e)
            finally:
                c.close()
            return "geschreven"

        assert (await anyio.to_thread.run_sync(read_only)).startswith("550")
    finally:
        listener.close()


async def test_gewoon_ftp_als_dat_mag(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await give(client, headers, "write")
    login, password = await app_password(client, headers)
    port, lo = free_port(), free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=False)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:

        def session() -> list[str]:
            c = ftplib.FTP(timeout=10)
            c.connect("127.0.0.1", port)
            c.login(login, password)
            c.storbinary("STOR a.txt", io.BytesIO(b"a"))
            names = c.nlst()
            c.quit()
            return names

        assert await anyio.to_thread.run_sync(session) == ["a.txt"]
    finally:
        listener.close()
