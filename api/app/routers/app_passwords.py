"""App-wachtwoorden beheren (web-app, rclone, agenda-apps, SMB): in de kern, los van de
Nextcloud-koppeling (plugin nextcloud, routers/nc_ocs.py), want CalDAV en de NAS-protocollen
gebruiken ze ook.

GET    /api/v1/account/app-passwords
POST   /api/v1/account/app-passwords {name}  -> 201 (het wachtwoord één keer te zien)
DELETE /api/v1/account/app-passwords/{id}    -> 204
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app import errors, plugins
from app.db import Session
from app.models import AppPassword
from app.nc.auth import new_app_password
from app.security import CurrentUser, hash_token

log = logging.getLogger("app.nc")

# Niet in de OpenAPI: die blijft gelijk aan 0.8.0 (tests/uit080); de web-app kent deze routes zelf
router = APIRouter(prefix="/api/v1", tags=["account"], include_in_schema=False)


# --- App-wachtwoorden beheren (voor de web-app en rclone) -------------------------------------


class AppPasswordOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None


class NewAppPassword(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class AppPasswordMade(AppPasswordOut):
    # Alleen nu te zien; daarna nooit meer
    password: str
    login: str


@router.get("/account/app-passwords")
async def list_app_passwords(user: CurrentUser, session: Session) -> list[AppPasswordOut]:
    rows = await session.scalars(
        select(AppPassword).where(AppPassword.user_id == user.id).order_by(AppPassword.created_at)
    )
    return [AppPasswordOut.model_validate(r, from_attributes=True) for r in rows]


@router.post("/account/app-passwords", status_code=201)
async def make_app_password(
    body: NewAppPassword, user: CurrentUser, session: Session
) -> AppPasswordMade:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Een gastaccount heeft geen eigen bestanden")
    secret = new_app_password()
    row = AppPassword(user_id=user.id, name=body.name.strip(), token_hash=hash_token(secret))
    session.add(row)
    await session.commit()
    for plugin_id, hook in plugins.hooks(await plugins.read(session), "app_password_created"):
        try:  # bv. de NT-hash voor SMB (nas-smb); een fout raakt alleen die plugin
            await hook(session, user, row, secret)
        except Exception:
            log.exception("plugin %s: haak app_password_created faalt", plugin_id)
    return AppPasswordMade(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        last_used_at=None,
        password=secret,
        login=user.email,
    )


@router.delete("/account/app-passwords/{password_id}", status_code=204)
async def drop_app_password(password_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    result = await session.execute(
        delete(AppPassword).where(AppPassword.id == password_id, AppPassword.user_id == user.id)
    )
    await session.commit()
    if not result.rowcount:
        raise errors.fail(404, "not_found", "Niet gevonden")
