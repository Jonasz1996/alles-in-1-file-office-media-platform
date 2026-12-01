"""Tekst uit een afbeelding (/tools/ocr-image; docs/backlog-tools.md punt 15).

POST /api/v1/tools/ocr   multipart: `file` (een afbeelding van je computer) of `id` (een
                         afbeelding uit Bestanden) -> {text, words}

De herkenning doet de mediaworker (Op.OCR, kind image), net als de OCR van foto's in de zoekindex
en "Tekstherkenning" bij de PDF-tools: alleen de worker start de herkenning (Keuze 22). Telt mee
bij de zware tools (pdf_tools.SLOTS: 1 per gebruiker, 2 op de server). Niets wordt bewaard.

Fouten: 404 not_found; 413 too_large; 422 invalid_input, not_a_file, pdf_ocr (de worker kan het
niet: uit, of zonder OCR), pdf_image (geen afbeelding); 429 rate_limited.
"""

from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Annotated

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob
from app.routers.files import Store, get_access
from app.routers.pdf_tools import SLOTS, _fail
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/tools", tags=["tools"])

MAX_BYTES = 50 * 1024 * 1024


class OcrOut(BaseModel):
    text: str
    words: int


async def recognise(settings: Settings, path: Path) -> dict:
    """{text, words} van één afbeelding, via de mediaworker."""
    from app import jobs
    from app.media import client
    from app.ocr import step, store

    busy = errors.fail(429, "rate_limited", "Even te druk; probeer het zo opnieuw")
    try:
        caps = await client.caps()
    except (client.WorkerBusy, TimeoutError):
        raise busy from None
    except (client.WorkerDown, OSError):
        raise _fail("pdf_ocr") from None
    if not caps.ocr:
        raise _fail("pdf_ocr")
    try:
        summary, words = await step._ocr(settings, path, "image", 1)
    except (client.WorkerBusy, TimeoutError, jobs.Defer):
        raise busy from None
    except (client.WorkerDown, client.WorkerFailed, OSError):
        raise _fail("pdf_ocr") from None
    state = summary.get("state")
    if state == "failed":
        raise _fail("pdf_image" if summary.get("code") == "ocr_bad_image" else "pdf_ocr")
    if state != "done":
        return {"text": "", "words": 0}
    return {"text": store.text_of(words), "words": len(words)}


@router.post("/ocr", response_model=OcrOut)
async def ocr_image(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File()] = None,
    id: Annotated[uuid.UUID | None, Form()] = None,  # noqa: A002 - de naam in het formulier
) -> dict:
    """De tekst van één afbeelding (upload of id uit Bestanden), herkend door de mediaworker."""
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
        if blob.size > MAX_BYTES:
            raise errors.fail(413, "too_large", "Te groot (hooguit 50 MB)")
        source = blobs.path(blob.sha256)
    await session.commit()  # niets openhouden tijdens het herkennen

    async with SLOTS.hold(user.id, "ocr"):
        if source is not None:
            return await recognise(settings, source)
        assert file is not None
        await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
        work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
        try:
            target = work / "in"
            total = 0
            async with await anyio.open_file(target, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Te groot (hooguit 50 MB)")
                    await out.write(chunk)
            return await recognise(settings, target)
        finally:
            await anyio.to_thread.run_sync(shutil.rmtree, work, True)
