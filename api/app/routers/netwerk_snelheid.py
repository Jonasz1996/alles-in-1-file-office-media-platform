"""Netwerk testen → Snelheidstest (plugin netwerk-snelheid, docs/netwerk.md), zoals OpenSpeedTest:
de browser meet hoe snel hij met deze server praat.

    GET    /api/v1/netwerk/snelheid/ping                 → 204 (zo klein mogelijk)
    GET    /api/v1/netwerk/snelheid/download?mb=25       → willekeurige bytes (geen cache)
    POST   /api/v1/netwerk/snelheid/upload               → {bytes} (de body wordt weggegooid)
    GET    /api/v1/netwerk/snelheid/resultaten           → {items} (de laatste 200)
    POST   /api/v1/netwerk/snelheid/resultaten           {download, upload, ping, jitter, label?}
    DELETE /api/v1/netwerk/snelheid/resultaten/{id}      → 204

De bytes zijn willekeurig (niet te comprimeren) en gaan niet door de JSON-compressie. Download en
upload hebben een bovengrens (MAX_MB per verzoek); de browser start er een paar tegelijk.
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import Session
from app.errors import fail
from app.models import NetResult
from app.netwerk.auth import Me

router = APIRouter(prefix="/api/v1/netwerk/snelheid", tags=["netwerk"])
MAX_MB = 200
CHUNK = 256 * 1024
_RANDOM = os.urandom(4 * 1024 * 1024)
NO_STORE = {"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"}


@router.get("/ping", status_code=204)
async def ping(user: Me) -> Response:
    return Response(status_code=204, headers=NO_STORE)


@router.get("/download")
async def download(user: Me, mb: float = 25) -> StreamingResponse:
    size = int(max(0.01, min(mb, MAX_MB)) * 1024 * 1024)

    async def body():
        sent = 0
        offset = int.from_bytes(os.urandom(2), "big") % (len(_RANDOM) - CHUNK)
        while sent < size:
            n = min(CHUNK, size - sent)
            start = (offset + sent) % (len(_RANDOM) - CHUNK)
            yield _RANDOM[start : start + n]
            sent += n

    return StreamingResponse(
        body(),
        media_type="application/octet-stream",
        headers={**NO_STORE, "Content-Length": str(size)},
    )


@router.post("/upload")
async def upload(request: Request, user: Me) -> dict[str, Any]:
    limit = MAX_MB * 1024 * 1024
    got = 0
    t0 = time.monotonic()
    async for chunk in request.stream():
        got += len(chunk)
        if got > limit:
            raise fail(413, "too_large", f"Hooguit {MAX_MB} MB per keer")
    return {"bytes": got, "ms": round((time.monotonic() - t0) * 1000, 1)}


class ResultIn(BaseModel):
    download: float = Field(ge=0, le=1_000_000)  # Mbit/s
    upload: float = Field(ge=0, le=1_000_000)
    ping: float = Field(ge=0, le=100_000)  # ms
    jitter: float = Field(0, ge=0, le=100_000)
    label: str = Field("", max_length=100)


def _out(r: NetResult) -> dict[str, Any]:
    return {"id": str(r.id), "at": r.at.isoformat(), "target": r.target, **(r.data or {})}


@router.get("/resultaten")
async def results(user: Me, session: Session) -> dict[str, Any]:
    rows = await session.scalars(
        select(NetResult)
        .where(NetResult.user_id == user.id, NetResult.kind == "speed")
        .order_by(NetResult.at.desc())
        .limit(200)
    )
    return {"items": [_out(r) for r in rows.all()]}


@router.post("/resultaten", status_code=201)
async def save(body: ResultIn, request: Request, user: Me, session: Session) -> dict[str, Any]:
    from app.security import client_ip
    from app.useragent import device_label

    ip = client_ip(request)
    data = body.model_dump()
    data["device"] = device_label(request.headers.get("user-agent"))
    data["ip"] = ip
    r = NetResult(
        user_id=user.id, kind="speed", target=body.label or data["device"] or ip, data=data
    )
    session.add(r)
    await session.commit()
    return _out(r)


@router.delete("/resultaten/{result_id}", status_code=204)
async def remove(result_id: uuid.UUID, user: Me, session: Session) -> Response:
    r = await session.get(NetResult, result_id)
    if r is None or r.user_id != user.id or r.kind != "speed":
        raise fail(404, "not_found", "Niet gevonden")
    await session.delete(r)
    await session.commit()
    return Response(status_code=204)
