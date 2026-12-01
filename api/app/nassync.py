"""NAS-sync in twee richtingen voor gewone bestanden (Jonas, 1-12-2026; voorstel "NAS-sync per
bestand", route A in twee richtingen; runbook docs/runbooks/nas-sync.md).

Per gebruiker die aan staat (tabel nas_user) zijn de bestanden van zijn hoofdmap ook gewone
bestanden op de NAS, in `<PLATFORM_NAS_DIR>/<map>/<pad zoals in het platform>`. Wat je op de NAS
verandert (via SMB of NFS), komt in het platform, en omgekeerd. Er zijn dus twee kopieën: die in
het platform (met versies, prullenbak, delen, zoeken) en die op de NAS.

Een ronde (elke `every_min` minuten, op één node: singleton) vergelijkt per pad drie dingen:
P (het platform nu), N (de NAS nu) en S (hoe het na de vorige ronde aan beide kanten was, tabel
nas_entry). Wie veranderde sinds S, wint:

- nieuw aan één kant: naar de andere kant;
- gewijzigd aan één kant: naar de andere kant. Op het platform wordt de oude inhoud een versie
  (place_file met replace), op de NAS wordt het bestand vervangen;
- aan beide kanten gewijzigd (een conflict): beide blijven. Het bestand op de NAS krijgt
  "(conflict NAS <datum>)" in zijn naam en komt zo als nieuw bestand in het platform; de versie
  van het platform komt op de oude naam;
- verwijderd aan één kant en aan de andere kant niet gewijzigd: aan de andere kant ook weg. Op het
  platform naar de prullenbak (30 dagen), op de NAS naar `<map>/.verwijderd/<datum>/<pad>`
  (na 30 dagen gewist door deze sync);
- verwijderd aan één kant maar gewijzigd aan de andere: wijzigen wint, het komt terug.

Herkent ook hernoemen en verplaatsen: een bestand dat aan de ene kant verdwijnt en met dezelfde
inhoud (sha256) aan dezelfde kant op een nieuw pad opduikt, wordt aan de andere kant verplaatst in
plaats van gewist en opnieuw gekopieerd (op het platform: dezelfde node, met zijn versies,
delingen en tags).

Veilig:
- Wordt in één ronde meer dan HOLD_SHARE van de bestanden (en minstens HOLD_MIN) verwijderd, of
  is de map op de NAS weg terwijl er al gesynct werd (een share die niet gemount is), dan doet de
  ronde niets: nas_user.held zegt waarom, en een beheerder bevestigt op /beheer → Opslag
  (`confirm`) of lost het op.
- Een bestand op de NAS dat jonger is dan MIN_AGE_S, of dat verandert terwijl het gelezen wordt,
  wacht tot de volgende ronde. Symlinks en speciale bestanden worden nooit gevolgd.
- Schrijven op de NAS: eerst naar `.~nassync-<id>` in dezelfde map, dan hernoemen. Er staat dus
  nooit een half bestand.
- Namen die SMB niet toelaat (`\\ : * ? " < > |`) worden op de NAS hun brede variant (bijv. `：`),
  en terug als het van de NAS komt.
- Niet gesynct: de prullenbak, oude versies, albums, wat anderen met je deelden, en op de NAS
  `.verwijderd`, `.zfs`, `@eaDir`, `#recycle`, `.DS_Store`, `Thumbs.db`, `desktop.ini`.

Er wordt nooit iets definitief gewist: het platform gebruikt de prullenbak, de NAS de map
`.verwijderd`. De gewone sync verandert niets aan de blob-opslag of aan de rsync-kopie op de NAS.
Bibliotheken doen er niet aan mee.

NAS-map (0040, run_map): een bibliotheek kan in plaats van in de blob-opslag op de NAS staan, in
`<PLATFORM_NAS_DIR>/<map>`, met één kopie. Dezelfde ronde, met deze verschillen: wat van de NAS
komt, wordt niet gekopieerd (de blob is een symlink naar het bestand op de NAS, _link); er zijn
geen versies (squash); en na elke ronde zet relink() elke blob van de map recht: een symlink
volgt een hernoemd of opzij gezet bestand, en een gewone blob die nu ook (nagekeken) op de NAS
staat en alleen in deze map gebruikt wordt, wordt een symlink. BlobStore.adopt maakt er weer
een gewoon bestand van zodra dezelfde inhoud ergens anders binnenkomt, en blobsplit laat
symlinks staan.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import logging
import os
import shutil
import stat
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import anyio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import singleton
from app.config import Settings
from app.db import get_engine
from app.models import (
    Blob,
    MediaLibrary,
    NasEntry,
    NasMap,
    NasMapEntry,
    NasUser,
    Node,
    Setting,
    User,
    Version,
)
from app.storage import BlobStore

log = logging.getLogger("platform.nassync")

KEY = "nas_sync"  # in de tabel setting: {"enabled": bool, "every_min": int}
EVERY_MIN = 5
TRASH = ".verwijderd"
TMP_PREFIX = ".~nassync-"
KEEP_DAYS = 30
MIN_AGE_S = 60  # een bestand op de NAS moet zo lang stil staan
HOLD_SHARE = 0.25
HOLD_MIN = 50
FREE_SHARE = 0.95  # wat een ronde naar de NAS schrijft, moet erop passen, met wat marge
SKIP = {".zfs", "@eaDir", "#recycle", ".DS_Store", "Thumbs.db", "desktop.ini", ".snapshot"}
CHUNK = 1024 * 1024

# Wat SMB niet toelaat → de brede variant (zoals rclone); terug bij het lezen van de NAS
_WIDE = {c: chr(ord(c) + 0xFEE0) for c in ':*?"<>|'} | {"\\": "＼"}
_NARROW = {v: k for k, v in _WIDE.items()}

_wake: asyncio.Event | None = None


def to_nas(name: str) -> str:
    return "".join(_WIDE.get(c, c) for c in name)


def from_nas(name: str) -> str:
    return "".join(_NARROW.get(c, c) for c in name)


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def _under(path: str, top: str) -> bool:
    return path == top or path.startswith(top + "/")


@dataclass
class PItem:
    """Een node in het platform."""

    kind: str  # file of dir
    node_id: uuid.UUID
    sha: str | None = None
    size: int = 0
    mtime: datetime | None = None


@dataclass
class NItem:
    """Een bestand of map op de NAS."""

    kind: str
    size: int = 0
    mtime_ns: int = 0


@dataclass
class SItem:
    """Hoe het na de vorige ronde aan beide kanten was."""

    kind: str
    sha: str | None = None
    size: int = 0
    mtime_ns: int = 0
    node_id: uuid.UUID | None = None


@dataclass
class Plan:
    """Wat een ronde gaat doen, per soort, met de paden (zie decide)."""

    push: list[str] = field(default_factory=list)  # platform → NAS (nieuw of gewijzigd)
    pull: list[str] = field(default_factory=list)  # NAS → platform (nieuw of gewijzigd)
    compare: list[str] = field(default_factory=list)  # aan beide kanten nieuw: inhoud vergelijken
    conflict: list[str] = field(default_factory=list)  # aan beide kanten gewijzigd
    mkdir_nas: list[str] = field(default_factory=list)
    mkdir_p: list[str] = field(default_factory=list)
    trash_p: list[str] = field(default_factory=list)  # weg op de NAS: naar de prullenbak
    trash_nas: list[str] = field(default_factory=list)  # weg op het platform: naar .verwijderd
    record: list[str] = field(default_factory=list)  # aan beide kanten gelijk, S bijwerken
    forget: list[str] = field(default_factory=list)  # aan beide kanten weg
    odd: list[str] = field(default_factory=list)  # map aan de ene, bestand aan de andere kant

    def deletions(self, s: dict[str, SItem]) -> int:
        """Hoeveel bestanden er in deze ronde verdwijnen (aan een van beide kanten)."""
        tops = self.trash_p + self.trash_nas
        return sum(1 for p, e in s.items() if e.kind == "file" and any(_under(p, t) for t in tops))


def p_changed(s: SItem, p: PItem) -> bool:
    return p.kind != s.kind or (p.kind == "file" and p.sha != s.sha)


def n_changed(s: SItem, n: NItem) -> bool:
    return n.kind != s.kind or (n.kind == "file" and (n.size, n.mtime_ns) != (s.size, s.mtime_ns))


def decide(p: dict[str, PItem], n: dict[str, NItem], s: dict[str, SItem]) -> Plan:
    """Het plan van een ronde, alleen uit de drie lijsten (zonder iets te lezen of te schrijven).

    Een map die aan één kant weg is: als niets eronder aan de andere kant veranderde, gaat de map
    als geheel weg (één keer naar de prullenbak of naar .verwijderd); anders komt hij terug, en
    gaat alleen wat ongewijzigd was weg."""
    plan = Plan()
    done: list[str] = []  # mappen die als geheel weg gaan: alles eronder is daarmee geregeld

    def covered(path: str) -> bool:
        return any(_under(path, d) for d in done)

    for path in sorted(set(p) | set(n) | set(s)):
        if covered(path):
            continue
        pi, ni, si = p.get(path), n.get(path), s.get(path)
        if pi and ni and pi.kind != ni.kind:
            plan.odd.append(path)
            done.append(path)
            continue
        kind = (pi or ni or si).kind  # type: ignore[union-attr]
        if kind == "dir" or (si and si.kind == "dir" and not (pi or ni)):
            if pi and ni:
                if not si:
                    plan.record.append(path)
            elif pi and not ni:
                if si and not _changed_below(path, p, s, side="p"):
                    plan.trash_p.append(path)
                    done.append(path)
                else:
                    plan.mkdir_nas.append(path)
            elif ni and not pi:
                if si and not _changed_below(path, n, s, side="n"):
                    plan.trash_nas.append(path)
                    done.append(path)
                else:
                    plan.mkdir_p.append(path)
            else:
                plan.forget.append(path)
            continue
        # Een bestand
        if pi and ni:
            if not si:
                plan.compare.append(path)
            else:
                pc, nc = p_changed(si, pi), n_changed(si, ni)
                if pc and nc:
                    plan.conflict.append(path)
                elif pc:
                    plan.push.append(path)
                elif nc:
                    plan.pull.append(path)
        elif pi:
            if si and not p_changed(si, pi):
                plan.trash_p.append(path)
            else:
                plan.push.append(path)
        elif ni:
            if si and not n_changed(si, ni):
                plan.trash_nas.append(path)
            else:
                plan.pull.append(path)
        else:
            plan.forget.append(path)
    return plan


def _changed_below(top: str, items: dict, s: dict[str, SItem], *, side: str) -> bool:
    """Is er onder `top` (de map zelf meegeteld) aan deze kant iets nieuw of gewijzigd sinds S?"""
    check = p_changed if side == "p" else n_changed
    for path, item in items.items():
        if not _under(path, top):
            continue
        si = s.get(path)
        if si is None or check(si, item):
            return True
    return False


# ---------------------------------------------------------------------------------------------
# De twee kanten lezen


async def platform_side(
    session: AsyncSession,
    owner_id: uuid.UUID,
    root_id: uuid.UUID,
    skip: frozenset[uuid.UUID] = frozenset(),
) -> dict[str, PItem]:
    """De levende bestanden en mappen onder root_id (van owner_id), per pad zoals op de NAS.
    skip: mappen die niet meedoen, met alles eronder (de bibliotheken, bij de gewone sync)."""
    rows = (
        await session.execute(
            select(
                Node.id,
                Node.parent_id,
                Node.name,
                Node.kind,
                Node.blob_id,
                Node.size,
                Node.modified_at,
            ).where(Node.owner_id == owner_id, Node.kind.in_(("file", "dir")), Node.dead == 0)
        )
    ).all()
    children: dict[uuid.UUID | None, list[Any]] = {}
    for r in rows:
        children.setdefault(r.parent_id, []).append(r)
    out: dict[str, PItem] = {}
    stack: list[tuple[uuid.UUID, str]] = [(root_id, "")]
    while stack:
        parent, prefix = stack.pop()
        for r in sorted(children.get(parent, []), key=lambda r: r.name):
            name = to_nas(r.name)
            if not prefix and name == TRASH:
                continue
            path = _join(prefix, name)
            if path in out or r.id in skip:  # twee namen die op de NAS gelijk zouden zijn: de
                continue  # eerste wint
            out[path] = PItem(r.kind, r.id, r.blob_id, r.size, r.modified_at)
            if r.kind == "dir":
                stack.append((r.id, path))
    return out


def nas_side(base: Path) -> dict[str, NItem]:
    """Wat er op de NAS onder base staat, zonder symlinks te volgen (in een thread)."""
    out: dict[str, NItem] = {}

    def walk(folder: Path, prefix: str) -> None:
        with os.scandir(folder) as it:
            for e in it:
                name = e.name
                if name in SKIP or name.startswith(TMP_PREFIX) or (not prefix and name == TRASH):
                    continue
                path = _join(prefix, name)
                st = e.stat(follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    out[path] = NItem("dir")
                    walk(Path(e.path), path)
                elif stat.S_ISREG(st.st_mode):
                    out[path] = NItem("file", st.st_size, st.st_mtime_ns)

    walk(base, "")
    return out


@dataclass(frozen=True)
class Scope:
    """Wat een ronde synct: de hoofdmap van een gebruiker (nas_entry, twee kopieën) of een
    bibliotheek met een NAS-map (nas_map_entry, één kopie: mode "map")."""

    model: Any  # NasEntry of NasMapEntry
    key: str  # user_id of library_id
    id: uuid.UUID
    root_id: uuid.UUID
    owner_id: uuid.UUID
    mode: str = "copy"  # copy of map

    @property
    def column(self) -> Any:
        return getattr(self.model, self.key)


async def state_of(session: AsyncSession, scope: Scope) -> dict[str, SItem]:
    rows = await session.scalars(select(scope.model).where(scope.column == scope.id))
    return {r.path: SItem(r.kind, r.sha256, r.size, r.mtime_ns, r.node_id) for r in rows}


# ---------------------------------------------------------------------------------------------
# Op de NAS (allemaal in een thread)


def _sha_of(path: Path) -> tuple[str, int, os.stat_result] | None:
    """sha256 en grootte van een bestand op de NAS, of None als het intussen veranderde."""
    import hashlib

    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            return None
        digest = hashlib.sha256()
        size = 0
        while chunk := os.read(fd, CHUNK):
            digest.update(chunk)
            size += len(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        return None
    return digest.hexdigest(), size, after


def _stage(path: Path, tmp_dir: Path) -> tuple[Path, str, int, os.stat_result] | None:
    """Kopieert een bestand van de NAS naar de werkmap van de BlobStore en telt de sha. None:
    het bestand veranderde tijdens het lezen (of is geen gewoon bestand)."""
    import hashlib
    import tempfile

    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            return None
        tmp_dir.mkdir(parents=True, exist_ok=True)
        out, name = tempfile.mkstemp(dir=tmp_dir, prefix="nas-")
        digest = hashlib.sha256()
        size = 0
        try:
            while chunk := os.read(fd, CHUNK):
                digest.update(chunk)
                view = memoryview(chunk)
                while view:
                    view = view[os.write(out, view) :]
                size += len(chunk)
        finally:
            os.close(out)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        os.unlink(name)
        return None
    return Path(name), digest.hexdigest(), size, after


def _link(path: Path, tmp_dir: Path) -> tuple[Path, str, int, os.stat_result] | None:
    """NAS-map: telt de sha van een bestand op de NAS zonder het te kopiëren, en zet in de
    werkmap van de BlobStore een symlink ernaar. Die gaat met adopt() als blob op zijn plek: de
    inhoud staat dan maar één keer, op de NAS. None: het veranderde tijdens het lezen."""
    found = _sha_of(path)
    if found is None:
        return None
    sha, size, st = found
    tmp_dir.mkdir(parents=True, exist_ok=True)
    link = tmp_dir / f"nas-{uuid.uuid4().hex}"
    os.symlink(path.absolute(), link)
    return link, sha, size, st


def _write(source: Path, target: Path, mtime: datetime | None) -> os.stat_result:
    """Zet de inhoud van source als target op de NAS: eerst een tijdelijke naam, dan hernoemen."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f"{TMP_PREFIX}{uuid.uuid4().hex}"
    try:
        shutil.copyfile(source, tmp)
        if mtime is not None:
            ns = int(mtime.timestamp() * 1e9)
            os.utime(tmp, ns=(ns, ns))
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return os.stat(target, follow_symlinks=False)


