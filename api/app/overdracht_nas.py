"""Overdracht via SFTP, SMB, FTP en NFS (plugin overdracht + de nas-plugins, 13-12,
docs/overdracht.md "Via de NAS-protocollen").

Een overdracht (versturen) kan een eigen login krijgen: gebruikersnaam `o-xxxxxx` en een
wachtwoord. Wie daarmee inlogt (SFTP, FTP, SMB) ziet alleen de map van die overdracht, alleen
lezen, met dezelfde grenzen als de downloadlink: aantal downloads, vervaldatum, beschikbaar
vanaf, toegelaten IP-adressen, en elke download in het log (via sftp/smb/ftp/nfs) met een
melding als de eigenaar dat wil. NFS kent geen wachtwoord: daar koppelt een client
`<server>:/o-xxxxxx` alleen vanaf de IP-adressen van de overdracht (die lijst is dan verplicht).

Een download telt bij het openen van een bestand om te lezen. Hetzelfde bestand opnieuw openen
of verder lezen vanaf hetzelfde IP-adres binnen 10 minuten na de laatste keer telt niet opnieuw
(NFS leest zonder "openen": elke READ verlengt die 10 minuten). Zo telt een download één keer,
ook als hij lang duurt of hervat wordt.

De NAS-plugins roepen dit alleen aan als de plugin overdracht aan staat.
"""

from __future__ import annotations

import logging
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify, plugins
from app.config import Settings
from app.models import Node, Transfer, TransferLog, User
from app.nas.vfs import Entry, IdVfs, Vfs, VfsError
from app.routers import files
from app.security import check_password, new_password_hash

log = logging.getLogger("platform.overdracht")

PREFIX = "o-"
WINDOW_S = 600
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
# (overdracht, bestand, ip) → monotonic van de laatste keer lezen
_seen: dict[tuple[uuid.UUID, uuid.UUID, str], float] = {}


def active() -> bool:
    return plugins.is_on(plugins.current(), "overdracht")


def new_login() -> tuple[str, str]:
    """Een nieuwe gebruikersnaam (o-xxxxxx) en een wachtwoord van 20 tekens."""
    login = PREFIX + "".join(secrets.choice(_ALPHABET) for _ in range(6))
    password = "".join(secrets.choice(_ALPHABET + _ALPHABET.upper()) for _ in range(20))
    return login, password


async def set_login(t: Transfer) -> str:
    """Zet een nieuwe login op de overdracht; geeft het wachtwoord (alleen nu te zien)."""
    from app.nas import ntlm

    login, password = new_login()
    t.nas_login = login
    t.nas_secret = await new_password_hash(password)
    t.nas_nt = ntlm.nt_hash(password).hex()
    return password


def is_login(name: str) -> bool:
    return name.strip().lower().startswith(PREFIX)


async def by_login(session: AsyncSession, name: str) -> Transfer | None:
    login = name.strip().lower()
    if not login.startswith(PREFIX) or not active():
        return None
    return await session.scalar(select(Transfer).where(Transfer.nas_login == login))


def usable(t: Transfer, ip: str, *, used_up_ok: bool = False) -> bool:
    """Mag deze overdracht nu via de NAS gelezen worden vanaf dit adres? used_up_ok: ook als
    het maximum bereikt is (een lopende download mag afmaken; count_read weigert een nieuwe)."""
    from app.routers.overdracht import ip_allowed, state_of

    states = ("open", "used_up") if used_up_ok else ("open",)
    return (
        t.kind == "send"
        and t.nas_login is not None
        and state_of(t) in states
        and ip_allowed(t, ip)
        and t.folder_id is not None
    )


async def login(session: AsyncSession, name: str, password: str, ip: str) -> Transfer | None:
    """SFTP en FTP: de overdracht bij deze login en dit wachtwoord, als hij nu bruikbaar is."""
    t = await by_login(session, name)
    if t is None or t.nas_secret is None:
        return None
    if not await check_password(t.nas_secret, password):
        return None
    owner = await session.get(User, t.owner_id)
    if owner is None or owner.disabled_at is not None or not usable(t, ip):
        return None
    return t


def nfs_allowed(t: Transfer, ip: str) -> bool:
    """NFS: alleen met een lijst van IP-adressen (geen wachtwoord), en dit adres moet erin."""
    return bool((t.allowed_ips or "").strip()) and usable(t, ip)


async def _inside(session: AsyncSession, folder_id: uuid.UUID, node: Node) -> bool:
    step: Node | None = node
    for _ in range(64):
        if step is None or step.deleted_at is not None:
            return False
        if step.id == folder_id:
            return True
        if step.parent_id is None:
            return False
        step = await session.get(Node, step.parent_id)
    return False


