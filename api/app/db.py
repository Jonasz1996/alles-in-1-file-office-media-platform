import asyncio
import errno
import logging
import sqlite3
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, MissingGreenlet
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.util import await_only

from app import dbgate
from app.config import Settings, get_settings

log = logging.getLogger("platform.db")


class Base(DeclarativeBase):
    pass


# Op elke verbinding met de database (Keuze 64, K1-03; bouwontwerp fase 6, "Het wissen"):
# - secure_delete: wat gewist wordt, zet SQLite op nul, ook in vrije pagina's. Debian bouwt
#   SQLite al met SECURE_DELETE (3.46.1 in python:3.12-slim); dit maakt het onafhankelijk van de
#   bouw.
# - temp_store=MEMORY: een sortering zonder index en een tijdelijke tabel blijven in het
#   geheugen. Anders schrijft SQLite die rijen naar een tijdelijk bestand op schijf, buiten de
#   database en de WAL.
PRIVACY = ("PRAGMA secure_delete=1", "PRAGMA temp_store=2")


def privacy(conn) -> None:
    """De pragma's van PRIVACY op een DBAPI-verbinding (sqlite3, of de adapter van aiosqlite).
    Ook voor een verbinding buiten de pool: tests/test_db_pragmas.py loopt ze allemaal na."""
    cur = conn.cursor()
    for sql in PRIVACY:
        cur.execute(sql)
    cur.close()


@lru_cache
def _engine(url: str) -> AsyncEngine:
    # hide_parameters: een DBAPIError (database is locked, schijf vol) zet de parameters niet
    # in zijn tekst, dus ook de zoekvraag q en bestandsnamen niet in de log (review Z0,
    # veilig F6)
    # pool_pre_ping niet bij SQLite: een verbinding met een bestand valt niet weg, en de ping
    # (SELECT 1) kostte met aiosqlite bij elk verzoek vier keer heen en weer naar zijn thread
    # (review golf 1 van fase 6, H2)
    sqlite = url.startswith("sqlite")
    engine = create_async_engine(url, pool_pre_ping=not sqlite, hide_parameters=True)
    if sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(conn, _record):
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            # Het checkpoint van de WAL niet in een COMMIT, terwijl die het schrijfslot heeft:
            # dat doet de checkpointer van app/dbgate.py, op een eigen verbinding
            cur.execute("PRAGMA wal_autocheckpoint=0")
            cur.close()
            privacy(conn)

        # Eén schrijver tegelijk, op volgorde (de nacontrole van golf 4, app/dbgate.py)
        dbgate.install(engine)
    else:
        event.listen(engine.sync_engine, "do_connect", _connect_with_retry)

    return engine


# --- Een korte hapering van de database (bugfixronde 8/12, punt 3) ----------------------------
#
# In het cluster wijst PLATFORM_DATABASE_URL naar het VIP van de database (Patroni). Verhuist
# dat VIP of start PostgreSQL opnieuw, dan weigert het een paar seconden verbindingen (Jonas
# 8-12: "Fout 500" bij Afvalkalender toevoegen, de DB-VIP weigerde even). Een nieuwe verbinding
# probeert het daarom opnieuw: na 0,2 s, dan steeds het dubbele tot 2 s, samen hooguit
# CONNECT_RETRY_S, elke poging hooguit CONNECT_TIMEOUT_S (asyncpg wacht anders 60 s op een VIP
# dat niet antwoordt). Een verbinding uit de pool die weg is, vangt pool_pre_ping op: die maakt
# dan een nieuwe, met dezelfde herkansing. Blijft de database weg, dan wordt de fout een 503
# met een duidelijke melding (unavailable, app/main.py) in plaats van een kale 500.

