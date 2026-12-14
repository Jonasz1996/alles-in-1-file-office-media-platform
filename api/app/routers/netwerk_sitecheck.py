"""Netwerk testen → Site-check (plugin netwerk-sitecheck, app/netwerk/sitecheck.py,
docs/netwerk.md), zoals Web-Check.

    POST   /api/v1/netwerk/sitecheck          {url, ports?} → verslag (ook bewaard)
    GET    /api/v1/netwerk/sitecheck          → {items: [{id, at, target, score}]}
    GET    /api/v1/netwerk/sitecheck/{id}     → verslag
    DELETE /api/v1/netwerk/sitecheck/{id}     → 204
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import plugins
from app.db import Session
from app.errors import fail
from app.models import NetResult
from app.netwerk import sitecheck as S
from app.netwerk.auth import Me

router = APIRouter(prefix="/api/v1/netwerk/sitecheck", tags=["netwerk"])
KEEP = 200


class CheckIn(BaseModel):
    url: str = Field(min_length=3, max_length=2000)
    ports: bool = True


@router.post("")
async def check(body: CheckIn, user: Me, session: Session) -> dict[str, Any]:
    opts = plugins.options_of(plugins.current(), "netwerk-sitecheck")
    try:
        report = await S.run(
            body.url,
            allow_lan=user.role == "admin",
            doh_url=str(opts.get("doh_url") or S.DEFAULT_DOH),
            ports=body.ports and bool(opts.get("ports", True)),
        )
    except S.CheckError as e:
        raise fail(422, "sitecheck_invalid", str(e)) from None
    r = NetResult(user_id=user.id, kind="site", target=report["host"][:500], data=report)
    session.add(r)
    await session.flush()
    old = (
        await session.scalars(
            select(NetResult.id)
            .where(NetResult.user_id == user.id, NetResult.kind == "site")
            .order_by(NetResult.at.desc())
            .offset(KEEP)
        )
    ).all()
    for oid in old:
        x = await session.get(NetResult, oid)
        if x is not None:
            await session.delete(x)
    await session.commit()
    return {"id": str(r.id), **report}


@router.get("")
async def history(user: Me, session: Session) -> dict[str, Any]:
    rows = await session.scalars(
        select(NetResult)
        .where(NetResult.user_id == user.id, NetResult.kind == "site")
        .order_by(NetResult.at.desc())
        .limit(KEEP)
    )
    return {
        "items": [
            {
                "id": str(r.id),
                "at": r.at.isoformat(),
                "target": r.target,
                "url": (r.data or {}).get("url"),
                "score": ((r.data or {}).get("score") or {}).get("value"),
            }
            for r in rows.all()
        ]
    }


async def _own(session, user, result_id: uuid.UUID) -> NetResult:
    r = await session.get(NetResult, result_id)
    if r is None or r.user_id != user.id or r.kind != "site":
        raise fail(404, "not_found", "Niet gevonden")
    return r


@router.get("/{result_id}")
async def one(result_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    r = await _own(session, user, result_id)
    return {"id": str(r.id), **(r.data or {})}


@router.delete("/{result_id}", status_code=204)
async def remove(result_id: uuid.UUID, user: Me, session: Session) -> Response:
    r = await _own(session, user, result_id)
    await session.delete(r)
    await session.commit()
    return Response(status_code=204)
