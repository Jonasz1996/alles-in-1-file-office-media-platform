"""NAS-shares (plugin nas-shares, docs/nas-protocollen.md "Shares"): een map als eigen SMB- of
NFS-share, met het verbindingspad erbij.

GET    /api/v1/nas/shares                 → [ShareOut] (eigen; de beheerder ziet alles)
GET    /api/v1/nas/shares/for/{node_id}   → ShareOut | null (de knop in Bestanden en Media)
POST   /api/v1/nas/shares {node_id, name?} → 201 ShareOut | 403 | 404 | 409 nas_share_exists
PATCH  /api/v1/nas/shares/{id} {expires_at?, read_only?, allowed_ips?} → ShareOut (13-12)
DELETE /api/v1/nas/shares/{id}            → 204 (de map en de bestanden blijven)
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app import plugins
from app.config import get_settings
from app.db import Session
from app.errors import fail
from app.models import Node, User
from app.nas import access, shares
from app.routers import files
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/nas/shares", tags=["nas"])

PROTOS = {"smb": "nas-smb", "nfs": "nas-nfs", "sftp": "nas-sftp", "ftp": "nas-ftp"}


class ShareIn(BaseModel):
    node_id: uuid.UUID
    name: str | None = Field(default=None, max_length=63)


class ShareOut(BaseModel):
    id: str
    name: str
    node_id: str
    folder: str  # het pad in Bestanden, bv. /Media/Films
    owner: str
    mine: bool
    # Per protocol dat aan staat: het adres om te koppelen
    paths: dict[str, str]
    # Het recht van de vrager per protocol (Beheer → NAS): off, read of write
    rights: dict[str, str]
    # Geavanceerd (13-12): vervaldatum, alleen lezen, toegelaten IP-adressen
    expires_at: str | None = None
    read_only: bool = False
    allowed_ips: str = ""
    expired: bool = False


class ShareChange(BaseModel):
    expires_at: datetime | None = None
    read_only: bool | None = None
    allowed_ips: str | None = Field(default=None, max_length=5000)


MESSAGES = {
    "nas_share_not_found": (404, "Share niet gevonden"),
    "nas_share_exists": (409, "Er is al een share met die naam"),
    "nas_share_name": (422, "Gebruik letters, cijfers, - _ of . (max 63)"),
    "nas_share_limit": (422, "Te veel shares"),
    "nas_share_ips": (422, "Geen geldig IP-adres of netwerk"),
}


def _error(e: shares.ShareError):
    status, message = MESSAGES.get(e.code, (422, e.code))
    return fail(status, e.code, message)


def _host(request: Request, state: dict[str, Any]) -> str:
    """Het adres dat clients gebruiken: PLATFORM_LAN_ADDRESS of het Extern adres van NFS of FTP
    (de VIP), anders de host in de adresbalk."""
    seen = request.url.hostname
    return plugins.lan_host(get_settings(), state, seen) or seen or "server"


def _paths(state: dict[str, Any], host: str, name: str, folder: str, email: str) -> dict[str, str]:
    on = {k for k, pid in PROTOS.items() if plugins.is_on(state, pid)}
    out: dict[str, str] = {}
    if "smb" in on:
        out["smb"] = f"\\\\{host}\\{name}"
    if "nfs" in on:
        port = int(plugins.options_of(state, "nas-nfs").get("port") or 2049)
        out["nfs"] = f"{host}:/{name}" if port == 2049 else f"{host}:/{name} (port={port})"
    if "sftp" in on and not shares.only_shares(state):
        port = int(plugins.options_of(state, "nas-sftp").get("port") or 2222)
        out["sftp"] = f"sftp://{email}@{host}:{port}{folder}"
    if "ftp" in on and not shares.only_shares(state):
        port = int(plugins.options_of(state, "nas-ftp").get("port") or 2121)
        out["ftp"] = f"ftp://{email}@{host}:{port}{folder}"
    return out


async def _view(
    session, request: Request, user: User, share: dict[str, Any], state: dict[str, Any]
) -> ShareOut | None:
    node = await session.get(Node, uuid.UUID(share["node_id"]))
    owner = await session.get(User, uuid.UUID(share["owner_id"]))
    if node is None or owner is None or node.deleted_at is not None:
        return None
    chain = await files.ancestors(session, node)
    folder = "/" + "/".join(n.name for n in chain[1:])
    value = await access.load(session)
    rights = {p: access.level(value, user.id, p) for p in PROTOS}
    return ShareOut(
        id=share["id"],
        name=share["name"],
        node_id=share["node_id"],
        folder=folder,
        owner=owner.display_name,
        mine=owner.id == user.id,
        paths=_paths(state, _host(request, state), share["name"], folder, user.email),
        rights=rights,
        expires_at=share.get("expires_at"),
        read_only=bool(share.get("read_only")),
        allowed_ips=str(share.get("allowed_ips") or ""),
        expired=shares.expired(share),
    )


@router.get("", response_model=list[ShareOut])
async def list_shares(request: Request, user: CurrentUser, session: Session) -> list[ShareOut]:
    state = await plugins.read(session)
    out = []
    for s in await shares.load(session):
        if s.get("owner_id") != str(user.id) and user.role != "admin":
            continue
        view = await _view(session, request, user, s, state)
        if view is not None:
            out.append(view)
    return sorted(out, key=lambda v: v.name.casefold())


@router.get("/for/{node_id}", response_model=ShareOut | None)
async def share_for(
    node_id: uuid.UUID, request: Request, user: CurrentUser, session: Session
) -> ShareOut | None:
    state = await plugins.read(session)
    for s in await shares.load(session):
        if s.get("node_id") == str(node_id) and s.get("owner_id") == str(user.id):
            return await _view(session, request, user, s, state)
    return None


@router.post("", status_code=201, response_model=ShareOut)
async def create_share(
    body: ShareIn, request: Request, user: CurrentUser, session: Session
) -> ShareOut:
    if user.role == "guest":
        raise fail(403, "nas_share_guest", "Een gast kan geen share maken")
    found = await files.get_tree_access(session, user, body.node_id, "owner")
    node = found.node
    if node.kind != "dir" or node.deleted_at is not None or node.id == user.root_id:
        raise fail(422, "nas_share_folder", "Kies een map (niet je hoofdmap)")
    existing = await shares.load(session)
    if any(s.get("node_id") == str(node.id) for s in existing):
        raise fail(409, "nas_share_exists", "Deze map is al een share")
    name = body.name or shares.slug(node.name)
    if body.name is None:  # een vrije naam zoeken: Films, Films-2, …
        base, n = name, 2
        while shares.by_name(existing, name) or name.casefold() in shares.RESERVED:
            name, n = f"{base[:60]}-{n}", n + 1
    try:
        share = await shares.add(session, user.id, node.id, name)
    except shares.ShareError as e:
        raise _error(e) from None
    view = await _view(session, request, user, share, await plugins.read(session))
    assert view is not None
    return view


@router.patch("/{share_id}", response_model=ShareOut)
async def change_share(
    share_id: str, body: ShareChange, request: Request, user: CurrentUser, session: Session
) -> ShareOut:
    values: dict[str, Any] = {}
    sent = body.model_fields_set
    try:
        if "expires_at" in sent:
            values["expires_at"] = body.expires_at.isoformat() if body.expires_at else None
        if body.read_only is not None:
            values["read_only"] = body.read_only
        if body.allowed_ips is not None:
            values["allowed_ips"] = shares.clean_networks(body.allowed_ips)
        found = await shares.change(session, share_id, user.id, user.role == "admin", values)
    except shares.ShareError as e:
        raise _error(e) from None
    view = await _view(session, request, user, found, await plugins.read(session))
    if view is None:
        raise fail(404, "nas_share_not_found", "Share niet gevonden")
    return view


@router.delete("/{share_id}", status_code=204)
async def delete_share(share_id: str, user: CurrentUser, session: Session) -> Response:
    try:
        await shares.remove(session, share_id, user.id, user.role == "admin")
    except shares.ShareError as e:
        raise _error(e) from None
    return Response(status_code=204)
