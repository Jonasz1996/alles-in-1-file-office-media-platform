"""De wachtrij van de downloader (plugin downloader): wat er loopt, hervatten, afwerken.

De taak `loop` draait op één node tegelijk (app.singleton): ze zet bij het begin wat nog "active"
stond terug in de wachtrij (een herstart of een andere node: de delen in de werkmap blijven, dus
het gaat verder waar het was), en neemt elke seconde links uit de wachtrij tot het maximum
tegelijk (optie). Pauzeren, hervatten en weghalen gebeuren in de database (de API kan op een
andere node draaien): de taak ziet het binnen een seconde en stopt de download.

Klaar: met het vinkje "scannen" eerst door ClamAV (de plugin virusscan; besmet = weg en een
melding), dan naar een map in Bestanden (place_file: rechten, quotum, versies, zoals een upload;
archieven desgewenst uitpakken met de tools) of naar de map pc/ van de plugin, waar de gebruiker
het met de browser ophaalt (na `bewaar_dagen` weg).
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import threading
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import notify, plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.downloader import fetch, links
from app.models import DlItem, DlPackage, User

log = logging.getLogger("platform.downloader")

PLUGIN = "downloader"
DATA = "downloader"
TICK_S = 1.0
CLEAN_EVERY_S = 600.0
MAX_ATTEMPTS = 5
KEEP_DONE = timedelta(days=30)
SCAN_TRIES = 3
VIDEO_TIMEOUT = httpx.Timeout(6 * 3600.0, connect=10.0)
RUNS = ("http", "ftp", "video")


def opts(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
    o = plugins.options_of(state, PLUGIN)

    def num(key: str, default: int, low: int, high: int) -> int:
        try:
            return max(low, min(high, int(o.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "parallel": num("parallel", 3, 1, 10),
        "parts": num("parts", 4, 1, 16),
        "speed_kb": num("speed_kb", 0, 0, 10_000_000),
        "lan": bool(o.get("lan", False)),
        "keep_days": num("keep_days", 7, 1, 365),
        "max_gb": num("max_gb", 0, 0, 100_000),
    }


def root(settings: Settings) -> Path:
    return plugins.state_dir(settings, DATA)


def work_dir(settings: Settings, item_id: uuid.UUID) -> Path:
    return root(settings) / "werk" / str(item_id)


def pc_file(settings: Settings, rel: str) -> Path | None:
    """Het bestand voor de pc (path van een DlItem), als het er (nog) is."""
    base = (root(settings) / "pc").resolve()
    p = (base / rel).resolve()
    if base not in p.parents or not p.is_file():
        return None
    return p


def video_ready(settings: Settings) -> bool:
    from app.youtube import service as yt

    return yt.enabled(settings)


def now() -> datetime:
    return datetime.now(UTC)


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    async with await anyio.open_file(path, "rb") as f:
        while chunk := await f.read(1 << 20):
            yield chunk


def _rm(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


class Done(Exception):
    """Het item is afgehandeld (klaar, mislukt, besmet) en de stand is al bewaard."""


class Runner:
    """De wachtrij van één node (zolang hij het slot heeft)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        self.tasks: dict[uuid.UUID, asyncio.Task] = {}
        self.progress: dict[uuid.UUID, fetch.Progress] = {}
        self.stops: dict[uuid.UUID, threading.Event] = {}
        self.last: dict[uuid.UUID, tuple[float, int]] = {}
        self.gone: set[uuid.UUID] = set()
        self.limiter = fetch.Limiter()
        self.o: dict[str, Any] = opts({})
        self._cleaned = 0.0

    async def run(self) -> None:
        async with self.maker() as s:
            await s.execute(
                update(DlItem).where(DlItem.state == "active").values(state="queued", speed=0)
            )
            await s.commit()
        try:
            while True:
                await self.tick()
                await asyncio.sleep(TICK_S)
        finally:
            for item_id, task in list(self.tasks.items()):
                self.stops[item_id].set()
                task.cancel()
            if self.tasks:
                await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    async def tick(self) -> int:
        """Eén ronde: stand nakijken, voortgang bewaren, nieuwe starten. Geeft hoeveel er
        nieuw starten (voor tests)."""
        loop = asyncio.get_running_loop()
        async with self.maker() as s:
            self.o = opts(await plugins.read(s, fresh=True))
            self.limiter.rate = self.o["speed_kb"] * 1024
            running = list(self.tasks)
            if running:
                rows = dict(
                    (await s.execute(select(DlItem.id, DlItem.state).where(DlItem.id.in_(running))))
                    .tuples()
                    .all()
                )
                for item_id in running:
                    if rows.get(item_id) != "active":
                        if item_id not in rows:
                            self.gone.add(item_id)
                        self.stops[item_id].set()
                        self.tasks[item_id].cancel()
                    elif (p := self.progress.get(item_id)) is not None:
                        t0, b0 = self.last.get(item_id, (loop.time(), p.done))
                        dt = loop.time() - t0
                        speed = int((p.done - b0) / dt) if dt > 0 else 0
                        self.last[item_id] = (loop.time(), p.done)
                        values: dict[str, Any] = {
                            "done_bytes": p.done,
                            "speed": max(0, speed),
                            "parts": p.parts,
                        }
                        if p.size is not None:
                            values["size"] = p.size
                        if p.name:
                            values["name"] = p.name[:255]
                        await s.execute(
                            update(DlItem)
                            .where(DlItem.id == item_id, DlItem.state == "active")
                            .values(**values)
                        )
            free = self.o["parallel"] - len(self.tasks)
            started = 0
            if free > 0:
                t = now()
                picked = (
                    await s.scalars(
                        select(DlItem)
                        .where(
                            DlItem.state == "queued",
                            DlItem.kind.in_(RUNS),
                            (DlItem.next_try_at.is_(None)) | (DlItem.next_try_at <= t),
                        )
                        .order_by(DlItem.created_at, DlItem.position)
                        .limit(free)
                    )
                ).all()
                for item in picked:
                    item.state, item.started_at, item.error = "active", t, None
                    started += 1
                await s.commit()
                for item in picked:
                    self._spawn(item.id)
            else:
                await s.commit()
        if loop.time() - self._cleaned > CLEAN_EVERY_S:
            self._cleaned = loop.time()
            await cleanup(self.settings, self.o["keep_days"], set(self.tasks))
        return started

    def _spawn(self, item_id: uuid.UUID) -> None:
        self.progress[item_id] = fetch.Progress()
        self.stops[item_id] = threading.Event()
        task = asyncio.create_task(self._run(item_id))
        self.tasks[item_id] = task

        def forget(_: asyncio.Task) -> None:
            self.tasks.pop(item_id, None)
            self.progress.pop(item_id, None)
            self.stops.pop(item_id, None)
            self.last.pop(item_id, None)
            if item_id in self.gone:
                self.gone.discard(item_id)
                _rm(work_dir(self.settings, item_id))

        task.add_done_callback(forget)

    async def wait(self) -> None:
        """Wachten tot alles wat loopt klaar is (tests)."""
        while self.tasks:
            await asyncio.gather(*list(self.tasks.values()), return_exceptions=True)

    async def _run(self, item_id: uuid.UUID) -> None:
        async with self.maker() as s:
            item = await s.get(DlItem, item_id)
            pkg = await s.get(DlPackage, item.package_id) if item else None
            if item is None or pkg is None:
                return
            url, kind, mode, attempts = item.url, item.kind, item.mode, item.attempts
        work = work_dir(self.settings, item_id)
        o = self.o
        max_bytes = o["max_gb"] * 1024**3
        progress = self.progress[item_id]
        try:
            path = await asyncio.to_thread(fetch.finished, work) if work.is_dir() else None
            if path is None:
                if kind == "http":
                    path = await fetch.http(
                        url,
                        work,
                        progress,
                        parts=o["parts"],
                        lan=o["lan"],
                        limiter=self.limiter,
                        max_bytes=max_bytes,
                    )
                elif kind == "ftp":
                    path = await asyncio.to_thread(
                        fetch.ftp,
                        url,
                        work,
                        progress,
                        self.stops[item_id],
                        lan=o["lan"],
                        limiter=self.limiter,
                        max_bytes=max_bytes,
                    )
                else:
                    path = await self._video(item_id, url, mode, work)
            await finish(self.settings, self.maker, item_id, path)
        except asyncio.CancelledError:
            raise
        except Done:
            pass
        except fetch.NotAFile:
            if video_ready(self.settings):
                await asyncio.to_thread(_rm, work)
                await self._set(item_id, kind="video", state="queued", error=None, done_bytes=0)
            else:
                await self._fail(item_id, "webpage")
        except fetch.FetchError as exc:
            if exc.retry and attempts + 1 < MAX_ATTEMPTS:
                wait = timedelta(seconds=30 * 2**attempts)
                await self._set(
                    item_id,
                    state="queued",
                    attempts=attempts + 1,
                    next_try_at=now() + wait,
                    error=str(exc)[:300],
                    speed=0,
                )
            else:
                await self._fail(item_id, str(exc))
        except fetch.Stopped:
            pass
        except Exception as exc:  # noqa: BLE001 - één download mislukt, de rest loopt door
            log.exception("downloader: %s mislukt", item_id)
            await self._fail(item_id, f"error: {type(exc).__name__}")

    async def _video(self, item_id: uuid.UUID, url: str, mode: str, work: Path) -> Path:
        from app.youtube import service as yt

        if not yt.enabled(self.settings):
            raise fetch.FetchError("video_off")
        job = str(item_id)
        body = {"url": url, "job": job, "kind": "audio" if mode == "audio" else "video"}
        body["lan"] = self.o["lan"]
        try:
            made = await yt._call(self.settings, "POST", "/video", VIDEO_TIMEOUT, json=body)
        except yt.YoutubeError as exc:
            raise fetch.FetchError("video", detail=str(exc)) from exc
        name = str(made.get("name", "")) if isinstance(made, dict) else ""
        source = yt.out_dir(self.settings) / job / name
        if not name or "/" in name or name.startswith(".") or not source.is_file():
            raise fetch.FetchError("video", detail="geen bestand")
        out = work / "out"
        out.mkdir(parents=True, exist_ok=True)
        target = out / links.clean_name(name)
        await asyncio.to_thread(shutil.move, str(source), str(target))
        await asyncio.to_thread(_rm, yt.out_dir(self.settings) / job)
        return target

    async def _set(self, item_id: uuid.UUID, **values: Any) -> None:
        async with self.maker() as s:
            await s.execute(update(DlItem).where(DlItem.id == item_id).values(**values))
            await s.commit()

    async def _fail(self, item_id: uuid.UUID, error: str) -> None:
        await self._set(item_id, state="failed", error=error[:300], speed=0)
        await tell(self.maker, item_id, "failed", error)