def _aside(base: Path, path: str, today: date) -> Path:
    """Een bestand of map op de NAS naar .verwijderd/<datum>/<pad>."""
    source = base / path
    target = base / TRASH / today.isoformat() / path
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while target.exists() or target.is_symlink():
        n += 1
        target = target.with_name(f"{Path(path).name} ({n})")
    os.rename(source, target)
    return target


def _purge(base: Path, today: date) -> int:
    """Wat langer dan KEEP_DAYS in .verwijderd staat, definitief weg."""
    trash = base / TRASH
    if not trash.is_dir():
        return 0
    gone = 0
    for e in os.scandir(trash):
        try:
            day = date.fromisoformat(e.name)
        except ValueError:
            continue
        if (today - day).days > KEEP_DAYS and e.is_dir(follow_symlinks=False):
            shutil.rmtree(e.path, ignore_errors=True)
            gone += 1
    return gone


def conflict_name(name: str, now: datetime) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    label = f" (conflict NAS {now:%Y-%m-%d %H%M})"
    return f"{stem}{label}.{ext}" if ext else f"{stem}{label}"


# ---------------------------------------------------------------------------------------------
# Een ronde voor één gebruiker


class Held(Exception):
    """De ronde stopt zonder iets te doen; de reden komt in nas_user.held."""


