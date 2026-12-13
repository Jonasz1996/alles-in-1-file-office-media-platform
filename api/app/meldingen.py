"""Meldingscentrum (plugin `meldingen`, docs/meldingen.md): het centrale meldingsysteem van 8/12.

Jonas: "1 centraal meldingsysteem in media dat ik direct kan zien of er nergens brandjes zijn".
Afspraken voor alle projecten (transport: ntfy op het Mailrelay-cluster (NTFY_URL), een
kanaal = topic per applicatie):

- ClusterForge meldt alle infra (dienst up/down, schijf, back-ups, certificaten, updates,
  DB-replica's) op het kanaal van de app; een app meldt alleen eigen functionele zaken.
- Problemen in plaats van een berichtenstroom: elke melding heeft een vaste probleem-ID (de
  `sequence_id` van ntfy 2.16+, X-Sequence-ID); een "Opgelost"-bericht met dezelfde ID sluit hem
  (tag `opgelost`/`resolved`, of een ntfy-"delete" van die ID). Herhalingen tellen op.
- Prioriteiten: 5 = dienst plat/dataverlies, 4 = degraded/back-up mislukt, 3 = waarschuwing,
  2 = info, 1 = gelukt/ruis. 1-2 is geen probleem: meteen dicht, wel in de lijst.

Zonder sequence_id valt de probleem-ID terug op een tag `id:<x>`, anders op de titel (zonder
"Opgelost: " ervoor). Ophalen: `poll=1&since=<laatste id>` per kanaal, elke POLL_S seconden op de
achtergrond (elke node mag: de unieke sleutels houden dubbels weg) en meteen bij "Vernieuwen".
Media blijft zonder ntfy gewoon werken: geen server bereikbaar = het statusbord zegt het.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events
from app.config import Settings
from app.db import get_engine
from app.models import (
    MeldingBericht,
    MeldingGelezen,
    MeldingLezer,
    MeldingProbleem,
    Setting,
    User,
)

log = logging.getLogger("platform.meldingen")

PLUGIN = "meldingen"
# Geen standaardadres (publieke release, 13/12): plugin-optie of NTFY_URL, anders uit
DEFAULT_URL = ""
DEFAULT_KANALEN = "media=Media, clusterforge=ClusterForge"
POLL_S = 60.0
TIMEOUT = 10.0
STATE_KEY = "meldingen_poll"  # setting: {kanaal: {"ok": bool, "at": iso, "error": code}}
KEEP_BERICHTEN = 50  # per probleem
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RESOLVED_TAGS = {"opgelost", "resolved", "white_check_mark", "heavy_check_mark"}
RESOLVED_TITLE = re.compile(r"^\s*(opgelost|resolved|weer ok|ok)\s*[:\-–]\s*", re.I)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Kanaal:
    topic: str
    name: str


@dataclass(frozen=True)
class Config:
    url: str
    token: str
    kanalen: tuple[Kanaal, ...]
    iedereen: bool

    @property
    def on(self) -> bool:
        return bool(self.url and self.kanalen)


def parse_kanalen(text: str) -> tuple[Kanaal, ...]:
    """'media=Media, clusterforge=ClusterForge, vaultx' → kanalen (ongeldige topics vallen weg)."""
    out: list[Kanaal] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\n]", text or ""):
        topic, _, name = part.partition("=")
        topic = topic.strip()
        if not TOPIC.match(topic) or topic in seen:
            continue
        seen.add(topic)
        out.append(Kanaal(topic, name.strip()[:60] or topic))
    return tuple(out[:30])


def config(state: dict[str, dict[str, Any]]) -> Config:
    """Plugin-instellingen gaan voor; leeg = de omgeving (ClusterForge zet NTFY_URL en een
    leestoken NTFY_READ_TOKEN), anders het VIP van het Mailrelay-cluster."""
    from app import plugins

    opts = plugins.options_of(state, PLUGIN)

    def pick(key: str, env: str, default: str = "") -> str:
        return str(opts.get(key) or "").strip() or os.environ.get(env, "").strip() or default

    return Config(
        url=pick("url", "NTFY_URL", DEFAULT_URL).rstrip("/"),
        token=pick("token", "NTFY_READ_TOKEN"),
        kanalen=parse_kanalen(pick("kanalen", "NTFY_KANALEN", DEFAULT_KANALEN)),
        iedereen=bool(opts.get("iedereen")),
    )


def current() -> Config:
    from app import plugins

    return config(plugins.current())


# --- een ntfy-bericht lezen ---------------------------------------------------------------------


@dataclass(frozen=True)
class Incoming:
    ntfy_id: str
    sleutel: str
    at: datetime
    title: str
    message: str
    priority: int
    tags: list[str]
    click: str | None
    opgelost: bool
    delete: bool = False


def _aware(at: datetime) -> datetime:
    """SQLite geeft een tijd zonder zone terug: dat is UTC."""
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _prio(value: Any) -> int:
    try:
        p = int(value or 3)
    except (TypeError, ValueError):
        return 3
    return p if 1 <= p <= 5 else 3


def incoming(data: dict[str, Any]) -> Incoming | None:
    """Eén regel van /json als bericht, of None (open, keepalive, clear, ...)."""
    event = data.get("event")
    if event not in ("message", "message_delete") or not data.get("id"):
        return None
    tags = [str(t)[:64] for t in (data.get("tags") or []) if isinstance(t, str)][:20]
    title = str(data.get("title") or "")[:500]
    message = str(data.get("message") or "")
    resolved = bool(RESOLVED_TAGS & {t.lower() for t in tags}) or bool(RESOLVED_TITLE.match(title))
    seq = str(data.get("sequence_id") or "").strip()
    tag_id = next((t[3:].strip() for t in tags if t.lower().startswith("id:")), "")
    base = RESOLVED_TITLE.sub("", title).strip() or message.strip()[:120]
    sleutel = seq or tag_id or ("titel:" + re.sub(r"\s+", " ", base.lower()))
    if event == "message_delete" and not seq:
        return None
    return Incoming(
        ntfy_id=str(data["id"])[:64],
        sleutel=sleutel[:200],
        at=datetime.fromtimestamp(int(data.get("time") or 0) or datetime.now(UTC).timestamp(), UTC),
        title=title,
        message=message,
        priority=_prio(data.get("priority")),
        tags=tags,
        click=(str(data["click"])[:1000] if data.get("click") else None),
        opgelost=resolved or event == "message_delete",
        delete=event == "message_delete",
    )


def parse_lines(text: str) -> list[Incoming]:
    out: list[Incoming] = []
    for line in text.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and (m := incoming(data)):
            out.append(m)
    return out


# --- opslaan --------------------------------------------------------------------------------


async def store(session: AsyncSession, kanaal: str, m: Incoming) -> MeldingProbleem | None:
    """Eén bericht in zijn probleem. Het probleem (nieuw of bijgewerkt), of None (al gezien)."""
    seen = await session.scalar(
        select(MeldingBericht.id).where(
            MeldingBericht.kanaal == kanaal, MeldingBericht.ntfy_id == m.ntfy_id
        )
    )
    if seen is not None:
        return None
    p = await session.scalar(
        select(MeldingProbleem).where(
            MeldingProbleem.kanaal == kanaal, MeldingProbleem.sleutel == m.sleutel
        )
    )
    if p is None and m.opgelost:
        if m.delete:
            return None  # iets wissen dat we nooit zagen
        # "Opgelost" zonder eerder probleem: als info bewaren (dicht)
    if p is None:
        p = MeldingProbleem(
            kanaal=kanaal,
            sleutel=m.sleutel,
            title=m.title,
            message=m.message,
            priority=m.priority,
            tags=m.tags,
            click=m.click,
            first_at=m.at,
            last_at=m.at,
            count=1,
            open=not m.opgelost and m.priority >= 3,
            closed_at=m.at if (m.opgelost or m.priority < 3) else None,
        )
        session.add(p)
        await session.flush()
    elif m.opgelost:
        if p.open:
            p.open = False
            p.closed_at = m.at
        p.last_at = max(_aware(p.last_at), m.at)
        if m.title and not m.delete:
            p.message = m.message or p.message
    else:
        if not p.open and m.priority >= 3:  # kwam terug: opnieuw open, opnieuw tellen
            p.first_at = m.at
            p.count = 0
            p.closed_at = None
            p.open = True
        p.count += 1
        p.last_at = m.at
        p.title = m.title or p.title
        p.message = m.message
        p.priority = m.priority
        p.tags = m.tags
        p.click = m.click or p.click
    session.add(
        MeldingBericht(
            probleem_id=p.id,
            kanaal=kanaal,
            ntfy_id=m.ntfy_id,
            at=m.at,
            title=m.title,
            message=m.message if not m.delete else "",
            priority=m.priority,
            opgelost=m.opgelost,
        )
    )
    try:
        await session.commit()
    except IntegrityError:  # een andere node was net eerder
        await session.rollback()
        return None
    await _trim(session, p.id)
    return p


async def _trim(session: AsyncSession, probleem_id: uuid.UUID) -> None:
    cutoff = await session.scalar(
        select(MeldingBericht.at)
        .where(MeldingBericht.probleem_id == probleem_id)
        .order_by(MeldingBericht.at.desc())
        .offset(KEEP_BERICHTEN)
        .limit(1)
    )
    if cutoff is not None:
        await session.execute(
            MeldingBericht.__table__.delete().where(  # type: ignore[attr-defined]
                MeldingBericht.probleem_id == probleem_id, MeldingBericht.at <= cutoff
            )
        )
        await session.commit()


async def _since(session: AsyncSession, kanaal: str) -> str:
    last = await session.scalar(
        select(MeldingBericht.ntfy_id)
        .where(MeldingBericht.kanaal == kanaal)
        .order_by(MeldingBericht.at.desc())
        .limit(1)
    )
    return last or "all"


# --- ophalen --------------------------------------------------------------------------------


async def fetch(cfg: Config, topic: str, since: str) -> list[Incoming]:
    headers = {"Authorization": f"Bearer {cfg.token}"} if cfg.token else {}
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.get(
            f"{cfg.url}/{topic}/json", params={"poll": "1", "since": since}, headers=headers
        )
    if r.status_code in (401, 403):
        raise PollError("auth")
    if r.status_code >= 400:
        raise PollError("server")
    return parse_lines(r.text)


class PollError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def viewers(session: AsyncSession, cfg: Config) -> list[uuid.UUID]:
    roles = ("admin", "user") if cfg.iedereen else ("admin",)
    rows = await session.scalars(select(User.id).where(User.role.in_(roles)))
    return list(rows)


async def refresh(session: AsyncSession, cfg: Config) -> dict[str, Any]:
    """Alle kanalen ophalen. {new, errors: {kanaal: code}}."""
    new: list[MeldingProbleem] = []
    errors: dict[str, str] = {}
    status: dict[str, dict[str, Any]] = {}
    now = datetime.now(UTC).isoformat()
    for k in cfg.kanalen:
        since = await _since(session, k.topic)
        await session.commit()
        try:
            found = await fetch(cfg, k.topic, since)
        except PollError as e:
            errors[k.topic] = e.code
        except httpx.HTTPError:
            errors[k.topic] = "unreachable"
        else:
            for m in found:
                if (p := await store(session, k.topic, m)) is not None:
                    new.append(p)
        status[k.topic] = {"ok": k.topic not in errors, "at": now, "error": errors.get(k.topic)}
    await _save_status(session, status)
    if new:
        ids = await viewers(session, cfg)
        top = max(new, key=lambda p: (p.open, p.priority))
        events.publish(
            ids,
            "meldingen",
            {"new": len(new), "priority": top.priority, "open": top.open, "title": top.title},
        )
    return {"new": len(new), "errors": errors}


async def _save_status(session: AsyncSession, status: dict[str, dict[str, Any]]) -> None:
    row = await session.get(Setting, STATE_KEY, populate_existing=True)
    if row is None:
        session.add(Setting(key=STATE_KEY, value=status))
    else:
        row.value = status
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()


async def poll_status(session: AsyncSession) -> dict[str, dict[str, Any]]:
    row = await session.get(Setting, STATE_KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


# --- lezen en gelezen -----------------------------------------------------------------------


def unread_clause(user_id: uuid.UUID, watermark: datetime | None):
    """Een SQL-voorwaarde: dit probleem is ongelezen voor deze gebruiker. Prioriteit 1 (ruis)
    telt nooit als ongelezen."""
    row = (
        select(MeldingGelezen.read_at)
        .where(
            MeldingGelezen.user_id == user_id,
            MeldingGelezen.probleem_id == MeldingProbleem.id,
        )
        .correlate(MeldingProbleem)
    )
    has_row = row.exists()
    explicit = or_(
        row.where(MeldingGelezen.read_at.is_(None)).exists(),
        row.where(MeldingGelezen.read_at < MeldingProbleem.last_at).exists(),
    )
    mark = watermark or EPOCH
    return and_(
        MeldingProbleem.priority >= 2,
        or_(and_(has_row, explicit), and_(~has_row, MeldingProbleem.last_at > mark)),
    )


async def watermark(session: AsyncSession, user_id: uuid.UUID) -> datetime | None:
    return await session.scalar(
        select(MeldingLezer.alles_gelezen_at).where(MeldingLezer.user_id == user_id)
    )


async def is_unread(session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID]) -> set:
    if not ids:
        return set()
    mark = await watermark(session, user_id)
    rows = await session.scalars(
        select(MeldingProbleem.id).where(MeldingProbleem.id.in_(ids), unread_clause(user_id, mark))
    )
    return set(rows)


async def mark(session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID], read: bool) -> None:
    now = datetime.now(UTC)
    for pid in ids:
        row = await session.get(MeldingGelezen, (user_id, pid))
        if row is None:
            exists = await session.get(MeldingProbleem, pid)
            if exists is None:
                continue
            session.add(
                MeldingGelezen(user_id=user_id, probleem_id=pid, read_at=now if read else None)
            )
        else:
            row.read_at = now if read else None
    await session.commit()


async def mark_all(session: AsyncSession, user_id: uuid.UUID, kanaal: str | None = None) -> None:
    """Alles als gelezen: zonder kanaal één watermerk (en de losse rijen weg); met een kanaal een
    rij per ongelezen probleem van dat kanaal."""
    now = datetime.now(UTC)
    if kanaal:
        mark_ = await watermark(session, user_id)
        ids = list(
            await session.scalars(
                select(MeldingProbleem.id).where(
                    MeldingProbleem.kanaal == kanaal, unread_clause(user_id, mark_)
                )
            )
        )
        await mark(session, user_id, ids, True)
        return
    row = await session.get(MeldingLezer, user_id)
    if row is None:
        session.add(MeldingLezer(user_id=user_id, alles_gelezen_at=now))
    else:
        row.alles_gelezen_at = now
    await session.execute(
        MeldingGelezen.__table__.delete().where(  # type: ignore[attr-defined]
            MeldingGelezen.user_id == user_id
        )
    )
    await session.commit()


async def overview(session: AsyncSession, cfg: Config, user_id: uuid.UUID) -> dict[str, Any]:
    """Het statusbord: per kanaal de stand (ok, warn, down, onbekend), open problemen en
    ongelezen."""
    mark_ = await watermark(session, user_id)
    open_rows = await session.execute(
        select(MeldingProbleem.kanaal, func.max(MeldingProbleem.priority), func.count())
        .where(MeldingProbleem.open.is_(True))
        .group_by(MeldingProbleem.kanaal)
    )
    opened = {k: (int(p), int(n)) for k, p, n in open_rows.all()}
    unread_rows = await session.execute(
        select(MeldingProbleem.kanaal, func.count())
        .where(unread_clause(user_id, mark_))
        .group_by(MeldingProbleem.kanaal)
    )
    unread = {k: int(n) for k, n in unread_rows.all()}
    polled = await poll_status(session)
    kanalen = []
    for k in cfg.kanalen:
        top, n = opened.get(k.topic, (0, 0))
        p = polled.get(k.topic) or {}
        if top >= 4:
            state = "down" if top == 5 else "problem"
        elif top == 3:
            state = "warn"
        elif p and not p.get("ok"):
            state = "unknown"
        else:
            state = "ok" if p else "unknown"
        kanalen.append(
            {
                "topic": k.topic,
                "name": k.name,
                "state": state,
                "open": n,
                "top": top,
                "unread": unread.get(k.topic, 0),
                "error": p.get("error"),
                "polled_at": p.get("at"),
            }
        )
    return {
        "kanalen": kanalen,
        "unread": sum(unread.get(k.topic, 0) for k in cfg.kanalen),
        "server": cfg.url,
    }


# --- op de achtergrond ----------------------------------------------------------------------


async def loop(settings: Settings) -> None:
    """De taak van de plugin: elke POLL_S seconden alle kanalen ophalen."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    await asyncio.sleep(5)
    while True:
        try:
            cfg = current()
            if cfg.on:
                async with maker() as session:
                    await refresh(session, cfg)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("meldingen: ophalen mislukt")
        await asyncio.sleep(POLL_S)
