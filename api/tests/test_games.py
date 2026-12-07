"""Games (plugin games, docs/games.md): een bibliotheek Games zonder scan, de lijst met spellen
(grootte, bestanden, hoesje), de torrents-soort game en uit = weg."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import games, plugins
from app.arr import torrents, tpb
from app.main import app
from app.models import Job
from app.plugins import catalog, runtime
from tests.test_files import mkdir
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import code, make, people  # noqa: F401
from tests.test_media_scanner import upload, world  # noqa: F401
from tests.test_media_sessions import maker
from tests.test_shares import share_with

pytestmark = pytest.mark.anyio
API = "/api/v1/games"


def test_manifest_en_hoesjes():
    p = catalog.by_id()["games"]
    assert p.builtin and p.default_on and not p.migrations and not p.tasks
    assert games.is_cover("Cover.JPG") and games.is_cover("folder.png")
    assert not games.is_cover("cover.txt") and not games.is_cover("screenshot.jpg")
    assert torrents.CATEGORIES["game"] == (1000, 4000) and tpb.CATS["game"].startswith("401")


@pytest.fixture
async def rt(people, client):  # noqa: F811
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_bibliotheek_games_zonder_scan(people, client, rt):  # noqa: F811
    p = people
    lib = await mkdir(client, p["jonas"], p["top"], "Games")
    zelda = await mkdir(client, p["jonas"], lib, "Zelda")
    await upload(client, p["jonas"], zelda, "game.iso", b"z" * 300)
    await upload(client, p["jonas"], zelda, "cover.jpg", b"\xff\xd8\xff" + b"j" * 50)
    sub = await mkdir(client, p["jonas"], zelda, "Saves")
    await upload(client, p["jonas"], sub, "save.dat", b"s" * 7)
    await upload(client, p["jonas"], lib, "tetris.nes", b"t" * 40)

    r = await make(client, p["jonas"], lib, kind="games", copies=2)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["kind"], body["scan_state"], body["copies"]) == ("games", "idle", 2)
    async with maker(p["settings"])() as session:
        job = await session.scalar(select(Job).where(Job.key == f"media.scan:{body['id']}"))
    assert job is None  # geen scan

    shelves = (await client.get(API, headers=p["jonas"])).json()
    assert len(shelves) == 1 and shelves[0]["name"] == "Games" and shelves[0]["mine"]
    by_name = {g["name"]: g for g in shelves[0]["games"]}
    assert set(by_name) == {"Zelda", "tetris.nes"}
    assert (by_name["Zelda"]["dir"], by_name["Zelda"]["files"], by_name["Zelda"]["size"]) == (
        True, 3, 300 + 53 + 7,
    )  # fmt: skip
    assert (by_name["tetris.nes"]["dir"], by_name["tetris.nes"]["size"]) == (False, 40)
    assert shelves[0]["size"] == 400
    # Bas ziet niets, tot Jonas de map deelt
    assert (await client.get(API, headers=p["bas"])).json() == []
    await share_with(client, p["jonas"], lib, user_id=p["bas_id"], permission="read")
    shelves = (await client.get(API, headers=p["bas"])).json()
    assert len(shelves) == 1 and not shelves[0]["mine"] and not shelves[0]["can_edit"]


async def test_games_uit(people, client, rt):  # noqa: F811
    p = people
    async with maker(p["settings"])() as session:
        await plugins.store(session, "games", enabled=False)
    await rt.refresh()
    assert (await client.get(API, headers=p["jonas"])).status_code == 404
    lib = await mkdir(client, p["jonas"], p["top"], "Spellen")
    r = await make(client, p["jonas"], lib, kind="games")
    assert r.status_code == 409 and code(r) == "media_games_off"
