"""De PDF-tools op /tools (Stirling-achtig): samenvoegen, splitsen, pagina's kiezen of weghalen,
draaien, comprimeren, afbeeldingen naar PDF en terug, paginanummers en watermerk, wachtwoord
eraf en de tekst eruit. Het werk zelf doet app/pdftools/work.py in een eigen proces.

POST /api/v1/tools/pdf/{op}     multipart: files (0..n), ids ("id,id,..."), opts (JSON), save
    De bronnen: geüploade bestanden (van je computer) en/of bestanden uit Bestanden (ids, in
    deze volgorde na de uploads; leesrecht genoeg). Antwoord:
    - save=false: het resultaat als download (één bestand, of een zip bij meerdere);
    - save=true (alleen met ids): het resultaat als nieuw bestand naast het eerste bestand uit
      Bestanden (of in je eigen hoofdmap, zoals bij Omzetten) -> 201 {nodes: [NodeOut]}.
POST /api/v1/tools/pdf/info     idem, alleen de eerste bron -> {pages} (voor de web-app)
POST /api/v1/tools/pdf/inspect  idem -> alles over de PDF als JSON (metadata, maten, lettertypen,
                                beveiliging, formulier, handtekeningen, bijlagen, inhoud)

Grenzen: samen hooguit MAX_BYTES, hooguit MAX_SOURCES bronnen, TIMEOUT s rekenen, en hooguit 2
tegelijk op de server en 1 per gebruiker (SLOTS; anders 429 rate_limited). Fouten: 404
not_found; 413 too_large; 422 invalid_input, not_a_file, pdf_unreadable, pdf_password, pdf_pages,
pdf_too_many, pdf_image, pdf_ocr, pdf_ocr_locked, pdf_ocr_pages, pdf_no_images,
pdf_no_bookmarks; 429
rate_limited; 504 pdf_timeout.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import time
import uuid
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from app.models import Blob
from app.routers.files import NodeOut, Store, get_access, one_out, place_file
from app.routers.office_saveas import copy_target
from app.security import CurrentUser
from app.toolopts import parse_opts

log = logging.getLogger("platform.pdftools")

MAX_OCR_PAGES = 100

router = APIRouter(prefix="/api/v1/tools/pdf", tags=["tools"])

OPS = (
    "merge",
    "pages",
    "remove",
    "split",
    "rotate",
    "images",
    "to_images",
    "compress",
    "unlock",
    "stamp",
    "text",
    "crop",
    "nup",
    "scale",
    "blank",
    "add_blank",
    "ocr",
    "extract_images",
    "add_image",
    "insert",
    "flatten",
    "redact",
    "strip_meta",
)
MAX_BYTES = 500 * 1024 * 1024
MAX_SOURCES = 100
TIMEOUT = 600.0
MEMORY_MB = 2048


_KIND: contextvars.ContextVar[str] = contextvars.ContextVar("tools_kind", default="other")


class ToolSlots:
    """Zware tools (PDF, omzetten, archieven, OCR): hooguit `total` tegelijk op de server en
    `per_user` per gebruiker; is er geen plek, dan meteen 429 (niet wachten). Eén proces, één
    event loop: tellen en verhogen gebeurt zonder await ertussen, dus zonder lock. `runs`,
    `refused`, de duur (`seconds`: per soort een histogram met BUCKETS) en de mislukte
    (`failed`: per soort en foutcode) tellen voor /metrics (sinds de start van dit proces)."""

    BUCKETS = (0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0)

    def __init__(self, total: int = 2, per_user: int = 1):
        self.total, self.per_user = total, per_user
        self.users: dict[uuid.UUID, int] = {}
        self.runs: dict[str, int] = {}
        self.refused = 0
        self.refused_kind: dict[str, int] = {}
        # soort -> (aantal per bucket, niet opgeteld; som in seconden; aantal)
        self.seconds: dict[str, tuple[list[int], float, int]] = {}
        # (soort, foutcode) -> aantal; de soort komt uit hold(), via een contextvar
        self.failed: dict[tuple[str, str], int] = {}
        # PDF-bewerking -> (som in seconden, aantal), voor de duur per bewerking (punt 107)
        self.op_seconds: dict[str, tuple[float, int]] = {}

    def fail(self, code: str) -> None:
        """Een mislukte bewerking tellen bij de soort van de hold() waarin ze liep."""
        key = (_KIND.get(), code)
        self.failed[key] = self.failed.get(key, 0) + 1

    def observe(self, kind: str, seconds: float) -> None:
        counts, total, n = self.seconds.get(kind) or ([0] * len(self.BUCKETS), 0.0, 0)
        for i, edge in enumerate(self.BUCKETS):
            if seconds <= edge:
                counts[i] += 1
                break
        self.seconds[kind] = (counts, total + seconds, n + 1)

    def busy(self, user_id: uuid.UUID) -> bool:
        return sum(self.users.values()) >= self.total or self.users.get(user_id, 0) >= self.per_user

    def check(self, user_id: uuid.UUID, kind: str = "other") -> None:
        """429 als er nu geen plek is (vóór het werk begint: geen werkmap voor niets)."""
        if self.busy(user_id):
            self.refused += 1
            self.refused_kind[kind] = self.refused_kind.get(kind, 0) + 1
            raise errors.fail(429, "rate_limited", "Even te druk; probeer het zo opnieuw")

    @asynccontextmanager
    async def hold(
        self, user_id: uuid.UUID, kind: str = "other", op: str | None = None
    ) -> AsyncIterator[None]:
        self.check(user_id, kind)
        self.users[user_id] = self.users.get(user_id, 0) + 1
        self.runs[kind] = self.runs.get(kind, 0) + 1
        started = time.monotonic()
        token = _KIND.set(kind)
        try:
            yield
        finally:
            _KIND.reset(token)
            took = time.monotonic() - started
            self.observe(kind, took)
            if op:
                total, n = self.op_seconds.get(op, (0.0, 0))
                self.op_seconds[op] = (total + took, n + 1)
            left = self.users[user_id] - 1
            if left:
                self.users[user_id] = left
            else:
                del self.users[user_id]


SLOTS = ToolSlots()


def configure_slots(settings: Settings) -> None:
    """De grenzen uit de instellingen (PLATFORM_TOOLS_SLOTS_TOTAL, ..._PER_USER), bij de start.
    Per gebruiker nooit meer dan op de hele node."""
    SLOTS.total = max(1, min(64, settings.tools_slots_total))
    SLOTS.per_user = max(1, min(SLOTS.total, settings.tools_slots_per_user))


API_DIR = Path(__file__).resolve().parents[2]

FILE_RESPONSES = {
    200: {
        "description": "Het resultaat, of JSON bij info, inspect en save",
        "content": {
            "application/pdf": {},
            "application/zip": {},
            "application/json": {},
        },
    }
}

# Wat er achter de naam van het resultaat komt, per bewerking
SUFFIX = {
    "merge": "samengevoegd",
    "pages": "pagina's",
    "remove": "pagina's weg",
    "split": "",
    "rotate": "gedraaid",
    "images": "",
    "to_images": "",
    "compress": "kleiner",
    "unlock": "zonder wachtwoord",
    "stamp": "gestempeld",
    "text": "",
    "crop": "bijgesneden",
    "nup": "",
    "scale": "",
    "blank": "",
    "add_blank": "met lege pagina's",
    "ocr": "",
    "extract_images": "",
    "add_image": "met afbeelding",
    "insert": "aangevuld",
    "flatten": "vast",
    "redact": "weggelakt",
    "strip_meta": "zonder metadata",
}

MESSAGES = {
    "pdf_unreadable": "Dit is geen leesbare PDF",
    "pdf_password": "Deze PDF heeft een wachtwoord; vul het in",
    "pdf_pages": "Die pagina's bestaan niet in dit document",
    "pdf_too_many": "Te veel pagina's (hooguit 2000)",
    "pdf_image": "Een van de afbeeldingen kon niet worden gelezen",
    "pdf_ocr": "Tekstherkenning lukte niet (staat de mediaworker aan, met OCR?)",
    "pdf_ocr_locked": "Haal eerst het wachtwoord eraf (Wachtwoord eraf), dan tekstherkenning",
    "pdf_no_images": "Er staan geen afbeeldingen in deze pagina's",
    "pdf_no_bookmarks": "Deze PDF heeft geen bladwijzers (op dat niveau)",
    "pdf_redact_none": "Die woorden staan niet (als tekst) in deze PDF",
    "pdf_redact_many": "Te veel treffers om weg te lakken (hooguit 500)",
    "invalid_input": "Ongeldige invoer",
}


def _fail(code: str):
    if code not in MESSAGES:
        code = "invalid_input"
    return errors.fail(422, code, MESSAGES[code])


def _ids(raw: str) -> list[uuid.UUID]:
    out = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                out.append(uuid.UUID(part))
            except ValueError:
                raise _fail("invalid_input") from None
    return out


def _stem(name: str) -> str:
    stem = PurePosixPath(name).stem or "document"
    return stem[:180]


def result_name(op: str, first: str, suffix: str, ext: str) -> str:
    """rapport.pdf + merge -> "rapport (samengevoegd).pdf"; split p1-2 -> "rapport (p1-2).pdf"."""
    parts = [p for p in (SUFFIX.get(op, ""), suffix) if p]
    label = f" ({', '.join(parts)})" if parts else ""
    return f"{_stem(first)}{label}.{ext}"


async def _ocr_options(settings: Settings, source: str, options: dict) -> dict:
    """Welke pagina's (spec), dan de herkenning; de PDF zelf mag geen wachtwoord hebben: de
    mediaworker opent hem zonder."""
    from app.pdftools import work

    if options.get("password"):
        raise _fail("pdf_ocr_locked")
    info = await run_worker({"op": "info", "sources": [source], "opts": {}})
    if "error" in info:
        raise _fail("pdf_ocr_locked" if info["error"] == "pdf_password" else info["error"])
    try:
        pages = sorted(set(work.parse_spec(options.get("spec"), int(info["pages"]))))
    except work.Fail as e:
        raise _fail(e.code) from None
    except ValueError:
        raise _fail("invalid_input") from None
    if len(pages) > MAX_OCR_PAGES:
        raise errors.fail(
            422, "pdf_ocr_pages", "Hooguit 100 pagina's tegelijk; kies minder pagina's"
        )
    return {"layers": await ocr_layers(settings, source, pages)}


async def ocr_layers(settings: Settings, source: str, pages: list[int]) -> dict[str, list]:
    """Tekstherkenning per pagina door de mediaworker (Op.OCR, zoals de OCR van de zoekindex;
    alleen de worker start de herkenning). Geeft per pagina (index vanaf 0) de woorden als
    [tekst, x, y, w, h], deel van de pagina zoals je hem ziet (app/ocr/store.placed)."""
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
    layers: dict[str, list] = {}
    for i in pages:
        try:
            # Dezelfde aanroep als de OCR van de zoekindex (die gaat vóór: dan jobs.Defer)
            summary, words = await step._ocr(settings, Path(source), "pdf", i + 1)
        except (client.WorkerBusy, TimeoutError, jobs.Defer):
            raise busy from None
        except (client.WorkerDown, client.WorkerFailed, OSError):
            raise _fail("pdf_ocr") from None
        if summary.get("state") == "failed":
            raise _fail("pdf_ocr")
        layers[str(i)] = store.placed(words, summary) if summary.get("state") == "done" else []
    return layers


class WorkerCrash(Exception):
    """Het proces stopte met een fout (een bestand dat het liet vallen, of te veel geheugen)."""


async def run_worker(request: dict, module: str = "app.pdftools.work") -> dict:
    """Het werk in een eigen proces, met een tijdgrens; bij overschrijden de hele groep weg.
    Ook voor Omzetten (app.convert.work)."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        module,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(API_DIR),
        start_new_session=True,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(json.dumps(request).encode()), TIMEOUT)
    except TimeoutError:
        with anyio.CancelScope(shield=True):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        SLOTS.fail("timeout")
        raise errors.fail(
            504, "pdf_timeout", "Dit duurde te lang; probeer minder pagina's"
        ) from None
    except BaseException:
        with anyio.CancelScope(shield=True):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        raise
    if proc.returncode != 0:
        log.warning("tools: het werk (%s) stopte met %s: %s", module, proc.returncode, err[-500:])
        SLOTS.fail("crash")
        raise WorkerCrash()
    answer = json.loads(out)
    if isinstance(answer, dict) and isinstance(answer.get("error"), str):
        SLOTS.fail(answer["error"])
    return answer


