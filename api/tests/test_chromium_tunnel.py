"""De WebSockets van de browser (plugin chromium, docs/browser.md) door de tunnel van serve.py
(app/office/tunnel.py, haakpunt own_host), met h11 en httptools, naar een nagemaakte container:
de upgrade zoals de container hem krijgt (Host en Origin van het eigen adres, Basic uit de
opties, nooit Cookie), bytes in beide richtingen, de weigeringen (Origin, geen cookie, niet
ingesteld, plugin uit), de grenzen, uitloggen sluit meteen, en office telt ze niet mee."""

import asyncio
import secrets
import uuid

import pytest

from app import plugins
from app.chromium import gate, host
from app.config import Settings
from app.office import tunnel
from app.office.gate import GateUser
from tests.test_serve_upgrade import IMPLEMENTATIONS, ds, head_of, public  # noqa: F401

pytestmark = pytest.mark.anyio
OWN = "browser.test"
FAMILY = uuid.uuid4()
USER = GateUser(uuid.uuid4(), FAMILY)
PATH = "/websockets?display=primary"


def upgrade(path: str = PATH, **extra: str) -> bytes:
    headers = {
        "Host": OWN,
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
        "Sec-WebSocket-Version": "13",
        "Origin": f"http://{OWN}",
        "Cookie": f"{gate.COOKIE}=goed; platform_session=geheim",
        **extra,
    }
    lines = [f"GET {path} HTTP/1.1", *(f"{k}: {v}" for k, v in headers.items())]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def settings(tmp_path) -> Settings:
    return Settings(data_dir=tmp_path, jwt_secret="app-" + secrets.token_hex(16))


@pytest.fixture
def browser(monkeypatch, ds):  # noqa: F811
    """De plugin aan, met de nep-container van ds; het cookie "goed" is van USER."""
    forgotten: list = []

    async def check(app, settings, headers):
        return USER if f"{gate.COOKIE}=goed" in headers.get("cookie", "") else None

    async def still(app, settings, user):
        return True

    monkeypatch.setattr(gate, "check", check)
    monkeypatch.setattr(gate, "still", still)
    monkeypatch.setattr(gate, "forget_login", forgotten.append)

    def configure(**options) -> None:
        values = {"address": f"http://{OWN}", "url": f"http://127.0.0.1:{ds.port}"}
        values.update(user="platform", password="geheim", **options)
        plugins._cache = {"chromium": {"installed": True, "enabled": True, "options": values}}

    configure()
    yield configure, forgotten
    plugins.reset_cache()
    host.clear()


async def refused(listener, data: bytes) -> int:
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(data)
    head = await head_of(reader)
    writer.close()
    return int(head.split(b" ", 2)[1])


@pytest.mark.parametrize("impl", IMPLEMENTATIONS, ids=lambda impl: impl.__name__)
async def test_naar_de_container(tmp_path, monkeypatch, ds, impl, browser):  # noqa: F811
    async with public(settings(tmp_path), impl, monkeypatch) as listener:
        reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
        writer.write(
            upgrade(
                Authorization="Basic aGFjazpoYWNr",
                **{"Sec-WebSocket-Protocol": "selkies", "X-Forwarded-For": "6.6.6.6"},
            )
        )
        assert (await head_of(reader)).startswith(b"HTTP/1.1 101 ")
        writer.write(b"beeld")
        assert await asyncio.wait_for(reader.readexactly(5), 5) == b"beeld"
        sent = ds.heads[0].decode()
        assert sent.startswith(f"GET {PATH} HTTP/1.1\r\n")
        assert f"Host: {OWN}\r\n" in sent  # het eigen adres: de container vergelijkt Origin
        assert f"origin: http://{OWN}\r\n" in sent
        assert "sec-websocket-protocol: selkies\r\n" in sent
        assert "Authorization: Basic cGxhdGZvcm06Z2VoZWlt\r\n" in sent  # platform:geheim
        assert f"X-Forwarded-Host: {OWN}\r\n" in sent
        assert "X-Forwarded-Proto: http\r\n" in sent
        assert "X-Forwarded-For: 127.0.0.1\r\n" in sent
        lowered = sent.lower()
        for gone in ("cookie", "platform_session", "aGFjazpoYWNr".lower(), "6.6.6.6"):
            assert gone not in lowered
        # Office telt hem niet mee
        assert tunnel.counts()["total"] == 0
        assert sum(1 for t in tunnel._open if t.own is not None and t.state == "open") == 1
        writer.close()
        for _ in range(100):
            if not tunnel._open:
                break
            await asyncio.sleep(0.02)
        assert not tunnel._open


@pytest.mark.parametrize("impl", IMPLEMENTATIONS, ids=lambda impl: impl.__name__)
async def test_weigeringen(tmp_path, monkeypatch, ds, impl, browser):  # noqa: F811
    configure, _ = browser
    async with public(settings(tmp_path), impl, monkeypatch) as listener:
        assert await refused(listener, upgrade(Origin="http://elders.test")) == 403
        assert await refused(listener, upgrade(Origin=f"https://{OWN}")) == 403  # ander schema
        assert await refused(listener, upgrade(Origin="null")) == 403
        assert await refused(listener, upgrade(Cookie=f"{gate.COOKIE}=vals")) == 401
        configure(url="")  # adres wel, container niet
        assert await refused(listener, upgrade()) == 503
        plugins.reset_cache()  # uit: dan is het gewoon geen office-pad
        assert await refused(listener, upgrade()) == 404
    assert ds.heads == []


@pytest.mark.parametrize("impl", IMPLEMENTATIONS[:1], ids=lambda impl: impl.__name__)
async def test_grenzen(tmp_path, monkeypatch, ds, impl, browser):  # noqa: F811
    monkeypatch.setattr(tunnel, "OWN_MAX_TUNNELS_USER", 2)
    async with public(settings(tmp_path), impl, monkeypatch) as listener:
        open_ = []
        for _ in range(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
            writer.write(upgrade())
            assert (await head_of(reader)).startswith(b"HTTP/1.1 101 ")
            open_.append(writer)
        assert await refused(listener, upgrade()) == 429
        for writer in open_:
            writer.close()


@pytest.mark.parametrize("impl", IMPLEMENTATIONS[:1], ids=lambda impl: impl.__name__)
async def test_uitloggen_sluit_meteen(tmp_path, monkeypatch, ds, impl, browser):  # noqa: F811
    _, forgotten = browser
    async with public(settings(tmp_path), impl, monkeypatch) as listener:
        reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
        writer.write(upgrade())
        assert (await head_of(reader)).startswith(b"HTTP/1.1 101 ")
        assert tunnel.close_login(uuid.uuid4()) == 0  # een andere login: niets
        assert tunnel.close_login(FAMILY) == 1
        assert FAMILY in forgotten  # de cache van de browser vergeet hem ook
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()


@pytest.mark.parametrize("impl", IMPLEMENTATIONS[:1], ids=lambda impl: impl.__name__)
async def test_geen_recht_meer_sluit_bij_de_controle(
    tmp_path,
    monkeypatch,
    ds,  # noqa: F811
    impl,
    browser,
):
    monkeypatch.setattr(tunnel, "RECHECK_SECONDS", 0.05)
    async with public(settings(tmp_path), impl, monkeypatch) as listener:
        reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
        writer.write(upgrade())
        assert (await head_of(reader)).startswith(b"HTTP/1.1 101 ")

        async def no(app, settings, user):
            return False

        monkeypatch.setattr(gate, "still", no)
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()
