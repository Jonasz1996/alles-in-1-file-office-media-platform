"""Muziek per map en profielen (plugin muziekmappen, docs/muziekmappen.md).

Jonas 6-12: "Muziek: per submap instellen en afbeelding per map; profielen bekijken en
afspeellijsten in één keer downloaden".

- Mappen: de submappen van een muziekbibliotheek zoals ze op schijf staan, met een afbeelding
  per map (cover/folder/front.jpg in de map, of zelf gekozen) en per map een eigen naam en
  volgorde. Instellingen gelden voor iedereen die de bibliotheek ziet; wijzigen mag wie de
  bibliotheek mag bewerken. Setting "music_folders" = {map_id: {title, image_id, sort}}.
- Profielen: een afspeellijst kan "op je profiel" staan; anderen zien je profiel met die
  lijsten, maar alleen de nummers die ze zelf mogen lezen (dezelfde regel als playlists.py).
  Setting "music_public" = {user_id: [playlist_id, ...]}.
- Albums: met de plugin aan is elke map met nummers één album (app/media/music.py, albums
  per map), met de naam en afbeelding van hier.
- Downloaden in één keer doet de web-app met de bestaande zip (POST /api/v1/archive/link).

Geen migratie; uit = geen routes en geen queries.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.media import library as media_library
from app.media import music, playlists
from app.media.types import Playlist, PlaylistDetail, PlaylistItem, Track
from app.models import MediaPlaylist, Node, Setting, User

FOLDERS = "music_folders"
PUBLIC = "music_public"
MAX_CHILDREN = 2000
MAX_DEPTH = 64
MAX_PUBLIC = 200
# Een afbeelding met een van deze namen in de map is de afbeelding van de map (zonder keuze)
COVER_NAMES = ("cover", "folder", "front", "album", "albumart")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
AUDIO_EXT = (".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma", ".alac", ".aiff")
Sort = Literal["name", "track", "added"]


class FolderSettings(BaseModel):
    """PUT …/folders/{id}/settings: alles leeg = terug naar de standaard."""

    title: str | None = Field(default=None, max_length=200)
    image_id: uuid.UUID | None = None
    sort: Sort = "name"


class FolderRef(BaseModel):
    id: uuid.UUID
    name: str
    title: str


class FolderCard(FolderRef):
    image_id: uuid.UUID | None = None


class FolderView(BaseModel):
    library_id: uuid.UUID
    folder: FolderCard
    settings: FolderSettings
    path: list[FolderRef] = Field(default_factory=list)
    folders: list[FolderCard] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=list)
    images: list[FolderRef] = Field(default_factory=list)
    can_edit: bool = False


class ProfileCard(BaseModel):
    user_id: uuid.UUID
    name: str
    playlists: int
    me: bool = False


class Profile(BaseModel):
    user_id: uuid.UUID
    name: str
    playlists: list[Playlist] = Field(default_factory=list)


class PublicIn(BaseModel):
    public: bool


def not_found() -> Exception:
    return errors.fail(404, "not_found", "Niet gevonden")


async def _setting(session: AsyncSession, key: str) -> dict[str, Any]:
    row = await session.get(Setting, key, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _store(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
    await session.commit()


def _is_image(name: str) -> bool:
    return name.lower().endswith(IMAGE_EXT)


def _is_cover(name: str) -> bool:
    stem, _, ext = name.lower().rpartition(".")
    return bool(stem) and stem in COVER_NAMES and f".{ext}" in IMAGE_EXT


def _is_audio(node: Node) -> bool:
    return (node.mime or "").startswith("audio/") or node.name.lower().endswith(AUDIO_EXT)


def _settings_of(value: Any) -> FolderSettings:
    if not isinstance(value, dict):
        return FolderSettings()
    try:
        return FolderSettings.model_validate(value)
    except ValueError:
        return FolderSettings()


async def _path(session: AsyncSession, root_id: uuid.UUID, folder_id: uuid.UUID) -> list[Node]:
    """De mappen van de wortel van de bibliotheek tot deze map; 404 als hij er niet onder ligt."""
    chain: list[Node] = []
    current: uuid.UUID | None = folder_id
    for _ in range(MAX_DEPTH):
        if current is None:
            break
        node = await session.get(Node, current)
        if node is None or node.kind != "dir" or node.deleted_at is not None:
            raise not_found()
        chain.append(node)
        if node.id == root_id:
            return list(reversed(chain))
        current = node.parent_id
    raise not_found()


async def _children(session: AsyncSession, parent_ids: list[uuid.UUID]) -> list[Node]:
    if not parent_ids:
        return []
    rows = await session.scalars(
        select(Node)
        .where(Node.parent_id.in_(parent_ids), Node.deleted_at.is_(None))
        .order_by(Node.name)
        .limit(MAX_CHILDREN * 4)
    )
    return list(rows.all())


def _title(node: Node, settings: FolderSettings) -> str:
    return (settings.title or "").strip() or node.name


def _sorted(tracks: list[tuple[Node, Track]], sort: Sort) -> list[Track]:
    if sort == "track":
        tracks.sort(
            key=lambda x: (x[1].disc or 0, x[1].track or 9999, x[1].title.casefold(), x[0].name)
        )
    elif sort == "added":
        tracks.sort(key=lambda x: (x[0].created_at, x[0].name), reverse=True)
    else:
        tracks.sort(key=lambda x: x[0].name.casefold())
    return [t for _, t in tracks]


async def folder_view(
    session: AsyncSession, user: User, library_id: uuid.UUID, folder: str
) -> FolderView:
    seen = await media_library.get_seen(session, user, library_id)
    lib = seen.library
    if lib.kind != "music":
        raise not_found()
    try:
        folder_id = lib.root_id if folder == "root" else uuid.UUID(folder)
    except ValueError as e:
        raise not_found() from e
    chain = await _path(session, lib.root_id, folder_id)
    here = chain[-1]
    stored = await _setting(session, FOLDERS)
    mine = _settings_of(stored.get(str(here.id)))

    children = await _children(session, [here.id])
    subfolders = [n for n in children if n.kind == "dir"][:MAX_CHILDREN]
    files = [n for n in children if n.kind == "file"]
    # Wat de vrager mag lezen (een gedeelde bibliotheek: via de deling van de wortel)
    ok = await playlists.readable(session, user, [n.id for n in files])
    files = [n for n in files if n.id in ok]
    audio = [n for n in files if _is_audio(n)][:MAX_CHILDREN]
    found = await playlists.tracks(session, [n.id for n in audio])
    tracks = _sorted([(n, found[n.id]) for n in audio if n.id in found], mine.sort)
    images = [n for n in files if _is_image(n.name)]

    # De afbeelding van elke submap: de gekozen, anders een cover-naam in die map (één query)
    grand = await _children(session, [n.id for n in subfolders])
    covers: dict[uuid.UUID, uuid.UUID] = {}
    for n in grand:
        if n.kind == "file" and n.parent_id is not None and _is_cover(n.name):
            covers.setdefault(n.parent_id, n.id)
    cover_ok = await playlists.readable(session, user, list(covers.values()))

    def card(node: Node, own: FolderSettings, auto: uuid.UUID | None) -> FolderCard:
        image = own.image_id or (auto if auto in cover_ok else None)
        return FolderCard(id=node.id, name=node.name, title=_title(node, own), image_id=image)

    sub_settings = {n.id: _settings_of(stored.get(str(n.id))) for n in subfolders}
    cards = [card(n, sub_settings[n.id], covers.get(n.id)) for n in subfolders]
    cards.sort(key=lambda c: c.title.casefold())
    own_cover = next((n.id for n in images if _is_cover(n.name)), None)
    return FolderView(
        library_id=lib.id,
        folder=FolderCard(
            id=here.id,
            name=lib.name if here.id == lib.root_id else here.name,
            title=lib.name if here.id == lib.root_id else _title(here, mine),
            image_id=mine.image_id or own_cover,
        ),
        settings=mine,
        path=[
            FolderRef(
                id=n.id,
                name=n.name,
                title=lib.name
                if n.id == lib.root_id
                else _title(n, _settings_of(stored.get(str(n.id)))),
            )
            for n in chain[:-1]
        ],
        folders=cards,
        tracks=tracks,
        images=[FolderRef(id=n.id, name=n.name, title=n.name) for n in images[:200]],
        can_edit=seen.can_edit,
    )


async def save_settings(
    session: AsyncSession,
    user: User,
    library_id: uuid.UUID,
    folder_id: uuid.UUID,
    body: FolderSettings,
) -> FolderSettings:
    seen = await media_library.get_seen(session, user, library_id, need="write")
    if seen.library.kind != "music":
        raise not_found()
    await _path(session, seen.library.root_id, folder_id)
    if body.image_id is not None:
        image = await session.get(Node, body.image_id)
        if (
            image is None
            or image.kind != "file"
            or image.parent_id != folder_id
            or image.deleted_at is not None
            or not _is_image(image.name)
        ):
            raise errors.fail(422, "invalid_input", "Kies een afbeelding uit deze map")
    title = (body.title or "").strip() or None
    clean = FolderSettings(title=title, image_id=body.image_id, sort=body.sort)
    stored = await _setting(session, FOLDERS)
    if clean == FolderSettings():
        stored.pop(str(folder_id), None)
    else:
        stored[str(folder_id)] = clean.model_dump(mode="json")
    await _store(session, FOLDERS, stored)
    # Albums per map: naam en hoes van het album volgen deze instellingen
    await music.schedule(session, seen.library.id, delay=1.0)
    await session.commit()
    return clean


# --- profielen ---


async def _public(session: AsyncSession) -> dict[str, list[str]]:
    value = await _setting(session, PUBLIC)
    return {k: [str(x) for x in v] for k, v in value.items() if isinstance(v, list)}


async def my_public(session: AsyncSession, user: User) -> list[uuid.UUID]:
    return [uuid.UUID(x) for x in (await _public(session)).get(str(user.id), [])]


async def set_public(
    session: AsyncSession, user: User, playlist_id: uuid.UUID, public: bool
) -> list[uuid.UUID]:
    if user.role == "guest":
        raise errors.fail(403, "forbidden", "Niet voor een gast")
    await playlists.owned(session, user, playlist_id)
    value = await _public(session)
    ids = [x for x in value.get(str(user.id), []) if x != str(playlist_id)]
    if public:
        if len(ids) >= MAX_PUBLIC:
            raise errors.fail(422, "invalid_input", f"Hooguit {MAX_PUBLIC} lijsten op je profiel")
        ids.append(str(playlist_id))
    if ids:
        value[str(user.id)] = ids
    else:
        value.pop(str(user.id), None)
    await _store(session, PUBLIC, dict(value))
    return [uuid.UUID(x) for x in ids]


async def _lists_of(
    session: AsyncSession, owner_id: uuid.UUID, ids: list[str]
) -> list[MediaPlaylist]:
    wanted = []
    for x in ids:
        try:
            wanted.append(uuid.UUID(x))
        except ValueError:
            continue
    if not wanted:
        return []
    rows = await session.scalars(
        select(MediaPlaylist).where(
            MediaPlaylist.id.in_(wanted), MediaPlaylist.owner_id == owner_id
        )
    )
    found = list(rows.all())
    found.sort(key=lambda p: (p.name.casefold(), str(p.id)))
    return found


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "forbidden", "Niet voor een gast")


async def profiles(session: AsyncSession, user: User) -> list[ProfileCard]:
    _no_guest(user)
    value = await _public(session)
    out: list[ProfileCard] = []
    owners = []
    for k in value:
        try:
            owners.append(uuid.UUID(k))
        except ValueError:
            continue
    if not owners:
        return []
    users = (
        await session.scalars(select(User).where(User.id.in_(owners), User.role != "guest"))
    ).all()
    for u in users:
        lists = await _lists_of(session, u.id, value.get(str(u.id), []))
        if lists:
            out.append(
                ProfileCard(
                    user_id=u.id, name=u.display_name, playlists=len(lists), me=u.id == user.id
                )
            )
    out.sort(key=lambda p: (not p.me, p.name.casefold()))
    return out


async def _owner(session: AsyncSession, user_id: uuid.UUID) -> User:
    owner = await session.get(User, user_id)
    if owner is None or owner.role == "guest":
        raise not_found()
    return owner


async def profile(session: AsyncSession, user: User, user_id: uuid.UUID) -> Profile:
    _no_guest(user)
    owner = await _owner(session, user_id)
    lists = await _lists_of(session, owner.id, (await _public(session)).get(str(owner.id), []))
    return Profile(
        user_id=owner.id,
        name=owner.display_name,
        playlists=[await playlists.summary(session, user, p) for p in lists],
    )


async def profile_playlist(
    session: AsyncSession, user: User, user_id: uuid.UUID, playlist_id: uuid.UUID
) -> PlaylistDetail:
    """Een lijst op het profiel van een ander: alleen de nummers die de vrager mag lezen."""
    _no_guest(user)
    owner = await _owner(session, user_id)
    public = (await _public(session)).get(str(owner.id), [])
    if str(playlist_id) not in public:
        raise not_found()
    lists = await _lists_of(session, owner.id, [str(playlist_id)])
    if not lists:
        raise not_found()
    found_list = lists[0]
    rows = await playlists._rows(session, found_list.id)  # noqa: SLF001
    ok = await playlists.readable(session, user, [row.node_id for row in rows])
    shown = [row for row in rows if row.node_id in ok]
    found = await playlists.tracks(session, ok)
    items = [
        PlaylistItem(id=row.id, node_id=row.node_id, track=found[row.node_id])
        for row in shown
        if row.node_id in found
    ]
    return PlaylistDetail(
        playlist=playlists._view(found_list, [row.node_id for row in shown], found),  # noqa: SLF001
        items=items,
    )
