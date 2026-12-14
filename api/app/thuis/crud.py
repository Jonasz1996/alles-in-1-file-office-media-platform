"""De gewone routes van een plugin van Thuis (docs/thuis.md), voor één of meer soorten:

    GET    {prefix}?archief=0|1          → {items: [...]}; elk ding met summary en next
    POST   {prefix}                      {kind?, title, data} → ding
    GET    {prefix}/{id}                 → {item, summary, logs, reminders, files}
    PATCH  {prefix}/{id}                 {title?, data?, archived?} → ding
    DELETE {prefix}/{id}                 → 204 (met log en herinneringen; de map blijft)
    POST   {prefix}/{id}/log             {kind, at?, data} → log
    PATCH  {prefix}/{id}/log/{log}       {at?, data?} → log
    DELETE {prefix}/{id}/log/{log}       → 204
    POST   {prefix}/{id}/map             → {folder_id} (de map in Bestanden, voor foto's)
    GET    {prefix}/{id}/bestanden       → {items: [{id, name, mime, size}]}

Alleen voor wie eigen bestanden heeft (geen gast). summary: wat de plugin over een ding
uitrekent (bv. het verbruik van een voertuig), uit zijn log.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.security import CurrentUser
from app.thuis import herinneringen as H
from app.thuis import kinds as K
from app.thuis import store

Summary = Callable[[HomeItem, list[HomeLog]], dict[str, Any]]
Cfg = Annotated[Settings, Depends(get_settings)]


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


class ItemIn(BaseModel):
    kind: str | None = None
    title: str = Field(min_length=1, max_length=300)
    data: dict[str, Any] = Field(default_factory=dict)


class ItemPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    data: dict[str, Any] | None = None
    archived: bool | None = None


class LogIn(BaseModel):
    kind: str = Field(min_length=1, max_length=24)
    at: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class LogPatch(BaseModel):
    at: str | None = None
    data: dict[str, Any] | None = None


def invalid(e: Exception):
    return fail(422, "thuis_invalid", str(e) or "Ongeldige invoer")


def not_found():
    return fail(404, "not_found", "Niet gevonden")


def build(
    prefix: str,
    kinds: tuple[str, ...],
    summary: Summary | None = None,
    tag: str = "thuis",
    router: APIRouter | None = None,
    log_limit: int = 5000,
) -> APIRouter:
    """De gewone routes, ná de eigen routes van de plugin in `router` (een eigen GET /iets moet
    vóór GET /{id} staan)."""
    router = router or APIRouter(prefix=prefix, tags=[tag])
    summarize = summary or (lambda _i, _l: {})

    async def _own(session, user, item_id: uuid.UUID) -> HomeItem:
        try:
            return await store.own(session, user.id, item_id, kinds)
        except store.NotFound:
            raise not_found() from None

    async def _full(session, i: HomeItem, with_logs: bool) -> dict[str, Any]:
        logs = await store.logs(session, i.id, log_limit)
        rems = await store.reminders(session, i.user_id, item_id=i.id)
        out = store.item_out(i)
        out["summary"] = summarize(i, logs)
        active = [r for r in rems if r.active]
        out["next"] = store.reminder_out(active[0]) if active else None
        if with_logs:
            out["logs"] = [store.log_out(x) for x in logs]
            out["reminders"] = [store.reminder_out(r) for r in rems]
        return out

    @router.get("")
    async def list_items(user: Me, session: Session, archief: bool = False) -> dict[str, Any]:
        rows = await store.items(session, user.id, kinds, archived=archief)
        return {"items": [await _full(session, i, False) for i in rows]}

    @router.post("", status_code=201)
    async def add(body: ItemIn, user: Me, session: Session, settings: Cfg) -> dict[str, Any]:
        kind = body.kind or kinds[0]
        if kind not in kinds:
            raise invalid(K.Invalid("Onbekende soort"))
        try:
            i = await store.create(session, user.id, kind, body.title, body.data)
        except K.Invalid as e:
            raise invalid(e) from None
        await H.sync_agenda_soon(settings, user.id)
        return await _full(session, i, True)

    @router.get("/{item_id}")
    async def one(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        out = await _full(session, i, True)
        out["files"] = await store.files_in(session, i.folder_id)
        return out

    @router.patch("/{item_id}")
    async def change(
        item_id: uuid.UUID, body: ItemPatch, user: Me, session: Session, settings: Cfg
    ) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        try:
            await store.update(session, i, body.model_dump())
        except K.Invalid as e:
            raise invalid(e) from None
        await H.sync_agenda_soon(settings, user.id)
        return await _full(session, i, True)

    @router.delete("/{item_id}", status_code=204)
    async def remove(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg) -> Response:
        i = await _own(session, user, item_id)
        await store.remove(session, i)
        await H.sync_agenda_soon(settings, user.id)
        return Response(status_code=204)

    @router.post("/{item_id}/log", status_code=201)
    async def add_log(
        item_id: uuid.UUID, body: LogIn, user: Me, session: Session, settings: Cfg
    ) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        try:
            x = await store.add_log(session, i, body.kind, body.at, body.data)
        except K.Invalid as e:
            raise invalid(e) from None
        await H.sync_agenda_soon(settings, user.id)
        return store.log_out(x)

    async def _log(session, i: HomeItem, log_id: uuid.UUID) -> HomeLog:
        x = await session.get(HomeLog, log_id)
        if x is None or x.item_id != i.id:
            raise not_found()
        return x

    @router.patch("/{item_id}/log/{log_id}")
    async def change_log(
        item_id: uuid.UUID,
        log_id: uuid.UUID,
        body: LogPatch,
        user: Me,
        session: Session,
        settings: Cfg,
    ) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        x = await _log(session, i, log_id)
        if body.at:
            x.at = store.at_of(body.at)
        if body.data is not None:
            try:
                x.value, x.data = store.log_data(
                    K.KINDS[i.kind], x.kind, {**(x.data or {}), **body.data}
                )
            except K.Invalid as e:
                raise invalid(e) from None
        await store.sync_auto(session, i)
        await session.commit()
        await H.sync_agenda_soon(settings, user.id)
        return store.log_out(x)

    @router.delete("/{item_id}/log/{log_id}", status_code=204)
    async def remove_log(
        item_id: uuid.UUID, log_id: uuid.UUID, user: Me, session: Session, settings: Cfg
    ) -> Response:
        i = await _own(session, user, item_id)
        x = await _log(session, i, log_id)
        await session.delete(x)
        await session.flush()
        await store.sync_auto(session, i)
        await session.commit()
        await H.sync_agenda_soon(settings, user.id)
        return Response(status_code=204)

    @router.post("/{item_id}/map")
    async def folder(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        try:
            node = await store.folder_of(session, user, i)
        except K.Invalid as e:
            raise fail(409, "no_root", str(e)) from None
        return {"folder_id": str(node.id)}

    @router.get("/{item_id}/bestanden")
    async def files(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
        i = await _own(session, user, item_id)
        return {"items": await store.files_in(session, i.folder_id)}

    return router