@dataclass
class Round:
    session: AsyncSession
    blobs: BlobStore
    user: User  # de eigenaar: van de hoofdmap, of van de bibliotheek
    scope: Scope
    base: Path
    p: dict[str, PItem]
    n: dict[str, NItem]
    s: dict[str, SItem]
    now: datetime
    stats: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)
    dirty: set[str] = field(default_factory=set)
    gone: set[str] = field(default_factory=set)
    # NAS-map: inhoud die in deze ronde op de NAS opzij ging (sha → (oud pad, nieuw pad))
    moved: dict[str, tuple[Path, Path]] = field(default_factory=dict)
    # NAS-map: de sha's van wat in deze ronde veranderde of wegging (nakijken in relink)
    touched: set[str] = field(default_factory=set)

    # --- S bijhouden

    def keep(self, path: str, item: SItem) -> None:
        old = self.s.get(path)
        if old is not None and old.sha and old.sha != item.sha:
            self.touched.add(old.sha)
        self.s[path] = item
        self.dirty.add(path)
        self.gone.discard(path)

    def drop(self, top: str) -> None:
        for path in [p for p in self.s if _under(p, top)]:
            if self.s[path].sha:
                self.touched.add(self.s[path].sha)  # type: ignore[arg-type]
            del self.s[path]
            self.gone.add(path)
            self.dirty.discard(path)

    async def save(self) -> None:
        model, column = self.scope.model, self.scope.column
        paths = list(self.gone | self.dirty)
        for i in range(0, len(paths), 500):
            await self.session.execute(
                delete(model).where(column == self.scope.id, model.path.in_(paths[i : i + 500]))
            )
        for path in self.dirty:
            e = self.s[path]
            self.session.add(
                model(
                    **{self.scope.key: self.scope.id},
                    path=path,
                    kind=e.kind,
                    sha256=e.sha,
                    size=e.size,
                    mtime_ns=e.mtime_ns,
                    node_id=e.node_id,
                )
            )
        await self.session.commit()
        self.dirty.clear()
        self.gone.clear()

    def fail(self, path: str, exc: BaseException | str) -> None:
        self.stats["fouten"] += 1
        if len(self.errors) < 20:
            self.errors.append(f"{path}: {exc}")
        log.warning("nas-sync %s: %s: %s", self.scope.id, path, exc)

    # --- het platform

    async def folder(self, path: str) -> Node:
        """De map op dit pad in het platform; ontbrekende mappen worden gemaakt."""
        from app.routers.files import notify, sibling

        if not path:
            return await self.session.get(Node, self.scope.root_id)  # type: ignore[return-value]
        item = self.p.get(path)
        if item is not None and item.kind == "dir":
            node = await self.session.get(Node, item.node_id)
            if node is not None:
                return node
        parent = await self.folder(_parent(path))
        name = from_nas(path.rpartition("/")[2])
        existing = await sibling(self.session, parent.id, name)
        if existing is not None:
            if existing.kind != "dir":
                raise OSError(errno.ENOTDIR, "er staat een bestand met die naam")
            node = existing
        else:
            node = Node(parent_id=parent.id, owner_id=self.user.id, name=name, kind="dir")
            self.session.add(node)
            await self.session.commit()
            await notify(self.session, node, "node.created")
            self.stats["mappen_platform"] += 1
        self.p[path] = PItem("dir", node.id)
        self.keep(path, SItem("dir", node_id=node.id))
        return node

    async def pull(self, path: str, *, replace: uuid.UUID | None = None) -> None:
        """Een bestand van de NAS in het platform zetten (nieuw, of als nieuwe inhoud van
        replace: de oude inhoud wordt dan een versie)."""
        from app.routers.files import place_file

        nitem = self.n[path]
        if self.now.timestamp() - nitem.mtime_ns / 1e9 < MIN_AGE_S:
            self.stats["wacht"] += 1
            return
        if self.scope.mode == "map":
            staged = await anyio.to_thread.run_sync(_link, self.base / path, self.blobs.tmp)
        else:
            staged = await anyio.to_thread.run_sync(_stage, self.base / path, self.blobs.tmp)
        if staged is None:
            self.stats["wacht"] += 1
            return
        tmp, sha, size, st = staged
        try:
            parent = await self.folder(_parent(path))
            name = from_nas(path.rpartition("/")[2])
            mtime = datetime.fromtimestamp(st.st_mtime_ns / 1e9, UTC)
            if replace is not None:
                node = await self.session.get(Node, replace)
                if node is None:
                    raise OSError(errno.ENOENT, "het bestand in het platform is weg")
                node = await place_file(
                    self.session,
                    self.blobs,
                    self.user,
                    parent,
                    node.name,
                    "replace",
                    sha,
                    size,
                    tmp,
                    actor=self.user,
                    only=node.id,
                    # Een NAS-map heeft geen versies: de oude inhoud staat niet meer op de NAS
                    squash=node.blob_id if self.scope.mode == "map" else None,
                    client_mtime=mtime,
                )
            else:
                node = await place_file(
                    self.session,
                    self.blobs,
                    self.user,
                    parent,
                    name,
                    "fail",
                    sha,
                    size,
                    tmp,
                    actor=self.user,
                    client_mtime=mtime,
                )
        except BaseException:
            await anyio.Path(tmp).unlink(missing_ok=True)
            raise
        self.p[path] = PItem("file", node.id, sha, size, node.modified_at)
        self.keep(path, SItem("file", sha, size, st.st_mtime_ns, node.id))
        self.stats["naar_platform"] += 1

    async def trash(self, path: str) -> None:
        """Weg op de NAS: in het platform naar de prullenbak (een map als geheel)."""
        from app.routers.files import notify, shared_below

        node = await self.session.get(Node, self.p[path].node_id)
        if node is not None and node.deleted_at is None and node.parent_id is not None:
            node.deleted_at = datetime.now(UTC)
            await self.session.commit()
            await notify(
                self.session, node, "node.deleted", below=await shared_below(self.session, node)
            )
        self.drop(path)
        self.stats["prullenbak"] += 1

    async def move_node(self, node_id: uuid.UUID, path: str) -> bool:
        """Hernoemd of verplaatst op de NAS: dezelfde node in het platform verplaatsen."""
        from app.routers.files import notify, sibling

        node = await self.session.get(Node, node_id)
        if node is None or node.deleted_at is not None:
            return False
        parent = await self.folder(_parent(path))
        name = from_nas(path.rpartition("/")[2])
        if await sibling(self.session, parent.id, name) is not None:
            return False
        old_parent = node.parent_id
        node.name, node.parent_id = name, parent.id
        await self.session.commit()
        await notify(self.session, node, "node.changed", old_parent)
        return True

    # --- de NAS

    async def push(self, path: str) -> None:
        item = self.p[path]
        source = self.blobs.path(item.sha or "")
        st = await anyio.to_thread.run_sync(_write, source, self.base / path, item.mtime)
        self.n[path] = NItem("file", st.st_size, st.st_mtime_ns)
        self.keep(path, SItem("file", item.sha, item.size, st.st_mtime_ns, item.node_id))
        self.stats["naar_nas"] += 1

    async def mkdir_nas(self, path: str) -> None:
        await anyio.to_thread.run_sync(
            lambda: (self.base / path).mkdir(parents=True, exist_ok=True)
        )
        self.n[path] = NItem("dir")
        self.keep(path, SItem("dir", node_id=self.p[path].node_id))
        self.stats["mappen_nas"] += 1

    async def aside(self, path: str) -> None:
        moved = await anyio.to_thread.run_sync(_aside, self.base, path, self.now.date())
        if self.scope.mode == "map":
            # De blobs die naar iets in deze map wezen, wijzen nu naar .verwijderd (zo kan het
            # nog uit de prullenbak van het platform terug, tot beide het na 30 dagen wissen)
            for p, e in self.s.items():
                if e.kind == "file" and e.sha and _under(p, path):
                    rest = p[len(path) :].lstrip("/")
                    self.moved[e.sha] = (self.base / p, moved / rest if rest else moved)
        self.drop(path)
        self.stats["naar_verwijderd"] += 1

    async def rename_nas(self, old: str, new: str) -> None:
        def go() -> os.stat_result:
            target = self.base / new
            target.parent.mkdir(parents=True, exist_ok=True)
            os.rename(self.base / old, target)
            return os.stat(target, follow_symlinks=False)

        st = await anyio.to_thread.run_sync(go)
        item = self.p[new]
        self.drop(old)
        self.n.pop(old, None)
        self.n[new] = NItem("file", st.st_size, st.st_mtime_ns)
        self.keep(new, SItem("file", item.sha, item.size, st.st_mtime_ns, item.node_id))
        self.stats["verplaatst_nas"] += 1


