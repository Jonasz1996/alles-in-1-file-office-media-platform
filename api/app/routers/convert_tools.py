"""Omzetten en bewerken van afbeeldingen op /tools (fase 10, eerste stuk). Het werk doet
app/convert/work.py in een eigen proces.

POST /api/v1/tools/convert/collage  multipart: files en/of ids (2 tot 20), opts -> JPG of PNG
POST /api/v1/tools/convert/favicon  multipart: file óf id, opts (fit, background, name) -> zip
POST /api/v1/tools/convert/image    multipart: file óf id, opts (JSON, zie work.py), mode
    mode download (standaard): het resultaat als download;
    mode copy (met id): als nieuw bestand naast het origineel, "<stam>.<ext>" (bestaat dat al,
        dan een nieuwe naam) -> 201 NodeOut;
    mode replace (met id): als nieuwe versie van het bestand zelf (de oude blijft als versie);
        alleen als het formaat hetzelfde blijft (anders 422 convert_ext) en met schrijfrecht.
Eén bestand per verzoek: de web-app loopt een selectie af en toont zo de voortgang.

Fouten: 403 read_only; 404 not_found; 413 too_large; 422 invalid_input, not_a_file, trashed,
convert_unreadable, convert_too_big, convert_failed, convert_ext; 429 rate_limited; 504
pdf_timeout.
"""

from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Annotated

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment
from app.models import Blob, Node, User
from app.routers.files import (
    Store,
    get_access,
    get_tree_access,
    is_trashed,
    one_out,
    place_file,
    writable,
)
from app.routers.office_saveas import copy_target
from app.routers.pdf_tools import SLOTS, WorkerCrash, _digest, _ids, run_worker
from app.security import CurrentUser
from app.toolopts import parse_opts

IMAGE_RESPONSES = {
    200: {
        "description": "De afbeelding, of JSON bij opslaan in Bestanden",
        "content": {
            "image/jpeg": {},
            "image/png": {},
            "image/webp": {},
            "image/avif": {},
            "application/json": {},
        },
    }
}

router = APIRouter(prefix="/api/v1/tools/convert", tags=["tools"])

MAX_BYTES = 200 * 1024 * 1024
# Gelukte omzettingen per doelformaat, sinds de start (backlog-tools punt 137)
FORMATS_DONE: dict[str, int] = {}
MIME = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "avif": "image/avif",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "ico": "image/x-icon",
    "pdf": "application/pdf",
    "heic": "image/heic",
    "jp2": "image/jp2",
    "tga": "image/x-tga",
    "qoi": "image/qoi",
    "ppm": "image/x-portable-pixmap",
    "icns": "image/icns",
    "jxl": "image/jxl",
}


LOGO_MAX_BYTES = 20 * 1024 * 1024


# JPEG XL: de handtekening van een losse codestream en van de container
JXL_MAGIC = (b"\xff\x0a", b"\x00\x00\x00\x0cJXL \r\n\x87\n")


def is_jxl(head: bytes) -> bool:
    return any(head.startswith(m) for m in JXL_MAGIC)


def jxl_distance(quality: object) -> float:
    """De kwaliteit (1..100) als distance van libjxl: 100 = verliesloos, 90 = 1.0 (visueel
    verliesloos), lager = kleiner."""
    q = quality if isinstance(quality, int) and not isinstance(quality, bool) else 90
    q = max(1, min(100, q or 90))
    return 0.0 if q == 100 else round(min(15.0, 0.1 + (100 - q) * 0.09), 2)


async def _jxl(src: Path, dest: Path, to: str, distance: float = 1.0) -> None:
    """Eén beeld van PNG naar JPEG XL of terug, in de mediaworker (Pillow kent JPEG XL niet)."""
    import os

    from app.media import client
    from app.media.wire import Op
    from app.media.worker.args import ImageArgs

    args = ImageArgs(demuxer="png_pipe" if to == "jxl" else "jpegxl_pipe", to=to, distance=distance)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600)
    try:
        try:
            call, _ = await client.call(Op.IMAGE, args, source=src, fds=[fd])
        finally:
            os.close(fd)
        async with call:
            async for _event in call.events():
                pass
    except client.WorkerFailed:
        raise _fail("convert_failed" if to == "jxl" else "convert_unreadable") from None
    except (client.WorkerBusy, TimeoutError):
        raise errors.fail(
            429, "rate_limited", "De mediaworker is te druk; probeer het zo opnieuw"
        ) from None
    except (client.WorkerDown, OSError):
        raise errors.fail(
            503, "convert_no_worker", "De mediaworker draait niet; JPEG XL kan nu niet"
        ) from None