async def count_read(
    maker: async_sessionmaker, transfer_id: uuid.UUID, node: Node, ip: str, via: str
) -> None:
    """Een bestand wordt gelezen: telt als download (eenmaal per 10 minuten per bestand en IP).
    Op, verlopen of een ander IP: VfsError denied."""
    from app.routers.overdracht import ip_allowed, state_of

    key = (transfer_id, node.id, ip)
    now = time.monotonic()
    last = _seen.get(key)
    if last is not None and now - last < WINDOW_S:
        _seen[key] = now  # verder lezen: verlengen, niet opnieuw tellen
        return
    async with maker() as session:
        t = await session.get(Transfer, transfer_id, populate_existing=True)
        if t is None or t.nas_login is None or not ip_allowed(t, ip):
            raise VfsError("denied", "Deze overdracht kan niet meer")
        if state_of(t) != "open":
            raise VfsError("denied", "Deze overdracht is op of verlopen")
        result = await session.execute(
            update(Transfer)
            .where(
                Transfer.id == t.id,
                Transfer.ended_at.is_(None),
                (Transfer.max_downloads.is_(None)) | (Transfer.downloads < Transfer.max_downloads),
            )
            .values(downloads=Transfer.downloads + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 0:
            await session.rollback()
            raise VfsError("denied", "Deze overdracht is al zo vaak gedownload als toegestaan")
        session.add(
            TransferLog(
                transfer_id=t.id,
                at=datetime.now(UTC),
                event="download",
                name=node.name[:255],
                size=node.size,
                counted=True,
                ip=ip[:45],
                user_agent=via.upper(),
                via=via,
            )
        )
        await session.commit()
        _seen[key] = now
        if len(_seen) > 10_000:  # opruimen
            for k, v in list(_seen.items()):
                if now - v > WINDOW_S:
                    del _seen[k]
        events.publish([t.owner_id], "overdracht", {"id": str(t.id)})
        if t.notify:
            await notify.add(
                session,
                [t.owner_id],
                "transfer",
                {"title": t.title, "event": "download", "name": node.name},
                link=f"/overdracht/{t.id}",
            )
    log.info("overdracht: %s via %s gedownload vanaf %s", node.name, via, ip)


class TransferVfs(Vfs):
    """Op pad (SFTP, FTP): de map van de overdracht is "/", alleen lezen, lezen telt."""

    def __init__(self, settings: Settings, t: Transfer, ip: str, via: str) -> None:
        super().__init__(settings, t.owner_id, writable=False)
        assert t.folder_id is not None
        self.transfer_id = t.id
        self.folder_id = t.folder_id
        self.ip = ip
        self.via = via

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[tuple[AsyncSession, User]]:
        async with super()._session() as (session, user):
            t = await session.get(Transfer, self.transfer_id, populate_existing=True)
            if t is None or not usable(t, self.ip, used_up_ok=True):
                raise VfsError("denied", "Deze overdracht kan niet meer")
            yield session, user

    async def _node(self, session: AsyncSession, user: User, parts: list[str]) -> Node:  # type: ignore[override]
        node = await session.get(Node, self.folder_id)
        if node is None or node.deleted_at is not None:
            raise VfsError("not_found", "/")
        for part in parts:
            if node.kind != "dir":
                raise VfsError("not_dir")
            child = await files.sibling(session, node.id, part)
            if child is None or child.deleted_at is not None:
                raise VfsError("not_found", "/".join(parts))
            node = child
        return node

    async def content(self, path: str) -> tuple[Path, int]:
        from app.nas.vfs import parts_of

        parts = parts_of(path)
        async with self._session() as (session, user):
            node = await self._node(session, user, parts)
            if node.kind == "dir":
                raise VfsError("is_dir")
        await count_read(self._maker, self.transfer_id, node, self.ip, self.via)
        return await super().content(path)


class TransferIdVfs(IdVfs):
    """Op id (SMB, NFS): de map van de overdracht is de wortel, alleen lezen, lezen telt. Een
    id buiten de map (een vervalst NFS-handle) bestaat niet."""

    def __init__(self, settings: Settings, t: Transfer, ip: str, via: str) -> None:
        assert t.folder_id is not None
        super().__init__(settings, t.owner_id, writable=False, root_id=t.folder_id)
        self.transfer_id = t.id
        self.ip = ip
        self.via = via

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[tuple[AsyncSession, User]]:
        async with super()._session() as (session, user):
            t = await session.get(Transfer, self.transfer_id, populate_existing=True)
            if t is None or not usable(t, self.ip, used_up_ok=True):
                raise VfsError("denied", "Deze overdracht kan niet meer")
            yield session, user

    async def _live(  # type: ignore[override]
        self, session: AsyncSession, user: User, node_id: uuid.UUID, need: str
    ) -> Node:
        node = await IdVfs._live(session, user, node_id, need)
        assert self.root_id is not None
        if not await _inside(session, self.root_id, node):
            raise VfsError("not_found")
        return node

    async def lookup(self, dir_id: uuid.UUID, name: str) -> Entry:
        if name == ".." and dir_id == self.root_id:
            return await self.entry(dir_id)
        return await super().lookup(dir_id, name)

    async def content_of(self, node_id: uuid.UUID) -> tuple[Path, int]:
        async with self._session() as (session, user):
            node = await self._live(session, user, node_id, "read")
            if node.kind == "dir":
                raise VfsError("is_dir")
        await count_read(self._maker, self.transfer_id, node, self.ip, self.via)
        return await super().content_of(node_id)