async def tell(maker, item_id: uuid.UUID, state: str, reason: str = "", where: str = "") -> None:
    """De melding (soort download, zoals bij torrents): klaar met een link naar de map,
    mislukt met een link naar de downloader."""
    async with maker() as s:
        item = await s.get(DlItem, item_id)
        if item is None:
            return
        pkg = await s.get(DlPackage, item.package_id)
        link = "/downloader"
        if state == "done" and pkg is not None and pkg.target == "cloud" and pkg.folder_id:
            link = f"/map/{pkg.folder_id}"
        params = {"release": (item.name or links.name_from_url(item.url))[:200], "state": state}
        params["where"] = where[:200]
        if reason:
            params["reason"] = reason[:200]
        await notify.add(s, [item.user_id], "download", params, link)


async def _scan(settings: Settings, maker, path: Path) -> tuple[str, str | None]:
    """("schoon"|"besmet"|"te_groot", handtekening). fetch.FetchError als het niet lukt."""
    from app import virusscan

    async with maker() as s:
        state = await plugins.read(s)
    if not plugins.is_on(state, "virusscan"):
        raise fetch.FetchError("scan_off")
    vo = virusscan._opts(state)
    if (await anyio.Path(path).stat()).st_size > vo["max_bytes"]:
        return "te_groot", None
    for attempt in range(SCAN_TRIES):
        try:
            found = await virusscan.scan_file(vo["host"], vo["port"], path)
        except virusscan.ClamdError as exc:
            if attempt == SCAN_TRIES - 1:
                raise fetch.FetchError("scan_failed", detail=str(exc)[:150]) from exc
            await asyncio.sleep(15)
            continue
        return ("besmet", found) if found else ("schoon", None)
    raise fetch.FetchError("scan_failed")


