"""De meter van Inzichten: elke minuut een meetpunt van het systeem in insight_sample.

Alleen als de plugin `inzichten` aan staat (een `task` in het manifest). Per ronde:

- per node (elk proces meet zijn eigen machine): processor, belasting, geheugen, schijf van
  data_dir, het geheugen van de app, en de streams die dit proces bedient;
- één keer voor het hele platform (node "*", via singleton.once, dus één node per ronde):
  de grootte van de database en de wachtrij. Elk uur ook het aantal accounts, bestanden en de
  totale opslag (een telling over grote tabellen: niet elke minuut). Elke node heeft een eigen
  ronde van een minuut en het slot houdt ze alleen uit elkaar: staat het punt "*" van deze
  minuut er al, dan deed een andere node dit deel al en slaat deze het over. Anders toetste
  het cluster de drempels drie keer per minuut, op telkens iets andere waarden.

Elk uur vat de meter het vorige uur samen (res "h", gemiddelde per node en meting) en ruimt hij
op: punten per minuut na RAW_KEEP, uren na HOUR_KEEP. Alles in een paar kleine query's per
minuut, buiten elk verzoek om (richtlijn 5).
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import dbdialect, singleton
from app.config import Settings
from app.db import get_engine
from app.insights import alerts
from app.models import Blob, InsightSample, Job, Node, User

log = logging.getLogger("platform.insights")

EVERY_S = 60.0
RAW_KEEP = timedelta(hours=49)
HOUR_KEEP = timedelta(days=400)
PLATFORM = "*"


# --- Meten op deze machine -----------------------------------------------------------------


class Cpu:
    """Processor in % tussen twee metingen, uit /proc/stat (in een LXC met lxcfs: die van de
    container)."""

    def __init__(self) -> None:
        self.last: tuple[int, int] | None = None

    @staticmethod
    def _read() -> tuple[int, int] | None:
        try:
            with open("/proc/stat") as f:
                parts = [int(x) for x in f.readline().split()[1:]]
        except (OSError, ValueError):
            return None
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        return sum(parts), idle

    def pct(self) -> float | None:
        now = self._read()
        if now is None:
            return None
        before, self.last = self.last, now
        if before is None:
            return None
        total, idle = now[0] - before[0], now[1] - before[1]
        if total <= 0:
            return None
        return round(100.0 * (total - idle) / total, 2)


def _meminfo() -> dict[str, int]:
    found: dict[str, int] = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                found[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return found


def _rss() -> float | None:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return float(int(line.split()[1]) * 1024)
    except (OSError, ValueError):
        pass
    return None


def _streams() -> float | None:
    try:
        from app.media import runtime

        bound = runtime.app()
        if bound is None:
            return None
        table = runtime.media_state(bound).sessions
        return float(len(table.open())) if table is not None else 0.0
    except Exception:  # noqa: BLE001 - media uit of nog niet gestart
        return None


def disk_metrics(path: Path) -> dict[str, float]:
    """Vrije ruimte van data_dir. In het cluster is dat de FUSE-mount van SeaweedFS: daar kan
    statfs lang duren, dus nooit in de event loop (zie Meter.disk)."""
    try:
        disk = shutil.disk_usage(path)
    except OSError:
        return {}
    found = {"disk_free": float(disk.free)}
    if disk.total:
        found["disk_pct"] = round(100.0 * disk.used / disk.total, 2)
    return found


def local_metrics(settings: Settings, cpu: Cpu) -> dict[str, float]:
    found: dict[str, float | None] = {"cpu_pct": cpu.pct(), "rss_bytes": _rss()}
    try:
        found["load1"] = round(os.getloadavg()[0], 2)
    except OSError:
        pass
    mem = _meminfo()
    if mem.get("MemTotal"):
        used = mem["MemTotal"] - mem.get("MemAvailable", mem.get("MemFree", 0))
        found["mem_bytes"] = float(used)
        found["mem_pct"] = round(100.0 * used / mem["MemTotal"], 2)
    found["streams"] = _streams()
    return {k: float(v) for k, v in found.items() if v is not None}


# --- Meten voor het hele platform ----------------------------------------------------------


async def platform_metrics(
    session: AsyncSession, settings: Settings, hourly: bool
) -> dict[str, float]:
    from app import usage

    found: dict[str, float] = {}
    found["db_bytes"] = float(await usage.database_bytes(session, settings))
    rows = (
        await session.execute(
            select(Job.status, func.count())
            .where(Job.status.in_(("queued", "running")))
            .group_by(Job.status)
        )
    ).all()
    counts = dict(rows)
    found["jobs_queued"] = float(counts.get("queued", 0))
    found["jobs_running"] = float(counts.get("running", 0))
    hour_ago = datetime.now(UTC) - timedelta(hours=1)
    found["jobs_failed"] = float(
        await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == "failed", Job.finished_at >= hour_ago)
        )
        or 0
    )
    if hourly:
        found["users"] = float(await session.scalar(select(func.count()).select_from(User)) or 0)
        found["files"] = float(
            await session.scalar(
                select(func.count())
                .select_from(Node)
                .where(Node.kind == "file", Node.deleted_at.is_(None))
            )
            or 0
        )
        found["blob_bytes"] = float(
            await session.scalar(select(func.coalesce(func.sum(Blob.size), 0))) or 0
        )
    return found


# --- Opslaan, samenvatten, opruimen --------------------------------------------------------


def minute_of(at: datetime) -> datetime:
    return at.replace(second=0, microsecond=0)


async def store(
    session: AsyncSession, at: datetime, node: str, values: dict[str, float], res: str = "m"
) -> None:
    if not values:
        return
    # In één keten, zodat de wachter van Keuze 3 (test_search_no_replace) de tabel ziet
    dialect = dbdialect.of(session)
    excluded = dialect.insert(InsightSample).excluded
    await session.execute(
        dialect.insert(InsightSample)
        .values(
            [
                {"at": at, "res": res, "node": node[:64], "metric": k, "value": v}
                for k, v in values.items()
            ]
        )
        .on_conflict_do_update(
            index_elements=["at", "res", "node", "metric"], set_={"value": excluded.value}
        )
    )


async def _done(session: AsyncSession, at: datetime) -> bool:
    """Deed een andere node het deel voor het hele platform van deze minuut al?"""
    found = await session.scalar(
        select(InsightSample.metric)
        .where(InsightSample.at == at, InsightSample.res == "m", InsightSample.node == PLATFORM)
        .limit(1)
    )
    return found is not None


async def summarize(session: AsyncSession, hour: datetime) -> int:
    """Het uur [hour, hour+1u) als één punt per node en meting (res "h", het gemiddelde).
    Opnieuw doen schrijft hetzelfde: veilig na een herstart of op twee nodes."""
    rows = (
        await session.execute(
            select(InsightSample.node, InsightSample.metric, func.avg(InsightSample.value))
            .where(
                InsightSample.res == "m",
                InsightSample.at >= hour,
                InsightSample.at < hour + timedelta(hours=1),
            )
            .group_by(InsightSample.node, InsightSample.metric)
        )
    ).all()
    per_node: dict[str, dict[str, float]] = {}
    for node, metric, value in rows:
        per_node.setdefault(node, {})[metric] = float(value or 0)
    for node, values in per_node.items():
        await store(session, hour, node, values, res="h")
    return len(rows)


async def prune(session: AsyncSession, now: datetime) -> None:
    await session.execute(
        delete(InsightSample).where(InsightSample.res == "m", InsightSample.at < now - RAW_KEEP)
    )
    await session.execute(
        delete(InsightSample).where(InsightSample.res == "h", InsightSample.at < now - HOUR_KEEP)
    )


class Meter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.cpu = Cpu()
        self.cpu.pct()  # eerste meting: de volgende geeft een verschil
        self.summarized: datetime | None = None
        # De meting van de schijf loopt in een thread; hangt ze (FUSE), dan start er geen tweede
        # en meet de meter de rest gewoon verder.
        self.disk_job: asyncio.Future[dict[str, float]] | None = None
        self.maker: Any = async_sessionmaker(get_engine(settings), expire_on_commit=False)

    async def disk(self) -> dict[str, float]:
        """De vrije ruimte, zonder de event loop te blokkeren: hoogstens 2 s wachten op een
        nieuwe meting; anders niets voor deze minuut (de lopende meting blijft lopen)."""
        if self.disk_job is None or self.disk_job.done():
            self.disk_job = asyncio.ensure_future(
                asyncio.to_thread(disk_metrics, Path(self.settings.data_dir))
            )
        try:
            return await asyncio.wait_for(asyncio.shield(self.disk_job), 2.0)
        except TimeoutError:
            log.warning(
                "Inzichten: de vrije ruimte van %s antwoordt niet binnen 2 s",
                self.settings.data_dir,
            )
            return {}
        except Exception:  # noqa: BLE001 - een meting minder, de rest gaat door
            return {}

    async def once(self, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        at = minute_of(now)
        local = local_metrics(self.settings, self.cpu)
        local.update(await self.disk())
        async with self.maker() as session:
            await store(session, at, self.settings.node_name, local)
            await session.commit()
        hour = now.replace(minute=0, second=0, microsecond=0)
        hourly = self.summarized != hour
        async with singleton.once(self.settings, "inzichten-meter") as mine:
            if not mine:
                return
            async with self.maker() as session:
                if await _done(session, at):
                    return
                values = await platform_metrics(session, self.settings, hourly)
                await store(session, at, PLATFORM, values)
                await alerts.evaluate(session, now)
                if hourly:
                    await summarize(session, hour - timedelta(hours=1))
                    await prune(session, now)
                await session.commit()
            self.summarized = hour


async def serve(settings: Settings) -> None:
    """De taak van de plugin: meten tot ze geannuleerd wordt (plugin uit)."""
    meter = Meter(settings)
    while True:
        try:
            await meter.once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - één ronde mislukt: de volgende probeert opnieuw
            log.exception("Inzichten: meten mislukt")
        await asyncio.sleep(EVERY_S)
