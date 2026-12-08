"""Gaming (plugin gaming, docs/gaming.md): standaard uit, het adres uit de opties, de status van
Moonlight Web (met cache) en geen toegang voor gasten. Jonas 8-12: Moonlight Web ingebed in de
tab, dus de origin van het adres in frame-src van de CSP zolang de plugin aan staat."""

from __future__ import annotations

import httpx
import pytest

from app import gaming, plugins
from app.main import WEB_CSP, app, web_csp
from app.plugins import catalog, runtime
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import people  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/gaming"


def test_manifest_en_adres():
    p = catalog.by_id()["gaming"]
    assert p.builtin and not p.default_on and not p.migrations and not p.tasks
    assert p.frame_option == "url"
    state = {"gaming": {"enabled": True, "options": {"url": "http://192.168.10.147:8080/"}}}
    assert gaming.address(state) == "http://192.168.10.147:8080"
    state = {"gaming": {"enabled": True, "options": {"url": " https://moonlight.example.org/ "}}}
    assert gaming.address(state) == "https://moonlight.example.org"
    for bad in (
        "javascript:alert(1)",
        "ftp://x",
        "",
        "http://",
        # Een login in het adres gaat naar elke gebruiker: nooit
        "https://jonas:geheim@moonlight.example.org",
        # Tekens die de CSP-header zouden openbreken
        "https://moonlight.example.org;script-src *",
    ):
        assert gaming.address({"gaming": {"enabled": True, "options": {"url": bad}}}) == ""


async def test_csp_laat_moonlight_web_toe(settings, client):  # noqa: F811
    async with maker(settings)() as session:
        await plugins.store(
            session, "gaming", enabled=True, options={"url": "https://moonlight.example.org/"}
        )
    csp = web_csp()
    assert "frame-src 'self' https://www.youtube-nocookie.com https://moonlight.example.org;" in csp
    assert csp.replace(" https://moonlight.example.org", "") == WEB_CSP
    async with maker(settings)() as session:
        await plugins.store(session, "gaming", enabled=False)
    assert web_csp() == WEB_CSP


@pytest.fixture
async def rt(people, client):  # noqa: F811
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_status(people, client, rt, monkeypatch):  # noqa: F811
    p = people
    assert (await client.get(API, headers=p["jonas"])).status_code == 404  # standaard uit
    async with maker(p["settings"])() as session:
        await plugins.store(session, "gaming", enabled=True, options={"url": "http://moon:8080"})
    await rt.refresh()
    gaming.clear()
    calls = []

    async def probe(url):
        calls.append(url)
        return True

    monkeypatch.setattr(gaming, "_probe", probe)
    r = await client.get(API, headers=p["jonas"])
    assert r.json() == {"url": "http://moon:8080", "reachable": True}
    await client.get(API, headers=p["bas"])
    assert calls == ["http://moon:8080/"]  # 30 s onthouden
    assert (await client.get(API, headers=p["gijs"])).status_code == 403

    gaming.clear()

    async def down(url):
        raise httpx.ConnectError("weg")

    monkeypatch.setattr(gaming, "_probe", down)
    assert (await client.get(API, headers=p["jonas"])).json()["reachable"] is False
