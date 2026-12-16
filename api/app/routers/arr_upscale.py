"""AI-upscaling: de rij op /beheer en de API voor de upscaler-container (fase 11, stap 5c), voor
video's en (sinds 0038) foto's.

Iedereen (/api/v1/upscale), op een eigen foto of video of een die je mag bewerken:
GET    /api/v1/upscale/status               → {enabled, start, end}
GET    /api/v1/upscale                      → [UpscaleOut] (wat jij in de rij zette)
POST   /api/v1/upscale                      UpscaleIn → 201 UpscaleOut | 404 | 403 read_only
                                            | 409 arr_upscale_exists | 422 arr_upscale_kind
                                            | 429 arr_upscale_full (hooguit MAX_PER_USER)
DELETE /api/v1/upscale/{id}                 → 204 (alleen je eigen opdracht)

Een foto: preset "natuurlijk" (foto's, Real-ESRGAN x4plus) of "animatie" (tekeningen), scale 2
of 4. Het resultaat komt naast het origineel als "<naam> - AI 4x.jpg" (zelfde formaat, met de
EXIF van het origineel). Een video: preset "animatie" (snel, het videomodel; ook goed voor
tekenfilm) of "natuurlijk" (film, het fotomodel per beeld: veel trager), altijd scale 2.

Beheerders (/api/v1/arr/upscale):
GET    /api/v1/arr/upscale                  → [UpscaleOut] (de nieuwste eerst)
POST   /api/v1/arr/upscale                  UpscaleIn → 201 UpscaleOut (zoals /api/v1/upscale,
                                            zonder de grens per gebruiker)
POST   /api/v1/arr/upscale/batch            BatchIn → {queued, skipped}: een heel seizoen (of
                                            een lijst video's) in één keer; wat al in de rij
                                            staat of geen video is, wordt overgeslagen
DELETE /api/v1/arr/upscale/{id}             → 204 (in de rij of bezig: geannuleerd)
GET    /api/v1/admin/arr/upscale            → UpscaleSettings (+ window_open, worker_seen_at)
PUT    /api/v1/admin/arr/upscale            UpscaleSettings → UpscaleSettings
POST   /api/v1/admin/arr/upscale/token      → {token} (één keer te zien; het oude vervalt)

De upscaler (/api/v1/upscaler, `Authorization: Bearer <token>`, anders 401):
POST   /api/v1/upscaler/claim               → 200 Claim | 204 (niets te doen, uit, of venster dicht)
GET    /api/v1/upscaler/jobs/{id}/source    → het origineel (Range kan)
POST   /api/v1/upscaler/jobs/{id}/progress  ProgressIn → {seconds_left} | 409 (geannuleerd)
PUT    /api/v1/upscaler/jobs/{id}/result    body = de mkv (of de png van een foto) → 204;
                                            naast het origineel als "<naam> - AI 4K.mkv" (of
                                            "<naam> - AI 2x.jpg"), van de eigenaar ervan
POST   /api/v1/upscaler/jobs/{id}/fail      FailIn → 204

Werk krijgt de upscaler alleen binnen het venster (app/arr/upscale.py), en per keer één job:
eerst een job die al liep (hervatten bij segments_done), dan de oudste in de rij. Er is maar één
upscaler: een job die loopt, is altijd van hem.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal

import anyio.to_thread
from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import errors, notify, vertaal
from app.arr import heartbeat, upscale, whisper
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import ArrUpscale, ArrWhisper, Node, Setting, User
from app.security import AdminUser, CurrentUser
from app.storage import BlobStore, TooLarge

router = APIRouter(
    prefix="/api/v1/arr/upscale", tags=["mediabeheer"], dependencies=[Depends(vertaal.taal)]
)
user_router = APIRouter(
    prefix="/api/v1/upscale", tags=["bestanden"], dependencies=[Depends(vertaal.taal)]
)
admin_router = APIRouter(
    prefix="/api/v1/admin/arr/upscale", tags=["beheer"], dependencies=[Depends(vertaal.taal)]
)
worker_router = APIRouter(prefix="/api/v1/upscaler", tags=["upscaler"])
Config = Annotated[Settings, Depends(get_settings)]
State = Literal["queued", "running", "done", "failed", "cancelled"]
SUFFIX = " - AI 4K"
MAX_RESULT_BYTES = 200 * 1024**3  # 200 GB
MAX_IMAGE_BYTES = 1024**3  # de png van een vergrote foto
MAX_PIXELS = 200_000_000  # een vergrote foto (bijv. 12 MP × 4 × 4 = 192 MP)
MAX_PER_USER = 20  # opdrachten in de rij of bezig, per gebruiker (niet voor beheerders)
Preset = Literal["natuurlijk", "animatie"]
# Foto's die de upscaler kan lezen (ffmpeg), en het formaat van het resultaat per extensie
IMAGE_OUT = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "bmp": "PNG",
             "tif": "PNG", "tiff": "PNG"}  # fmt: skip
VIDEO_EXT = {"mkv", "mp4", "m4v", "mov", "avi", "webm", "ts", "m2ts", "wmv", "mpg", "mpeg"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _aware(v: dt.datetime | None) -> dt.datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=dt.UTC)


class UpscaleIn(BaseModel):
    node_id: uuid.UUID
    # Een video altijd 2; een foto 2 of 4
    scale: Literal[2, 4] = 2
    # Zonder: natuurlijk voor een foto, animatie (het snelle model) voor een video
    preset: Preset | None = None


class UpscaleOut(BaseModel):
    id: uuid.UUID
    node_id: uuid.UUID
    name: str
    kind: Literal["video", "image"]
    preset: Preset
    scale: int
    state: State
    segments_done: int
    segments_total: int | None
    reason: str | None
    result_node_id: uuid.UUID | None
    created_at: dt.datetime
    updated_at: dt.datetime


class UpscaleSettings(BaseModel):
    enabled: bool = False
    start: int = Field(default=20, ge=0, le=59)
    end: int = Field(default=35, ge=0, le=59)
    vram_mb: int = Field(default=4096, ge=1024, le=8192)


class UpscaleView(UpscaleSettings):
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
    kind: Literal["video", "image"]
    preset: Preset
    scale: int
    segments_done: int
    seconds_left: int
    vram_mb: int


class ProgressIn(BaseModel):
    segments_done: int = Field(ge=0, le=1_000_000)
    segments_total: int | None = Field(default=None, ge=1, le=1_000_000)


class WindowOut(BaseModel):
    seconds_left: int


class FailIn(BaseModel):
    reason: str = Field(max_length=200)


async def _out(session, row: ArrUpscale) -> UpscaleOut:
    node = await session.get(Node, row.node_id)
    return UpscaleOut(
        id=row.id,
        node_id=row.node_id,
        name=node.name if node is not None else "?",
        kind=row.kind,  # type: ignore[arg-type]
        preset=row.preset,  # type: ignore[arg-type]
        scale=row.scale,
        state=row.state,  # type: ignore[arg-type]
        segments_done=row.segments_done,
        segments_total=row.segments_total,
        reason=vertaal.here(row.reason),
        result_node_id=row.result_node_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# --- beheerders ---------------------------------------------------------------------------------


@router.get("", response_model=list[UpscaleOut])
async def queue(admin: AdminUser, session: Session):
    rows = await session.scalars(
        select(ArrUpscale).order_by(ArrUpscale.created_at.desc()).limit(200)
    )
    return [await _out(session, r) for r in rows]


def kind_of(node: Node) -> Literal["video", "image"] | None:
    """Een foto of video die de upscaler kan lezen, op de extensie (en het soort van de blob)."""
    ext = node.name.rsplit(".", 1)[-1].lower() if "." in node.name else ""
    mime = (node.mime or "").lower()
    if ext in IMAGE_OUT and not mime.startswith("video/"):
        return "image"
    if ext in VIDEO_EXT or mime.startswith("video/"):
        return "video"
    return None


async def _add(session, user: User, body: UpscaleIn, as_admin: bool) -> ArrUpscale:
    """In de rij zetten. Via /api/v1/upscale (as_admin False) alleen wat de gebruiker mag zien,
    naast het origineel mag schrijven, en hooguit MAX_PER_USER tegelijk; de beheerdersroute
    (/api/v1/arr/upscale, zoals sinds fase 11) kijkt niet naar rechten of de grens."""
    from app.routers.files import get_access
    from app.routers.office_new import target_folder

    if as_admin:
        node = await session.get(Node, body.node_id)
    else:
        node = (await get_access(session, user, body.node_id, "read")).node
    if node is None or node.kind != "file" or not node.blob_id or node.deleted_at is not None:
        raise fail(404, "not_found", "Dat bestand bestaat niet")
    kind = kind_of(node)
    if kind is None:
        raise fail(422, "arr_upscale_kind", "Alleen een foto (jpg, png, webp) of een video kan")
    if kind == "video" and body.scale != 2:
        raise fail(422, "invalid_input", "Een video kan alleen ×2", field="scale")
    # Het resultaat komt naast het origineel: daar moet je mogen schrijven
    if not as_admin:
        await target_folder(session, user, node.parent_id)
    busy = await session.scalar(
        select(ArrUpscale.id).where(
            ArrUpscale.node_id == node.id, ArrUpscale.state.in_(("queued", "running"))
        )
    )
    if busy is not None:
        raise fail(409, "arr_upscale_exists", "Dit bestand staat al in de rij")
    if not as_admin and user.role != "admin":
        mine = await session.scalar(
            select(func.count())
            .select_from(ArrUpscale)
            .where(ArrUpscale.created_by == user.id, ArrUpscale.state.in_(("queued", "running")))
        )
        if (mine or 0) >= MAX_PER_USER:
            raise fail(429, "arr_upscale_full", f"Je hebt al {MAX_PER_USER} opdrachten in de rij")
    preset = body.preset or ("natuurlijk" if kind == "image" else "animatie")
    row = ArrUpscale(
        node_id=node.id,
        scale=body.scale,
        kind=kind,
        preset=preset,
        state="queued",
        created_by=user.id,
    )
    session.add(row)
    await session.commit()
    return row


@router.post("", status_code=201, response_model=UpscaleOut)
async def add(body: UpscaleIn, admin: AdminUser, session: Session):
    return await _out(session, await _add(session, admin, body, as_admin=True))


class BatchIn(BaseModel):
    """Feature 6/12: een volledig seizoen in één keer. node_ids: de afleveringen (de web-app stuurt
    die van één seizoen), in de volgorde waarin ze aan de beurt moeten komen."""

    node_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    preset: Preset | None = None


class BatchOut(BaseModel):
    queued: int
    skipped: int


@router.post("/batch", response_model=BatchOut)
async def add_batch(body: BatchIn, admin: AdminUser, session: Session) -> BatchOut:
    queued = skipped = 0
    for node_id in dict.fromkeys(body.node_ids):
        try:
            await _add(session, admin, UpscaleIn(node_id=node_id, preset=body.preset), True)
            queued += 1
        except errors.HTTPException:  # _add faalt vóór het iets toevoegt: niets terug te draaien
            skipped += 1
    return BatchOut(queued=queued, skipped=skipped)


# --- iedereen -----------------------------------------------------------------------------------


class StatusOut(BaseModel):
    enabled: bool
    start: int
    end: int


@user_router.get("/status", response_model=StatusOut)
async def status(user: CurrentUser, session: Session):
    conf = await upscale.load(session)
    return StatusOut(enabled=conf.enabled, start=conf.start, end=conf.end)


@user_router.get("", response_model=list[UpscaleOut])
async def mine(user: CurrentUser, session: Session):
    rows = await session.scalars(
        select(ArrUpscale)
        .where(ArrUpscale.created_by == user.id)
        .order_by(ArrUpscale.created_at.desc())
        .limit(100)
    )
    return [await _out(session, r) for r in rows]


@user_router.post("", status_code=201, response_model=UpscaleOut)
async def add_mine(body: UpscaleIn, user: CurrentUser, session: Session):
    if not (await upscale.load(session)).enabled:
        raise fail(409, "arr_upscale_off", "AI-upscaling staat uit")
    return await _out(session, await _add(session, user, body, as_admin=False))


@user_router.delete("/{job_id}", status_code=204)
async def cancel_mine(job_id: uuid.UUID, user: CurrentUser, session: Session):
    row = await session.get(ArrUpscale, job_id)
    if row is None or row.created_by != user.id:
        raise fail(404, "not_found", "Die opdracht bestaat niet")
    return await _cancel(session, row)


@router.delete("/{job_id}", status_code=204)
async def cancel(job_id: uuid.UUID, admin: AdminUser, session: Session):
    row = await session.get(ArrUpscale, job_id)
    if row is None:
        raise fail(404, "not_found", "Die opdracht bestaat niet")
    return await _cancel(session, row)


async def _cancel(session, row: ArrUpscale) -> Response:
    if row.state in ("queued", "running"):
        row.state = "cancelled"
        row.updated_at = _now()
        await session.commit()
    else:
        await session.delete(row)
        await session.commit()
    return Response(status_code=204)


async def _view(session) -> UpscaleView:
    conf = await upscale.load(session)
    seen = await session.scalar(select(ArrUpscale.seen_at).order_by(ArrUpscale.seen_at.desc()))
    return UpscaleView(
        enabled=conf.enabled,
        start=conf.start,
        end=conf.end,
        vram_mb=conf.vram_mb,
        token_set=conf.token_sha is not None,
        window_open=upscale.seconds_left(dt.datetime.now(), conf.start, conf.end) > 0,
        worker_seen_at=heartbeat.latest(seen, heartbeat.get("upscaler").seen_at),
        worker_note=heartbeat.get("upscaler").note,
        bad_token_at=heartbeat.get("upscaler").bad_token_at,
    )


@admin_router.get("", response_model=UpscaleView)
async def settings_view(admin: AdminUser, session: Session):
    return await _view(session)


@admin_router.put("", response_model=UpscaleView)
async def settings_save(body: UpscaleSettings, admin: AdminUser, session: Session):
    if body.start == body.end:
        raise fail(422, "invalid_input", "Het venster mag niet leeg zijn", field="end")
    conf = await upscale.load(session)
    await upscale.store(
        session,
        replace(conf, enabled=body.enabled, start=body.start, end=body.end, vram_mb=body.vram_mb),
    )
    return await _view(session)


@admin_router.post("/token")
async def token(admin: AdminUser, session: Session):
    return {"token": await upscale.new_token(session)}


# --- de upscaler --------------------------------------------------------------------------------


async def worker(
    session: Session,
    settings: Config,
    authorization: Annotated[str | None, Header()] = None,
) -> upscale.UpscaleConf:
    conf = await upscale.load(session)
    given = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not (upscale.token_ok(conf, given) or upscale.key_ok(settings.upscale_worker_key, given)):
        heartbeat.bad_token("upscaler")
        raise fail(401, "unauthorized", "Geen geldig token van de upscaler")
    return conf


Worker = Annotated[upscale.UpscaleConf, Depends(worker)]


async def _job(session, job_id: uuid.UUID) -> ArrUpscale:
    row = await session.get(ArrUpscale, job_id)
    if row is None:
        raise fail(404, "not_found", "Die opdracht bestaat niet")
    if row.state != "running":
        raise fail(409, "arr_upscale_stopped", "Deze opdracht loopt niet (meer)")
    return row


def _idle(kind: str, note: str) -> Response:
    """Niets te doen: 204, met de reden in X-Platform-Note (ASCII), zodat de helper die in zijn
    log zet (bugfixronde 1 van 8/12: de log zei alleen "niets te doen", terwijl de kaart bezet
    bleef door een vastgelopen job van de andere helper)."""
    heartbeat.seen(kind, note)
    return Response(status_code=204, headers={"X-Platform-Note": note})


class ClaimIn(BaseModel):
    # Testronde 13/12: de helper vond geen bruikbare Vulkan-GPU ("invalid gpu device"): niets
    # geven, één melding voor de beheerders, en later opnieuw
    gpu_error: str | None = Field(None, max_length=300)


GPU_ERRORS = ("invalid gpu device", "vkcreateinstance", "vkenumeratephysicaldevices", "no vulkan")


GPU_NOTE = "upscaler_gpu"  # setting: {"at": iso} van de laatste melding over de GPU
GPU_NOTE_EVERY = dt.timedelta(hours=24)


async def _no_gpu(session, reason: str) -> Response:
    """Niets geven. De beheerders horen het hooguit één keer per GPU_NOTE_EVERY, ook over een
    herstart van de app of de helper heen (online-test 13/12: de melding kwam na elke update
    opnieuw als push, en leek op een mislukte taak)."""
    note = f"geen bruikbare GPU: {reason}"[:200]
    resp = _idle("upscaler", note.encode("ascii", "replace").decode())
    heartbeat.BEATS["upscaler"].gpu_error = reason
    row = await session.get(Setting, GPU_NOTE)
    now = _now()
    last = _parse((row.value or {}).get("at")) if row is not None else None
    if last is None or now - last >= GPU_NOTE_EVERY:
        if row is None:
            session.add(Setting(key=GPU_NOTE, value={"at": now.isoformat()}))
        else:
            row.value = {"at": now.isoformat()}
        await session.commit()
        admins = list(await session.scalars(select(User.id).where(User.role == "admin")))
        await notify.add(session, admins, "upscaler_gpu", {"reason": reason[:200]}, "/beheer/media")
    return resp


def _parse(value) -> dt.datetime | None:
    try:
        at = dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.replace(tzinfo=dt.UTC)


async def _gpu_back(session) -> None:
    """De GPU werkt weer: wat door het ontbreken ervan mislukte, terug in de rij (één keer)."""
    heartbeat.get("upscaler").gpu_error = None
    rows = await session.scalars(select(ArrUpscale).where(ArrUpscale.state == "failed"))
    now = _now()
    changed = False
    for row in rows:
        reason = (row.reason or "").lower()
        if any(e in reason for e in GPU_ERRORS):
            row.state, row.reason, row.updated_at = "queued", None, now
            changed = True
    if changed:
        await session.commit()
    # De melding "geen bruikbare GPU" klopt niet meer: weg uit het belletje en het dashboard
    # (webcheck 14/12: het dashboard toonde hem nog toen de GPU al werkte)
    global _gpu_notes_checked
    note = await session.get(Setting, GPU_NOTE)
    if note is not None or not _gpu_notes_checked:
        _gpu_notes_checked = True
        if note is not None:
            await session.delete(note)
        await session.commit()
        await notify.forget_kind(session, "upscaler_gpu", lambda p: True)
        await notify.forget_kind(session, "task", _old_gpu_note)


_gpu_notes_checked = False  # één keer per proces ook de meldingen van vóór de setting


def _old_gpu_note(p: dict) -> bool:
    """De GPU-melding van vóór 565fad32: een taak "upscale" met titel "geen bruikbare GPU"."""
    return p.get("task") == "upscale" and "geen bruikbare gpu" in str(p.get("title", "")).lower()


@worker_router.post("/claim", response_model=Claim)
async def claim(conf: Worker, session: Session, body: ClaimIn | None = None):
    if body is not None and body.gpu_error:
        return await _no_gpu(session, body.gpu_error)
    await _gpu_back(session)
    left = upscale.seconds_left(dt.datetime.now(), conf.start, conf.end)
    if not conf.enabled or left <= 0:
        return _idle("upscaler", "uit" if not conf.enabled else "buiten het venster")
    # De kaart is van de ondertitelaar (Whisper) zolang die bezig is
    if await whisper.gpu_busy(session, ArrWhisper):
        return _idle("upscaler", "de kaart is van de ondertitelaar")
    now = _now()
    rows = list(
        await session.scalars(
            select(ArrUpscale)
            .where(ArrUpscale.state.in_(("running", "queued")))
            .order_by(ArrUpscale.state.desc(), ArrUpscale.created_at)  # running vóór queued
        )
    )
    # Er is maar één upscaler: een job die loopt, is van hem (hervatten)
    row = next((r for r in rows if r.state == "running"), None) or (rows[0] if rows else None)
    if row is None:
        return _idle("upscaler", "niets in de rij")
    node = await session.get(Node, row.node_id)
    if node is None or not node.blob_id or node.deleted_at is not None:
        row.state, row.reason, row.updated_at = "failed", "het origineel is weg", now
        await session.commit()
        return _idle("upscaler", "het origineel is weg")
    row.state = "running"
    row.seen_at = row.updated_at = now
    await session.commit()
    heartbeat.seen("upscaler", None)
    return Claim(
        id=row.id,
        name=node.name,
        size=node.size,
        kind=row.kind,  # type: ignore[arg-type]
        preset=row.preset,  # type: ignore[arg-type]
        scale=row.scale,
        segments_done=row.segments_done,
        seconds_left=left,
        vram_mb=conf.vram_mb,
    )


@worker_router.get("/jobs/{job_id}/source")
async def source(job_id: uuid.UUID, conf: Worker, session: Session, settings: Config):
    row = await _job(session, job_id)
    node = await session.get(Node, row.node_id)
    if node is None or not node.blob_id:
        raise fail(404, "not_found", "Het origineel is weg")
    path = BlobStore(settings.blob_dir).path(node.blob_id)
    return FileResponse(path, media_type="application/octet-stream", filename=node.name)


@worker_router.post("/jobs/{job_id}/progress", response_model=WindowOut)
async def progress(job_id: uuid.UUID, body: ProgressIn, conf: Worker, session: Session):
    row = await _job(session, job_id)
    row.segments_done = body.segments_done
    if body.segments_total is not None:
        row.segments_total = body.segments_total
    row.seen_at = row.updated_at = _now()
    await session.commit()
    left = upscale.seconds_left(dt.datetime.now(), conf.start, conf.end)
    return WindowOut(seconds_left=left if conf.enabled else 0)


def result_name(name: str, kind: str = "video", scale: int = 2) -> str:
    stem, ext = name.rsplit(".", 1) if "." in name else (name, "")
    if kind == "image":
        out = ext.lower() if IMAGE_OUT.get(ext.lower()) in ("JPEG", "WEBP") else "png"
        if out == "png" and ext.lower() == "png":
            out = ext  # de schrijfwijze van het origineel
        elif ext.lower() in ("jpg", "jpeg", "webp"):
            out = ext
        tail = f" - AI {scale}x.{out}"
        return stem[: 255 - len(tail)] + tail
    return f"{stem}{SUFFIX}.mkv"[:255]


def finish_image(png: Path, original: Path, target: Path, fmt: str) -> tuple[str, int]:
    """De png van de upscaler als het formaat van het origineel (JPEG of WebP op kwaliteit 95, of
    PNG), met de EXIF en het kleurprofiel van het origineel (in een thread). Geeft (sha256,
    grootte). Een beeld van meer dan MAX_PIXELS geeft ValueError."""
    import hashlib

    from PIL import Image

    with Image.open(original) as src:
        exif = src.info.get("exif")
        icc = src.info.get("icc_profile")
    with Image.open(png) as big:
        if big.width * big.height > MAX_PIXELS:
            raise ValueError("te groot")
        img = big.convert("RGB") if fmt == "JPEG" and big.mode not in ("RGB", "L") else big
        opts: dict = {}
        if exif:
            opts["exif"] = exif
        if icc:
            opts["icc_profile"] = icc
        if fmt in ("JPEG", "WEBP"):
            opts["quality"] = 95
        if fmt == "JPEG":
            opts["subsampling"] = 0
        img.save(target, fmt, **opts)
    digest = hashlib.sha256()
    with open(target, "rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest(), target.stat().st_size


@worker_router.put("/jobs/{job_id}/result", status_code=204)
async def result(
    job_id: uuid.UUID, request: Request, conf: Worker, session: Session, settings: Config
):
    from app.routers.files import place_file

    row = await _job(session, job_id)
    node = await session.get(Node, row.node_id)
    parent = await session.get(Node, node.parent_id) if node and node.parent_id else None
    owner = await session.get(User, node.owner_id) if node else None
    if node is None or parent is None or owner is None or parent.deleted_at is not None:
        raise fail(404, "not_found", "De map van het origineel is weg")
    blobs = BlobStore(settings.blob_dir)
    image = row.kind == "image"
    name = result_name(node.name, row.kind, row.scale)
    original = blobs.path(node.blob_id) if node.blob_id else None
    await session.commit()
    limit = MAX_IMAGE_BYTES if image else MAX_RESULT_BYTES
    try:
        tmp, sha, size = await blobs.receive(request.stream(), limit)
    except TooLarge as exc:
        raise errors.fail(413, "too_large", "Het resultaat is te groot") from exc
    final = tmp
    try:
        if image:
            if original is None:
                raise fail(404, "not_found", "Het origineel is weg")
            ext = name.rsplit(".", 1)[-1].lower()
            final = tmp.with_name(tmp.name + ".out")
            try:
                sha, size = await anyio.to_thread.run_sync(
                    finish_image, tmp, original, final, IMAGE_OUT.get(ext, "PNG")
                )
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise fail(422, "invalid_input", "Het resultaat is geen bruikbare foto") from exc
        placed = await place_file(
            session,
            blobs,
            owner,
            parent,
            name,
            "replace",
            sha,
            size,
            final,
            actor=owner,
            tz=settings.timezone,
        )
    finally:
        tmp.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
    row = await session.get(ArrUpscale, job_id)
    if row is not None:
        row.state = "done"
        row.result_node_id = placed.id
        row.reason = None
        row.seen_at = row.updated_at = _now()
        by, title, folder = row.created_by, placed.name, placed.parent_id
        await session.commit()
        await notify.task(session, by, "upscale", "done", title, folder_id=folder)
    return Response(status_code=204)


@worker_router.post("/jobs/{job_id}/fail", status_code=204)
async def failed(job_id: uuid.UUID, body: FailIn, conf: Worker, session: Session):
    row = await _job(session, job_id)
    if any(e in (body.reason or "").lower() for e in GPU_ERRORS):
        # Geen fout van de job maar van de GPU (een oudere helper, of de GPU viel net weg):
        # terug in de rij, geen melding per taak (online-test 13/12); de GPU-melding volgt via
        # de claim
        row.state, row.reason, row.updated_at = "queued", None, _now()
        await session.commit()
        return await _no_gpu(session, body.reason or "")
    row.state = "failed"
    row.reason = body.reason
    row.seen_at = row.updated_at = _now()
    node = await session.get(Node, row.node_id)
    by, title, reason = row.created_by, node.name if node else "", body.reason
    # Wie geen beheerder is, ziet de rij op /beheer niet: dan de map van het origineel
    creator = await session.get(User, by) if by else None
    folder = node.parent_id if node and creator and creator.role != "admin" else None
    await session.commit()
    await notify.task(session, by, "upscale", "failed", title, reason=reason, folder_id=folder)
    return Response(status_code=204)
