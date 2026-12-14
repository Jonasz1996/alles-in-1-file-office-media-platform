"""/health/ready (storing 6/12): 200 als database en datamap werken, anders 503 met de reden."""

import asyncio

import pytest

from app import main

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def fresh_cache():
    main._READY_CACHE.clear()
    yield
    main._READY_CACHE.clear()


async def test_ready_ok(client):
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {"database": "ok", "data": "ok"}}


async def test_ready_data_hangs(client, monkeypatch):
    monkeypatch.setattr(main, "READY_TIMEOUT", 0.2)
    real = main.os.listdir

    def slow(path):
        import time

        time.sleep(1)
        return real(path)

    monkeypatch.setattr(main.os, "listdir", slow)
    r = await client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["data"] == "geen antwoord"
    assert (await client.get("/health")).status_code == 200  # liveness blijft
    await asyncio.sleep(0.9)


async def test_ready_data_gone(client, settings, monkeypatch):
    def broken(path):
        raise OSError(107, "Transport endpoint is not connected")

    monkeypatch.setattr(main.os, "listdir", broken)
    r = await client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["data"] == "fout 107"