def _fail(code: str):
    if code == "convert_unreadable":
        return errors.fail(422, "convert_unreadable", "Deze afbeelding kon niet worden gelezen")
    if code == "convert_too_big":
        return errors.fail(422, "convert_too_big", "Deze afbeelding heeft te veel pixels")
    if code == "convert_failed":
        return errors.fail(422, "convert_failed", "Opslaan in dit formaat lukte niet")
    if code == "convert_logo":
        return errors.fail(422, "convert_logo", "Het logo kon niet worden gelezen")
    return errors.fail(422, "invalid_input", "Ongeldige invoer")


@router.post(
    "/image",
    responses=IMAGE_RESPONSES,
)
async def convert_image(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - zo heet het veld
    opts: Annotated[str, Form(max_length=2000)] = "{}",
    mode: Annotated[str, Form(pattern="^(download|copy|replace)$")] = "download",
    logo: Annotated[UploadFile | None, File()] = None,
):
    """Een afbeelding omzetten (formaat, kleiner, draaien, metadata weg): als download, of als kopie
    of vervanging in Bestanden. Met `logo` (een afbeelding, hooguit 20 MB) en `opts.logo` komt
    dat logo erop."""
    if (file is None) == (id is None) or (mode != "download" and id is None):
        raise _fail("invalid_input")
    try:
        options = parse_opts(opts)
    except ValueError:
        raise _fail("invalid_input") from None

    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        node: Node | None = None
        if file is not None:
            name = (file.filename or "afbeelding").rsplit("/", 1)[-1]
            source = work / "in"
            total = 0
            async with await anyio.open_file(source, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Te groot (hooguit 200 MB)")
                    await out.write(chunk)
        else:
            need = "write" if mode == "replace" else "read"
            found = await (get_tree_access if mode == "replace" else get_access)(
                session, user, id, need
            )
            node = found.node
            if node.kind != "file" or not node.blob_id:
                raise errors.fail(422, "not_a_file", "Alleen bestanden")
            if mode == "replace" and found.owner and await is_trashed(session, node):
                raise errors.fail(422, "trashed", "Zet het bestand eerst terug uit de prullenbak")
            blob = await session.get(Blob, node.blob_id)
            if blob is None:
                raise errors.fail(404, "not_found", "Niet gevonden")
            if blob.size > MAX_BYTES:
                raise errors.fail(413, "too_large", "Te groot (hooguit 200 MB)")
            name = node.name
            source = blobs.path(blob.sha256)
        logo_path: Path | None = None
        if logo is not None:
            logo_path = work / "logo"
            total = 0
            async with await anyio.open_file(logo_path, "wb") as out:
                while chunk := await logo.read(1024 * 1024):
                    total += len(chunk)
                    if total > LOGO_MAX_BYTES:
                        raise errors.fail(413, "too_large", "Het logo is te groot (hooguit 20 MB)")
                    await out.write(chunk)
        folder = await copy_target(session, user, node) if mode == "copy" and node else None
        await session.commit()

        to_jxl = options.get("format") == "jxl"
        if to_jxl:  # eerst alles met Pillow naar PNG, daarna JPEG XL in de mediaworker
            options = {**options, "format": "png"}
            options.pop("target_kb", None)
        async with await anyio.open_file(source, "rb") as fh:
            head = await fh.read(16)
        from_jxl = is_jxl(head)
        SLOTS.check(user.id, "convert")
        async with SLOTS.hold(user.id, "convert"):
            out_dir = work / "out"
            out_dir.mkdir()
            if from_jxl:
                decoded = work / "in.png"
                await _jxl(Path(source), decoded, "png")
                source = decoded
                if not options.get("format"):
                    to_jxl = True  # "hetzelfde als de bron"
                    options = {**options, "format": "png"}
            try:
                answer = await run_worker(
                    {
                        "source": str(source),
                        "out": str(out_dir),
                        "opts": options,
                        "logo": str(logo_path) if logo_path else None,
                        "max_pixels": settings.preview_max_pixels,
                        "memory_mb": 2048,
                    },
                    "app.convert.work",
                )
            except WorkerCrash:
                raise _fail("convert_unreadable") from None
        if "error" in answer:
            raise _fail(answer["error"])
        path = Path(answer["path"])
        ext = str(answer["ext"])
        if path.parent != out_dir or ext not in MIME:
            raise _fail("invalid_input")
        if to_jxl:
            jxl = out_dir / "out.jxl"
            async with SLOTS.hold(user.id, "convert"):
                await _jxl(path, jxl, "jxl", jxl_distance(options.get("quality")))
            path, ext = jxl, "jxl"
        FORMATS_DONE[ext] = FORMATS_DONE.get(ext, 0) + 1  # /metrics (punt 137)
        stem = PurePosixPath(name).stem or "afbeelding"
        result = f"{stem}.{ext}"

        if mode == "download":
            return FileResponse(
                path,
                media_type=MIME[ext],
                headers={
                    "Content-Disposition": attachment(result, f"afbeelding.{ext}"),
                    "Cache-Control": "no-store",
                },
                background=BackgroundTask(shutil.rmtree, work, True),
            )

        sha, size = await _digest(path)
        if mode == "copy":
            placed = await place_file(
                session,
                blobs,
                folder.owner,
                folder.parent,
                result,
                "rename",
                sha,
                size,
                path,
                actor=user,
                guard=folder.guard,
                tz=settings.timezone,
            )
        else:
            if PurePosixPath(name).suffix.lower().lstrip(".").replace("jpeg", "jpg") != ext:
                raise errors.fail(
                    422,
                    "convert_ext",
                    "Vervangen kan alleen in hetzelfde formaat; kies anders een kopie",
                )
            node = await session.get(Node, id)
            parent = await session.get(Node, node.parent_id)
            owner = user if node.owner_id == user.id else await session.get(User, node.owner_id)
            placed = await place_file(
                session,
                blobs,
                owner,
                parent,
                node.name,
                "replace",
                sha,
                size,
                path,
                actor=user,
                guard=None if node.owner_id == user.id else writable(user.id, node.id),
                only=node.id,
                tz=settings.timezone,
            )
        out = await one_out(session, user, placed)
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        return Response(out.model_dump_json(), status_code=201, media_type="application/json")
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        raise


@router.post("/info")
async def image_info(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - zo heet het veld
) -> dict:
    """Foto-informatie: formaat, maat en EXIF (ook GPS, met de plek in graden) van één
    afbeelding, zonder de pixels te decoderen. Het lezen gebeurt in een eigen proces, zoals bij
    omzetten; niets wordt bewaard."""
    if (file is None) == (id is None):
        raise _fail("invalid_input")
    source: Path | None = None
    if id is not None:
        node = (await get_access(session, user, id, "read")).node
        if node.kind != "file" or not node.blob_id:
            raise errors.fail(422, "not_a_file", "Alleen bestanden")
        blob = await session.get(Blob, node.blob_id)
        if blob is None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        source = blobs.path(blob.sha256)
    await session.commit()

    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        if source is None:
            assert file is not None
            source = work / "in"
            total = 0
            async with await anyio.open_file(source, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Te groot (hooguit 200 MB)")
                    await out.write(chunk)
        async with SLOTS.hold(user.id, "info"):
            try:
                answer = await run_worker(
                    {
                        "op": "info",
                        "source": str(source),
                        "max_pixels": settings.preview_max_pixels,
                        "memory_mb": 512,
                    },
                    "app.convert.work",
                )
            except WorkerCrash:
                raise _fail("convert_unreadable") from None
        if "error" in answer:
            raise _fail(answer["error"])
        return answer
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)


async def _save_next_to(
    session, blobs, settings, user, folder, filename: str, path: Path, work: Path
):
    """Het resultaat als nieuw bestand in `folder` (copy_target van het origineel; bestaat de
    naam al, dan een nieuwe naam) -> 201 NodeOut. Ruimt de werkmap op."""
    sha, size = await _digest(path)
    placed = await place_file(
        session,
        blobs,
        folder.owner,
        folder.parent,
        filename,
        "rename",
        sha,
        size,
        path,
        actor=user,
        guard=folder.guard,
        tz=settings.timezone,
    )
    out = await one_out(session, user, placed)
    await anyio.to_thread.run_sync(shutil.rmtree, work, True)
    return Response(out.model_dump_json(), status_code=201, media_type="application/json")


@router.post("/favicon", responses={200: {"content": {"application/zip": {}}}})
async def favicon_pack(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - zo heet het veld
    opts: Annotated[str, Form(max_length=500)] = "{}",
    save: Annotated[bool, Form()] = False,
):
    """Favicon-pakket: één afbeelding naar een zip met favicon.ico, PNG's van 16 tot 512 px,
    apple-touch-icon, site.webmanifest en de HTML-regels. opts: fit (pad of crop), background
    (#rrggbb, voor apple-touch-icon en het manifest), name (voor het manifest). Met `save` (en
    `id`) als "<naam> favicon.zip" naast het origineel -> 201 NodeOut."""
    if (file is None) == (id is None) or (save and id is None):
        raise _fail("invalid_input")
    try:
        options = parse_opts(opts)
    except ValueError:
        raise _fail("invalid_input") from None
    source: Path | None = None
    name = "favicon"
    if id is not None:
        node = (await get_access(session, user, id, "read")).node
        if node.kind != "file" or not node.blob_id:
            raise errors.fail(422, "not_a_file", "Alleen bestanden")
        blob = await session.get(Blob, node.blob_id)
        if blob is None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        if blob.size > MAX_BYTES:
            raise errors.fail(413, "too_large", "Te groot (hooguit 200 MB)")
        source = blobs.path(blob.sha256)
        name = f"{PurePosixPath(node.name).stem or 'afbeelding'} favicon"
    folder = await copy_target(session, user, node) if save and id is not None else None
    await session.commit()

    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        if source is None:
            assert file is not None
            source = work / "in"
            total = 0
            async with await anyio.open_file(source, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Te groot (hooguit 200 MB)")
                    await out.write(chunk)
        SLOTS.check(user.id, "favicon")
        async with SLOTS.hold(user.id, "favicon"):
            out_dir = work / "out"
            out_dir.mkdir()
            try:
                answer = await run_worker(
                    {
                        "op": "favicon",
                        "source": str(source),
                        "out": str(out_dir),
                        "opts": options,
                        "max_pixels": settings.preview_max_pixels,
                        "memory_mb": 2048,
                    },
                    "app.convert.work",
                )
            except WorkerCrash:
                raise _fail("convert_unreadable") from None
        if "error" in answer:
            raise _fail(answer["error"])
        path = Path(answer["path"])
        if path.parent != out_dir:
            raise _fail("invalid_input")
        if folder is not None:
            return await _save_next_to(
                session, blobs, settings, user, folder, f"{name}.zip", path, work
            )
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        raise
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": attachment(f"{name}.zip", "favicon.zip")},
        background=BackgroundTask(shutil.rmtree, work, True),
    )


async def _combine(
    user,
    session,
    blobs,
    settings: Settings,
    files: list[UploadFile],
    ids: str,
    opts: str,
    save: bool,
    *,
    op: str,
    name: str,
    exts: tuple[str, ...],
    most: int,
):
    """Collage en animatie: 2 tot `most` beelden uit uploads en/of Bestanden, in de volgorde
    `opts.order` (indexen in eerst de uploads, dan de ids), door de worker tot een `name.<ext>`.
    Met `save` (alleen met ids) naast de eerste -> 201 NodeOut, anders de download."""
    try:
        options = parse_opts(opts)
    except ValueError:
        raise _fail("invalid_input") from None
    node_ids = _ids(ids)
    if not 2 <= len(files) + len(node_ids) <= most or (save and (files or not node_ids)):
        raise _fail("invalid_input")

    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        sources: list[str] = []
        total = 0
        first_node: Node | None = None
        for i, f in enumerate(files):
            target = work / f"in-{i}"
            async with await anyio.open_file(target, "wb") as out:
                while chunk := await f.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Samen te groot (hooguit 200 MB)")
                    await out.write(chunk)
            sources.append(str(target))
        for node_id in node_ids:
            node = (await get_access(session, user, node_id, "read")).node
            if node.kind != "file" or not node.blob_id:
                raise errors.fail(422, "not_a_file", "Alleen bestanden")
            blob = await session.get(Blob, node.blob_id)
            if blob is None:
                raise errors.fail(404, "not_found", "Niet gevonden")
            total += blob.size
            if total > MAX_BYTES:
                raise errors.fail(413, "too_large", "Samen te groot (hooguit 200 MB)")
            sources.append(str(blobs.path(blob.sha256)))
            first_node = first_node or node
        folder = await copy_target(session, user, first_node) if save and first_node else None
        await session.commit()
        order = options.get("order")
        if order is not None:
            if not isinstance(order, list) or sorted(o for o in order if type(o) is int) != list(
                range(len(sources))
            ):
                raise _fail("invalid_input")
            sources = [sources[i] for i in order]

        SLOTS.check(user.id, op)
        async with SLOTS.hold(user.id, op):
            out_dir = work / "out"
            out_dir.mkdir()
            try:
                answer = await run_worker(
                    {
                        "op": op,
                        "sources": sources,
                        "out": str(out_dir),
                        "opts": options,
                        "max_pixels": settings.preview_max_pixels,
                        "memory_mb": 2048,
                    },
                    "app.convert.work",
                )
            except WorkerCrash:
                raise _fail("convert_unreadable") from None
        if "error" in answer:
            raise _fail(answer["error"])
        path = Path(answer["path"])
        ext = str(answer["ext"])
        if path.parent != out_dir or ext not in exts:
            raise _fail("invalid_input")
        if folder is not None:
            return await _save_next_to(
                session, blobs, settings, user, folder, f"{name}.{ext}", path, work
            )
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        raise
    return FileResponse(
        path,
        media_type=MIME[ext],
        headers={"Content-Disposition": attachment(f"{name}.{ext}")},
        background=BackgroundTask(shutil.rmtree, work, True),
    )


@router.post("/collage", responses=IMAGE_RESPONSES)
async def collage(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 - FastAPI leest dit zo
    ids: Annotated[str, Form(max_length=40 * 20)] = "",
    opts: Annotated[str, Form(max_length=500)] = "{}",
    save: Annotated[bool, Form()] = False,
):
    """Collage: 2 tot 20 afbeeldingen naast elkaar, onder elkaar of in een raster, als JPG,
    PNG of WebP. opts: layout (row, column, grid), size (hoogte, breedte of vakje in px), gap, cols,
    background (#rrggbb), format (jpg, png), order (de volgorde als indexen in eerst de uploads,
    dan de ids). Uploads (`files`) en/of uit Bestanden (`ids`). Met
    `save` (alleen met `ids`) als "collage.<ext>" naast de eerste -> 201 NodeOut."""
    return await _combine(
        user,
        session,
        blobs,
        settings,
        files,
        ids,
        opts,
        save,
        op="collage",
        name="collage",
        exts=("jpg", "png", "webp"),
        most=20,
    )


@router.post("/animate", responses=IMAGE_RESPONSES)
async def animate(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 - FastAPI leest dit zo
    ids: Annotated[str, Form(max_length=40 * 100)] = "",
    opts: Annotated[str, Form(max_length=500)] = "{}",
    save: Annotated[bool, Form()] = False,
):
    """Animatie: 2 tot 100 afbeeldingen als GIF of WebP, in de gegeven volgorde. opts: size
    (vak in px, 50 tot 1000), delay (ms per beeld), loop, background, format (gif, webp), order
    (zoals bij collage). Met `save` (alleen met `ids`) als "animatie.<ext>" naast de eerste."""
    return await _combine(
        user,
        session,
        blobs,
        settings,
        files,
        ids,
        opts,
        save,
        op="animate",
        name="animatie",
        exts=("gif", "webp"),
        most=100,
    )
