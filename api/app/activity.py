"""Activiteit (BACKLOG punt 32): wie wat toevoegde, wijzigde, verplaatste, weggooide,
terugzette of deelde, de nieuwste eerst, zoals Nextcloud Activiteit.

Eén rij per gebeurtenis in `activity`. De rij onthoudt de naam, de map erboven en het pad van
nummers (mpath) van dat moment: zo blijft de regel leesbaar als het bestand later hernoemd of
definitief weg is, en vind je hem terug onder elke map erboven (een prefix van mpath).

Wie het deed, komt uit `ACTOR`: de aanmelding van het verzoek (CurrentUser of een
app-wachtwoord) zet die. Zonder ACTOR (de mediaimport, een openbare link, Office) blijft de
actor leeg: de web-app toont dan "iemand via een link of het systeem".

Wie wat ziet (GET /api/v1/activity): de eigenaar alles in zijn eigen boom, en wie een map of
bestand gedeeld kreeg, alles daaronder. Definitief verwijderen staat er niet in (de prullenbak
legen is geen nieuws), weggooien wel.

`record_nodes` en `record` schrijven in een eigen sessie met een eigen commit, ná de commit van
het verzoek, en een fout breekt het verzoek nooit (zoals app.securitylog). Wat ouder is dan
`KEEP`, gaat weg (hooguit één keer per uur, bij het schrijven), in stukken van `PURGE_CHUNK`
rijen met elk een eigen commit (BACKLOG punt 56): zo houdt PostgreSQL geen lange lock op een
grote tabel, en een ronde doet er hooguit `PURGE_ROUNDS`; de rest komt het volgende uur.
"""

from __future__ import annotations

import contextvars
import logging
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Activity, Node

log = logging.getLogger("platform.activity")

Action = Literal[
    "created", "updated", "renamed", "moved", "deleted", "restored", "shared", "linked"
]
ACTIONS: tuple[str, ...] = Action.__args__  # type: ignore[attr-defined]
KEEP = timedelta(days=90)
PURGE_EVERY_S = 3600.0
PURGE_CHUNK = 5000
PURGE_ROUNDS = 20
# Zoveel regels per keer hooguit (een bulkactie over duizenden bestanden): de rest telt
# mee in `detail` van de laatste regel ("+N")
MAX_ROWS = 200
_last_purge = 0.0

# Wie het verzoek doet: gezet door de aanmelding (security.logged_in_user, nc.auth)
ACTOR: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar(
    "activity_actor", default=None
)


def action_of(
    node: Node,
    type: str,
    *,
    moved: bool = False,
    media_type: str | None = None,
    action: str | None = None,
) -> str | None:
    """Wat er gebeurde, uit het event van files.notify(); None = niet bewaren."""
    if action is not None:
        return action or None
    if node.kind not in ("file", "dir"):
        return None
    if type == "node.created":
        return "created"
    if type == "node.deleted":
        # Definitief verwijderd (de rij is weg): geen activiteit
        return None if inspect(node).was_deleted else "deleted"
    if type == "node.changed":
        if media_type == "node.version":
            return "updated"
        return "moved" if moved else "renamed"
    return None


async def record_nodes(
    session: AsyncSession,
    nodes: Sequence[Node],
    action: str,
    *,
    detail: str | None = None,
) -> None:
    """Een regel per node (hooguit MAX_ROWS). Roep aan ná de commit van het verzoek."""
    global _last_purge
    if not nodes:
        return
    try:
        actor = ACTOR.get()
        ids = [n.id for n in nodes[:MAX_ROWS]]
        parent = aliased(Node)
        rows = (
            await session.execute(
                select(Node.id, Node.owner_id, Node.name, Node.kind, Node.mpath, parent.name)
                .outerjoin(parent, parent.id == Node.parent_id)
                .where(Node.id.in_(ids))
            )
        ).all()
        rest = len(nodes) - len(ids)
        now = datetime.now(UTC)
        async with AsyncSession(session.bind, expire_on_commit=False) as own:
            for i, (node_id, owner_id, name, kind, mpath, place) in enumerate(rows):
                extra = f"+{rest}" if rest and i == len(rows) - 1 else detail
                own.add(
                    Activity(
                        at=now,
                        owner_id=owner_id,
                        actor_id=actor,
                        node_id=node_id,
                        name=name,
                        kind=kind,
                        action=action,
                        place=place,
                        mpath=mpath or "",
                        detail=extra[:255] if extra else None,
                    )
                )
            await own.commit()
            if time.monotonic() - _last_purge > PURGE_EVERY_S:
                _last_purge = time.monotonic()
                await purge(own, now - KEEP)
    except Exception:  # noqa: BLE001 - de activiteit breekt het verzoek nooit
        log.exception("activiteit: %s niet bewaard", action)


async def purge(session: AsyncSession, before: datetime) -> int:
    """Haalt de regels van voor `before` weg, per PURGE_CHUNK met een eigen commit; geeft
    hoeveel."""
    gone = 0
    for _ in range(PURGE_ROUNDS):
        ids = (
            await session.scalars(
                select(Activity.id).where(Activity.at < before).limit(PURGE_CHUNK)
            )
        ).all()
        if not ids:
            break
        await session.execute(delete(Activity).where(Activity.id.in_(ids)))
        await session.commit()
        gone += len(ids)
        if len(ids) < PURGE_CHUNK:
            break
    return gone


async def from_notify(
    session: AsyncSession,
    nodes: Sequence[Node],
    type: str,
    *,
    moved: set[uuid.UUID] | None = None,
    media_type: str | None = None,
    action: str | None = None,
    detail: str | None = None,
) -> None:
    """De haak in files.notify() en notify_many(): per soort handeling één keer schrijven."""
    moved = moved or set()
    groups: dict[str, list[Node]] = {}
    for node in nodes:
        what = action_of(node, type, moved=node.id in moved, media_type=media_type, action=action)
        if what is not None:
            groups.setdefault(what, []).append(node)
    for what, group in groups.items():
        await record_nodes(session, group, what, detail=detail)
