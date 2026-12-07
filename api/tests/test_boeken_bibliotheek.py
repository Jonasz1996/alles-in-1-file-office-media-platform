"""Een bibliotheek Boeken maken (plugin boeken, docs/boeken.md): soort books, geen scan van
media, kopieën in het cluster (zoals Games), en alleen met de plugin aan."""

from __future__ import annotations

import dataclasses

import pytest
from sqlalchemy import select

from app import plugins
from app.main import app
from app.models import Job
from app.plugins import catalog, runtime
from tests.test_files import mkdir
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_library_api import code, make, people  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/boeken"


@pytest.fixture
async def rt(people, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(catalog, "PLUGINS", tuple(
        dataclasses.replace(p, tasks=()) if p.id == "boeken" else p for p in catalog.PLUGINS
    ))  # fmt: skip
    r = runtime.Runtime(app, people["settings"])
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_bibliotheek_boeken_met_kopieen(people, client, rt):  # noqa: F811
    p = people
    lib = await mkdir(client, p["jonas"], p["top"], "Boeken")
    r = await make(client, p["jonas"], lib, kind="books", copies=2)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["kind"], body["scan_state"], body["copies"]) == ("books", "idle", 2)
    async with maker(p["settings"])() as session:
        job = await session.scalar(select(Job).where(Job.key == f"media.scan:{body['id']}"))
    assert job is None  # media scant hem niet; Boeken leest de map zelf

    overview = (await client.get(API, headers=p["jonas"])).json()
    [shelf] = overview["libraries"]
    assert (shelf["id"], shelf["copies"], shelf["mine"]) == (body["id"], 2, True)
    # Het aantal kopieën aanpassen (alleen een beheerder), zoals bij elke bibliotheek
    r = await client.patch(f"/api/v1/media/libraries/{body['id']}", json={"copies": 3},
                           headers=p["jonas"])  # fmt: skip
    assert r.status_code == 200 and r.json()["copies"] == 3
    r = await client.patch(f"/api/v1/media/libraries/{body['id']}", json={"copies": 1},
                           headers=p["bas"])  # fmt: skip
    assert r.status_code in (403, 404)
    # Een gewone gebruiker ziet hem niet
    assert (await client.get(API, headers=p["bas"])).json()["libraries"] == []


async def test_boeken_uit(people, client, rt):  # noqa: F811
    p = people
    async with maker(p["settings"])() as session:
        await plugins.store(session, "boeken", enabled=False)
    await rt.refresh()
    assert (await client.get(API, headers=p["jonas"])).status_code == 404
    lib = await mkdir(client, p["jonas"], p["top"], "Boeken")
    r = await make(client, p["jonas"], lib, kind="books")
    assert r.status_code == 409 and code(r) == "media_books_off"
