"""Toestel zoeken (plugin toestel-zoeken, routers/toestel_zoeken.py, app/toestel/service.py):
een toestel aanmelden met een eigen sleutel, plekken en stand melden, opdrachten (rinkelen met een
bericht, stoppen, nu zoeken) ophalen en afhandelen, de stroom voor "direct bereikbaar", alleen
eigen toestellen, uitzetten en verwijderen, opruimen van oude plekken, kaarttegels via de server;
plugin uit = 404."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select

from app.db import Base, get_engine
from app.main import app
from app.models import FindCommand, FindDevice, FindLocation
from app.plugins import catalog, runtime
from app.routers import toestel_zoeken as tz
from app.toestel import service
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/toestel-zoeken"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def code(r) -> str:
    return r.json()["detail"]["code"]


async def register(client, headers, install: str = "installatie-1", **extra) -> tuple[dict, str]:
    body = {
        "install_id": install,
        "name": "Pixel van Jonas",
        "model": "Google Pixel 8",
        "os": "Android 15",
        "app_version": "0.4.0",
        **extra,
    }
    r = await client.post(f"{API}/devices", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    return out["device"], out["token"]


def dev(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def login_other(client, settings, email: str = "ines@example.com", role: str = "user"):
    async with maker(settings)() as session:
        await create_user(session, email, display_name="Ines", role=role)
        await session.commit()
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_migratie_gelijk_aan_het_model(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "find_" in repr(c)] == []


def test_in_de_catalogus():
    p = catalog.by_id()["toestel-zoeken"]
    assert p.builtin and p.default_on and p.migrations == ("0057",)
    assert p.routers == ("app.routers.toestel_zoeken:router",)
    assert p.tasks == ("app.toestel.service:loop",)
    assert {o.key for o in p.options} == {"tiles_url", "tiles_attribution", "keep_days"}
    tiles = next(o for o in p.options if o.key == "tiles_url")
    assert tiles.kind == "url" and "{z}" in str(tiles.default)


async def test_aanmelden_melden_en_overzicht(client, admin, settings, rt):
    headers, _ = admin
    r = await client.get(f"{API}/overview", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["devices"] == [] and r.json()["tiles"] is True
    assert r.json()["attribution"] == "© OpenStreetMap-bijdragers" and r.json()["keep_days"] == 30

    device, token = await register(client, headers)
    assert (
        token.startswith("tz_")
        and device["enabled"] is True
        and device["name"] == "Pixel van Jonas"
    )
    # Alleen de sha256 van de sleutel staat in de database
    async with maker(settings)() as session:
        row = await session.get(FindDevice, uuid.UUID(device["id"]))
        assert row.token_hash == service.hash_token(token) and token not in repr(row.__dict__)

    at = datetime.now(UTC) - timedelta(minutes=2)
    r = await client.post(
        f"{API}/device/report",
        json={
            "lat": 51.05,
            "lon": 3.72,
            "accuracy": 12.5,
            "provider": "fused",
            "at": at.isoformat(),
            "battery": 64,
            "charging": False,
            "network": "wifi",
            "interval_min": 15,
            "direct": True,
        },
        headers=dev(token),
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"commands": []}
    # Zonder plek: alleen de stand (bv. geen toestemming voor de locatie)
    r = await client.post(
        f"{API}/device/report", json={"battery": 63, "problem": "no_permission"}, headers=dev(token)
    )
    assert r.status_code == 200

    r = await client.get(f"{API}/overview", headers=headers)
    d = r.json()["devices"][0]
    assert d["battery"] == 63 and d["network"] == "wifi" and d["direct"] is True
    assert d["problem"] == "no_permission" and d["interval_min"] == 15
    assert d["last"]["lat"] == 51.05 and d["last"]["accuracy"] == 12.5
    assert d["last"]["provider"] == "fused" and d["last"]["reason"] == "schedule"
    assert abs(datetime.fromisoformat(d["last"]["at"]) - at) < timedelta(seconds=1)
    assert d["online"] is False and d["last_seen_at"]

    # Een plek uit de toekomst (verkeerde klok) telt als nu; lat zonder lon kan niet
    future = datetime.now(UTC) + timedelta(days=2)
    r = await client.post(
        f"{API}/device/report",
        json={"lat": 51.06, "lon": 3.73, "at": future.isoformat(), "reason": "app"},
        headers=dev(token),
    )
    assert r.status_code == 200
    r = await client.post(f"{API}/device/report", json={"lat": 51.0}, headers=dev(token))
    assert r.status_code == 422 and code(r) == "toestel_bad_location"
    r = await client.post(f"{API}/device/report", json={"lat": 91, "lon": 3}, headers=dev(token))
    assert r.status_code == 422

    r = await client.get(f"{API}/devices/{device['id']}/locations?hours=24", headers=headers)
    points = r.json()
    assert [p["lat"] for p in points] == [51.05, 51.06]
    assert datetime.fromisoformat(points[1]["at"]) <= datetime.now(UTC) + timedelta(seconds=5)
    assert points[1]["reason"] == "app"

    # Hernoemen; opnieuw aanmelden (zelfde installatie) houdt de naam en geeft een nieuwe sleutel
    r = await client.patch(
        f"{API}/devices/{device['id']}", json={"name": "  Werkgsm  "}, headers=headers
    )
    assert r.status_code == 200 and r.json()["name"] == "Werkgsm"
    r = await client.patch(f"{API}/devices/{device['id']}", json={"name": "   "}, headers=headers)
    assert r.status_code == 422 and code(r) == "toestel_bad_name"
    again, token2 = await register(client, headers, name="Pixel")
    assert again["id"] == device["id"] and again["name"] == "Werkgsm" and token2 != token
    r = await client.post(f"{API}/device/report", json={"battery": 1}, headers=dev(token))
    assert r.status_code == 401 and code(r) == "toestel_token"
    assert (await client.get(f"{API}/device/commands", headers=dev(token2))).status_code == 200
    # Geen sleutel, een JWT of iets anders: 401
    for bad in ({}, headers, {"Authorization": "Bearer tz_onzin"}, {"Authorization": "Basic eA=="}):
        assert (await client.get(f"{API}/device/commands", headers=bad)).status_code == 401


async def test_opdrachten_rinkelen_stoppen_en_zoeken(client, admin, settings, rt):
    headers, _ = admin
    device, token = await register(client, headers)
    url = f"{API}/devices/{device['id']}/commands"

    r = await client.post(
        url, json={"kind": "ring", "message": " Bel  0471 12 34 56 "}, headers=headers
    )
    assert r.status_code == 201, r.text
    ring = r.json()
    assert ring["status"] == "pending" and ring["message"] == "Bel 0471 12 34 56"
    assert (await client.post(url, json={"kind": "wipe"}, headers=headers)).status_code == 422

    # Het toestel haalt ze op (bij een melding of apart): daarna "delivered", niet nog eens
    r = await client.post(f"{API}/device/report", json={"battery": 50}, headers=dev(token))
    got = r.json()["commands"]
    assert [(c["id"], c["kind"], c["message"]) for c in got] == [
        (ring["id"], "ring", "Bel 0471 12 34 56")
    ]
    assert (await client.get(f"{API}/device/commands", headers=dev(token))).json() == {
        "commands": []
    }

    ack = f"{API}/device/commands/{ring['id']}"
    assert (await client.post(ack, json={"status": "busy"}, headers=dev(token))).status_code == 204
    d = (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]
    assert d["commands"][0]["status"] == "busy" and d["commands"][0]["delivered_at"]
    r = await client.post(
        ack, json={"status": "done", "detail": "gestopt op het toestel"}, headers=dev(token)
    )
    assert r.status_code == 204
    d = (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]
    assert (
        d["commands"][0]["status"] == "done"
        and d["commands"][0]["detail"] == "gestopt op het toestel"
    )
    # Een afgeronde opdracht verandert niet meer; die van een ander toestel bestaat niet
    await client.post(ack, json={"status": "failed"}, headers=dev(token))
    d = (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]
    assert d["commands"][0]["status"] == "done"
    other, other_token = await register(client, headers, install="installatie-2")
    r = await client.post(ack, json={"status": "done"}, headers=dev(other_token))
    assert r.status_code == 404

    # Stoppen laat een rinkelopdracht die nog niet opgehaald werd vervallen
    r = await client.post(url, json={"kind": "ring"}, headers=headers)
    second = r.json()["id"]
    r = await client.post(url, json={"kind": "stop"}, headers=headers)
    assert r.status_code == 201 and r.json()["message"] == ""
    got = (await client.get(f"{API}/device/commands", headers=dev(token))).json()["commands"]
    assert [c["kind"] for c in got] == ["stop"]
    async with maker(settings)() as session:
        assert (await session.get(FindCommand, uuid.UUID(second))).status == "expired"

    # Te laat opgehaald: rinkelen na een uur niet meer, nu zoeken wel (tot een dag)
    await client.post(url, json={"kind": "ring"}, headers=headers)
    await client.post(url, json={"kind": "locate"}, headers=headers)
    async with maker(settings)() as session:
        rows = (
            await session.scalars(select(FindCommand).where(FindCommand.status == "pending"))
        ).all()
        for row in rows:
            row.created_at = datetime.now(UTC) - timedelta(hours=2)
        await session.commit()
    got = (await client.get(f"{API}/device/commands", headers=dev(token))).json()["commands"]
    assert [c["kind"] for c in got] == ["locate"]


async def test_alleen_eigen_toestellen_en_geen_gasten(client, admin, settings, rt):
    headers, _ = admin
    device, _token = await register(client, headers)
    ines = await login_other(client, settings)
    assert (await client.get(f"{API}/overview", headers=ines)).json()["devices"] == []
    for method, path, body in (
        ("PATCH", f"/devices/{device['id']}", {"name": "van mij"}),
        ("DELETE", f"/devices/{device['id']}", None),
        ("GET", f"/devices/{device['id']}/locations", None),
        ("POST", f"/devices/{device['id']}/commands", {"kind": "ring"}),
    ):
        r = await client.request(method, f"{API}{path}", json=body, headers=ines)
        assert r.status_code == 404, (method, path, r.text)
    guest = await login_other(client, settings, "gast@example.com", role="guest")
    assert (await client.get(f"{API}/overview", headers=guest)).status_code == 403
    r = await client.post(f"{API}/devices", json={"install_id": "gast-toestel-1"}, headers=guest)
    assert r.status_code == 403
    r = await client.post(f"{API}/devices", json={"install_id": "a/b"}, headers=headers)
    assert r.status_code == 422


async def test_uitzetten_en_verwijderen(client, admin, settings, rt):
    headers, _ = admin
    device, token = await register(client, headers)
    await client.post(f"{API}/device/report", json={"lat": 50.9, "lon": 4.4}, headers=dev(token))
    # Uitgezet in de app: sleutel weg, plekken blijven, geen opdrachten meer
    assert (await client.delete(f"{API}/device", headers=dev(token))).status_code == 204
    d = (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]
    assert d["enabled"] is False and d["last"]["lat"] == 50.9
    r = await client.post(
        f"{API}/devices/{device['id']}/commands", json={"kind": "ring"}, headers=headers
    )
    assert r.status_code == 409 and code(r) == "toestel_off"
    assert (await client.get(f"{API}/device/commands", headers=dev(token))).status_code == 401
    # Weer aanzetten in de app = opnieuw aanmelden
    _, token = await register(client, headers)
    assert (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]["enabled"]

    # Verwijderen op het web: alles weg, de sleutel werkt niet meer
    assert (
        await client.delete(f"{API}/devices/{device['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get(f"{API}/overview", headers=headers)).json()["devices"] == []
    assert (await client.get(f"{API}/device/commands", headers=dev(token))).status_code == 401
    async with maker(settings)() as session:
        assert await session.scalar(select(func.count()).select_from(FindLocation)) == 0


async def next_chunk(gen, seconds: float = 5) -> str:
    return await asyncio.wait_for(anext(gen), seconds)


async def test_stroom_direct_bereikbaar(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    device, token = await register(client, headers)
    device_id = uuid.UUID(device["id"])
    url = f"{API}/devices/{device['id']}/commands"
    first = (await client.post(url, json={"kind": "locate"}, headers=headers)).json()
    async with maker(settings)() as session:
        row = await session.get(FindDevice, device_id)
        user_id, token_hash = row.user_id, row.token_hash

    monkeypatch.setattr(tz, "PING", 0.2)
    gen = tz._stream(settings, device_id, user_id, token_hash)
    assert (await next_chunk(gen)).startswith("retry:")
    # Wat al klaarstond, komt meteen
    chunk = await next_chunk(gen)
    assert chunk.startswith("event: opdracht\n") and first["id"] in chunk
    assert service.online(device_id)
    d = (await client.get(f"{API}/overview", headers=headers)).json()["devices"][0]
    assert d["online"] is True and d["commands"][0]["status"] == "delivered"
    # Stilte: een ping
    assert (await next_chunk(gen)) == ": ping\n\n"
    # Een nieuwe opdracht komt meteen (wake), met het bericht
    ring = (
        await client.post(url, json={"kind": "ring", "message": "Hier!"}, headers=headers)
    ).json()
    chunk = await next_chunk(gen)
    while chunk.startswith(":"):
        chunk = await next_chunk(gen)
    assert ring["id"] in chunk and '"message":"Hier!"' in chunk
    # Opnieuw aangemeld (nieuwe sleutel): deze stroom stopt
    await register(client, headers)
    chunk = await next_chunk(gen)
    while chunk.startswith(":"):
        chunk = await next_chunk(gen)
    assert chunk.startswith("event: uit\n")
    with pytest.raises(StopAsyncIteration):
        await next_chunk(gen)
    assert not service.online(device_id)


async def test_stroom_stopt_bij_verwijderen(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    device, token = await register(client, headers)
    device_id = uuid.UUID(device["id"])
    async with maker(settings)() as session:
        row = await session.get(FindDevice, device_id)
        user_id, token_hash = row.user_id, row.token_hash
    gen = tz._stream(settings, device_id, user_id, token_hash)
    assert (await next_chunk(gen)).startswith("retry:")
    task = asyncio.ensure_future(next_chunk(gen))
    await asyncio.sleep(0.05)
    assert (
        await client.delete(f"{API}/devices/{device['id']}", headers=headers)
    ).status_code == 204
    assert (await task).startswith("event: uit\n")
    await gen.aclose()
    assert not service.online(device_id)
    # Een stroom met een sleutel die niet (meer) geldt: meteen "uit"
    gen = tz._stream(settings, device_id, user_id, token_hash)
    assert (await next_chunk(gen)).startswith("retry:")
    assert (await next_chunk(gen)).startswith("event: uit\n")
    await gen.aclose()
    # Via HTTP: zonder geldige sleutel 401
    assert (await client.get(f"{API}/device/stream", headers=dev(token))).status_code == 401


async def test_opruimen(client, admin, settings, rt):
    headers, _ = admin
    device, token = await register(client, headers)
    device_id = uuid.UUID(device["id"])
    for lat in (50.0, 50.1, 50.2):
        await client.post(f"{API}/device/report", json={"lat": lat, "lon": 4.0}, headers=dev(token))
    await client.post(
        f"{API}/devices/{device['id']}/commands", json={"kind": "ring"}, headers=headers
    )
    old = datetime.now(UTC) - timedelta(days=40)
    async with maker(settings)() as session:
        for row in (await session.scalars(select(FindLocation))).all():
            row.received_at = old
            row.at = old + timedelta(minutes=row.lat * 10)
        for row in (await session.scalars(select(FindCommand))).all():
            row.created_at = old
        await session.commit()
    async with maker(settings)() as session:
        assert await service.prune(session, 30) == 2
        await session.commit()
    async with maker(settings)() as session:
        left = (await session.scalars(select(FindLocation))).all()
        assert [r.lat for r in left] == [50.2]  # de nieuwste blijft altijd
        assert (await session.scalars(select(FindCommand))).one().status == "expired"
        # 0 dagen = alles houden
        assert await service.prune(session, 0) == 0
    assert await service.run_once(settings) is True
    assert service.keep_days({"keep_days": "x"}) == 30 and service.keep_days({"keep_days": -3}) == 0
    assert device_id


async def test_kaarttegels(client, admin, settings, rt, monkeypatch):
    headers, _ = admin
    asked: list[tuple[str, int, int, int]] = []

    async def fake_tile(_settings, template, z, x, y):
        asked.append((template, z, x, y))
        return PNG, "image/png"

    monkeypatch.setattr(tz.tilecache, "tile", fake_tile)
    r = await client.get(f"{API}/tiles/2/1/3", headers=headers)
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert asked == [("https://tile.openstreetmap.org/{z}/{x}/{y}.png", 2, 1, 3)]
    assert (await client.get(f"{API}/tiles/2/4/0", headers=headers)).status_code == 404
    assert (await client.get(f"{API}/tiles/2/1/3")).status_code == 401

    # Leeg: geen kaart (een raster), geen bron
    r = await client.put(
        "/api/v1/admin/plugins/toestel-zoeken/options",
        json={"values": {"tiles_url": "", "keep_days": 7}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    o = (await client.get(f"{API}/overview", headers=headers)).json()
    assert o["tiles"] is False and o["attribution"] is None and o["keep_days"] == 7
    r = await client.get(f"{API}/tiles/2/1/3", headers=headers)
    assert r.status_code == 404 and code(r) == "toestel_tiles_off"


async def test_uit(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/toestel-zoeken/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/overview", headers=headers)).status_code == 404
    assert await service.run_once(settings) is False


def test_sleutel_uit_de_kop():
    assert service.bearer("Bearer tz_abc") == "tz_abc"
    assert service.bearer("bearer  tz_abc ") == "tz_abc"
    assert service.bearer("Bearer eyJhbGciOi") is None
    assert service.bearer("Basic tz_abc") is None
    assert service.bearer(None) is None
    assert service.bearer("Bearer tz_" + "x" * 300) is None