async def _digest(path: Path) -> tuple[str, int]:
    def run() -> tuple[str, int]:
        digest = hashlib.sha256()
        size = 0
        with open(path, "rb") as f:
            while chunk := f.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size

    return await anyio.to_thread.run_sync(run)


def _zip(files: list[tuple[Path, str]], target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        taken: set[str] = set()
        for path, name in files:
            n, k = name, 2
            while n in taken:
                stem, dot, ext = name.rpartition(".")
                n = f"{stem} ({k}).{ext}" if dot else f"{name} ({k})"
                k += 1
            taken.add(n)
            z.write(path, n)


def _disposition(name: str) -> str:
    return attachment(name, "document.pdf")


MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jp2": "image/jp2",
    "tiff": "image/tiff",
    "txt": "text/plain",
}


@router.post(
    "/{op}",
    responses=FILE_RESPONSES,
)
async def pdf_tool(
    op: str,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 - FastAPI leest dit zo
    ids: Annotated[str, Form(max_length=40 * MAX_SOURCES)] = "",
    opts: Annotated[str, Form(max_length=10_000)] = "{}",
    save: Annotated[bool, Form()] = False,
):
    """Een PDF-bewerking (op: merge, insert, pages, …; zie OPS) op uploads (`files`) of
    bestanden uit Bestanden (`ids`). Zonder `save` het resultaat als download (PDF, of een zip
    bij meerdere bestanden); met `save` 201 {nodes} naast het origineel. info en inspect geven
    JSON."""
    if op not in OPS and op not in ("info", "inspect", "thumbs"):
        raise errors.fail(404, "not_found", "Niet gevonden")
    try:
        options = parse_opts(opts)
    except ValueError:
        raise _fail("invalid_input") from None
    node_ids = _ids(ids)
    if not files and not node_ids:
        raise _fail("invalid_input")
    if len(files) + len(node_ids) > MAX_SOURCES:
        raise _fail("invalid_input")
    if save and not node_ids:
        raise _fail("invalid_input")

    # De bronnen: eerst de uploads (al op schijf, bij python-multipart), dan uit Bestanden
    names: list[str] = []
    total = 0
    work_root = blobs.tmp
    await anyio.Path(work_root).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=work_root)))
    try:
        sources: list[str] = []
        for i, f in enumerate(files):
            target = work / f"in-{i}"
            async with await anyio.open_file(target, "wb") as out:
                while chunk := await f.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise errors.fail(413, "too_large", "Samen te groot (hooguit 500 MB)")
                    await out.write(chunk)
            sources.append(str(target))
            names.append((f.filename or "document.pdf").rsplit("/", 1)[-1])
        first_node = None
        for node_id in node_ids:
            node = (await get_access(session, user, node_id, "read")).node
            if node.kind != "file" or not node.blob_id:
                raise errors.fail(422, "not_a_file", "Alleen bestanden")
            blob = await session.get(Blob, node.blob_id)
            if blob is None:
                raise errors.fail(404, "not_found", "Niet gevonden")
            total += blob.size
            if total > MAX_BYTES:
                raise errors.fail(413, "too_large", "Samen te groot (hooguit 500 MB)")
            sources.append(str(blobs.path(blob.sha256)))
            names.append(node.name)
            first_node = first_node or node
        target_folder = await copy_target(session, user, first_node) if save else None
        await session.commit()  # niets openhouden tijdens het rekenen

        SLOTS.check(user.id, "pdf")
        async with SLOTS.hold(user.id, "pdf", op):
            out_dir = work / "out"
            out_dir.mkdir()
            if op == "ocr":
                options = await _ocr_options(settings, sources[0], options)
            try:
                answer = await run_worker(
                    {
                        "op": op,
                        "sources": sources,
                        "out": str(out_dir),
                        "opts": options,
                        "memory_mb": MEMORY_MB,
                    }
                )
            except WorkerCrash:
                raise _fail("pdf_unreadable") from None
        if "error" in answer:
            raise _fail(answer["error"])
        if op in ("info", "inspect", "thumbs"):
            # Geen bestand: de werkmap meteen weg (info liet hem eerder staan)
            await anyio.to_thread.run_sync(shutil.rmtree, work, True)
            return {"pages": answer["pages"]} if op == "info" else answer

        # Logo erop: de naam komt van de PDF, ook als de afbeelding eerst kwam
        first = names[0]
        if op == "add_image":
            first = next((n for n in names if n.lower().endswith(".pdf")), first)
        made = []
        for item in answer["files"]:
            path = Path(item["path"])
            if path.parent != out_dir:  # alleen wat het werk in out zette
                raise _fail("invalid_input")
            ext = path.suffix.lstrip(".") or "pdf"
            made.append((path, result_name(op, first, item["suffix"], ext)))

        if save:
            nodes: list[NodeOut] = []
            for path, name in made:
                sha, size = await _digest(path)
                placed = await place_file(
                    session,
                    blobs,
                    target_folder.owner,
                    target_folder.parent,
                    name,
                    "rename",
                    sha,
                    size,
                    path,
                    actor=user,
                    guard=target_folder.guard,
                    tz=settings.timezone,
                )
                nodes.append(await one_out(session, user, placed))
            await anyio.to_thread.run_sync(shutil.rmtree, work, True)
            return Response(
                json.dumps({"nodes": [n.model_dump(mode="json") for n in nodes]}),
                status_code=201,
                media_type="application/json",
            )

        if len(made) == 1:
            path, name = made[0]
            mime = MIME.get(path.suffix.lstrip("."), "application/octet-stream")
        else:
            path = work / "resultaat.zip"
            await anyio.to_thread.run_sync(_zip, made, path)
            name = f"{_stem(names[0])}.zip"
            mime = "application/zip"
        return FileResponse(
            path,
            media_type=mime,
            headers={"Content-Disposition": _disposition(name), "Cache-Control": "no-store"},
            background=BackgroundTask(shutil.rmtree, work, True),
        )
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
        raise