async def finish(settings: Settings, maker, item_id: uuid.UUID, path: Path) -> None:
    """Het bestand is binnen: scannen, dan naar Bestanden of naar de map voor de pc."""
    async with maker() as s:
        item = await s.get(DlItem, item_id)
        pkg = await s.get(DlPackage, item.package_id) if item else None
        if item is None or pkg is None:
            return
        scan, target, folder_id, extract = pkg.scan, pkg.target, pkg.folder_id, pkg.extract
    work = work_dir(settings, item_id)
    size = (await anyio.Path(path).stat()).st_size
    name = path.name
    verdict, signature = ("", None)
    note: str | None = None
    if scan:
        verdict, signature = await _scan(settings, maker, path)
        if verdict == "besmet":
            await asyncio.to_thread(_rm, work)
            async with maker() as s:
                await s.execute(
                    update(DlItem)
                    .where(DlItem.id == item_id)
                    .values(state="infected", virus=(signature or "?")[:200], speed=0, name=name)
                )
                await s.commit()
            await tell(maker, item_id, "failed", f"virus: {signature}")
            raise Done
        if verdict == "te_groot":
            note = "scan_too_big"
    where = ""
    values: dict[str, Any] = {}
    if target == "cloud":
        where, values, extra = await _to_cloud(
            settings, maker, item_id, folder_id, path, verdict, extract
        )
        note = note or extra
    else:
        rel = f"{item_id}/{name}"
        dest = root(settings) / "pc" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.move, str(path), str(dest))
        values["path"] = rel
        where = "pc"
    await asyncio.to_thread(_rm, work)
    async with maker() as s:
        await s.execute(
            update(DlItem)
            .where(DlItem.id == item_id)
            .values(
                state="done",
                done_at=now(),
                size=size,
                done_bytes=size,
                speed=0,
                name=name,
                error=note,
                **values,
            )
        )
        await s.commit()
    await tell(maker, item_id, "done", where=where)


