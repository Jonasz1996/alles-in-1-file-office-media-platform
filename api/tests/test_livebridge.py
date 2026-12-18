"""Live gebeurtenissen tussen de nodes (app/livebridge.py): zonder database de codering en het
afleveren, met PostgreSQL (marker pg) twee bruggen zoals op twee nodes."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from app import events, livebridge
from app.config import Settings
from app.nc import etags


def test_een_kleine_gebeurtenis_gaat_heel_mee():
    user = uuid.uuid4()
    msg = json.loads(livebridge.encode("a", {user}, "node.created", {"id": "x"}))
    assert msg == {"o": "a", "u": [user.hex], "t": "node.created", "d": {"id": "x"}}


def test_te_groot_wordt_opnieuw_laden_voor_die_gebruikers():
    user = uuid.uuid4()
    data = {"ids": [str(uuid.uuid4()) for _ in range(500)]}
    payload = livebridge.encode("a", {user}, "node.deleted", data)
    assert len(payload.encode()) <= livebridge.MAX_PAYLOAD
    assert json.loads(payload) == {"o": "a", "u": [user.hex], "r": 1}


def test_te_veel_gebruikers_wordt_opnieuw_laden_voor_iedereen():
    users = {uuid.uuid4() for _ in range(400)}
    assert json.loads(livebridge.encode("a", users, "x", {})) == {"o": "a", "r": 1}


def test_publish_gaat_ook_naar_de_outbox(monkeypatch):
    seen = []
    monkeypatch.setattr(events, "outbox", lambda *args: seen.append(args))
    user = uuid.uuid4()
    events.publish(iter([user, user]), "x", {"a": 1})
    assert seen == [({user}, "x", {"a": 1})]


@pytest.mark.anyio
async def test_eigen_meldingen_overslaan_andere_afleveren():
    bridge = livebridge.Bridge("postgresql://niet-gebruikt", origin="hier")
    user = uuid.uuid4()
    with events.hub.subscribe(user) as sub:
        bridge._on_notify(None, 0, "", livebridge.encode("hier", {user}, "x", {"i": 1}))
        assert sub.queue.empty()
        bridge._on_notify(None, 0, "", livebridge.encode("daar", {user}, "x", {"i": 2}))
        assert sub.queue.get_nowait() == {"type": "x", "data": {"i": 2}}
        bridge._on_notify(None, 0, "", "geen json")  # breekt niets
    assert bridge.received == 1


@pytest.mark.anyio
async def test_opnieuw_laden_laat_afhaken_en_vernieuwt_de_etags():
    bridge = livebridge.Bridge("postgresql://niet-gebruikt", origin="hier")
    user, ander = uuid.uuid4(), uuid.uuid4()
    boot = etags.BOOT
    with events.hub.subscribe(user) as sub, events.hub.subscribe(ander) as other:
        bridge._on_notify(None, 0, "", json.dumps({"o": "daar", "u": [user.hex], "r": 1}))
        assert [e async for e in sub] == []  # afgehaakt
        assert events.hub.listeners(ander) == 1
        assert other.queue.empty()
    assert etags.BOOT != boot


def test_dsn_zonder_driver():
    dsn = livebridge.dsn_of("postgresql+asyncpg://u:p%40w@db:5432/platform")
    assert dsn == "postgresql://u:p%40w@db:5432/platform"


def test_alleen_op_postgresql(tmp_path):
    assert livebridge.maybe_start(Settings(data_dir=tmp_path, database_url="")) is None


# -- met PostgreSQL: twee bruggen op dezelfde database, zoals twee nodes


async def _wait(cond, seconds: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not cond():
        assert asyncio.get_running_loop().time() < deadline, "duurde te lang"
        await asyncio.sleep(0.02)


@pytest.mark.anyio
@pytest.mark.pg
async def test_twee_nodes_zien_elkaars_gebeurtenissen(settings, monkeypatch):
    monkeypatch.setattr(livebridge, "CHECK_S", 0.05)
    monkeypatch.setattr(livebridge, "RETRY_FIRST_S", 0.05)
    dsn = livebridge.dsn_of(settings.db_url)
    node1, node2 = livebridge.Bridge(dsn, "node1"), livebridge.Bridge(dsn, "node2")
    node1.start()
    node2.start()
    try:
        await asyncio.wait_for(node1.listening.wait(), 10)
        await asyncio.wait_for(node2.listening.wait(), 10)
        user = uuid.uuid4()
        with events.hub.subscribe(user) as sub:
            node1.send({user}, "node.created", {"id": "x", "naam": "één"})
            event = await asyncio.wait_for(sub.queue.get(), 10)
            assert event == {"type": "node.created", "data": {"id": "x", "naam": "één"}}
            # node1 ziet zijn eigen melding niet terug: geen tweede keer
            await asyncio.sleep(0.3)
            assert sub.queue.empty()
            assert node1.received == 0 and node2.received == 1

            # De verbinding van node2 valt weg (failover): opnieuw luisteren, en wie via node2
            # verbonden was, haakt af en laadt opnieuw
            import asyncpg

            admin = await asyncpg.connect(dsn)
            try:
                await admin.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE application_name = 'platform-live' AND query LIKE 'LISTEN%'"
                )
            finally:
                await admin.close()
            await asyncio.wait_for(anext(aiter(sub), "afgehaakt"), 10)
        await _wait(lambda: node1.listening.is_set() and node2.listening.is_set())
        with events.hub.subscribe(user) as sub:
            node1.send({user}, "x", {"weer": True})
            assert (await asyncio.wait_for(sub.queue.get(), 10))["data"] == {"weer": True}
    finally:
        await node1.stop()
        await node2.stop()
    assert events.outbox is None
