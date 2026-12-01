"""Het beveiligingslog (BACKLOG punt 2).

Eén rij per gebeurtenis in `security_event`: aanmelden (gelukt, mislukt, op slot), wachtwoord
en 2FA gewijzigd, accounts aangemaakt, gewijzigd, geblokkeerd of verwijderd door een beheerder,
en publieke links. De beheerder ziet het op /beheer → Beveiliging (GET
/api/v1/admin/security/events). Wat ouder is dan `KEEP`, gaat weg (hooguit één keer per uur
opgeruimd, bij het schrijven).

`record` schrijft in een eigen sessie met een eigen commit: een log mag nooit de transactie van
het verzoek meenemen of tegenhouden, en een fout in het log breekt het verzoek niet (alleen een
regel in de log). Roep het aan ná de commit van het verzoek.

Nooit in het log: wachtwoorden, codes, tokens, de link zelf.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SecurityEvent

log = logging.getLogger("platform.auth")

Kind = Literal[
    "login_ok",
    "login_failed",
    "login_locked",
    "password_changed",
    "password_set_by_admin",
    "totp_on",
    "totp_off",
    "totp_reset_by_admin",
    "user_created",
    "user_changed",
    "user_blocked",
    "user_unblocked",
    "user_deleted",
    "link_created",
    "link_removed",
    "sso_login",
    "sso_linked",
    "sso_unlinked",
    "passkey_added",
    "passkey_removed",
]
KINDS: tuple[str, ...] = Kind.__args__  # type: ignore[attr-defined]
KEEP = timedelta(days=180)
PURGE_EVERY_S = 3600.0
_last_purge = 0.0


async def record(
    session: AsyncSession,
    kind: Kind,
    *,
    user_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    email: str | None = None,
    ip: str | None = None,
    detail: str | None = None,
) -> None:
    global _last_purge
    try:
        async with AsyncSession(session.bind, expire_on_commit=False) as own:
            own.add(
                SecurityEvent(
                    at=datetime.now(UTC),
                    kind=kind,
                    user_id=user_id,
                    actor_id=actor_id,
                    email=email[:320] if email else None,
                    ip=ip[:64] if ip else None,
                    detail=detail[:300] if detail else None,
                )
            )
            if time.monotonic() - _last_purge > PURGE_EVERY_S:
                _last_purge = time.monotonic()
                await own.execute(
                    delete(SecurityEvent).where(SecurityEvent.at < datetime.now(UTC) - KEEP)
                )
            await own.commit()
    except Exception:  # noqa: BLE001 - het log breekt het verzoek nooit
        log.exception("beveiligingslog: %s niet bewaard", kind)
