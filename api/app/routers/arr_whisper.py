"""Automatische ondertitels met Whisper: de rij op /beheer en de API voor de ondertitelaar.

Beheerders (/api/v1/arr/whisper):
GET    /api/v1/arr/whisper                  → [WhisperOut] (de nieuwste eerst)
POST   /api/v1/arr/whisper                  WhisperIn → 201 WhisperOut | 404
                                            | 409 arr_whisper_exists | 422 arr_whisper_kind
DELETE /api/v1/arr/whisper/{id}             → 204 (in de rij of bezig: geannuleerd)
GET    /api/v1/admin/arr/whisper            → WhisperView (+ window_open, worker_seen_at)
PUT    /api/v1/admin/arr/whisper            WhisperSettings → WhisperView
POST   /api/v1/admin/arr/whisper/token      → {token} (één keer te zien; het oude vervalt)

De ondertitelaar (/api/v1/whisper, `Authorization: Bearer <token>`, anders 401):
POST   /api/v1/whisper/claim                → 200 Claim | 204 (niets te doen, uit, venster
                                            dicht, of de kaart is van de upscaler)
GET    /api/v1/whisper/jobs/{id}/source     → de video (Range kan)
POST   /api/v1/whisper/jobs/{id}/progress   ProgressIn → {seconds_left} | 409 (geannuleerd)
PUT    /api/v1/whisper/jobs/{id}/result?lang=nl  body = de .srt (UTF-8) → 204; naast de video
                                            als "<naam>.<taal>.whisper.srt", van de eigenaar
POST   /api/v1/whisper/jobs/{id}/fail       FailIn → 204

Werk krijgt de ondertitelaar alleen binnen het venster (app/arr/whisper.py) en als de upscaler
de kaart niet gebruikt, per keer één job: eerst een job die al liep (hervatten bij
chunks_done), dan de oudste in de rij.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import replace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import errors, notify, vertaal
from app.arr import heartbeat, subfill, upscale, whisper
from app.arr.subs import _once
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import ArrUpscale, ArrWhisper, MediaItem, Node, User
from app.security import AdminUser
from app.storage import BlobStore, TooLarge

router = APIRouter(
    prefix="/api/v1/arr/whisper", tags=["mediabeheer"], dependencies=[Depends(vertaal.taal)]
)
admin_router = APIRouter(
    prefix="/api/v1/admin/arr/whisper", tags=["beheer"], dependencies=[Depends(vertaal.taal)]
)
worker_router = APIRouter(prefix="/api/v1/whisper", tags=["ondertitelaar"])
Config = Annotated[Settings, Depends(get_settings)]
State = Literal["queued", "running", "done", "failed", "cancelled"]
Task = Literal["transcribe", "translate"]
Model = Literal["large-v3-turbo", "large-v3", "medium", "small", "base"]
SUFFIX = "whisper"
MAX_RESULT_BYTES = 5 * 1024 * 1024
LANG = re.compile(r"^(auto|[a-z]{2,3})$")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class WhisperIn(BaseModel):
    node_id: uuid.UUID
    # Leeg: wat op /beheer staat
    language: str | None = Field(default=None, pattern=LANG.pattern)
    task: Task | None = None


class WhisperOut(BaseModel):
    id: uuid.UUID
    node_id: uuid.UUID
    name: str
    state: State
    task: Task
    language: str
    detected: str | None
    chunks_done: int
    chunks_total: int | None
    reason: str | None
    result_node_id: uuid.UUID | None
    auto: bool
    created_at: dt.datetime
    updated_at: dt.datetime


class WhisperSettings(BaseModel):
    enabled: bool = False
    start: int = Field(default=20, ge=0, le=59)
    end: int = Field(default=35, ge=0, le=59)
    vram_mb: int = Field(default=3072, ge=1024, le=8192)
    model: Model = "large-v3-turbo"
    language: str = Field(default="auto", pattern=LANG.pattern)
    task: Task = "transcribe"
    auto: bool = False
    # De taal waarin elke film en aflevering een ondertitel hoort te hebben ("" = geen);
    # Whisper in een andere taal wordt daarna vertaald (app/arr/subfill.py)
    target: str = Field(default="nl", pattern=r"^([a-z]{2})?$")
    # Eerst een bestaande ondertitel in een andere taal vertalen (zonder grafische kaart)
    translate_first: bool = True


class WhisperView(WhisperSettings):
    token_set: bool
    window_open: bool
    worker_seen_at: dt.datetime | None
    # Bug 4 van 6/12: waarom de helper niets kreeg, en of er een met een fout token kwam
    worker_note: str | None = None
    bad_token_at: dt.datetime | None = None


class Claim(BaseModel):
    id: uuid.UUID
    name: str
    size: int
    task: Task
    # De taal voor Whisper: wat gevraagd is, of wat het eerste stuk liet horen ("auto" = nog
    # niet bekend)
    language: str
    model: str
    chunks_done: int
    seconds_left: int
    vram_mb: int


class ProgressIn(BaseModel):
    chunks_done: int = Field(ge=0, le=100_000)
    chunks_total: int | None = Field(default=None, ge=1, le=100_000)
    detected: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")


class WindowOut(BaseModel):
    seconds_left: int


class FailIn(BaseModel):
    reason: str = Field(max_length=200)


async def _out(session, row: ArrWhisper) -> WhisperOut:
    node = await session.get(Node, row.node_id)
    return WhisperOut(
        id=row.id,
        node_id=row.node_id,
        name=node.name if node is not None else "?",
        state=row.state,  # type: ignore[arg-type]
        task=row.task,  # type: ignore[arg-type]
        language=row.language,
        detected=row.detected,
        chunks_done=row.chunks_done,
        chunks_total=row.chunks_total,
        reason=vertaal.here(row.reason),
        result_node_id=row.result_node_id,
        auto=row.auto,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# --- beheerders ---------------------------------------------------------------------------------


@router.get("", response_model=list[WhisperOut])
async def queue(admin: AdminUser, session: Session):
    rows = await session.scalars(
        select(ArrWhisper).order_by(ArrWhisper.created_at.desc()).limit(200)
    )
    return [await _out(session, r) for r in rows]


@router.post("", status_code=201, response_model=WhisperOut)
async def add(body: WhisperIn, admin: AdminUser, session: Session):
    node = await session.get(Node, body.node_id)
    if node is None or node.kind != "file" or not node.blob_id or node.deleted_at is not None:
        raise fail(404, "not_found", "Dat bestand bestaat niet")
    item = await session.get(MediaItem, body.node_id)
    if item is None or item.kind not in ("movie", "episode", "video"):
        raise fail(422, "arr_whisper_kind", "Alleen een film, aflevering of video kan")
    busy = await session.scalar(
        select(ArrWhisper.id).where(
            ArrWhisper.node_id == node.id, ArrWhisper.state.in_(("queued", "running"))
        )
    )
    if busy is not None:
        raise fail(409, "arr_whisper_exists", "Deze video staat al in de rij")
    conf = await whisper.load(session)
    row = ArrWhisper(
        node_id=node.id,
        state="queued",
        task=body.task or conf.task,
        language=body.language or conf.language,
        created_by=admin.id,
    )
    session.add(row)
    await session.commit()
    return await _out(session, row)


@router.delete("/{job_id}", status_code=204)
async def cancel(job_id: uuid.UUID, admin: AdminUser, session: Session):
    row = await session.get(ArrWhisper, job_id)
    if row is None:
        raise fail(404, "not_found", "Die opdracht bestaat niet")
    if row.state in ("queued", "running"):
        row.state = "cancelled"
        row.updated_at = _now()
    else:
        # Klaar, mislukt of geannuleerd: weg uit de lijst. Met "auto" aan kan de app een video
        # zonder ondertitel dan later opnieuw in de rij zetten.
        await session.delete(row)
    await session.commit()
    return Response(status_code=204)


async def _view(session) -> WhisperView:
    conf = await whisper.load(session)
    seen = await session.scalar(select(ArrWhisper.seen_at).order_by(ArrWhisper.seen_at.desc()))
    return WhisperView(
        enabled=conf.enabled,
        start=conf.start,
        end=conf.end,
        vram_mb=conf.vram_mb,
        model=conf.model,  # type: ignore[arg-type]
        language=conf.language,
        task=conf.task,  # type: ignore[arg-type]
        auto=conf.auto,
        target=conf.target,
        translate_first=conf.translate_first,
        token_set=conf.token_sha is not None,
        window_open=upscale.seconds_left(dt.datetime.now(), conf.start, conf.end) > 0,
        worker_seen_at=heartbeat.latest(seen, heartbeat.get("whisper").seen_at),
        worker_note=heartbeat.get("whisper").note,
        bad_token_at=heartbeat.get("whisper").bad_token_at,
    )


@admin_router.get("", response_model=WhisperView)
async def settings_view(admin: AdminUser, session: Session):
    return await _view(session)


@admin_router.put("", response_model=WhisperView)
async def settings_save(body: WhisperSettings, admin: AdminUser, session: Session):
    if body.start == body.end:
        raise fail(422, "invalid_input", "Het venster mag niet leeg zijn", field="end")
    conf = await whisper.load(session)
    await whisper.store(
        session,
        replace(
            conf,
            enabled=body.enabled,
            start=body.start,
            end=body.end,
            vram_mb=body.vram_mb,
            model=body.model,
            language=body.language,
            task=body.task,
            auto=body.auto,
            target=body.target,
            translate_first=body.translate_first,
        ),
    )
    return await _view(session)


@admin_router.post("/token")
async def token(admin: AdminUser, session: Session):
    return {"token": await whisper.new_token(session)}


# --- de ondertitelaar ---------------------------------------------------------------------------


async def worker(
    session: Session,
    settings: Config,
    authorization: Annotated[str | None, Header()] = None,
) -> whisper.WhisperConf:
    conf = await whisper.load(session)
    given = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not (whisper.token_ok(conf, given) or upscale.key_ok(settings.whisper_worker_key, given)):
        heartbeat.bad_token("whisper")
        raise fail(401, "unauthorized", "Geen geldig token van de ondertitelaar")
    return conf


Worker = Annotated[whisper.WhisperConf, Depends(worker)]


async def _job(session, job_id: uuid.UUID) -> ArrWhisper:
    row = await session.get(ArrWhisper, job_id)
    if row is None:
        raise fail(404, "not_found", "Die opdracht bestaat niet")
    if row.state != "running":
        raise fail(409, "arr_whisper_stopped", "Deze opdracht loopt niet (meer)")
    return row


def _idle(kind: str, note: str) -> Response:
    """Niets te doen: 204, met de reden in X-Platform-Note (ASCII), zodat de helper die in zijn
    log zet (bugfixronde 1 van 8/12: de log zei alleen "niets te doen", terwijl de kaart bezet
    bleef door een vastgelopen job van de andere helper)."""
    heartbeat.seen(kind, note)
    return Response(status_code=204, headers={"X-Platform-Note": note})


@worker_router.post("/claim", response_model=Claim)
async def claim(conf: Worker, session: Session):
    left = upscale.seconds_left(dt.datetime.now(), conf.start, conf.end)
    if not conf.enabled or left <= 0:
        return _idle("whisper", "uit" if not conf.enabled else "buiten het venster")
    if await whisper.gpu_busy(session, ArrUpscale):
        return _idle("whisper", "de kaart is van de upscaler")
    now = _now()
    rows = list(
        await session.scalars(
            select(ArrWhisper)
            .where(ArrWhisper.state.in_(("running", "queued")))
            .order_by(ArrWhisper.state.desc(), ArrWhisper.created_at)  # running vóór queued
        )
    )
    row = next((r for r in rows if r.state == "running"), None) or (rows[0] if rows else None)
    if row is None:
        return _idle("whisper", "niets in de rij")
    node = await session.get(Node, row.node_id)
    if node is None or not node.blob_id or node.deleted_at is not None:
        row.state, row.reason, row.updated_at = "failed", "de video is weg", now
        await session.commit()
        return _idle("whisper", "de video is weg")
    row.state = "running"
    row.seen_at = row.updated_at = now
    await session.commit()
    heartbeat.seen("whisper", None)
    return Claim(
        id=row.id,
        name=node.name,
        size=node.size,
        task=row.task,  # type: ignore[arg-type]
        language=row.detected or row.language,
        model=conf.model,
        chunks_done=row.chunks_done,
        seconds_left=left,
        vram_mb=conf.vram_mb,
    )


@worker_router.get("/jobs/{job_id}/source")
async def source(job_id: uuid.UUID, conf: Worker, session: Session, settings: Config):
    row = await _job(session, job_id)
    node = await session.get(Node, row.node_id)
    if node is None or not node.blob_id:
        raise fail(404, "not_found", "De video is weg")
    path = BlobStore(settings.blob_dir).path(node.blob_id)
    return FileResponse(path, media_type="application/octet-stream", filename=node.name)


@worker_router.post("/jobs/{job_id}/progress", response_model=WindowOut)
async def progress(job_id: uuid.UUID, body: ProgressIn, conf: Worker, session: Session):
    row = await _job(session, job_id)
    row.chunks_done = body.chunks_done
    if body.chunks_total is not None:
        row.chunks_total = body.chunks_total
    if body.detected is not None and row.detected is None:
        row.detected = body.detected
    row.seen_at = row.updated_at = _now()
    await session.commit()
    left = upscale.seconds_left(dt.datetime.now(), conf.start, conf.end)
    return WindowOut(seconds_left=left if conf.enabled else 0)


def result_name(video: str, lang: str) -> str:
    stem = video.rsplit(".", 1)[0] if "." in video else video
    tail = f".{lang}.{SUFFIX}.srt"
    return stem[: 255 - len(tail)] + tail


@worker_router.put("/jobs/{job_id}/result", status_code=204)
async def result(
    job_id: uuid.UUID,
    request: Request,
    conf: Worker,
    session: Session,
    settings: Config,
    lang: Annotated[str, Query(pattern=r"^[a-z]{2,3}$")],
):
    from app.routers.files import place_file

    row = await _job(session, job_id)
    node = await session.get(Node, row.node_id)
    parent = await session.get(Node, node.parent_id) if node and node.parent_id else None
    owner = await session.get(User, node.owner_id) if node else None
    if node is None or parent is None or owner is None or parent.deleted_at is not None:
        raise fail(404, "not_found", "De map van de video is weg")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_RESULT_BYTES:
            raise errors.fail(413, "too_large", "De ondertitel is te groot")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise fail(422, "invalid_input", "De ondertitel is geen UTF-8") from exc
    if text.strip() and "-->" not in text:
        raise fail(422, "invalid_input", "Dat is geen SRT")
    blobs = BlobStore(settings.blob_dir)
    await session.commit()
    try:
        tmp, sha, size = await blobs.receive(_once(data), MAX_RESULT_BYTES)
    except TooLarge as exc:
        raise errors.fail(413, "too_large", "De ondertitel is te groot") from exc
    try:
        placed = await place_file(
            session,
            blobs,
            owner,
            parent,
            result_name(node.name, lang),
            "replace",
            sha,
            size,
            tmp,
            actor=owner,
            tz=settings.timezone,
        )
    finally:
        tmp.unlink(missing_ok=True)
    row = await session.get(ArrWhisper, job_id)
    if row is not None:
        row.state = "done"
        row.result_node_id = placed.id
        row.detected = row.detected or lang
        row.reason = None
        row.seen_at = row.updated_at = _now()
        by, title, folder = row.created_by, placed.name, placed.parent_id
        # Bugfixronde 1 van 8/12: in een andere taal dan de doeltaal (standaard nl) → het
        # platform vertaalt (app/arr/subfill.py); de ondertitel in de gesproken taal blijft
        if conf.target and lang != conf.target and text.strip():
            await subfill.queue(
                session,
                node.id,
                subfill.SourceSub("whisper", lang, node=placed.id),
                conf.target,
                whisper_id=row.id,
            )
        await session.commit()
        await notify.task(session, by, "whisper", "done", title, folder_id=folder)
    return Response(status_code=204)


@worker_router.post("/jobs/{job_id}/fail", status_code=204)
async def failed(job_id: uuid.UUID, body: FailIn, conf: Worker, session: Session):
    row = await _job(session, job_id)
    row.state = "failed"
    row.reason = body.reason
    row.seen_at = row.updated_at = _now()
    node = await session.get(Node, row.node_id)
    by, title, reason = row.created_by, node.name if node else "", body.reason
    await session.commit()
    await notify.task(session, by, "whisper", "failed", title, reason=reason)
    return Response(status_code=204)