CONNECT_RETRY_S = 15.0
CONNECT_TIMEOUT_S = 5.0
_RETRY_FIRST = 0.2
_RETRY_MAX = 2.0
UNAVAILABLE = "De database is even niet bereikbaar. Probeer het zo opnieuw."
# Netwerkfouten die vanzelf overgaan (een VIP dat verhuist, een node die herstart)
_DOWN_ERRNOS = frozenset(
    {
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.ECONNABORTED,
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
        errno.EHOSTDOWN,
        errno.ENETDOWN,
        errno.ETIMEDOUT,
        errno.EPIPE,
    }
)
# PostgreSQL: 08xxx = verbinding; 57P01-03 = stopt of start (nog) op; 53300 = te veel
# verbindingen. Een verkeerd wachtwoord (28P01) of een ontbrekende database gaat niet over.
_DOWN_STATES = ("57P01", "57P02", "57P03", "53300")
_down_since: list[float] = []


def transient(exc: BaseException | None) -> bool:
    """Gaat deze fout bij het verbinden vanzelf over (de database even weg of vol)?"""
    if exc is None:
        return False
    if isinstance(exc, ConnectionError | TimeoutError):
        return True
    if isinstance(exc, OSError):
        return exc.errno in _DOWN_ERRNOS
    state = str(getattr(exc, "sqlstate", "") or "")
    return state.startswith("08") or state in _DOWN_STATES


class DatabaseUnavailable(ConnectionError):
    """De database bleef weg, ook na de herkansingen bij het verbinden. Een ConnectionError
    (dus een OSError), zoals de fout van asyncpg die erachter zit: wie OSError opvangt (de
    lussen van achtergrondtaken, plugins.read_or_none), vangt deze ook op."""


def unavailable(exc: BaseException) -> bool:
    """Kwam deze fout doordat de database even niet te bereiken was? Dan een 503 met
    UNAVAILABLE in plaats van een kale 500 (errors.database_down): na de herkansingen bij het
    verbinden, of een verbinding die midden in een verzoek wegviel."""
    if isinstance(exc, DatabaseUnavailable):
        return True
    if isinstance(exc, DBAPIError):
        return bool(exc.connection_invalidated) or transient(exc.orig)
    return False


def _pause(seconds: float) -> None:
    try:
        await_only(asyncio.sleep(seconds))
    except MissingGreenlet:  # een synchrone engine buiten asyncio: gewoon wachten
        time.sleep(seconds)


def _connect_with_retry(dialect: Any, _record: Any, cargs: Any, cparams: dict[str, Any]) -> Any:
    """Haak do_connect van SQLAlchemy: verbinden, bij een fout die vanzelf overgaat opnieuw
    (zie boven). Draait in de greenlet van de async engine, dus wachten kan met await_only."""
    if dialect.driver == "asyncpg":
        cparams.setdefault("timeout", CONNECT_TIMEOUT_S)
    start = time.monotonic()
    wait = _RETRY_FIRST
    while True:
        try:
            conn = dialect.connect(*cargs, **cparams)
        except Exception as exc:
            if not transient(exc):
                raise
            left = CONNECT_RETRY_S - (time.monotonic() - start)
            if left <= 0:
                raise DatabaseUnavailable(f"{type(exc).__name__}: {exc}") from exc
            if not _down_since:
                _down_since.append(start)
                log.warning(
                    "Database niet bereikbaar (%s: %s); opnieuw proberen, hooguit %.0f s",
                    type(exc).__name__,
                    exc,
                    CONNECT_RETRY_S,
                )
            _pause(min(wait, left))
            wait = min(wait * 2, _RETRY_MAX)
            continue
        if _down_since:
            log.warning("Database weer bereikbaar na %.1f s", time.monotonic() - _down_since[0])
            _down_since.clear()
        return conn


def get_engine(settings: Settings) -> AsyncEngine:
    return _engine(settings.db_url)


async def get_session(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncIterator[AsyncSession]:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]


