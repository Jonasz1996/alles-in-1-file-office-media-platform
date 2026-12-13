"""Printen via SMB (haak `smb_printer` voor de eigen SMB-server van de plugin nas-smb).

Een printer met SMB aan is een print-share met zijn naam: `\\\\server\\<naam>`. Wat een client
erin schrijft, gaat bij het sluiten als opdracht naar CUPS, op naam van wie aangemeld is. Zo
werken:
- Windows: Printer toevoegen → lokale printer → nieuwe poort "Local Port" met `\\\\server\\<naam>`
  en een driver op de pc (of `net use LPT1: \\\\server\\<naam>`);
- macOS en Linux (CUPS): smb://server/<naam>.

Wie mag printen, zegt de printer (Beheer → Printers); NAS-toegang voor bestanden is niet nodig.
"""

from __future__ import annotations

import contextlib
import logging
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.printserver import config, serve
from app.printserver.cups import CupsError

log = logging.getLogger("app.printserver.smb")


async def _who(session: AsyncSession, user_id: uuid.UUID) -> config.Who | None:
    user = await session.get(User, user_id)
    if user is None or user.disabled_at is not None:
        return None
    return await config.who_of(session, user)


async def printer(session: AsyncSession, user_id: uuid.UUID, share: str) -> str | None:
    """De naam van de printer achter deze share, als deze gebruiker er via SMB op mag printen."""
    run = serve.RUNNING
    if run is None:
        return None
    p = run.config.by_name(share)
    if p is None or not p.smb:
        return None
    who = await _who(session, user_id)
    return p.name if who is not None and config.may_print(p, who) else None


async def any_printer(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Mag deze gebruiker op minstens één printer via SMB printen (dan mag hij inloggen, ook
    zonder NAS-toegang voor bestanden)?"""
    run = serve.RUNNING
    if run is None:
        return False
    who = await _who(session, user_id)
    if who is None:
        return False
    return any(p.smb and config.may_print(p, who) for p in run.config.printers)


async def submit(
    session: AsyncSession, user_id: uuid.UUID, name: str, path: Path, title: str, ip: str
) -> None:
    """De gespoolde opdracht naar CUPS; het bestand gaat daarna weg."""
    try:
        run = serve.RUNNING
        if run is None:
            log.warning("printserver: SMB-opdracht voor %s, maar de printserver draait niet", name)
            return
        who = await _who(session, user_id)
        p = run.config.by_name(name)
        if who is None or p is None or not p.smb or not config.may_print(p, who):
            return

        async def data() -> AsyncIterator[bytes]:
            async with await anyio.open_file(path, "rb") as f:
                while chunk := await f.read(256 * 1024):
                    yield chunk

        job = await run.cups.print_job(
            p.name, data(), user=who.ident, title=title or f"SMB van {ip}"
        )
        log.info("printserver: SMB-opdracht %s op %s van %s (%s)", job, p.name, who.ident, ip)
    except CupsError as e:
        log.warning("printserver: SMB-opdracht op %s mislukt: %s", name, e)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


class _Hook:
    """Wat de SMB-server vraagt (haakpunt smb_printer)."""

    printer = staticmethod(printer)
    any_printer = staticmethod(any_printer)
    submit = staticmethod(submit)


HOOK = _Hook()
