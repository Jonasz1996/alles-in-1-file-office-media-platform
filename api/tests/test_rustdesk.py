"""RustDesk (plugin rustdesk, docs/rustdesk.md): standaard uit, instellingen nagekeken, status
van hbbs (met cache) en geen toegang voor gasten."""

from __future__ import annotations

import pytest

from app import plugins, rustdesk
from app.main import app
from app.plugins import catalog, runtime
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import people  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/rustdesk"
KEY = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw="


def cfg(**opts):
    return rustdesk.config({"rustdesk": {"enabled": True, "options": opts}})


def test_manifest_en_instellingen():
    p = catalog.by_id()["rustdesk"]
    assert p.builtin and not p.default_on and not p.migrations
    assert (
        cfg(id_server="http://192.168.10.147:21116/", key=f" {KEY} ")["id_server"]
        == "192.168.10.147"
    )
    assert cfg(id_server="rustdesk.jbogaert.be")["id_server"] == "rustdesk.jbogaert.be"
    assert cfg(id_server="a b;rm")["id_server"] == ""
    assert cfg(key=KEY)["key"] == KEY and cfg(key="<script>")["key"] == ""
    assert cfg(web_url="javascript:alert(1)")["web_url"] == ""
    assert cfg(web_url="https://rd.lan/web")["web_url"] == "https://rd.lan/web"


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
        await plugins.store(
            session, "rustdesk", enabled=True, options={"id_server": "rd.lan", "key": KEY}
        )
    await rt.refresh()
    rustdesk.clear()
    calls = []

    async def probe(host, port):
        calls.append((host, port))
        return True

    monkeypatch.setattr(rustdesk, "_probe", probe)
    body = (await client.get(API, headers=p["jonas"])).json()
    assert body == {
        "id_server": "rd.lan",
        "relay_server": "rd.lan:21117",
        "key": KEY,
        "web_url": "",
        "reachable": True,
    }
    await client.get(API, headers=p["bas"])
    assert calls == [("rd.lan", 21116)]
    assert (await client.get(API, headers=p["gijs"])).status_code == 403
