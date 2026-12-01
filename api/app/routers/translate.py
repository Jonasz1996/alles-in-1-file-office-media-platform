"""Vertalen op /tools. Zie app/translate/: de eigen motor (plugin vertalen-lokaal) als die aan
staat en modellen heeft, anders een LibreTranslate-server.

GET  /api/v1/tools/translate/config      -> {configured, can_edit, languages, error, url, has_key,
     local}. url, has_key en local (stand van de eigen motor) alleen voor een beheerder;
     languages leeg (met error) als de motor weg is.
PUT  /api/v1/tools/translate/config      (beheerder) {url, key, keep_key} -> idem
     Leeg adres zet Vertalen uit. Een nieuw adres moet de talen kunnen geven (anders 503).
POST /api/v1/tools/translate             {text, source ("auto"), target} -> {text, detected}
POST /api/v1/tools/translate/file        multipart: file óf id, source, target, save
     txt, md, srt of vtt (hooguit 2 MB), docx of odt (hooguit 20 MB; de alinea's in hun eigen
     opmaak), pdf (alleen met id: de tekst die het zoeken al las; het resultaat is een .txt).
     De vorm blijft (app/translate/files.py). save=true met een id: naast het origineel als
     "<naam>.<doel>.<ext>" -> 201 {node}; anders als download.

Fouten: 404 not_found; 413 too_large; 422 invalid_input, translate_format;
502 translate_failed; 503 translate_off, translate_unreachable.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel, Field

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment
from app.models import Blob, BlobText
from app.routers.files import Store, get_access, one_out, place_file
from app.routers.office_saveas import copy_target
from app.security import AdminUser, CurrentUser
from app.translate import engine, files

log = logging.getLogger("platform.translate")
router = APIRouter(prefix="/api/v1/tools/translate", tags=["tools"])
Config = Annotated[Settings, Depends(get_settings)]

MAX_TEXT = 20_000
MAX_FILE = 2 * 1024 * 1024
# docx en odt: de tekst is maar een deel van het bestand
MAX_DOC = 20 * 1024 * 1024
DOC_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "odt": "application/vnd.oasis.opendocument.text",
}
LANG = r"^(auto|[a-z]{2,3}([-_][A-Za-z]{2,4})?)$"


# Zoveel tekens uit een PDF hooguit (de motor vertaalt in stukken)
MAX_PDF_CHARS = 500_000


async def _pdf_text(path: Path) -> str:
    """De tekst van een PDF via de worker (Op.TEXT); leeg als dat niet lukt."""
    from app.extract import batch

    try:
        fd = batch.open_blob(path)
    except OSError:
        return ""
    try:
        ran = await batch.via_worker([fd], ["pdf"], max_chars=MAX_PDF_CHARS)
    except Exception:  # noqa: BLE001 - worker weg of druk: dan de tekst van het zoeken
        log.warning("vertalen: de tekst van een PDF lezen via de worker mislukte", exc_info=True)
        return ""
    finally:
        os.close(fd)
    found = ran.found[0] if ran.found else None
    return found.text if found is not None and found.state != "failed" else ""


def _engine_fail(e: engine.EngineError):
    if e.code == "translate_off":
        return errors.fail(503, "translate_off", "Vertalen is nog niet ingesteld")
    if e.code == "translate_unreachable":
        return errors.fail(503, "translate_unreachable", "De vertaalserver is niet bereikbaar")
    return errors.fail(502, "translate_failed", "Vertalen lukte niet")


class ConfigOut(BaseModel):
    configured: bool
    can_edit: bool
    languages: list[dict]
    error: str | None = None
    url: str | None = None
    has_key: bool = False
    # De eigen motor (plugin vertalen-lokaal): alleen voor een beheerder, None als die uit staat
    local: dict | None = None


class ConfigIn(BaseModel):
    url: str = Field(default="", max_length=2000)
    key: str = Field(default="", max_length=500)
    keep_key: bool = True


async def _config(session, settings, user) -> ConfigOut:
    conf = await engine.load(session, settings)
    admin = user.role == "admin"
    try:
        motor = engine.pick(settings, conf)
    except engine.EngineError:
        motor = None  # geen eigen motor en geen adres: niet ingesteld
    out = ConfigOut(
        configured=motor is not None,
        can_edit=admin,
        languages=[],
        url=conf.url if admin else None,
        has_key=bool(conf.key) if admin else False,
        local=engine.local_info(settings) if admin else None,
    )
    if motor is not None:
        await session.commit()  # niets openhouden tijdens het verzoek naar buiten
        try:
            out.languages = await motor.languages()
        except engine.EngineError as e:
            out.error = e.code
    return out


@router.get("/config")
async def get_config(user: CurrentUser, session: Session, settings: Config) -> ConfigOut:
    return await _config(session, settings, user)


@router.put("/config")
async def put_config(
    body: ConfigIn, user: AdminUser, session: Session, settings: Config
) -> ConfigOut:
    url = body.url.strip()
    if url and not engine.valid_url(url):
        raise errors.fail(422, "invalid_input", "Een adres begint met http:// of https://")
    if url:
        old = await engine.load(session, settings)
        key = (old.key if body.keep_key else body.key.strip()) or None
        try:
            await engine.Libre(engine.Conf(url=url, key=key)).languages()
        except engine.EngineError as e:
            raise _engine_fail(e) from None
    await engine.save(session, settings, url or None, body.key.strip() or None, body.keep_key)
    return await _config(session, settings, user)


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    source: str = Field(default="auto", pattern=LANG)
    target: str = Field(pattern=LANG)


class TranslateOut(BaseModel):
    text: str
    detected: str | None


@router.post("")
async def translate(
    body: TranslateIn, user: CurrentUser, session: Session, settings: Config
) -> TranslateOut:
    conf = await engine.load(session, settings)
    await session.commit()
    try:
        # Per alinea: de motor houdt de alinea's zo zeker uit elkaar
        parts, template = files.segments("txt", body.text)
        done, detected = await engine.pick(settings, conf).translate(
            parts, body.source, body.target
        )
    except engine.EngineError as e:
        engine.STATS.fail("text", e.code)
        raise _engine_fail(e) from None
    engine.STATS.ok("text", sum(map(len, parts)))
    return TranslateOut(text=files.rebuild(template, done), detected=detected)


@router.post("/file")
async def translate_file(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Config,
    target: Annotated[str, Form(pattern=LANG)],
    source: Annotated[str, Form(pattern=LANG)] = "auto",
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - zo heet het veld
    save: Annotated[bool, Form()] = False,
):
    if (file is None) == (id is None) or (save and id is None):
        raise errors.fail(422, "invalid_input", "Kies één bestand")
    node = None
    text_of_pdf: str | None = None
    if file is not None:
        name = (file.filename or "tekst.txt").rsplit("/", 1)[-1]
        data = await file.read(MAX_DOC + 1)
    else:
        node = (await get_access(session, user, id, "read")).node
        if node.kind != "file" or not node.blob_id:
            raise errors.fail(422, "not_a_file", "Alleen bestanden")
        blob = await session.get(Blob, node.blob_id)
        if blob is None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        name = node.name
        if files.kind_of(name) == files.PDF:
            # De tekstlaag van de PDF zelf (de lezer van zoeken, in de worker: pdfium nooit in
            # het app-proces); lukt dat niet, dan wat het zoeken en de OCR al lazen
            await session.commit()
            text_of_pdf = await _pdf_text(blobs.path(blob.sha256))
            if not text_of_pdf.strip():
                row = await session.get(BlobText, blob.sha256)
                if row is not None:
                    text_of_pdf = "\n\n".join(p for p in (row.body, row.ocr) if p.strip())
            if not text_of_pdf.strip():
                raise errors.fail(
                    422,
                    "translate_no_text",
                    "In deze PDF is geen tekst gevonden (een scan zonder tekstlaag: eerst OCR)",
                )
            data = b""
        else:
            if blob.size > MAX_DOC:
                raise errors.fail(413, "too_large", "Te groot om te vertalen (hooguit 20 MB)")
            data = await anyio.Path(blobs.path(blob.sha256)).read_bytes()
    kind = files.kind_of(name)
    if kind is None or (kind == files.PDF and text_of_pdf is None):
        raise errors.fail(
            422,
            "translate_format",
            "Alleen tekst (.txt, .md), ondertitels (.srt, .vtt), documenten (.docx, .odt) en "
            "PDF's uit Bestanden",
        )
    if len(data) > (MAX_DOC if kind in files.DOCS else MAX_FILE):
        raise errors.fail(413, "too_large", "Te groot om te vertalen")
    doc = None
    if kind in files.DOCS:
        try:
            doc = files.Document(kind, data)
        except files.DocError:
            raise errors.fail(
                422, "translate_format", "Dit document kan niet gelezen worden"
            ) from None
        parts, template = doc.parts(), []
    else:
        source_text = text_of_pdf if kind == files.PDF else files.decode(data)
        parts, template = files.segments("txt" if kind == files.PDF else kind, source_text)
    conf = await engine.load(session, settings)
    folder = await copy_target(session, user, node) if save and node else None
    await session.commit()
    try:
        done, detected = await engine.pick(settings, conf).translate(parts, source, target)
    except engine.EngineError as e:
        engine.STATS.fail("file", e.code)
        raise _engine_fail(e) from None
    engine.STATS.ok("file", sum(map(len, parts)))
    stem = PurePosixPath(name).stem
    if doc is not None:
        out = doc.rebuild(done)
        media = DOC_TYPES[kind]
        result = f"{stem}.{target}.{kind}"
    else:
        out = files.rebuild(template, done).encode("utf-8")
        media = "text/plain; charset=utf-8"
        result = f"{stem}.{target}.{'txt' if kind == files.PDF else kind}"

    if folder is None:
        return Response(
            out,
            media_type=media,
            headers={
                "Content-Disposition": attachment(result, "vertaling.txt"),
                "Cache-Control": "no-store",
                "X-Detected-Language": detected or "",
            },
        )
    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    fd, tmp = await anyio.to_thread.run_sync(lambda: tempfile.mkstemp(dir=blobs.tmp))
    path = Path(tmp)
    try:

        def write() -> None:
            with os.fdopen(fd, "wb") as f:
                f.write(out)

        await anyio.to_thread.run_sync(write)
        placed = await place_file(
            session,
            blobs,
            folder.owner,
            folder.parent,
            result,
            "rename",
            hashlib.sha256(out).hexdigest(),
            len(out),
            path,
            actor=user,
            guard=folder.guard,
            tz=settings.timezone,
        )
    finally:
        await anyio.Path(path).unlink(missing_ok=True)
    node_out = await one_out(session, user, placed)
    return Response(node_out.model_dump_json(), status_code=201, media_type="application/json")
