"""Virusscan (plugin `virusscan`; uit = deze routers bestaan niet).

Beheer:
GET  /api/v1/admin/virusscan                 de stand: clamd bereikbaar, tellingen, vondsten.

Bestanden (wie het bestand mag lezen):
GET  /api/v1/virusscan/files/{id}            de laatste uitslag van dit bestand:
     {status: schoon|besmet|te_groot|fout|niet_gescand, signature, scanned_at}
POST /api/v1/virusscan/files/{id}            nu scannen (rechtsklik, Virusscan) -> idem.
     Besmet: zoals op de achtergrond (prullenbak als quarantaine aan staat, meldingen).
GET  /api/v1/virusscan/folders/{id}          de bestanden onder deze map om te scannen, één
     per inhoud: {files: [{id, name, size}], more}; de web-app scant ze een voor een (met
     voortgang), zodat geen enkel verzoek lang duurt.

Fouten: 404 not_found; 422 not_a_file, not_a_folder; 503 virusscan_unreachable.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app import errors, virusscan
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, Node, VirusResult
from app.routers.files import get_access, subtree_rows
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/admin/virusscan", tags=["virusscan"])
files = APIRouter(prefix="/api/v1/virusscan", tags=["virusscan"])
Config = Annotated[Settings, Depends(get_settings)]

# Een map: hooguit zoveel inhouden in één lijst
MAX_FOLDER = 5000


@router.get("")
async def get_status(admin: AdminUser, session: Session) -> dict[str, Any]:
    """Of clamd bereikbaar is, hoeveel er gescand is en de laatste vondsten."""
    return await virusscan.status(session)


class ScanOut(BaseModel):
    status: str
    signature: str | None = None
    scanned_at: datetime | None = None


def _out(row: VirusResult | None) -> ScanOut:
    if row is None:
        return ScanOut(status="niet_gescand")
    return ScanOut(status=row.status, signature=row.signature, scanned_at=row.scanned_at)


async def _file(session, user, node_id: uuid.UUID) -> Node:
    node = (await get_access(session, user, node_id, "read")).node
    if node.kind != "file" or not node.blob_id:
        raise errors.fail(422, "not_a_file", "Alleen bestanden")
    return node


@files.get("/files/{node_id}")
async def file_status(node_id: uuid.UUID, user: CurrentUser, session: Session) -> ScanOut:
    node = await _file(session, user, node_id)
    return _out(await session.get(VirusResult, node.blob_id))


@files.post("/files/{node_id}")
async def scan_file(
    node_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> ScanOut:
    node = await _file(session, user, node_id)
    blob = await session.get(Blob, node.blob_id)
    if blob is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    try:
        row = await virusscan.scan_now(session, settings, blob.sha256, blob.size)
    except virusscan.ClamdError as exc:
        # Met de oorzaak (adres, poort, wat er misging): dan zie je meteen of het de instelling
        # of de scanner zelf is
        raise errors.fail(
            503,
            "virusscan_unreachable",
            f"De virusscanner (ClamAV) is niet bereikbaar: {exc}",
            cause=str(exc),
        ) from None
    return _out(row)


class FolderFile(BaseModel):
    id: uuid.UUID
    name: str
    size: int


class FolderOut(BaseModel):
    files: list[FolderFile]
    more: bool


@files.get("/folders/{node_id}")
async def folder_files(node_id: uuid.UUID, user: CurrentUser, session: Session) -> FolderOut:
    folder = (await get_access(session, user, node_id, "read")).node
    if folder.kind == "file":
        raise errors.fail(422, "not_a_folder", "Alleen mappen")
    rows = await subtree_rows(
        session, folder.id, Node.id, Node.name, Node.kind, Node.blob_id, live=True
    )
    seen: set[str] = set()
    picked: list[tuple[uuid.UUID, str, str]] = []
    more = False
    for nid, name, kind, sha in rows:
        if kind != "file" or not sha or sha in seen:
            continue
        if len(picked) >= MAX_FOLDER:
            more = True
            break
        seen.add(sha)
        picked.append((nid, name, sha))
    sizes: dict[str, int] = {}
    if picked:
        for part in range(0, len(picked), 500):
            chunk = [sha for *_, sha in picked[part : part + 500]]
            query = select(Blob.sha256, Blob.size).where(Blob.sha256.in_(chunk))
            for sha, size in await session.execute(query):
                sizes[sha] = size
    return FolderOut(
        files=[FolderFile(id=nid, name=name, size=sizes.get(sha, 0)) for nid, name, sha in picked],
        more=more,
    )