async def _to_cloud(
    settings: Settings,
    maker,
    item_id: uuid.UUID,
    folder_id: uuid.UUID | None,
    path: Path,
    verdict: str,
    extract: bool,
) -> tuple[str, dict[str, Any], str | None]:
    from app.routers.files import place_file
    from app.routers.office_new import target_folder
    from app.storage import BlobStore

    note: str | None = None
    async with maker() as s:
        item = await s.get(DlItem, item_id)
        user = await s.get(User, item.user_id) if item else None
        if user is None or user.disabled_at is not None:
            raise fetch.FetchError("folder")
        try:
            target = await target_folder(s, user, folder_id)
        except HTTPException as exc:
            raise fetch.FetchError("folder") from exc
        await s.commit()
        blobs = BlobStore(settings.blob_dir)
        tmp, sha, size = await blobs.receive(_chunks(path), 0)
        try:
            node = await place_file(
                s,
                blobs,
                target.owner,
                target.parent,
                path.name,
                "rename",
                sha,
                size,
                tmp,
                actor=user,
                guard=target.guard,
                tz=settings.timezone,
            )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            raise fetch.FetchError("place", detail=str(detail.get("code") or exc)) from exc
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)
        node_id, where = node.id, target.parent.name
        if verdict in ("schoon", "te_groot"):
            from app import virusscan

            await virusscan.record(s, sha, verdict)
        if extract and links.is_archive(path.name):
            state = await plugins.read(s)
            if plugins.is_on(state, "tools"):
                from app.routers.archive_tools import Extract
                from app.routers.archive_tools import extract as unpack

                try:
                    await unpack(Extract(id=node_id), user, s, blobs, settings)
                except HTTPException as exc:
                    detail = exc.detail if isinstance(exc.detail, dict) else {}
                    note = f"unpack: {detail.get('code') or exc.status_code}"
            else:
                note = "unpack: tools_off"
        await s.commit()
    return where, {"node_id": node_id}, note


async def cleanup(settings: Settings, keep_days: int, running: set[uuid.UUID]) -> None:
    """Bestanden voor de pc na keep_days weg; klare pakketten na KEEP_DONE weg; werkmappen
    zonder item weg."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    t = now()
    async with maker() as s:
        old = (
            await s.scalars(
                select(DlItem).where(
                    DlItem.path.is_not(None), DlItem.done_at < t - timedelta(days=keep_days)
                )
            )
        ).all()
        for item in old:
            await asyncio.to_thread(_rm, root(settings) / "pc" / str(item.id))
            item.path, item.error = None, "expired"
        # Pakketten waarvan alles al lang klaar is
        stale = (
            await s.scalars(select(DlPackage.id).where(DlPackage.created_at < t - KEEP_DONE))
        ).all()
        for pid in stale:
            states = set(
                (await s.scalars(select(DlItem.state).where(DlItem.package_id == pid))).all()
            )
            if states <= {"done", "failed", "infected"}:
                for item_id in (
                    await s.scalars(select(DlItem.id).where(DlItem.package_id == pid))
                ).all():
                    await asyncio.to_thread(_rm, root(settings) / "pc" / str(item_id))
                await s.execute(delete(DlPackage).where(DlPackage.id == pid))
        await s.commit()
        known = set((await s.scalars(select(DlItem.id))).all())
    werk = root(settings) / "werk"
    if werk.is_dir():
        for d in werk.iterdir():
            try:
                item_id = uuid.UUID(d.name)
            except ValueError:
                continue
            if item_id not in known and item_id not in running:
                await asyncio.to_thread(_rm, d)
    pc = root(settings) / "pc"
    if pc.is_dir():
        for d in pc.iterdir():
            try:
                item_id = uuid.UUID(d.name)
            except ValueError:
                continue
            if item_id not in known:
                await asyncio.to_thread(_rm, d)


async def loop(settings: Settings) -> None:
    """De taak van de plugin: de wachtrij, op één node tegelijk, tot ze geannuleerd wordt."""
    while True:
        try:
            async with singleton.once(settings, "downloader") as mine:
                if mine:
                    await Runner(settings).run()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende keer opnieuw
            log.exception("downloader: wachtrij gestopt")
        await asyncio.sleep(10)
