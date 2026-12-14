"""Muziek per map en profielen (plugin muziekmappen, docs/muziekmappen.md). Media uit: 503.

GET /api/v1/muziekmappen/libraries/{id}/folders/{map|root}           → FolderView
PUT /api/v1/muziekmappen/libraries/{id}/folders/{map}/settings       FolderSettings → FolderSettings
                                                                     (403 als je niet mag bewerken)
GET /api/v1/muziekmappen/public                                      → [playlist_id] (op je profiel)
PUT /api/v1/muziekmappen/public/{playlist_id}                        PublicIn → [playlist_id]
GET /api/v1/muziekmappen/profiles                                    → [ProfileCard]
GET /api/v1/muziekmappen/profiles/{user_id}                          → Profile
GET /api/v1/muziekmappen/profiles/{user_id}/playlists/{playlist_id}  → PlaylistDetail
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app import muziekmappen
from app.db import Session
from app.media import runtime
from app.media import viewer as media_viewer
from app.media.types import PlaylistDetail
from app.security import CurrentUser

router = APIRouter(
    prefix="/api/v1/muziekmappen",
    tags=["muziekmappen"],
    dependencies=[Depends(runtime.require), Depends(media_viewer.resolve)],
)


@router.get("/libraries/{library_id}/folders/{folder}", response_model=muziekmappen.FolderView)
async def folder(
    library_id: uuid.UUID,
    folder: Annotated[str, Path(max_length=40)],
    user: CurrentUser,
    session: Session,
):
    return await muziekmappen.folder_view(session, user, library_id, folder)


@router.put(
    "/libraries/{library_id}/folders/{folder_id}/settings",
    response_model=muziekmappen.FolderSettings,
)
async def folder_settings(
    library_id: uuid.UUID,
    folder_id: uuid.UUID,
    body: muziekmappen.FolderSettings,
    user: CurrentUser,
    session: Session,
):
    return await muziekmappen.save_settings(session, user, library_id, folder_id, body)


@router.get("/public", response_model=list[uuid.UUID])
async def public(user: CurrentUser, session: Session):
    return await muziekmappen.my_public(session, user)


@router.put("/public/{playlist_id}", response_model=list[uuid.UUID])
async def set_public(
    playlist_id: uuid.UUID, body: muziekmappen.PublicIn, user: CurrentUser, session: Session
):
    return await muziekmappen.set_public(session, user, playlist_id, body.public)


@router.get("/profiles", response_model=list[muziekmappen.ProfileCard])
async def profiles(user: CurrentUser, session: Session):
    return await muziekmappen.profiles(session, user)


@router.get("/profiles/{user_id}", response_model=muziekmappen.Profile)
async def profile(user_id: uuid.UUID, user: CurrentUser, session: Session):
    return await muziekmappen.profile(session, user, user_id)


@router.get("/profiles/{user_id}/playlists/{playlist_id}", response_model=PlaylistDetail)
async def profile_playlist(
    user_id: uuid.UUID, playlist_id: uuid.UUID, user: CurrentUser, session: Session
):
    return await muziekmappen.profile_playlist(session, user, user_id, playlist_id)
