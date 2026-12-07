"""Externe opslag (plugin `extern`, docs/externe-opslag.md): verbindingen naar SMB, SFTP, FTP/FTPS
en NFS die een gebruiker bewaart en in Bestanden → Externe opslag doorbladert en bewerkt.

De verbindingen staan per gebruiker in de setting "extern" (geen tabel, geen migratie), het
wachtwoord en een SSH-sleutel versleuteld (AES-GCM met het app-geheim, zoals mail en ntfy). Ze
gaan nooit terug naar de browser.

Een backend opent per verzoek een eigen verbinding (`opened`), met een kleine pool voor het
bladeren: een verbinding die net gebruikt werd, blijft IDLE_S open voor het volgende verzoek van
dezelfde gebruiker op dezelfde verbinding.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.extern.base import Backend, ExternError, RemoteEntry, clean, join  # noqa: F401
from app.media.providers.secrets import seal, unseal
from app.models import Setting

KEY = "extern"
MAX_CONNECTIONS = 30
KINDS = ("smb", "sftp", "ftp", "ftps", "nfs")
DEFAULT_PORT = {"smb": 445, "sftp": 22, "ftp": 21, "ftps": 21, "nfs": 2049}
IDLE_S = 60.0


@dataclass
class Connection:
    id: str
    name: str
    kind: str
    host: str
    port: int
    share: str = ""  # SMB: de share; NFS: de export
    path: str = "/"  # startmap
    username: str = ""
    domain: str = ""
    uid: int = 1000
    gid: int = 1000
    readonly: bool = False
    host_key: str = ""
    password: str = field(default="", repr=False)  # ontsleuteld, alleen in het geheugen
    private_key: str = field(default="", repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "host": self.host,
            "port": self.port,
            "share": self.share,
            "path": self.path,
            "username": self.username,
            "domain": self.domain,
            "uid": self.uid,
            "gid": self.gid,
            "readonly": self.readonly,
            "has_password": bool(self.password),
            "has_key": bool(self.private_key),
            "host_key": self.host_key,
        }


async def _all(session: AsyncSession) -> tuple[Setting | None, dict[str, list[dict]]]:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    # Een diepe kopie: anders ziet SQLAlchemy een wijziging binnenin niet als wijziging
    return row, {k: copy.deepcopy(v) for k, v in value.items() if isinstance(v, list)}


def _from_row(settings: Settings, raw: dict[str, Any]) -> Connection:
    cid = str(raw["id"])
    kind = str(raw.get("kind") or "sftp")
    return Connection(
        id=cid,
        name=str(raw.get("name") or ""),
        kind=kind,
        host=str(raw.get("host") or ""),
        port=int(raw.get("port") or DEFAULT_PORT.get(kind, 0)),
        share=str(raw.get("share") or ""),
        path=str(raw.get("path") or "/"),
        username=str(raw.get("username") or ""),
        domain=str(raw.get("domain") or ""),
        uid=int(raw.get("uid", 1000)),
        gid=int(raw.get("gid", 1000)),
        readonly=bool(raw.get("readonly", False)),
        host_key=str(raw.get("host_key") or ""),
        password=unseal(settings, "extern:" + cid, raw.get("secret")) or "",
        private_key=unseal(settings, "extern-key:" + cid, raw.get("key")) or "",
    )


async def connections(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID
) -> list[Connection]:
    _, everyone = await _all(session)
    return [_from_row(settings, c) for c in everyone.get(str(user_id), [])]


async def connection(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, cid: str
) -> Connection:
    for c in await connections(session, settings, user_id):
        if c.id == cid:
            return c
    raise ExternError("not_found", "verbinding")


async def save(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    data: dict[str, Any],
    cid: str | None = None,
) -> Connection:
    """Bewaren (nieuw, of bijwerken met cid). Leeg wachtwoord of lege sleutel bij bijwerken = de
    oude houden; `clear_password` en `clear_key` wissen ze. Een ander adres vergeet de onthouden
    sleutel van de server."""
    row, everyone = await _all(session)
    mine = everyone.get(str(user_id), [])
    password = data.pop("password", "") or ""
    private_key = data.pop("private_key", "") or ""
    clear_password = data.pop("clear_password", False)
    clear_key = data.pop("clear_key", False)
    if cid is None:
        if len(mine) >= MAX_CONNECTIONS:
            raise ExternError("too_many")
        entry: dict[str, Any] = {"id": uuid.uuid4().hex}
        mine.append(entry)
    else:
        found = [c for c in mine if c.get("id") == cid]
        if not found:
            raise ExternError("not_found", "verbinding")
        entry = found[0]
        if any(entry.get(k) != data.get(k) for k in ("host", "port", "kind") if k in data):
            entry["host_key"] = ""
    entry.update({k: v for k, v in data.items() if k != "id"})
    if password:
        entry["secret"] = seal(settings, "extern:" + entry["id"], password)
    elif clear_password:
        entry.pop("secret", None)
    if private_key:
        entry["key"] = seal(settings, "extern-key:" + entry["id"], private_key)
    elif clear_key:
        entry.pop("key", None)
    everyone[str(user_id)] = mine
    if row is None:
        session.add(Setting(key=KEY, value=everyone))
    else:
        row.value = dict(everyone)
    await session.commit()
    pool.forget(user_id, entry["id"])
    return _from_row(settings, entry)


async def remember_host_key(
    session: AsyncSession, user_id: uuid.UUID, cid: str, host_key: str
) -> None:
    row, everyone = await _all(session)
    for c in everyone.get(str(user_id), []):
        if c.get("id") == cid and not c.get("host_key"):
            c["host_key"] = host_key
            assert row is not None
            row.value = dict(everyone)
            await session.commit()
            return


async def remove(session: AsyncSession, user_id: uuid.UUID, cid: str) -> None:
    row, everyone = await _all(session)
    mine = everyone.get(str(user_id), [])
    left = [c for c in mine if c.get("id") != cid]
    if row is None or len(left) == len(mine):
        raise ExternError("not_found", "verbinding")
    everyone[str(user_id)] = left
    row.value = dict(everyone)
    await session.commit()
    pool.forget(user_id, cid)


def backend(c: Connection) -> Backend:
    """Een (nog niet verbonden) backend voor deze verbinding."""
    if not c.host:
        raise ExternError("invalid", "adres")
    if c.kind == "sftp":
        from app.extern.sftp import SftpBackend

        return SftpBackend(c.host, c.port, c.username, c.password, c.private_key, c.host_key)
    if c.kind in ("ftp", "ftps"):
        from app.extern.ftp import FtpBackend

        return FtpBackend(c.host, c.port, c.username, c.password, c.kind == "ftps", c.host_key)
    if c.kind == "smb":
        from app.extern.smb import SmbBackend

        if not c.share:
            raise ExternError("invalid", "share")
        return SmbBackend(c.host, c.port, c.share, c.username, c.password, c.domain)
    if c.kind == "nfs":
        from app.extern.nfs import NfsBackend

        return NfsBackend(c.host, c.port, c.share or "/", c.uid, c.gid)
    raise ExternError("invalid", "soort")


class Pool:
    """Verbindingen die net gebruikt werden, per (gebruiker, verbinding), één tegelijk in
    gebruik. Na IDLE_S zonder gebruik dicht."""

    def __init__(self) -> None:
        self._idle: dict[tuple[str, str], tuple[Backend, float]] = {}
        self._reaper: asyncio.Task | None = None

    def forget(self, user_id: uuid.UUID, cid: str) -> None:
        item = self._idle.pop((str(user_id), cid), None)
        if item is not None:
            _close_later(item[0])

    @contextlib.asynccontextmanager
    async def get(self, user_id: uuid.UUID, c: Connection) -> AsyncIterator[Backend]:
        key = (str(user_id), c.id)
        item = self._idle.pop(key, None)
        b = item[0] if item else None
        if b is None:
            b = backend(c)
            await b.connect()
        ok = False
        try:
            yield b
            ok = True
        finally:
            if ok and key not in self._idle:
                self._idle[key] = (b, time.monotonic())
                self._start_reaper()
            else:
                _close_later(b)

    def _start_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.get_running_loop().create_task(self._reap())

    async def _reap(self) -> None:
        while self._idle:
            await asyncio.sleep(5)
            now = time.monotonic()
            for key, (b, at) in list(self._idle.items()):
                if now - at > IDLE_S:
                    self._idle.pop(key, None)
                    await _close(b)

    async def close_all(self) -> None:
        items, self._idle = list(self._idle.values()), {}
        for b, _ in items:
            await _close(b)


async def _close(b: Backend) -> None:
    try:
        await asyncio.wait_for(b.close(), 5)
    except Exception:  # noqa: BLE001 - weg is weg
        pass


def _close_later(b: Backend) -> None:
    try:
        asyncio.get_running_loop().create_task(_close(b))
    except RuntimeError:
        pass


pool = Pool()


async def test(c: Connection) -> tuple[list[RemoteEntry], str]:
    """Verbinden en de startmap lezen; geeft ook de (nieuwe) sleutel van de server."""
    b = backend(c)
    await b.connect()
    try:
        entries = await b.list(join(c.path, "/"))
        return entries, str(getattr(b, "seen_host_key", "") or "")
    finally:
        await _close(b)
