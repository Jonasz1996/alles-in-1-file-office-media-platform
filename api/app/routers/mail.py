"""Mail (plugin `mail`, app/mail.py, docs/mail.md). Alles voor de ingelogde gebruiker, niet
voor een gast.

    GET    /api/v1/mail/relay                            → {relay: {host, port} | null}
    GET    /api/v1/mail/accounts                         → [account] (zonder wachtwoord)
    POST   /api/v1/mail/accounts                         → account (eerst testen: IMAP-login)
    PUT    /api/v1/mail/accounts/{id}                    → account (leeg wachtwoord = het oude)
    DELETE /api/v1/mail/accounts/{id}                    → 204
    GET    /api/v1/mail/{id}/folders                     → [{name, use}]
    GET    /api/v1/mail/{id}/messages?folder=&page=      → {total, page, items}
    GET    /api/v1/mail/{id}/message/{uid}?folder=       → de mail als tekst, met bijlagen
    GET    /api/v1/mail/{id}/message/{uid}/attachment/{i}?folder=  → het bestand
    DELETE /api/v1/mail/{id}/message/{uid}?folder=       → 204 (naar de prullenbak)
    POST   /api/v1/mail/{id}/send                        → 204

Fouten van de server worden vaste codes (mail_auth, mail_unreachable, …): nooit de tekst van de
mailserver in een antwoord of log.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app import mail, plugins
from app.config import Settings, get_settings
from app.db import Session
from app.disposition import attachment as disposition
from app.errors import fail
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/mail", tags=["mail"])
Cfg = Annotated[Settings, Depends(get_settings)]

_STATUS = {
    "not_found": (404, "Niet gevonden"),
    "too_many": (409, "Te veel accounts"),
    "auth": (422, "De mailserver weigert de login"),
    "unreachable": (502, "De mailserver is niet bereikbaar"),
    "folder": (404, "Map niet gevonden"),
    "server": (502, "De mailserver gaf een fout"),
    "send": (502, "Versturen mislukt"),
    "no_recipient": (422, "Geen geldige ontvanger"),
}


def _fail(e: mail.MailError):
    status, text = _STATUS.get(e.code, (502, "Fout van de mailserver"))
    return fail(status, "not_found" if e.code == "not_found" else f"mail_{e.code}", text)


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except mail.MailError as e:
        raise _fail(e) from None


class AccountIn(BaseModel):
    name: str = Field("", max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    imap_host: str = Field(min_length=1, max_length=253)
    imap_port: int = Field(993, ge=1, le=65535)
    smtp_host: str = Field(min_length=1, max_length=253)
    smtp_port: int = Field(465, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=254)
    password: str = Field("", max_length=1000)
    smtp_security: Literal["auto", "tls", "starttls", "none"] = "auto"
    smtp_login: bool = True


class SendIn(BaseModel):
    to: str = Field(min_length=3, max_length=4000)
    cc: str = Field("", max_length=4000)
    subject: str = Field("", max_length=1000)
    text: str = Field("", max_length=1_000_000)
    in_reply_to: str = Field("", max_length=1000)


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]


async def _account(session, settings, user, account_id: str) -> mail.Account:
    try:
        return await mail.account(session, settings, user.id, account_id)
    except mail.MailError as e:
        raise _fail(e) from None


@router.get("/relay")
async def relay(user: Me, session: Session) -> dict[str, Any]:
    """De relay die de beheerder instelde (bv. het relaycluster van ClusterForge), zodat de web-app
    die als SMTP-server kan invullen; null als er geen is."""
    found = mail.relay_of(await plugins.read(session))
    return {"relay": {"host": found[0], "port": found[1]} if found else None}


@router.get("/accounts")
async def list_accounts(user: Me, session: Session, settings: Cfg) -> list[dict[str, Any]]:
    return [a.public() for a in await mail.accounts(session, settings, user.id)]


@router.post("/accounts", status_code=201)
async def add_account(body: AccountIn, user: Me, session: Session, settings: Cfg) -> dict:
    if not body.password:
        raise fail(422, "invalid_input", "Wachtwoord nodig", field="password")
    data = body.model_dump()
    probe = mail.Account(id="test", **{**data})
    await _run(mail.folders, probe)  # eerst testen: wie niet kan inloggen, bewaart niets
    try:
        return (await mail.save(session, settings, user.id, data)).public()
    except mail.MailError as e:
        raise _fail(e) from None


@router.put("/accounts/{account_id}")
async def update_account(
    account_id: str, body: AccountIn, user: Me, session: Session, settings: Cfg
) -> dict:
    old = await _account(session, settings, user, account_id)
    data = body.model_dump()
    probe = mail.Account(id=old.id, **{**data, "password": body.password or old.password})
    await _run(mail.folders, probe)
    try:
        return (await mail.save(session, settings, user.id, data, account_id)).public()
    except mail.MailError as e:
        raise _fail(e) from None


@router.delete("/accounts/{account_id}", status_code=204)
async def remove_account(account_id: str, user: Me, session: Session) -> Response:
    try:
        await mail.remove(session, user.id, account_id)
    except mail.MailError as e:
        raise _fail(e) from None
    return Response(status_code=204)


@router.get("/{account_id}/folders")
async def list_folders(account_id: str, user: Me, session: Session, settings: Cfg) -> list[dict]:
    a = await _account(session, settings, user, account_id)
    await session.commit()  # geen open transactie terwijl de mailserver antwoordt
    return await _run(mail.folders, a)


@router.get("/{account_id}/messages")
async def list_messages(
    account_id: str,
    user: Me,
    session: Session,
    settings: Cfg,
    folder: Annotated[str, Query(max_length=500)] = "INBOX",
    page: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict:
    a = await _account(session, settings, user, account_id)
    await session.commit()
    return await _run(mail.messages, a, folder, page)


@router.get("/{account_id}/message/{uid}")
async def read_message(
    account_id: str,
    uid: int,
    user: Me,
    session: Session,
    settings: Cfg,
    folder: Annotated[str, Query(max_length=500)] = "INBOX",
) -> dict:
    a = await _account(session, settings, user, account_id)
    await session.commit()
    return await _run(mail.read, a, folder, uid)


@router.get("/{account_id}/message/{uid}/attachment/{index}")
async def get_attachment(
    account_id: str,
    uid: int,
    index: int,
    user: Me,
    session: Session,
    settings: Cfg,
    folder: Annotated[str, Query(max_length=500)] = "INBOX",
) -> Response:
    a = await _account(session, settings, user, account_id)
    await session.commit()
    name, _type, data = await _run(mail.attachment, a, folder, uid, index)
    # Altijd als download en als application/octet-stream: niets van buiten in de web-app tonen
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": disposition(name), "Cache-Control": "no-store"},
    )


@router.delete("/{account_id}/message/{uid}", status_code=204)
async def delete_message(
    account_id: str,
    uid: int,
    user: Me,
    session: Session,
    settings: Cfg,
    folder: Annotated[str, Query(max_length=500)] = "INBOX",
) -> Response:
    a = await _account(session, settings, user, account_id)
    await session.commit()
    await _run(mail.delete, a, folder, uid)
    return Response(status_code=204)


@router.post("/{account_id}/send", status_code=204)
async def send(
    account_id: str, body: SendIn, user: Me, session: Session, settings: Cfg
) -> Response:
    a = await _account(session, settings, user, account_id)
    await session.commit()
    msg = mail.build(a, body.to, body.cc, body.subject, body.text, body.in_reply_to)
    await _run(mail.send, a, msg)
    return Response(status_code=204)
