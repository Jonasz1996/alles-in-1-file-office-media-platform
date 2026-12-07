"""Herinneringen van Thuis (plugin thuis, docs/thuis.md): meldingen en de agenda "Thuis".

Melding (belletje, en via de haak notification_added ook ntfy en mail):
- "soon": lead_days voor de vervaldag (bv. 30 dagen voor de keuring), als lead_days > 0;
- "today": op de vervaldag zelf;
- "late": wat vervallen is en nog geen melding kreeg (de server lag stil), één keer.
notified_for houdt bij waarvoor al een melding ging (de vervaldag, of de vervaldag min
lead_days voor "soon"); het zetten is een voorwaardelijke UPDATE, zodat in een cluster maar één
node de melding stuurt. Een herinnering van een plugin die uit staat, zwijgt.

Agenda: staat de plugin agenda aan (en de optie "agenda" van thuis), dan krijgt elke gebruiker
met herinneringen een agenda "Thuis" (slug thuis) met per herinnering een afspraak van een hele
dag op de vervaldag, zonder VALARM (de melding komt al van hier). sync_agenda zet die gelijk:
na elke wijziging en elk uur.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import notify
from app.config import Settings
from app.db import get_engine
from app.models import DavCollection, DavObject, HomeReminder, User
from app.thuis import store

log = logging.getLogger("platform.thuis")

ROUND_S = 300.0
AGENDA_EVERY = timedelta(hours=1)
SLUG = "thuis"
PATHS = {
    "thuis-voertuigen": "/thuis/voertuigen",
    "thuis-planten": "/thuis/planten",
    "thuis-inventaris": "/thuis/inventaris",
    "thuis-onderhoud": "/thuis/onderhoud",
    "thuis-kosten": "/thuis/kosten",
    "thuis-recepten": "/thuis/recepten",
    "thuis-documenten": "/thuis/documenten",
    "thuis-verbruik": "/thuis/verbruik",
    "thuis": "/thuis",
}


def link_of(r: HomeReminder) -> str:
    base = PATHS.get(r.plugin, "/thuis")
    return f"{base}/{r.item_id}" if r.item_id and r.plugin != "thuis" else base


def stage_of(r: HomeReminder, day: date) -> tuple[str, date] | None:
    """Welke melding nu moet ("soon", "today" of "late") en de datum die notified_for wordt;
    None = niets."""
    if not r.active:
        return None
    if day >= r.due:
        if r.notified_for == r.due:
            return None
        return ("today" if day == r.due else "late"), r.due
    if r.lead_days > 0:
        soon = r.due - timedelta(days=r.lead_days)
        if day >= soon and (r.notified_for is None or r.notified_for < soon):
            return "soon", soon
    return None


def _on(plugin_id: str) -> bool:
    from app import plugins

    return plugins.is_on(plugins.current(), plugin_id)


async def run_round(settings: Settings, day: date | None = None) -> int:
    """Eén ronde: de meldingen die nu moeten. Geeft het aantal verstuurde."""
    day = day or store.today()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    sent = 0
    async with maker() as session:
        rows = (
            await session.scalars(
                select(HomeReminder).where(
                    HomeReminder.active.is_(True),
                    HomeReminder.due <= day + timedelta(days=366),
                )
            )
        ).all()
        for r in rows:
            if not _on(r.plugin):
                continue
            todo = stage_of(r, day)
            if todo is None:
                continue
            stage, mark = todo
            old = r.notified_for
            cond = (
                HomeReminder.notified_for.is_(None)
                if old is None
                else HomeReminder.notified_for == old
            )
            res = await session.execute(
                update(HomeReminder)
                .where(HomeReminder.id == r.id, cond)
                .values(notified_for=mark)
                .execution_options(synchronize_session=False)
            )
            await session.commit()
            if res.rowcount != 1:
                continue
            await notify.add(
                session,
                [r.user_id],
                "thuis",
                {
                    "title": r.title,
                    "due": r.due.isoformat(),
                    "stage": stage,
                    "plugin": r.plugin,
                    "days": (r.due - day).days,
                },
                link_of(r),
            )
            sent += 1
    return sent


# --- agenda ---------------------------------------------------------------------------------


def agenda_on() -> bool:
    from app import plugins

    state = plugins.current()
    if not plugins.is_on(state, "agenda"):
        return False
    return bool(plugins.options_of(state, "thuis").get("agenda", True))


def _event(r: HomeReminder, base_url: str = "") -> str:
    from app import ical

    start = datetime.combine(r.due, time(0), UTC)
    text = r.notes or ""
    return ical.build_event(
        f"thuis-{r.id}@platform",
        r.title,
        start,
        start + timedelta(days=1),
        all_day=True,
        description=text,
        now=store.aware(r.created_at),
    )


async def sync_agenda(session: AsyncSession, settings: Settings, user_id: uuid.UUID) -> None:
    """De agenda "Thuis" van deze gebruiker gelijk zetten met zijn herinneringen (van plugins die
    aan staan). Zonder herinneringen en zonder agenda: niets."""
    if not agenda_on():
        return
    from app.routers import caldav

    rows = [r for r in await store.reminders(session, user_id) if r.active and _on(r.plugin)]
    c = await session.scalar(
        select(DavCollection).where(
            DavCollection.owner_id == user_id,
            DavCollection.kind == "calendar",
            DavCollection.slug == SLUG,
        )
    )
    if c is None:
        if not rows:
            return
        c = DavCollection(
            owner_id=user_id,
            kind="calendar",
            slug=SLUG,
            name="Thuis",
            color="#2e7d32",
            components="VEVENT,VTODO",
            seq=0,
        )
        session.add(c)
        await session.commit()
    if c.source_url:
        return  # de gebruiker heeft zelf een abonnement met die naam: niet aankomen
    wanted = {f"thuis-{r.id}.ics": _event(r) for r in rows}
    have = {
        o.name: o
        for o in (
            await session.scalars(
                select(DavObject).where(
                    DavObject.collection_id == c.id, DavObject.deleted.is_(False)
                )
            )
        ).all()
    }
    for name in have:
        if name.startswith("thuis-") and name not in wanted:
            await caldav.remove_object(session, c, name, sync=True)
    for name, data in wanted.items():
        o = have.get(name)
        if o is not None and o.data == data:
            continue
        try:
            await caldav.store_object(session, settings, c, name, data, sync=True)
        except caldav.DavError:
            await session.rollback()
            log.warning("thuis: afspraak %s niet bewaard", name)


async def sync_agenda_soon(settings: Settings, user_id: uuid.UUID) -> None:
    """Na een wijziging: op de achtergrond, een fout breekt het verzoek niet."""
    if not agenda_on():
        return

    async def run() -> None:
        try:
            maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
            async with maker() as session:
                await sync_agenda(session, settings, user_id)
        except Exception:  # noqa: BLE001
            log.exception("thuis: agenda niet bijgewerkt")

    task = asyncio.get_running_loop().create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


_tasks: set[asyncio.Task] = set()


async def sync_all(settings: Settings) -> None:
    if not agenda_on():
        return
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        users = (await session.scalars(select(HomeReminder.user_id).distinct())).all()
        with_cal = (
            await session.scalars(
                select(DavCollection.owner_id).where(
                    DavCollection.slug == SLUG, DavCollection.kind == "calendar"
                )
            )
        ).all()
        for user_id in set(users) | set(with_cal):
            if await session.get(User, user_id) is None:
                continue
            try:
                await sync_agenda(session, settings, user_id)
            except Exception:  # noqa: BLE001
                await session.rollback()
                log.exception("thuis: agenda van %s niet bijgewerkt", user_id)


async def loop(settings: Settings) -> None:
    """De taak van de plugin thuis: elke 5 minuten de meldingen, elk uur de agenda's."""
    await asyncio.sleep(10)
    last_agenda = datetime.min.replace(tzinfo=UTC)
    while True:
        try:
            await run_round(settings)
            if datetime.now(UTC) - last_agenda > AGENDA_EVERY:
                last_agenda = datetime.now(UTC)
                await sync_all(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("thuis: ronde mislukt")
        await asyncio.sleep(ROUND_S)


__all__ = ["loop", "run_round", "sync_agenda", "sync_agenda_soon", "stage_of"]
