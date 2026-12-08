"""Bugfixronde 8/12 punt 3: een korte hapering van de database (het VIP van Patroni dat
verhuist, PostgreSQL dat herstart) vangt het verbinden op met herkansingen; blijft de database
weg, dan een 503 met een duidelijke melding in plaats van een kale 500 (app/db.py,
errors.database_down)."""

from __future__ import annotations

import errno
import socket

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app import db
from app.db import get_session
from app.main import app
from tests.factories import code_of

pytestmark = pytest.mark.anyio


class _State(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def test_wat_vanzelf_overgaat():
    assert db.transient(ConnectionRefusedError(errno.ECONNREFUSED, "weg"))
    assert db.transient(TimeoutError())
    assert db.transient(OSError(errno.EHOSTUNREACH, "No route to host"))
    assert db.transient(_State("57P03"))  # the database system is starting up
    assert db.transient(_State("08006"))
    assert db.transient(_State("53300"))  # te veel verbindingen
    assert not db.transient(_State("28P01"))  # verkeerd wachtwoord: gaat niet over
    assert not db.transient(PermissionError(errno.EACCES, "geen rechten"))
    assert not db.transient(OSError(errno.ENOENT, "weg"))
    assert not db.transient(ValueError("iets anders"))
    assert not db.transient(None)


def test_unavailable():
    assert db.unavailable(db.DatabaseUnavailable("ConnectionRefusedError: weg"))
    # Midden in een verzoek: SQLAlchemy markeert de verbinding als weg
    gone = OperationalError("SELECT 1", {}, ConnectionResetError(), connection_invalidated=True)
    assert db.unavailable(gone)
    assert not db.unavailable(IntegrityError("INSERT", {}, ValueError("dubbel")))
    # Een gewone OSError (een download waarvan de client wegvalt) is geen database
    assert not db.unavailable(ConnectionResetError())
    # En DatabaseUnavailable blijft een OSError voor wie die opvangt (lussen, read_or_none)
    assert isinstance(db.DatabaseUnavailable("x"), OSError)


class _Dialect:
    driver = "asyncpg"

    def __init__(self, failures: list[BaseException]) -> None:
        self.failures = failures
        self.calls: list[dict] = []

    def connect(self, *cargs, **cparams):
        self.calls.append(dict(cparams))
        if self.failures:
            raise self.failures.pop(0)
        return "verbinding"


def test_verbinden_probeert_opnieuw(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr(db, "_pause", waits.append)
    dialect = _Dialect([ConnectionRefusedError(), _State("57P03")])
    assert db._connect_with_retry(dialect, None, (), {}) == "verbinding"
    assert len(dialect.calls) == 3 and waits == [0.2, 0.4]
    # asyncpg wacht niet 60 s op een VIP dat niet antwoordt
    assert dialect.calls[0]["timeout"] == db.CONNECT_TIMEOUT_S

    # Gaat het niet vanzelf over, dan meteen de fout zelf
    dialect = _Dialect([_State("28P01")])
    with pytest.raises(_State):
        db._connect_with_retry(dialect, None, (), {})
    assert len(dialect.calls) == 1

    # Na CONNECT_RETRY_S: DatabaseUnavailable, met de oorzaak erachter
    monkeypatch.setattr(db, "CONNECT_RETRY_S", 0.0)
    dialect = _Dialect([ConnectionRefusedError(errno.ECONNREFUSED, "weg")])
    with pytest.raises(db.DatabaseUnavailable) as caught:
        db._connect_with_retry(dialect, None, (), {})
    assert isinstance(caught.value.__cause__, ConnectionRefusedError)


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_een_echte_engine_naar_een_dichte_poort(monkeypatch):
    """Het hele pad met asyncpg: de herkansingen lopen in de greenlet van SQLAlchemy (await,
    geen time.sleep die de event loop stillegt)."""
    monkeypatch.setattr(db, "CONNECT_RETRY_S", 0.5)
    monkeypatch.setattr(db, "_RETRY_FIRST", 0.05)
    engine = db._engine(f"postgresql+asyncpg://x:y@127.0.0.1:{_closed_port()}/z")
    try:
        with pytest.raises(db.DatabaseUnavailable):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


async def test_een_verzoek_krijgt_een_503_met_uitleg(client, monkeypatch):
    async def down():
        raise db.DatabaseUnavailable("ConnectionRefusedError: [Errno 111] 192.168.10.144:5432")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = down
    try:
        r = await client.get("/api/v1/branding")
    finally:
        del app.dependency_overrides[get_session]
    assert r.status_code == 503 and code_of(r) == "db_unavailable"
    assert r.json()["detail"]["message"] == db.UNAVAILABLE
    assert r.headers["retry-after"] == "5"