async def run_user(
    session: AsyncSession,
    blobs: BlobStore,
    nas_dir: Path,
    nu: NasUser,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Eén ronde voor één gebruiker. Held: niets gedaan (reden in nu.held, door de aanroeper
    bewaard). De bibliotheken in zijn boom doen niet mee: dat is media, geen gewone bestanden
    (een bibliotheek kan wel zelf een NAS-map hebben, run_map)."""
    user = await session.get(User, nu.user_id)
    if user is None or user.root_id is None:
        raise Held("de gebruiker heeft geen hoofdmap")
    scope = Scope(NasEntry, "user_id", user.id, user.root_id, user.id)
    skip = frozenset(await session.scalars(select(MediaLibrary.root_id)))
    return await _run(session, blobs, nas_dir / nu.folder, user, scope, nu.confirm, now, skip)


async def run_map(
    session: AsyncSession,
    blobs: BlobStore,
    nas_dir: Path,
    nm: NasMap,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Eén ronde voor een bibliotheek met een NAS-map (één kopie, zie relink)."""
    lib = await session.get(MediaLibrary, nm.library_id)
    user = await session.get(User, lib.owner_id) if lib else None
    if lib is None or user is None:
        raise Held("de bibliotheek is weg")
    scope = Scope(NasMapEntry, "library_id", lib.id, lib.root_id, lib.owner_id, mode="map")
    # Andere bibliotheken die in deze zitten, doen hier niet mee
    skip = frozenset(
        await session.scalars(select(MediaLibrary.root_id).where(MediaLibrary.id != lib.id))
    )
    return await _run(session, blobs, nas_dir / nm.folder, user, scope, nm.confirm, now, skip)


async def _run(
    session: AsyncSession,
    blobs: BlobStore,
    base: Path,
    user: User,
    scope: Scope,
    confirm: bool,
    now: datetime | None,
    skip: frozenset[uuid.UUID],
) -> dict[str, int]:
    now = now or datetime.now(UTC)
    s = await state_of(session, scope)
    if not await anyio.to_thread.run_sync(base.is_dir):
        if s and not confirm:
            raise Held("de map op de NAS is weg (is de share gemount?)")
        await anyio.to_thread.run_sync(lambda: base.mkdir(parents=True, exist_ok=True))
    if s and not confirm:
        # Een lege map waar al bestanden gesynct werden: een share die niet gemount is
        empty = not await anyio.to_thread.run_sync(lambda: any(os.scandir(base)))
        if empty and any(e.kind == "file" for e in s.values()):
            raise Held("de map op de NAS is leeg (is de share gemount?)")
    p = await platform_side(session, scope.owner_id, scope.root_id, skip)
    n = await anyio.to_thread.run_sync(nas_side, base)
    await session.commit()  # de leestransactie dicht
    plan = decide(p, n, s)
    gone = plan.deletions(s)
    files = sum(1 for e in s.values() if e.kind == "file")
    if gone > max(HOLD_MIN, files * HOLD_SHARE) and not confirm:
        raise Held(f"{gone} van {files} bestanden zouden verdwijnen")
    need = sum(p[x].size for x in plan.push if p[x].kind == "file")
    if need:
        free = await anyio.to_thread.run_sync(lambda: shutil.disk_usage(base).free)
        if need > free * FREE_SHARE:
            raise Held(f"te weinig plaats op de NAS: {need} bytes nodig, {free} vrij")
    r = Round(session, blobs, user, scope, base, p, n, s, now)
    await _apply(r, plan)
    await r.save()
    if scope.mode == "map":
        await relink(r)
    r.stats["weg_uit_verwijderd"] += await anyio.to_thread.run_sync(_purge, base, now.date())
    out = {k: v for k, v in r.stats.items() if v}
    out["bestanden"] = sum(1 for e in r.s.values() if e.kind == "file")
    if r.errors:
        out["laatste_fouten"] = r.errors  # type: ignore[assignment]
    return out


async def _apply(r: Round, plan: Plan) -> None:
    s_before = dict(r.s)

    async def guarded(path: str, coro) -> None:
        try:
            await coro
        except Held:
            raise
        except Exception as exc:  # noqa: BLE001 - één pad mag de rest niet tegenhouden
            with contextlib.suppress(Exception):
                await r.session.rollback()
            r.fail(path, exc)

    for path in plan.odd:
        r.fail(path, "aan de ene kant een map, aan de andere een bestand")

    # 1. Mappen eerst (van boven naar onder)
    for path in plan.mkdir_nas:
        await guarded(path, r.mkdir_nas(path))
    for path in plan.mkdir_p:
        await guarded(path, r.folder(path))
    for path in plan.record:
        pi, ni = r.p[path], r.n[path]
        r.keep(path, SItem(pi.kind, pi.sha, ni.size, ni.mtime_ns, pi.node_id))

    # 2. Verplaatst op het platform: een nieuw pad met dezelfde inhoud als iets dat op de NAS
    #    weg zou gaan → op de NAS hernoemen in plaats van kopiëren en wegzetten
    leaving: dict[str, list[str]] = {}
    for top in plan.trash_nas:
        for path, e in s_before.items():
            if e.kind == "file" and e.sha and _under(path, top) and path in r.n:
                leaving.setdefault(e.sha, []).append(path)
    pushes = []
    for path in plan.push:
        sha = r.p[path].sha
        if path not in s_before and sha in leaving and leaving[sha] and path not in r.n:
            old = leaving[sha].pop()
            await guarded(path, r.rename_nas(old, path))
        else:
            pushes.append(path)

    # 3. Verplaatst op de NAS: een nieuw bestand op de NAS met dezelfde inhoud als een node die
    #    naar de prullenbak zou gaan → die node verplaatsen
    trashing: dict[int, list[str]] = {}
    for top in plan.trash_p:
        for path, e in s_before.items():
            if e.kind == "file" and e.sha and e.node_id and _under(path, top):
                trashing.setdefault(e.size, []).append(path)
    pulls = []
    for path in plan.pull:
        ni = r.n[path]
        if path in s_before or ni.size not in trashing or path in r.p:
            pulls.append(path)
            continue
        found = await anyio.to_thread.run_sync(_sha_of, r.base / path)
        match = next(
            (old for old in trashing[ni.size] if found and s_before[old].sha == found[0]), None
        )
        if found and match:
            e = s_before[match]

            async def moved(old=match, new=path, e=e, st=found[2]) -> None:
                if await r.move_node(e.node_id, new):
                    trashing[e.size].remove(old)
                    r.drop(old)
                    r.p.pop(old, None)
                    r.p[new] = PItem("file", e.node_id, e.sha, e.size)
                    r.keep(new, SItem("file", e.sha, e.size, st.st_mtime_ns, e.node_id))
                    r.stats["verplaatst_platform"] += 1
                else:
                    await r.pull(new)

            await guarded(path, moved())
        else:
            pulls.append(path)

    # 4. Inhoud
    for path in pushes:
        await guarded(path, r.push(path))
    for path in pulls:
        si = r.s.get(path)
        replace = r.p[path].node_id if path in r.p and si is not None else None
        await guarded(path, r.pull(path, replace=replace))
    for path in plan.compare:

        async def compare(path=path) -> None:
            found = await anyio.to_thread.run_sync(_sha_of, r.base / path)
            pi = r.p[path]
            if found and found[0] == pi.sha:
                r.keep(path, SItem("file", pi.sha, pi.size, found[2].st_mtime_ns, pi.node_id))
                r.stats["gelijk"] += 1
            elif found:
                await conflict(path)

        await guarded(path, compare())

    async def conflict(path: str) -> None:
        name = conflict_name(path.rpartition("/")[2], r.now)
        new = _join(_parent(path), name)
        await anyio.to_thread.run_sync(os.rename, r.base / path, r.base / new)
        r.n[new] = r.n.pop(path)
        r.n[new].mtime_ns = 0  # meteen binnenhalen, niet op MIN_AGE_S wachten
        await r.pull(new)
        await r.push(path)
        r.stats["conflicten"] += 1

    for path in plan.conflict:
        await guarded(path, conflict(path))

    # 5. Weg (wat niet verplaatst bleek)
    for path in plan.trash_p:
        if path in r.p and any(_under(q, path) for q in s_before):
            if r.p[path].kind == "file" and path not in r.s:
                continue  # intussen verplaatst
            await guarded(path, r.trash(path))
    for path in plan.trash_nas:
        if path in r.n and await anyio.to_thread.run_sync((r.base / path).exists):
            await guarded(path, r.aside(path))
    for path in plan.forget:
        r.drop(path)


# ---------------------------------------------------------------------------------------------
# NAS-map: één kopie (de blob is een symlink naar het bestand op de NAS)


def _relink(blob: Path, target: Path) -> None:
    """Zet blob als symlink naar target (eerst een tijdelijke naam ernaast, dan hernoemen)."""
    blob.parent.mkdir(parents=True, exist_ok=True)
    tmp = blob.parent / f".{blob.name}.nas-{uuid.uuid4().hex}"
    os.symlink(target, tmp)
    try:
        os.replace(tmp, blob)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _look(blob: Path) -> tuple[str, Path | None]:
    """("link", doel), ("file", None) of ("none", None)."""
    try:
        st = os.lstat(blob)
    except FileNotFoundError:
        return "none", None
    if stat.S_ISLNK(st.st_mode):
        return "link", Path(os.readlink(blob))
    return ("file", None) if stat.S_ISREG(st.st_mode) else ("none", None)


async def relink(r: Round) -> None:
    """Na een ronde van een NAS-map: elke blob van deze map wijst naar een bestand op de NAS dat
    die inhoud heeft.

    - een symlink naar een pad dat weg is of veranderde (hernoemd, verplaatst, opzij in
      .verwijderd, overschreven): naar een pad met die inhoud, als er een is;
    - een blob die er niet is (maar wel gebruikt wordt): de symlink opnieuw;
    - een gewone blob (nieuw in het platform, en nu ook op de NAS): wordt een symlink, als
      alleen bestanden in deze map hem gebruiken (geen versies, niets elders) en het bestand op
      de NAS echt die inhoud heeft. Pas dan staat de inhoud maar één keer.
    """
    holders: dict[str, list[Path]] = {}
    for path, e in r.s.items():
        ni = r.n.get(path)
        if e.kind != "file" or not e.sha or ni is None or ni.kind != "file":
            continue
        if (ni.size, ni.mtime_ns) == (e.size, e.mtime_ns):
            holders.setdefault(e.sha, []).append(r.base / path)
    shas = sorted(set(holders) | r.touched | set(r.moved))
    if not shas:
        return
    mine = {pi.node_id for pi in r.p.values() if pi.kind == "file"}
    users: dict[str, set[uuid.UUID]] = {}
    versioned: set[str] = set()
    for i in range(0, len(shas), 500):
        part = shas[i : i + 500]
        for sha, node_id in await r.session.execute(
            select(Node.blob_id, Node.id).where(Node.blob_id.in_(part))
        ):
            users.setdefault(sha, set()).add(node_id)
        versioned.update(
            await r.session.scalars(select(Version.blob_id).where(Version.blob_id.in_(part)))
        )
        known = set(await r.session.scalars(select(Blob.sha256).where(Blob.sha256.in_(part))))
        for sha in part:
            if sha not in known:
                users.pop(sha, None)
    await r.session.commit()
    base = r.base.absolute()
    for sha in shas:
        if sha not in users:
            continue  # niemand gebruikt de inhoud nog: het opruimen haalt de blob weg
        blob = r.blobs.path(sha)
        found = holders.get(sha, [])
        if not found and sha in r.moved:
            found = [r.moved[sha][1]]
        want = found[0].absolute() if found else None
        checked = None
        what, target = await anyio.to_thread.run_sync(_look, blob)
        if what == "link":
            if target is None or not _under(str(target), str(base)):
                continue  # niet van deze map
            if target in (f.absolute() for f in found):
                continue
            if want is None:
                r.stats["zonder_inhoud"] += 1
                continue
            key = "blob_verlegd"
        elif what == "none":
            if want is None:
                continue
            key = "blob_verlegd"
        elif want is not None and users[sha] <= mine and sha not in versioned:
            # Nog twee kopieën: de NAS-kopie eerst nakijken (buiten het slot: dat duurt), dan
            # pas de blob weg
            checked = await anyio.to_thread.run_sync(_sha_of, want)
            if checked is None or checked[0] != sha:
                continue
            key = "een_kopie"
        else:
            continue
        async with r.blobs.lock:
            # Intussen niets veranderd aan de blob, en (bij een_kopie) niet aan de NAS-kopie?
            if await anyio.to_thread.run_sync(_look, blob) != (what, target):
                continue
            if checked is not None:
                st = await anyio.to_thread.run_sync(os.stat, want)
                if (st.st_size, st.st_mtime_ns) != (checked[2].st_size, checked[2].st_mtime_ns):
                    continue
            await anyio.to_thread.run_sync(_relink, blob, want)
            r.stats[key] += 1


# ---------------------------------------------------------------------------------------------
# De lus


async def conf(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY)
    value = dict(row.value) if row else {}
    return {
        "enabled": bool(value.get("enabled", False)),
        "every_min": int(value.get("every_min", EVERY_MIN)),
    }


async def run_all(settings: Settings, session: AsyncSession) -> int:
    """Een ronde voor elke gebruiker en elke NAS-map die aan staat; geeft hoeveel lukten."""
    assert settings.nas_dir is not None
    blobs = BlobStore(settings.blob_dir)
    users = (await session.scalars(select(NasUser).where(NasUser.enabled.is_(True)))).all()
    maps = (await session.scalars(select(NasMap).where(NasMap.enabled.is_(True)))).all()
    jobs: list[tuple[Any, Any, Any]] = [(NasUser, nu.user_id, run_user) for nu in users]
    jobs += [(NasMap, nm.library_id, run_map) for nm in maps]
    done = 0
    for model, key, fn in jobs:
        started = datetime.now(UTC)
        row = await session.get(model, key)
        if row is None:
            continue
        try:
            stats = await fn(session, blobs, settings.nas_dir, row)
            row.held, row.last_error, row.last_ok_at, row.stats = None, None, started, stats
            done += 1
        except Held as exc:
            await session.rollback()
            row = await session.get(model, key)
            row.held = str(exc)
        except Exception as exc:  # noqa: BLE001 - de volgende gaat gewoon door
            log.exception("nas-sync %s", key)
            await session.rollback()
            row = await session.get(model, key)
            row.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        row.last_run_at = started
        row.confirm = False
        await session.commit()
    return done


def kick() -> None:
    """Nu een ronde (op deze node; heeft een andere node het slot, dan daar bij de volgende)."""
    if _wake is not None:
        _wake.set()


async def loop(settings: Settings) -> None:
    global _wake
    _wake = asyncio.Event()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    log.info("nas-sync: NAS in %s", settings.nas_dir)
    try:
        while True:
            _wake.clear()
            every = EVERY_MIN
            try:
                async with maker() as session:
                    c = await conf(session)
                    every = max(1, c["every_min"])
                    if c["enabled"]:
                        async with singleton.once(settings, "nas-sync") as mine:
                            if mine:
                                await run_all(settings, session)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
                log.exception("nas-sync: ronde mislukt")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(_wake.wait(), every * 60)
    finally:
        _wake = None


def default_folder(user: User) -> str:
    """De standaardnaam van de map op de NAS: het deel van het e-mailadres voor de @."""
    local = (user.email or str(user.id)).split("@")[0]
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in local) or str(user.id)


def check_path(name: str) -> str:
    """Een geldige map voor een NAS-map onder PLATFORM_NAS_DIR: een of meer stukken met /
    ertussen (bijv. media/films), elk zoals check_folder."""
    parts = [check_folder(x) for x in name.strip().strip("/").split("/")]
    return "/".join(parts)


def overlaps(a: str, b: str) -> bool:
    """Of twee mappen onder PLATFORM_NAS_DIR in elkaar zitten (of dezelfde zijn)."""
    return _under(a, b) or _under(b, a)


def check_folder(name: str) -> str:
    """Een geldige mapnaam onder PLATFORM_NAS_DIR: één stuk, geen . of .., geen /."""
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(name)
    return name
