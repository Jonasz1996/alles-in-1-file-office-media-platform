"""Ondertekenen (plugin ondertekenen, docs/ondertekenen.md): PDF's ondertekenen zoals LibreSign,
met de eID (een gekwalificeerde elektronische handtekening, PAdES) of met een getekende
handtekening die je vrij op de pagina zet.

GET  /api/v1/ondertekenen/handtekeningen  → {folder_id, items: [{id, name, size}]}: je bewaarde
     handtekeningen (PNG's in de map Handtekeningen van je bestanden)
POST /api/v1/ondertekenen/handtekeningen  (multipart: file, name) → node: een getekende
     handtekening bewaren; minstens MIN_WIDTH pixels breed (scherp genoeg voor elk systeem)
POST /api/v1/ondertekenen/plaatsen {file_id, image_id, places, lang?} → {node}: de afbeelding
     op de pagina's (geen digitale handtekening), als "<naam> (ondertekend).pdf" ernaast
POST /api/v1/ondertekenen/eid/voorbereiden {file_id, certificate, algorithms?, image_id?, place?,
     reason?, location?, lang?} → {token, hash, hash_function, signer}: de PDF klaarzetten met
     een handtekeningveld; de browser laat de kaart `hash` ondertekenen (Web eID)
POST /api/v1/ondertekenen/eid/afronden {token, signature} → {node, timestamp, warning?}
POST /api/v1/ondertekenen/controleren {file_id} → {signatures: [...]}

Het werk met de PDF gebeurt in een eigen proces (app/ondertekenen/work.py). Tussen voorbereiden
en afronden (de pincode) staat de klaargezette PDF in data_dir/ondertekenen/wacht/<token>, hooguit
WAIT_S seconden; het certificaat en de hash staan erbij, zodat afronden alleen kan met precies die
handtekening.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import errors, plugins
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, Node, User
from app.routers import files as files_router
from app.routers.files import NodeOut, Store, get_access, one_out, place_file
from app.routers.office_saveas import copy_target
from app.security import CurrentUser
from app.storage import TooLarge

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/ondertekenen", tags=["ondertekenen"])

API_DIR = Path(__file__).resolve().parents[2]
FOLDER = "Handtekeningen"
MAX_PDF = 100 * 1024 * 1024
MAX_IMAGE = 10 * 1024 * 1024
MAX_UPLOAD = 8 * 1024 * 1024
# Een handtekening van 6 cm breed op 300 dpi is ±700 pixels; de tekenpagina maakt er 2400
MIN_WIDTH = 600
MAX_SIDE = 8000
WAIT_S = 15 * 60
TIMEOUT = 120
MEMORY_MB = 1536
TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
# Hooguit zoveel werk tegelijk (elk een eigen proces met een PDF in het geheugen)
SLOTS = asyncio.Semaphore(2)

# Wat het werk (work.py) teruggeeft → de fout van de API
WORK_ERRORS: dict[str, tuple[int, str, str]] = {
    "pdf_unreadable": (422, "pdf_unreadable", "Deze PDF kan niet gelezen worden"),
    "pdf_encrypted": (
        422,
        "sign_pdf_encrypted",
        "Deze PDF heeft een wachtwoord; haal het er eerst af (Tools → PDF-tools → Ontgrendelen)",
    ),
    "pdf_locked": (
        422,
        "sign_pdf_locked",
        "Deze PDF is vergrendeld: wie hem certificeerde, staat geen handtekeningen meer toe",
    ),
    "invalid_page": (422, "sign_invalid_page", "Die pagina bestaat niet in deze PDF"),
    "image_invalid": (422, "sign_image_invalid", "De handtekening moet een PNG-afbeelding zijn"),
    "eid_certificate": (422, "eid_certificate", "Het certificaat van de kaart is niet te lezen"),
    "eid_unsupported": (
        422,
        "eid_unsupported",
        "Deze kaart ondertekent op een manier die we (nog) niet kennen",
    ),
    "eid_signature_invalid": (
        422,
        "eid_signature_invalid",
        "De handtekening van de kaart klopt niet met het certificaat; probeer opnieuw",
    ),
    "invalid_input": (422, "invalid_input", "Ongeldige invoer"),
}

NAMES = {"nl": "ondertekend", "en": "signed"}
LINES = {
    "nl": ("Digitaal ondertekend door {name}", "{when}"),
    "en": ("Digitally signed by {name}", "{when}"),
}


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")


def _lang(value: str | None) -> str:
    return "en" if (value or "").lower().startswith("en") else "nl"


def _b64(value: str, code: str = "invalid_input") -> bytes:
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise errors.fail(422, code, "Ongeldige invoer") from None
    if not data:
        raise errors.fail(422, code, "Ongeldige invoer")
    return data


class Place(BaseModel):
    page: int = Field(ge=1, le=100_000)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class PlaceIn(BaseModel):
    file_id: uuid.UUID
    image_id: uuid.UUID
    places: list[Place] = Field(min_length=1, max_length=50)
    lang: str | None = Field(None, max_length=10)


class Algorithm(BaseModel):
    cryptoAlgorithm: str = Field(max_length=20)  # noqa: N815 - zoals Web eID het noemt
    hashFunction: str = Field(max_length=20)  # noqa: N815
    paddingScheme: str = Field(max_length=20)  # noqa: N815


class PrepareIn(BaseModel):
    file_id: uuid.UUID
    certificate: str = Field(min_length=100, max_length=20_000)
    algorithms: list[Algorithm] = Field(default_factory=list, max_length=50)
    image_id: uuid.UUID | None = None
    place: Place | None = None
    reason: str = Field("", max_length=200)
    location: str = Field("", max_length=200)
    lang: str | None = Field(None, max_length=10)


class FinishIn(BaseModel):
    token: str = Field(min_length=20, max_length=64)
    signature: str = Field(min_length=10, max_length=4000)


class CheckIn(BaseModel):
    file_id: uuid.UUID


# --- hulpjes ----------------------------------------------------------------------------------


def _root(settings: Settings) -> Path:
    return plugins.state_dir(settings, "ondertekenen")


async def _run(request: dict) -> dict:
    """Het werk in een eigen proces (zoals de PDF-tools), met een tijdgrens; bij overschrijden de
    hele groep weg."""
    async with SLOTS:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "app.ondertekenen.work",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(API_DIR),
            start_new_session=True,
        )
        try:
            out, err = await asyncio.wait_for(
                proc.communicate(json.dumps({**request, "memory_mb": MEMORY_MB}).encode()),
                TIMEOUT,
            )
        except BaseException as e:
            with anyio.CancelScope(shield=True):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()
            if isinstance(e, TimeoutError):
                raise errors.fail(504, "sign_timeout", "Dit duurde te lang") from None
            raise
    if proc.returncode != 0:
        log.warning("ondertekenen: het werk stopte met %s: %s", proc.returncode, err[-500:])
        raise errors.fail(*WORK_ERRORS["pdf_unreadable"])
    answer = json.loads(out)
    code = answer.get("error") if isinstance(answer, dict) else "invalid_input"
    if code:
        raise errors.fail(*WORK_ERRORS.get(code, WORK_ERRORS["pdf_unreadable"]))
    return answer


async def _pdf(session, user: User, blobs, node_id: uuid.UUID) -> tuple[Node, Path]:
    node = (await get_access(session, user, node_id, "read")).node
    if node.kind != "file" or not node.blob_id:
        raise errors.fail(422, "not_a_file", "Alleen bestanden")
    if not node.name.lower().endswith(".pdf") and (node.mime or "") != "application/pdf":
        raise errors.fail(422, "sign_not_pdf", "Alleen een PDF kan ondertekend worden")
    blob = await session.get(Blob, node.blob_id)
    if blob is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    if blob.size > MAX_PDF:
        raise errors.fail(413, "too_large", "Te groot (hooguit 100 MB)")
    return node, blobs.path(blob.sha256)


async def _png(session, user: User, blobs, node_id: uuid.UUID) -> Path:
    node = (await get_access(session, user, node_id, "read")).node
    if node.kind != "file" or not node.blob_id:
        raise errors.fail(422, "not_a_file", "Alleen bestanden")
    if not node.name.lower().endswith(".png") and (node.mime or "") != "image/png":
        raise errors.fail(422, "sign_image_invalid", WORK_ERRORS["image_invalid"][2])
    blob = await session.get(Blob, node.blob_id)
    if blob is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    if blob.size > MAX_IMAGE:
        raise errors.fail(413, "too_large", "Te groot (hooguit 10 MB)")
    return blobs.path(blob.sha256)


def _signed_name(name: str, lang: str) -> str:
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    stem = re.sub(r" \((ondertekend|signed)\)$", "", stem)
    return f"{stem[:200]} ({NAMES[lang]}).pdf"


async def _place_result(session, blobs, settings, user: User, node: Node, path: Path, lang: str):
    target = await copy_target(session, user, node)

    def digest() -> tuple[str, int]:
        import hashlib

        h = hashlib.sha256()
        size = 0
        with open(path, "rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
                size += len(chunk)
        return h.hexdigest(), size

    sha, size = await anyio.to_thread.run_sync(digest)
    placed = await place_file(
        session,
        blobs,
        target.owner,
        target.parent,
        _signed_name(node.name, lang),
        "rename",
        sha,
        size,
        path,
        actor=user,
        guard=target.guard,
        tz=settings.timezone,
    )
    return await one_out(session, user, placed)


def _workdir(blobs) -> Path:
    Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=blobs.tmp))


def _sweep(wait: Path) -> None:
    """Klaargezette handtekeningen die niet afgerond werden (geen pincode, venster dicht)."""
    if not wait.is_dir():
        return
    limit = time.time() - WAIT_S
    for d in wait.iterdir():
        try:
            if d.stat().st_mtime < limit:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def _now_text(settings: Settings) -> str:
    try:
        tz = ZoneInfo(settings.timezone)
    except Exception:
        tz = UTC
    return datetime.now(tz).strftime("%d-%m-%Y %H:%M")


# --- handtekeningen (afbeeldingen) ------------------------------------------------------------


async def _folder(session, user: User, create: bool) -> Node | None:
    if not user.root_id:
        return None
    found = await files_router.sibling(session, user.root_id, FOLDER)
    if found is not None and found.kind == "dir" and found.deleted_at is None:
        return found
    if not create:
        return None
    name = FOLDER if found is None else await files_router.free_name(session, user.root_id, FOLDER)
    folder = Node(parent_id=user.root_id, owner_id=user.id, name=name, kind="dir")
    session.add(folder)
    await session.flush()
    return folder


@router.get("/handtekeningen")
async def signatures(user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    folder = await _folder(session, user, create=False)
    if folder is None:
        return {"folder_id": None, "items": []}
    rows = await session.scalars(
        select(Node)
        .where(Node.parent_id == folder.id, Node.kind == "file", Node.deleted_at.is_(None))
        .order_by(Node.modified_at.desc())
        .limit(200)
    )
    items = [
        {"id": str(n.id), "name": n.name, "size": n.size}
        for n in rows.all()
        if n.name.lower().endswith(".png")
    ]
    return {"folder_id": str(folder.id), "items": items}


def _check_png(path: Path) -> tuple[int, int]:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_SIDE * MAX_SIDE
    try:
        with Image.open(path) as im:
            if im.format != "PNG":
                raise ValueError("geen png")
            im.verify()
            return im.size
    except Exception:
        raise errors.fail(422, "sign_image_invalid", WORK_ERRORS["image_invalid"][2]) from None


@router.post("/handtekeningen", status_code=201)
async def save_signature(
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form(max_length=120)] = "",
) -> NodeOut:
    _no_guest(user)

    async def chunks():
        while chunk := await file.read(256 * 1024):
            yield chunk

    try:
        tmp, sha, size = await blobs.receive(chunks(), MAX_UPLOAD)
    except TooLarge:
        raise errors.fail(413, "too_large", "Te groot (hooguit 8 MB)") from None
    try:
        width, height = await anyio.to_thread.run_sync(_check_png, tmp)
        if width < MIN_WIDTH:
            raise errors.fail(
                422,
                "sign_image_small",
                f"Te kleine afbeelding: minstens {MIN_WIDTH} pixels breed",
                min=MIN_WIDTH,
            )
        if width > MAX_SIDE or height > MAX_SIDE:
            raise errors.fail(422, "sign_image_invalid", WORK_ERRORS["image_invalid"][2])
        folder = await _folder(session, user, create=True)
        if folder is None:
            raise errors.fail(404, "folder_not_found", "Map niet gevonden")
        base = re.sub(r"\.png$", "", name.strip(), flags=re.I) or "Handtekening"
        file_name = files_router.clean_name(f"{base[:100]}.png")
        placed = await place_file(
            session,
            blobs,
            user,
            folder,
            file_name,
            "rename",
            sha,
            size,
            tmp,
            actor=user,
            tz=settings.timezone,
        )
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    return await one_out(session, user, placed)


# --- alleen de afbeelding --------------------------------------------------------------------


@router.post("/plaatsen", status_code=201)
async def place(
    body: PlaceIn,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    _no_guest(user)
    node, source = await _pdf(session, user, blobs, body.file_id)
    image = await _png(session, user, blobs, body.image_id)
    await copy_target(session, user, node)  # mag er iets naast? (vóór het werk)
    await session.commit()
    work = await anyio.to_thread.run_sync(_workdir, blobs)
    try:
        out = work / "uit.pdf"
        await _run(
            {
                "op": "stamp",
                "source": str(source),
                "image": str(image),
                "out": str(out),
                "places": [p.model_dump() for p in body.places],
            }
        )
        made = await _place_result(session, blobs, settings, user, node, out, _lang(body.lang))
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
    return {"node": made.model_dump(mode="json")}


# --- met de eID -------------------------------------------------------------------------------


def _certificate(der: bytes):
    from cryptography import x509 as cx

    try:
        cert = cx.load_der_x509_certificate(der)
    except ValueError:
        raise errors.fail(*WORK_ERRORS["eid_certificate"]) from None
    now = datetime.now(UTC)
    if cert.not_valid_after_utc < now or cert.not_valid_before_utc > now:
        raise errors.fail(
            422, "eid_expired", "Het certificaat op de kaart is verlopen (of nog niet geldig)"
        )
    return cert


@router.post("/eid/voorbereiden")
async def prepare(
    body: PrepareIn,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.ondertekenen import work as W

    _no_guest(user)
    der = _b64(body.certificate, "eid_certificate")
    cert = _certificate(der)
    node, source = await _pdf(session, user, blobs, body.file_id)
    image = await _png(session, user, blobs, body.image_id) if body.image_id else None
    await copy_target(session, user, node)
    await session.commit()
    lang = _lang(body.lang)
    name = W.signer_name(cert)
    lines = [x.format(name=name, when=_now_text(settings)) for x in LINES[lang]]
    root = _root(settings)
    wait = root / "wacht"
    await anyio.to_thread.run_sync(_sweep, wait)
    token = secrets.token_urlsafe(24)
    folder = wait / token
    await anyio.Path(folder).mkdir(parents=True, exist_ok=True)
    try:
        answer = await _run(
            {
                "op": "prepare",
                "source": str(source),
                "out": str(folder / "klaar.pdf"),
                "cert": body.certificate,
                "algorithms": [a.model_dump() for a in body.algorithms],
                "place": body.place.model_dump() if body.place else None,
                "image": str(image) if image else None,
                "lines": lines,
                "reason": body.reason.strip(),
                "location": body.location.strip(),
                "chain_cache": str(root / "certs"),
            }
        )
    except BaseException:
        await anyio.to_thread.run_sync(shutil.rmtree, folder, True)
        raise
    state = {
        "user_id": str(user.id),
        "file_id": str(node.id),
        "lang": lang,
        "cert": body.certificate,
        "chain": answer["chain"],
        "md": answer["md"],
        "signed_attrs": answer["signed_attrs"],
        "document_digest": answer["document_digest"],
        "region": answer["region"],
        "created": time.time(),
    }
    await anyio.Path(folder / "staat.json").write_text(json.dumps(state))
    return {
        "token": token,
        "hash": answer["hash"],
        "hash_function": answer["hash_function"],
        "signer": answer["signer"],
    }


@router.post("/eid/afronden", status_code=201)
async def finish(
    body: FinishIn,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    _no_guest(user)
    if not TOKEN.match(body.token):
        raise errors.fail(404, "sign_expired", "Te lang gewacht; begin opnieuw")
    folder = _root(settings) / "wacht" / body.token
    try:
        state = json.loads(await anyio.Path(folder / "staat.json").read_text())
    except (OSError, ValueError):
        raise errors.fail(404, "sign_expired", "Te lang gewacht; begin opnieuw") from None
    if state.get("user_id") != str(user.id) or time.time() - state.get("created", 0) > WAIT_S:
        raise errors.fail(404, "sign_expired", "Te lang gewacht; begin opnieuw")
    _b64(body.signature, "eid_signature_invalid")
    node = (await get_access(session, user, uuid.UUID(state["file_id"]), "read")).node
    await session.commit()
    opts = plugins.options_of(plugins.current(), "ondertekenen")
    out = folder / "ondertekend.pdf"
    answer = await _run(
        {
            "op": "finish",
            "prepared": str(folder / "klaar.pdf"),
            "out": str(out),
            "cert": state["cert"],
            "chain": state["chain"],
            "md": state["md"],
            "signed_attrs": state["signed_attrs"],
            "document_digest": state["document_digest"],
            "region": state["region"],
            "signature": body.signature,
            "tsa_url": str(opts.get("tsa_url") or "").strip(),
        }
    )
    try:
        made = await _place_result(session, blobs, settings, user, node, out, state["lang"])
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, folder, True)
    result: dict[str, Any] = {
        "node": made.model_dump(mode="json"),
        "timestamp": answer["timestamp"],
    }
    if answer.get("tsa_error"):
        result["warning"] = "tsa_failed"
    return result


# --- nakijken ---------------------------------------------------------------------------------


@router.post("/controleren")
async def check(body: CheckIn, user: CurrentUser, session: Session, blobs: Store) -> dict[str, Any]:
    _no_guest(user)
    _node, source = await _pdf(session, user, blobs, body.file_id)
    await session.commit()
    answer = await _run({"op": "verify", "source": str(source)})
    return {"signatures": answer["signatures"]}
