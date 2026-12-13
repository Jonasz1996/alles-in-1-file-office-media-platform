"""AI-assistent (plugin `assistent`, app/assistent.py, docs/assistent.md).

    GET  /api/v1/assistent/status  → {model, loaded, vision, tools_ok, queue, tools, loading,
                                      load, ...}
    POST /api/v1/assistent/chat    ChatIn → NDJSON-stroom (app/assistent.chat)
    POST /api/v1/assistent/load    {model?} → NDJSON-stroom: loading ..., loaded | error
                                   (het model laden als er niets geladen is, app/assistent_laden)
    GET  /api/v1/assistent/kennis?q=…  → platte tekst: de kennisbank (app/assistent_kennis), voor
                                   de tool kennisbank

Niet voor een gast. De tools voert de web-app zelf uit (met bevestiging bij schrijven).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from app import assistent as ai
from app import assistent_kennis as kennis
from app import assistent_laden as laden
from app import plugins, previews
from app.assistent_tools import Tool, active, for_model, for_web, modules_for, select
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import Node
from app.routers import files as files_router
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


# Fouten die niet "probeer het straks opnieuw" zijn
LOAD_STATUS = {"other_model": 409, "no_target": 409, "not_found": 404}
NDJSON_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def _on(state: dict[str, dict[str, Any]]) -> set[str]:
    return {pid for pid in state if plugins.is_on(state, pid)}


def _tools(state: dict[str, dict[str, Any]], me: Any, request: Request) -> list[Tool]:
    """De tools voor deze gebruiker: plugins die aan staan, beheer alleen voor een beheerder,
    media alleen als media aan staat."""
    from app.media import runtime as media_runtime

    return active(_on(state), admin=me.role == "admin", media=media_runtime.enabled(request.app))


@router.get("/status")
async def status(me: Me, session: Session, settings: Cfg, request: Request) -> dict[str, Any]:
    """Hoe het ervoor staat. `loading`: een laadbeurt die nu loopt ({model, elapsed, expected});
    `load`: als er niets geladen is, wat de knop "Model laden" zou laden (app/assistent_laden)."""
    state = await plugins.read(session)
    mem = await laden.memory(session)
    await session.close()
    cfg = ai.config(state)
    tools = _tools(state, me, request)
    busy = laden.LOADER.busy()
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
        "loading": busy.info() if busy is not None else None,
        "load": None,
        # Hoe lang het antwoord van een tool mag zijn (de web-app kort het in)
        "result_chars": ai.result_chars(0),
    }
    try:
        if not cfg.url:
            raise ai.AssistError("url", URL_WRONG)
        models = await ai.loaded(cfg.url)
        out["reachable"] = True
        if busy is not None and not models:
            # Laadt nog (Ollama toont het meestal al in /api/ps, maar niet altijd)
            choice = ai.Choice(busy.model, None, False)
        else:
            choice = ai.choose(cfg, models)
    except ai.AssistError as e:
        out["error"] = {"code": e.code, "message": e.message, **e.params}
        if e.code == "not_loaded" and busy is None:
            out["load"] = await laden.offer(
                cfg, mem, admin=me.role == "admin", tz=settings.timezone
            )
        return out
    caps = await ai.capabilities(cfg.url, choice.model)
    out.update(
        model=choice.model,
        loaded=choice.loaded and busy is None,
        vision="vision" in caps,
        tools_ok="tools" in caps,
        context=choice.context,
        result_chars=ai.result_chars(choice.context),
    )
    # Zonder ingesteld model: onthouden welk model de assistent gebruikt (voor de knop)
    if (
        busy is None
        and not cfg.model
        and choice.loaded
        and not ai.same_model(str(mem.get("laatst_geladen") or ""), choice.model)
    ):
        await laden.remember_model(settings, choice.model)
    return out


class LoadIn(BaseModel):
    # Alleen voor een beheerder, en alleen als er geen model is ingesteld (de keuze in het paneel)
    model: str | None = Field(None, max_length=200)


async def _one(line: bytes):
    yield line


@router.post("/load")
async def load(body: LoadIn, me: Me, session: Session, settings: Cfg) -> StreamingResponse:
    """Het model laden als er niets geladen is (app/assistent_laden.begin), met de voortgang als
    stroom. Loopt er al een laadbeurt, dan volg je die. Een fout vooraf (ander model geladen,
    pauzevenster, geen model) is een gewone fout; daarna komt alles als regels."""
    state = await plugins.read(session)
    mem = await laden.memory(session)
    await session.close()
    cfg = ai.config(state)
    if not cfg.url:
        raise fail(422, "assistent_url", URL_WRONG)
    wanted = (body.model or "").strip() or None if me.role == "admin" else None
    try:
        job = await laden.begin(
            cfg, mem, tz=settings.timezone, wanted=wanted, on_done=laden.saver(settings)
        )
    except ai.AssistError as e:
        raise _err(e, LOAD_STATUS.get(e.code, 503)) from None
    if job is None:
        name = cfg.model or wanted or str(mem.get("laatst_geladen") or "")
        stream = _one(ai._event("loaded", model=name, seconds=0))
    else:
        stream = laden.follow(job, final=True)
    return StreamingResponse(stream, media_type="application/x-ndjson", headers=NDJSON_HEADERS)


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
    # Jarvis (plugin jarvis): de gebruiker sprak deze vraag in deze taal en het antwoord wordt
    # voorgelezen: kort, in spreektaal, zonder opmaak (app/jarvis.voice_prompt)
    stem: Literal["nl", "en"] | None = None


def _app(ctx: dict[str, Any]) -> str:
    """Het onderdeel dat open staat (de id uit web/src/nav/apps.ts)."""
    v = ctx.get("app")
    return v if isinstance(v, str) else ""


def _question(sent: list[MessageIn]) -> str:
    """De laatste vraag van de gebruiker."""
    return next((m.content for m in reversed(sent) if m.role == "user"), "")


def _used(sent: list[MessageIn], last: int = 6) -> set[str]:
    """De tools die het model net gebruikte (de vorige vraag en deze): die blijven erbij."""
    out: set[str] = set()
    for m in sent[-last:]:
        out.update(c.name for c in m.tool_calls)
        if m.tool_name:
            out.add(m.tool_name)
    return out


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
async def chat(
    body: ChatIn, me: Me, session: Session, settings: Cfg, request: Request
) -> StreamingResponse:
    """Eén beurt van het gesprek. Fouten vóór de wachtrij (geen model, geen afbeelding) zijn een
    gewone fout (422/503); daarna komt alles als regels in de stroom (app/assistent.chat)."""
    state = await plugins.read(session)
    cfg = ai.config(state)
    if not cfg.url:
        raise fail(422, "assistent_url", URL_WRONG)
    sent = body.messages[-MAX_MESSAGES:]
    msgs = [m.model_dump(mode="json") for m in sent]
    try:
        # Laadt het model nog (de knop, of vanzelf hieronder): eerst dat volgen, in de stroom
        job = laden.LOADER.busy()
        if job is None and cfg.may_load:
            models = await ai.loaded(cfg.url)
            if not models:
                job = await laden.begin(
                    cfg,
                    await laden.memory(session),
                    tz=settings.timezone,
                    on_done=laden.saver(settings),
                )
        if job is not None:
            choice = ai.Choice(job.model, None, False)  # contextvenster nog onbekend
        else:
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
    # Alleen de tools die bij deze vraag passen: elke tool kost plaats in het venster
    # (app/assistent_tools.select)
    chosen = select(
        _tools(state, me, request), modules_for(_app(body.context), _question(sent), _used(sent))
    )
    tools = for_model(chosen) if "tools" in caps else []
    think = cfg.think if "thinking" in caps else None
    limit = ai.budget(choice.context, tools, think=bool(think))
    history = ai.to_ollama("", msgs, images)[1:]
    voice = ""
    if body.stem and plugins.is_on(state, "jarvis"):
        from app import jarvis

        voice = jarvis.voice_prompt(jarvis.config(state).name, body.stem)
    system = ai.system_prompt(
        me.display_name,
        body.context,
        settings.timezone,
        room=ai.system_room(limit, history) - len(voice),
    )
    system += voice
    messages = ai.fit([{"role": "system", "content": system}, *history], limit)
    await session.close()  # niet met een databaseverbinding op de GPU wachten
    before = laden.follow(job, final=False) if job is not None else None
    return StreamingResponse(
        ai.chat(cfg, messages, tools, settings.timezone, think=think, before=before),
        media_type="application/x-ndjson",
        headers=NDJSON_HEADERS,
    )


# --- de kennisbank ------------------------------------------------------------------------------

# Hoogstens zoveel rijen uit de map met notities bekijken (de rest telt niet mee)
MAX_NOTE_ROWS = 5000


def _uitleg(settings: Settings) -> Path | None:
    """De teksten van "Hoe werkt dit?" uit de gebouwde web-app (vite.config.ts: kennis)."""
    for root in (settings.web_dist, Path(__file__).resolve().parents[3] / "web" / "dist"):
        path = root / "kennis" / "uitleg.json"
        if path.is_file():
            return path
    return None


async def _notes(
    session, me: Any, settings: Settings, name: str
) -> tuple[list[kennis.Passage], tuple[str, str] | None]:
    """De eigen notities: tekst- en markdownbestanden in de map `name` in de eigen bestanden
    (ook in submappen, niet uit de prullenbak). Alleen de eigen boom van de gebruiker."""
    if not me.root_id:
        return [], None
    folder = await files_router.sibling(session, me.root_id, name)
    if folder is None or folder.kind != "dir":
        return [], None
    rows = await files_router.subtree_rows(
        session,
        folder.id,
        Node.id,
        Node.kind,
        Node.name,
        Node.size,
        Node.blob_id,
        live=True,
        limit=MAX_NOTE_ROWS,
    )
    picked = [r for r in rows if r.kind == "file" and r.blob_id and kennis.is_note(r.name, r.size)]
    picked = picked[: kennis.MAX_NOTES]
    blobs = BlobStore(settings.blob_dir)

    def read_all() -> list[kennis.Passage]:
        out: list[kennis.Passage] = []
        for r in picked:
            path = blobs.path(r.blob_id)
            try:
                out += kennis.note_passages(str(r.id), r.blob_id, r.name, path.read_bytes)
            except OSError:
                continue  # de inhoud is (nog) niet op deze node: overslaan
        return out

    found = await anyio.to_thread.run_sync(read_all)
    if picked:
        what = f"{len(picked)} tekst- of markdownbestand{'en' if len(picked) != 1 else ''}"
    else:
        what = "nog geen tekst- of markdownbestanden"
    return found, (str(folder.id), what)


@router.get("/kennis", response_class=PlainTextResponse)
async def kennisbank(
    me: Me,
    session: Session,
    settings: Cfg,
    q: Annotated[str, Query(min_length=1, max_length=300)],
) -> PlainTextResponse:
    """Zoeken in de kennisbank (app/assistent_kennis, docs/assistent.md "Kennisbank"): de
    handleiding, de uitleg, de plugins (een beheerder ziet ook hun instellingen en de
    documentatie) en de eigen notities, op trefwoorden (BM25, geen model). Platte tekst voor het
    model, zo lang als het antwoord van een tool mag zijn."""
    state = await plugins.read(session)
    name = kennis.folder_name(state)
    notes, folder = await _notes(session, me, settings, name)
    await session.close()
    corpus = await anyio.to_thread.run_sync(kennis.static, kennis.docs_dir(), _uitleg(settings))
    role = "admin" if me.role == "admin" else "user"
    found = await anyio.to_thread.run_sync(kennis.search, q, corpus[role], notes)
    text = kennis.render(q, found, _on(state), folder, name, ai.result_chars(0))
    return PlainTextResponse(text, headers={"Cache-Control": "no-store"})