async def lock_tree(session: AsyncSession) -> None:
    """Op PostgreSQL het slot van de boom (node_lock_tree() van migratie 0013), tot de commit.
    Voor een schrijver die in één transactie met meer dan één statement nodes vastzet (wissen,
    een opnamedatum): anders zet hij ze vast in een andere volgorde dan een verplaatsing erboven
    (die gaat op volgorde van mpath), en dan stopt PostgreSQL er één met 40P01 (review PG13-1).
    Neem het vóór de eerste rij van node in de transactie. Op SQLite niets: daar is maar één
    schrijver. Heeft deze transactie het slot al, dan geen tweede statement. Een savepoint dat
    terugrolt, laat een slot dat erin genomen is los: dan vraagt de volgende aanroep het opnieuw
    (tests/test_pg_tree_lock.py)."""
    if session.get_bind().dialect.name != "postgresql":
        return
    sync = getattr(session, "sync_session", None)  # None: een nagemaakte sessie (tests)
    if sync is not None and _tree_lock_held(sync, session.info.get("tree_lock")):
        return
    await session.execute(text("SELECT node_lock_tree()"))
    if sync is not None:
        session.info["tree_lock"] = sync.get_nested_transaction() or sync.get_transaction()


def _tree_lock_held(sync, taken) -> bool:
    """Is taken (de transactie of het savepoint waarin lock_tree het slot nam) de transactie van
    nu of een erboven? Dan geldt het slot nog. Een savepoint dat terugrolde of klaar is, staat
    niet meer in die rij: dan opnieuw (een tweede keer hetzelfde slot kan altijd)."""
    current = sync.get_nested_transaction() or sync.get_transaction()
    while current is not None:
        if current is taken:
            return True
        current = current.parent
    return False


# --- De WAL leegmaken ------------------------------------------------------------------------
#
# Na een migratie (app/migrate.py, app/cli.py) en eens per uur (app/jobs.py) gaat de WAL leeg:
# met secure_delete staan gewiste bytes dan nergens meer, ook niet in -wal (bouwontwerp §3.1a en
# "Het wissen"). Altijd op een eigen verbinding met busy_timeout 0: met de gewone 5 s laat een
# checkpoint dat op een lezer wacht alle schrijvers ±5 s wachten (K2-08). Eerst PASSIVE, dat het
# schrijfslot niet neemt; dan heeft TRUNCATE bijna niets meer te kopiëren en heeft hij het slot
# maar even. Een lezer of schrijver in de weg: busy = 1, en er wacht niemand.

BACKOFF_FIRST = 0.05  # s: de eerste wachttijd na busy; daarna steeds het dubbele
BACKOFF_MAX = 5.0  # s


@dataclass(frozen=True)
class Checkpoint:
    """De uitkomst van PRAGMA wal_checkpoint: busy 1 als iemand in de weg zat (de WAL is dan
    niet leeg), log de pagina's in de WAL en done hoeveel daarvan in de database staan (-1:
    onbekend). Alleen getallen: zo kan hij in een log."""

    busy: int
    log: int
    done: int


def sqlite_path(url: str) -> Path | None:
    """Het bestand van een SQLite-database, of None (PostgreSQL, in het geheugen)."""
    found = make_url(url)
    name = found.database or ""
    if found.get_backend_name() != "sqlite" or not name or name == ":memory:":
        return None
    if name.startswith("file:"):
        return None
    return Path(name)


def wal_truncate(path: Path) -> Checkpoint:
    """Eén keer de WAL leeg, zonder te wachten (zie boven). Synchroon: in een thread draaien."""
    uri = Path(path).absolute().as_uri() + "?mode=rw"
    con = sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None)
    try:
        privacy(con)
        try:
            con.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            busy, log, done = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.OperationalError as exc:
            # Een ander checkpoint (app/dbgate.py) heeft het slot van het checkpoint
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return Checkpoint(1, -1, -1)
            raise
        return Checkpoint(int(busy), int(log), int(done))
    finally:
        con.close()


async def wal_truncate_retry(path: Path, budget: float) -> Checkpoint:
    """wal_truncate tot busy = 0, opnieuw na 50 ms, dan steeds het dubbele tot 5 s, en hooguit
    budget seconden; de laatste uitkomst. Wachten gebeurt hier, met asyncio.sleep, nooit in
    SQLite."""
    wait = BACKOFF_FIRST
    deadline = time.monotonic() + budget
    while True:
        found = await asyncio.to_thread(wal_truncate, path)
        left = deadline - time.monotonic()
        if not found.busy or left <= 0:
            return found
        await asyncio.sleep(min(wait, left))
        wait = min(wait * 2, BACKOFF_MAX)
