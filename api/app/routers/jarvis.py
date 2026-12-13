"""Jarvis (plugin `jarvis`, app/jarvis.py, docs/jarvis.md): spraak voor de AI-assistent.

    GET  /api/v1/jarvis/status            → {naam, talen, opvolgen_s, voorlezen_server, stt,
                                             model, error?}
    POST /api/v1/jarvis/stt?doel=wek|vraag&lang=auto|nl|en   body: WAV (mono 16 kHz 16 bit)
                                          → {text, language}
    POST /api/v1/jarvis/tts               {text, lang} → audio/wav (404 jarvis_no_tts: de
                                             browser leest zelf voor)

Niet voor een gast. Het gesprek gaat via /api/v1/assistent/chat (met `stem`).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app import jarvis, plugins
from app.db import Session
from app.errors import fail
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/jarvis", tags=["jarvis"])


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


def _err(e: jarvis.SpeechError):
    return fail(e.status, f"jarvis_{e.code}", e.message)


async def _cfg(session) -> jarvis.Config:
    cfg = jarvis.config(await plugins.read(session))
    await session.close()  # niet met een databaseverbinding op de spraakdienst wachten
    return cfg


@router.get("/status")
async def status(me: Me, session: Session) -> dict[str, Any]:
    cfg = await _cfg(session)
    out: dict[str, Any] = {
        "naam": cfg.name,
        "talen": list(cfg.langs),
        "opvolgen_s": cfg.follow_s,
        "voorlezen_server": cfg.server_tts,
        "stt": False,
        "model": None,
    }
    try:
        h = await jarvis.health(cfg)
        out["stt"] = bool(h.get("stt"))
        out["model"] = h.get("model")
        out["voorlezen_server"] = cfg.server_tts and bool(h.get("tts"))
        if not out["stt"]:
            out["error"] = {"code": "jarvis_starting", "message": "De spraakdienst start nog."}
    except jarvis.SpeechError as e:
        out["voorlezen_server"] = False
        out["error"] = {"code": f"jarvis_{e.code}", "message": e.message}
    return out


@router.post("/stt")
async def stt(
    request: Request,
    me: Me,
    session: Session,
    doel: Annotated[Literal["wek", "vraag"], Query()] = "vraag",
    lang: Annotated[str, Query(pattern=r"^(auto|nl|en)$")] = "auto",
) -> dict[str, Any]:
    wake = doel == "wek"
    limit = jarvis.MAX_WAKE_S if wake else jarvis.MAX_ASK_S
    size = request.headers.get("content-length")
    if size is not None and size.isdigit() and int(size) > 44 + (limit + 1) * jarvis.BYTES_PER_S:
        raise fail(413, "jarvis_too_long", f"Hoogstens {limit} seconden.")
    cfg = await _cfg(session)
    try:
        if not cfg.url or not cfg.token:
            jarvis._need(cfg)
        audio = await request.body()
        jarvis.check_wav(audio, limit)
        return await jarvis.transcribe(cfg, audio, wake=wake, lang=lang)
    except jarvis.SpeechError as e:
        raise _err(e) from None


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    lang: Literal["nl", "en"] = "nl"


@router.post("/tts")
async def tts(body: SpeakIn, me: Me, session: Session) -> Response:
    cfg = await _cfg(session)
    try:
        wav = await jarvis.speak(cfg, body.text, body.lang)
    except jarvis.SpeechError as e:
        raise _err(e) from None
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})
