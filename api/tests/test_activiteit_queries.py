"""Activiteit zonder verrassingen (BACKLOG punt 41): een vast aantal queries voor GET /activity
en voor het schrijven bij een bulkactie, en een plan dat een index gebruikt."""

from __future__ import annotations

import pytest
from sqlalchemy import event, select

from app import activity
from app.db import get_engine
from app.models import Activity, Node
from tests.factories import maker
from tests.search.plans import assert_plan, pg_stappen
from tests.test_files import mkdir, put
from tests.test_search import count_queries

pytestmark = pytest.mark.anyio

URL = "/api/v1/activity"


async def test_lezen_een_vast_aantal_queries(client, admin, settings):
    headers, _ = admin
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    weinig = await mkdir(client, headers, root, "Weinig")
    veel = await mkdir(client, headers, root, "Veel")
    await put(client, headers, weinig, "a.txt", b"a")
    for i in range(40):
        await put(client, headers, veel, f"b{i}.txt", b"b")

    async def statements(**params):
        with count_queries(settings) as seen:
            r = await client.get(URL, params=params, headers=headers)
        assert r.status_code == 200, r.text
        return seen

    small = await statements(folder=weinig)
    large = await statements(folder=veel)
    assert len(small) == len(large), "\n----\n".join(large)
    assert len(await statements()) <= len(large)
    # Met filters (punt 39) ook
    assert len(await statements(who="others", action="created")) <= len(large)


async def test_schrijven_bij_een_bulkactie(client, admin, settings):
    """record_nodes: een vast aantal queries, of het nu 5 of 1000 nodes zijn (hooguit MAX_ROWS
    regels; de laatste zegt +N)."""
    headers, _ = admin
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    folder = await mkdir(client, headers, root, "Bulk")
    for i in range(10):
        await put(client, headers, folder, f"c{i}.txt", b"c")

    async with maker(settings)() as session:
        nodes = list((await session.scalars(select(Node).where(Node.name.like("c%.txt")))).all())
        assert len(nodes) == 10

        async def queries(batch):
            with count_queries(settings) as seen:
                await activity.record_nodes(session, batch, "moved")
            return seen

        few = await queries(nodes[:5])
        # 1000 nodes: dezelfde tien keer 100, zoals een bulkactie die ze allemaal raakt
        many = await queries([n for _ in range(100) for n in nodes])
        assert len(few) == len(many), "\n----\n".join(many)
        rows = (
            await session.scalars(
                select(Activity).where(Activity.action == "moved").order_by(Activity.id)
            )
        ).all()
        # 5 + de 10 verschillende (de rest zijn dubbele ids); één regel zegt +N
        assert any(r.detail and r.detail.startswith("+") for r in rows)


async def test_het_plan_gebruikt_een_index(client, admin, settings):
    """De vraag van GET /activity (alles wat je ziet, de nieuwste eerst): geen tabel helemaal
    doorlopen en geen tijdelijke sortering; op PostgreSQL geen Seq Scan op activity."""
    headers, _ = admin
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    for i in range(5):
        await put(client, headers, root, f"d{i}.txt", b"d")
    engine = get_engine(settings)
    gezien: list[tuple[str, tuple]] = []

    def bij(conn, cursor, statement, parameters, context, executemany):
        gezien.append((statement, parameters))

    event.listen(engine.sync_engine, "before_cursor_execute", bij)
    try:
        assert (await client.get(URL, headers=headers)).status_code == 200
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", bij)
    sql, args = next(g for g in gezien if "FROM activity" in g[0] and "ORDER BY" in g[0])
    async with maker(settings)() as db:
        if engine.dialect.name == "postgresql":
            stappen = await db.run_sync(lambda s: pg_stappen(s.connection(), sql, args))
            op_activity = [s for s in stappen if s.get("Relation Name") == "activity"]
            assert op_activity, stappen
            assert all(s["Node Type"] != "Seq Scan" for s in op_activity), stappen
            return
        plan = await db.run_sync(lambda s: assert_plan(s.connection(), sql, args))
    assert "ix_activity" in plan.tekst(), plan.tekst()
    assert "USE TEMP B-TREE FOR ORDER BY" not in plan, plan.tekst()


async def test_opruimen_in_stukken(client, admin, settings, monkeypatch):
    """BACKLOG punt 56: de purge van KEEP in stukken van PURGE_CHUNK, met een grens per ronde."""
    import uuid
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app import activity
    from app.db import get_engine
    from app.models import Activity

    monkeypatch.setattr(activity, "PURGE_CHUNK", 7)
    monkeypatch.setattr(activity, "PURGE_ROUNDS", 3)
    now = datetime.now(UTC)
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    owner = uuid.UUID(me["id"])
    async with AsyncSession(get_engine(settings), expire_on_commit=False) as session:
        for i in range(30):
            session.add(Activity(at=now - timedelta(days=100 if i < 25 else 1), owner_id=owner,
                                 node_id=uuid.uuid4(), name=f"f{i}", kind="file",
                                 action="created", mpath=""))  # fmt: skip
        await session.commit()

        async def left() -> int:
            return await session.scalar(
                select(func.count()).select_from(Activity).where(Activity.owner_id == owner)
            )

        # Eén ronde: 3 stukken van 7
        assert await activity.purge(session, now - activity.KEEP) == 21
        assert await left() == 9
        assert await activity.purge(session, now - activity.KEEP) == 4
        assert await left() == 5
        assert await activity.purge(session, now - activity.KEEP) == 0
