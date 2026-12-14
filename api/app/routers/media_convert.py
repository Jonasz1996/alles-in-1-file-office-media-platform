"""Audio en video omzetten op /tools (Tools → Converteren, ConvertX-achtig; plugin `tools`).

Het werk doet de mediaworker (Op.CONVERT, worker/ops/convert.py): alleen de worker start
ffmpeg (Keuze 11, regel 4). Omzetten duurt lang (een film: minuten tot een uur), dus de vraag
start een opdracht en de web-app vraagt de stand op:

POST   /api/v1/tools/media/convert   multipart: file óf id, opts (JSON: ConvertOpts), mode
    mode copy (met id): het resultaat komt naast het origineel ("<stam>.<ext>", bestaat dat al:
        een nieuwe naam); mode download: het resultaat blijft een uur klaar om te downloaden.
    -> 202 JobOut. De probe draait meteen: een onleesbaar bestand of een bestand zonder beeld
    of geluid geeft meteen 422.
GET    /api/v1/tools/media/jobs              -> [JobOut] van jezelf, nieuwste eerst
GET    /api/v1/tools/media/jobs/{id}/download -> het bestand (mode download, state done)
DELETE /api/v1/tools/media/jobs/{id}          -> stoppen en weghalen (204)

De opdrachten staan in het geheugen van dit proces (zoals de plaatsen van toolslots): na een
herstart zijn ze weg; wat al in Bestanden staat, blijft. Hooguit RUNNING tegelijk op de server,
de rest wacht (state queued); hooguit PER_USER opdrachten per gebruiker die nog niet klaar zijn.

Fouten: 403 read_only; 404 not_found; 413 too_large; 422 invalid_input, not_a_file,
convert_unreadable, convert_no_video, convert_no_audio; 429 rate_limited; 503 convert_no_worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import errors
from app.config import Settings, get_settings
from app.db import Session, get_engine
from app.disposition import attachment
from app.models import Blob, Node, User
from app.routers.files import Store, get_access, one_out, place_file
from app.routers.office_saveas import copy_target
from app.routers.pdf_tools import _digest
from app.security import CurrentUser
from app.storage import BlobStore

log = logging.getLogger("platform.tools.media")

router = APIRouter(prefix="/api/v1/tools/media", tags=["tools"])

MAX_UPLOAD = 4 * 1024**3  # app/bodylimit.py
MAX_BLOB = 50 * 1024**3  # uit Bestanden (de worker leest de blob zelf)
RUNNING = 2  # tegelijk op de server
PER_USER = 10  # nog niet klaar, per gebruiker
KEEP_S = 3600  # een download blijft een uur
PROBE_S = 60.0

Target = Literal[
    "mp4", "mov", "mkv", "webm", "gif", "mp3", "m4a", "aac", "ogg", "opus", "flac", "wav"
]
MIME = {
    "mp4": "video/mp4", "mov": "video/quicktime", "mkv": "video/x-matroska",
    "webm": "video/webm", "gif": "image/gif", "mp3": "audio/mpeg", "m4a": "audio/mp4",
    "aac": "audio/aac", "ogg": "audio/ogg", "opus": "audio/ogg", "flac": "audio/flac",
    "wav": "audio/wav",
}  # fmt: skip


class ConvertOpts(BaseModel):
    """Wat de web-app kiest (zie ConvertArgs in worker/args.py; de demuxer kiest de server)."""

    model_config = {"extra": "forbid"}

    target: Target
    video: bool = True
    audio: bool = True
    height: Literal[0, 144, 240, 360, 480, 720, 1080, 1440, 2160] = 0
    quality: Literal["hoog", "normaal", "klein"] = "normaal"
    audio_k: int = Field(default=192, ge=32, le=320)
    fps: int = Field(default=0, ge=0, le=60)
    start_s: float = Field(default=0, ge=0, le=7 * 24 * 3600)
    end_s: float = Field(default=0, ge=0, le=7 * 24 * 3600)
    speed: Literal[0.5, 1.0, 1.5, 2.0] = 1.0
    mono: bool = False
    normalize: bool = False


State = Literal["queued", "running", "done", "failed"]


class JobOut(BaseModel):
    id: uuid.UUID
    name: str
    target: str
    state: State
    percent: int | None
    error: str | None = None
    result: dict | None = None  # NodeOut (mode copy)
    download: bool = False
    created_at: dt.datetime


@dataclass
class Job:
    id: uuid.UUID
    user_id: uuid.UUID
    name: str  # de naam van het resultaat
    target: str
    mode: str
    work: Path
    source: Path
    demuxer: str
    duration_ms: int | None
    opts: ConvertOpts
    node_id: uuid.UUID | None
    state: State = "queued"
    t_ms: int = 0
    error: str | None = None
    result: dict | None = None
    out: Path | None = None
    created_at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.UTC))
    finished: float | None = None
    task: asyncio.Task | None = None

    def view(self) -> JobOut:
        percent = None
        if self.state == "done":
            percent = 100
        elif self.state == "running" and self.duration_ms:
            span = self.duration_ms - int(self.opts.start_s * 1000)
            if self.opts.end_s:
                span = int((self.opts.end_s - self.opts.start_s) * 1000)
            span = max(1, int(span / self.opts.speed))
            percent = max(0, min(99, self.t_ms * 100 // span))
        return JobOut(
            id=self.id, name=self.name, target=self.target, state=self.state, percent=percent,
            error=self.error, result=self.result,
            download=self.mode == "download" and self.state == "done" and self.out is not None,
            created_at=self.created_at,
        )  # fmt: skip


JOBS: dict[uuid.UUID, Job] = {}
_gate: asyncio.Semaphore | None = None


def _semaphore() -> asyncio.Semaphore:
    global _gate
    if _gate is None:
        _gate = asyncio.Semaphore(RUNNING)
    return _gate


def _sweep() -> None:
    """Klare downloads na een uur weg (de map ook)."""
    now = time.monotonic()
    for job in list(JOBS.values()):
        if job.finished is not None and now - job.finished > KEEP_S:
            JOBS.pop(job.id, None)
            shutil.rmtree(job.work, ignore_errors=True)


def _fail(code: str):
    messages = {
        "convert_unreadable": "Dit bestand kon niet als audio of video worden gelezen",
        "convert_no_video": "Dit bestand heeft geen beeld; kies een geluidsformaat",
        "convert_no_audio": "Dit bestand heeft geen geluid",
    }
    if code in messages:
        return errors.fail(422, code, messages[code])
    return errors.fail(422, "invalid_input", "Ongeldige invoer")


async def _probe(source: Path):
    """De probe van de worker: (demuxer, duur, heeft beeld, heeft geluid)."""
    from app.media import client
    from app.media.worker.args import demuxer_of

    try:
        probe = await client.probe(source, limit_s=PROBE_S)
    except client.WorkerFailed:
        raise _fail("convert_unreadable") from None
    except (client.WorkerBusy, TimeoutError):
        raise errors.fail(429, "rate_limited", "Even te druk; probeer het zo opnieuw") from None
    except (client.WorkerDown, OSError):
        raise errors.fail(
            503, "convert_no_worker", "De mediaworker draait niet; omzetten kan nu niet"
        ) from None
    demuxer = demuxer_of(probe.container)
    if probe.state != "ready" or demuxer is None:
        raise _fail("convert_unreadable")
    video = probe.video() is not None
    audio = any(s.type == "audio" for s in probe.streams)
    return demuxer, probe.duration_ms, video, audio


def _result_name(name: str, target: str) -> str:
    stem = PurePosixPath(name).stem or "omgezet"
    return f"{stem}.{target}"


@router.post("/convert", status_code=202, response_model=JobOut)
async def convert(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - zo heet het veld
    opts: Annotated[str, Form(max_length=2000)] = "{}",
    mode: Annotated[str, Form(pattern="^(download|copy)$")] = "download",
):
    """Een audio- of videobestand omzetten (op de achtergrond). Zie de uitleg bovenaan."""
    if (file is None) == (id is None) or (mode == "copy" and id is None):
        raise _fail("invalid_input")
    try:
        options = ConvertOpts.model_validate_json(opts)
    except ValidationError:
        raise _fail("invalid_input") from None
    if options.end_s and options.end_s <= options.start_s:
        raise _fail("invalid_input")
    _sweep()
    mine = [j for j in JOBS.values() if j.user_id == user.id and j.state in ("queued", "running")]
    if len(mine) >= PER_USER:
        raise errors.fail(429, "rate_limited", "Je hebt al veel omzettingen lopen; wacht even")

    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        node_id: uuid.UUID | None = None
        if file is not None:
            name = (file.filename or "bestand").rsplit("/", 1)[-1]
            source = work / "in"
            total = 0
            async with await anyio.open_file(source, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_UPLOAD:
                        raise errors.fail(413, "too_large", "Te groot (hooguit 4 GB)")
                    await out.write(chunk)
        else:
            found = await get_access(session, user, id, "read")
            node = found.node
            if node.kind != "file" or not node.blob_id:
                raise errors.fail(422, "not_a_file", "Alleen bestanden")
            blob = await session.get(Blob, node.blob_id)
            if blob is None:
                raise errors.fail(404, "not_found", "Niet gevonden")
            if blob.size > MAX_BLOB:
                raise errors.fail(413, "too_large", "Te groot (hooguit 50 GB)")
            if mode == "copy":
                await copy_target(session, user, node)  # 403/404 nu, niet pas na een uur
            name = node.name
            node_id = node.id
            source = blobs.path(blob.sha256)
        await session.commit()
        demuxer, duration_ms, has_video, has_audio = await _probe(source)
        video = options.video and options.target in ("mp4", "mov", "mkv", "webm", "gif")
        if video and not has_video:
            raise _fail("convert_no_video")
        if not video and not has_audio:
            raise _fail("convert_no_audio")
        if video and not has_audio:
            options = options.model_copy(update={"audio": False})
        if not video:
            options = options.model_copy(update={"video": False, "audio": True})
        job = Job(
            id=uuid.uuid4(), user_id=user.id, name=_result_name(name, options.target),
            target=options.target, mode=mode, work=work, source=source, demuxer=demuxer,
            duration_ms=duration_ms, opts=options, node_id=node_id,
        )  # fmt: skip
        JOBS[job.id] = job
        job.task = asyncio.create_task(_run(job, settings, user.id))
        return job.view()
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        raise


async def _run(job: Job, settings: Settings, user_id: uuid.UUID) -> None:
    from app.media import client
    from app.media.wire import Op
    from app.media.worker.args import ConvertArgs

    try:
        async with _semaphore():
            job.state = "running"
            out = job.work / f"uit.{job.target}"
            args = ConvertArgs(demuxer=job.demuxer, **job.opts.model_dump())
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600)
            try:
                call, _ = await client.call(Op.CONVERT, args, source=job.source, fds=[fd])
            finally:
                os.close(fd)
            async with call:
                async for event in call.events():
                    if event.get("ev") == "progress" and isinstance(event.get("t_ms"), int):
                        job.t_ms = event["t_ms"]
            job.out = out
            if job.mode == "copy":
                job.result = await _save(job, settings, user_id, out)
                job.out = None
                await anyio.to_thread.run_sync(shutil.rmtree, job.work, True)
            job.state = "done"
    except asyncio.CancelledError:
        await anyio.to_thread.run_sync(shutil.rmtree, job.work, True)
        raise
    except Exception as exc:  # noqa: BLE001 - de opdracht faalt, de server niet
        log.warning("omzetten mislukt: %s", exc)
        job.state = "failed"
        job.error = _reason(exc)
        await anyio.to_thread.run_sync(shutil.rmtree, job.work, True)
    finally:
        job.finished = time.monotonic()


def _reason(exc: Exception) -> str:
    from app.media import client

    if isinstance(exc, client.WorkerDown):
        return "De mediaworker stopte; probeer het opnieuw"
    if isinstance(exc, client.WorkerBusy):
        return "De mediaworker is te druk; probeer het zo opnieuw"
    if isinstance(exc, client.WorkerFailed):
        return "Omzetten lukte niet met deze instellingen"
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict) and detail.get("message"):
        return str(detail["message"])
    return "Omzetten lukte niet"


async def _save(job: Job, settings: Settings, user_id: uuid.UUID, path: Path) -> dict:
    """Het resultaat naast het origineel (zoals een kopie bij afbeeldingen omzetten)."""
    blobs = BlobStore(settings.blob_dir)
    sha, size = await _digest(path)
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.get(User, user_id)
        node = await session.get(Node, job.node_id)
        if user is None or node is None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        folder = await copy_target(session, user, node)
        placed = await place_file(
            session, blobs, folder.owner, folder.parent, job.name, "rename", sha, size, path,
            actor=user, guard=folder.guard, tz=settings.timezone,
        )  # fmt: skip
        out = await one_out(session, user, placed)
        await session.commit()
        return out.model_dump(mode="json")


def _mine(user: User, job_id: uuid.UUID) -> Job:
    job = JOBS.get(job_id)
    if job is None or job.user_id != user.id:
        raise errors.fail(404, "not_found", "Niet gevonden")
    return job


@router.get("/jobs", response_model=list[JobOut])
async def jobs(user: CurrentUser):
    _sweep()
    mine = [j for j in JOBS.values() if j.user_id == user.id]
    return [j.view() for j in sorted(mine, key=lambda j: j.created_at, reverse=True)]


@router.get("/jobs/{job_id}/download")
async def download(user: CurrentUser, job_id: uuid.UUID):
    job = _mine(user, job_id)
    if job.state != "done" or job.out is None or not job.out.exists():
        raise errors.fail(404, "not_found", "Niet (meer) klaar om te downloaden")
    return FileResponse(
        job.out,
        media_type=MIME[job.target],
        headers={
            "Content-Disposition": attachment(job.name, f"omgezet.{job.target}"),
            "Cache-Control": "no-store",
        },
    )


@router.delete("/jobs/{job_id}", status_code=204)
async def remove(user: CurrentUser, job_id: uuid.UUID):
    job = _mine(user, job_id)
    JOBS.pop(job.id, None)
    if job.task and not job.task.done():
        job.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await job.task
    await anyio.to_thread.run_sync(shutil.rmtree, job.work, True)
    return Response(status_code=204)


# Voor de tests
def _reset() -> None:
    global _gate
    JOBS.clear()
    _gate = None
