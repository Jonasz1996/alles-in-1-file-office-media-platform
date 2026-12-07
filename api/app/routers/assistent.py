"""AI-assistent (plugin `assistent`, app/assistent.py, docs/assistent.md).

    GET  /api/v1/assistent/status  → {model, loaded, vision, tools_ok, queue, tools, ...}
    POST /api/v1/assistent/chat    ChatIn → NDJSON-stroom (app/assistent.chat)

Niet voor een gast. De tools voert de web-app zelf uit (met bevestiging bij schrijven).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import assistent as ai
from app import plugins, previews
from app.assistent_tools import active, for_model, for_web
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.routers.files import get_tree_access
from app.security import CurrentUser
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/assistent", tags=["assistent"])
Cfg = Annotated[Settings, Depends(get_settings)]

MAX_MESSAGES = 60
URL_WRONG = "Het adres van de AI-server klopt niet (Beheer → Plugins → AI-assistent)."
MAX_IMAGES = 4


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


def _err(e: ai.AssistError, status: int = 503):
    return fail(status, f"assistent_{e.code}", e.message, **e.params)


def _on(state: dict[str, dict[str, Any]]) -> set[str]:
    return {pid for pid in state if plugins.is_on(state, pid)}


@router.get("/status")
async def status(me: Me, session: Session) -> dict[str, Any]:
    state = await plugins.read(session)
    await session.close()
    cfg = ai.config(state)
    tools = active(_on(state))
    out: dict[str, Any] = {
        "configured": bool(cfg.url),
        "reachable": False,
        "model": None,
        "loaded": False,
        "vision": False,
        "tools_ok": False,
        "error": None,
        "queue": {"active": ai.QUEUE.active, "waiting": len(ai.QUEUE.line)},
        "pauses": [f"{a}-{b}" for a, b in cfg.pauses],
        "tools": for_web(tools),
    }
    try:
        if not cfg.url:
            raise ai.AssistError("url", URL_WRONG)
        models = await ai.loaded(cfg.url)
        out["reachable"] = True
        choice = ai.choose(cfg, models)
    except ai.AssistError as e:
        out["error"] = {"code": e.code, "message": e.message}
        return out
    caps = await ai.capabilities(cfg.url, choice.model)
    out.update(
        model=choice.model,
        loaded=choice.loaded,
        vision="vision" in caps,
        tools_ok="tools" in caps,
        context=choice.context,
    )
    return out


class ImageIn(BaseModel):
    file_id: uuid.UUID | None = None
    data: str | None = Field(None, max_length=60_000_000)


class CallIn(BaseModel):
    id: str = Field("", max_length=50)
    name: str = Field(max_length=100)
    arguments: dict[str, Any] = Field(default_factory=dict)


class MessageIn(BaseModel):
    role: Literal["user", "assistant", "tool"]
    content: str = Field("", max_length=60_000)
    images: list[ImageIn] = Field(default_factory=list, max_length=8)
    tool_calls: list[CallIn] = Field(default_factory=list, max_length=20)
    tool_name: str = Field("", max_length=100)


class ChatIn(BaseModel):
    messages: list[MessageIn] = Field(min_length=1)
    context: dict[str, Any] = Field(default_factory=dict)


async def _file_image(session, user, settings: Settings, node_id: uuid.UUID) -> str:
    """Een bestand als afbeelding voor het model: de preview (foto, pdf, document), anders de
    afbeelding zelf. Met dezelfde toegang als de inhoud."""
    found = await get_tree_access(session, user, node_id, "read")
    node = found.node
    if node.kind != "file" or not node.blob_id:
        raise ai.AssistError("image", "Dit is geen bestand met een afbeelding.")
    blobs = BlobStore(settings.blob_dir)
    folder = previews.directory(blobs, node.blob_id)
    for size in (previews.LARGE, previews.DISPLAY):
        p = anyio.Path(folder / f"{size}.webp")
        if await p.is_file():
            return await anyio.to_thread.run_sync(ai.jpeg, await p.read_bytes())
    if (node.mime or "").startswith("image/") and node.size <= ai.MAX_IMAGE_BYTES:
        raw = await anyio.Path(blobs.path(node.blob_id)).read_bytes()
        try:
            return await anyio.to_thread.run_sync(ai.jpeg, raw)
        except Exception as e:  # noqa: BLE001
            raise ai.AssistError("image", "Deze afbeelding kan ik niet lezen.") from e
    raise ai.AssistError(
        "image", "Van dit bestand is (nog) geen afbeelding. Probeer het straks opnieuw."
    )


@router.post("/chat")
async def chat(body: ChatIn, me: Me, session: Session, settings: Cfg) -> StreamingResponse:
    """Eén beurt van het gesprek. Fouten vóór de wachtrij (geen model, geen afbeelding) zijn een
    gewone fout (422/503); daarna komt alles als regels in de stroom (app/assistent.chat)."""
    state = await plugins.read(session)
    cfg = ai.config(state)
    if not cfg.url:
        raise fail(422, "assistent_url", URL_WRONG)
    sent = body.messages[-MAX_MESSAGES:]
    msgs = [m.model_dump(mode="json") for m in sent]
    try:
        choice = ai.choose(cfg, await ai.loaded(cfg.url))
        caps = await ai.capabilities(cfg.url, choice.model)
        # De afbeeldingen: elk een vaste sleutel; alleen de laatste MAX_IMAGES gaan mee (zwaar
        # voor het model), de oudere vallen weg uit de berichten
        wanted: list[dict[str, Any]] = []
        for mi, raw in enumerate(msgs):
            pics = [i for i in raw.get("images") or [] if i.get("file_id") or i.get("data")]
            for pi, img in enumerate(pics):
                img["_key"] = f"file:{img['file_id']}" if img.get("file_id") else f"data:{mi}:{pi}"
            raw["images"] = pics
            wanted.extend(pics)
        keep = {id(i) for i in wanted[-MAX_IMAGES:]}
        for raw in msgs:
            raw["images"] = [i for i in raw["images"] if id(i) in keep]
        if keep and "vision" not in caps:
            raise ai.AssistError("no_vision", "Het geladen model kan geen afbeeldingen bekijken.")
        images: dict[str, str] = {}
        for img in wanted[-MAX_IMAGES:]:
            if img["_key"] in images:
                continue
            if img.get("file_id"):
                images[img["_key"]] = await _file_image(
                    session, me, settings, uuid.UUID(str(img["file_id"]))
                )
            else:
                images[img["_key"]] = await anyio.to_thread.run_sync(ai.data_image, img["data"])
    except ai.AssistError as e:
        raise _err(e, 422 if e.code in ("image", "no_vision") else 503) from None
    tools = for_model(active(_on(state))) if "tools" in caps else []
    limit = ai.budget(choice.context, tools)
    system = ai.system_prompt(
        me.display_name, body.context, settings.timezone, page_chars=min(6000, limit // 4)
    )
    messages = ai.fit(ai.to_ollama(system, msgs, images), limit)
    think = cfg.think if "thinking" in caps else None
    await session.close()  # niet met een databaseverbinding op de GPU wachten
    return StreamingResponse(
        ai.chat(cfg, messages, tools, settings.timezone, think=think),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
