"""Een agenda overnemen van een andere agenda-app via haar iCal-adres (plugin agenda,
docs/agenda-plugin.md): voor de losse Agenda-app (`http://192.168.105.172:5269/ics`), en voor
elke app die een iCal-adres geeft.

Anders dan een abonnement (app/subscriptions.py) gebeurt dit één keer en worden de afspraken en
taken gewone, bewerkbare items. Per UID één item: opnieuw overnemen werkt bij wat veranderde en
dubbelt niets. Wat in de bron verdween, blijft hier staan (het is nu van jou).

Zonder agenda gekozen komt alles in een eigen agenda met de naam uit de bron (X-WR-CALNAME) of
"Agenda"; bestaat er al een eigen agenda met die naam (slug), dan die: zo komt een tweede keer in
dezelfde agenda.

Ook vanaf de console: `python -m app.cli agenda-import <e-mail> <adres> [--agenda NAAM]`.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import ical, subscriptions
from app.config import Settings
from app.models import DavCollection, DavObject, User

MAX_ITEMS = 5000
DEFAULT_NAME = "Agenda"


class TakeoverError(Exception):
    """Wat de gebruiker te zien krijgt (code voor de API, tekst in het Nederlands)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Result:
    added: int = 0
    updated: int = 0
    failed: list[str] = field(default_factory=list)


async def import_text(
    session: AsyncSession, settings: Settings, c: DavCollection, text: str
) -> Result:
    """Alles uit een .ics (of .vcf voor een adresboek) in de verzameling; per UID één item, een
    UID dat er al is, wordt overschreven."""
    from app.routers import caldav

    items = ical.split_calendar(text) if c.kind == "calendar" else ical.split_cards(text)
    if not items:
        raise TakeoverError("agenda_import_empty", "Er staat niets in dat bestand")
    if len(items) > MAX_ITEMS:
        raise TakeoverError("invalid_input", "Te veel items in één keer")
    ext = "ics" if c.kind == "calendar" else "vcf"
    out = Result()
    for uid, data in items:
        name = await session.scalar(
            select(DavObject.name).where(
                DavObject.collection_id == c.id,
                DavObject.uid == uid,
                DavObject.deleted.is_(False),
            )
        )
        if name is None:
            name = caldav.object_name(uid, ext)
        try:
            created, _etag = await caldav.store_object(session, settings, c, name, data)
        except caldav.DavError:
            await session.rollback()
            out.failed.append(uid)
            continue
        if created:
            out.added += 1
        else:
            out.updated += 1
    return out


def slug_of(name: str) -> str:
    """Een slug voor CalDAV (caldav.SLUG) uit een naam: "Agenda Jonas" → "agenda-jonas"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60]
    return slug or "agenda"


async def _target(
    session: AsyncSession, user: User, name: str, calendar_id: uuid.UUID | None
) -> DavCollection:
    from app.routers import caldav

    own = await caldav.collections(session, user, "calendar")
    if calendar_id is not None:
        c = next((c for c in own if c.id == calendar_id), None)
        if c is None:
            raise TakeoverError("not_found", "Die agenda bestaat niet")
        if c.source_url:
            raise TakeoverError("agenda_read_only", caldav.SUBSCRIPTION)
        return c
    slug = slug_of(name)
    if slug.startswith(caldav.SHARED):
        slug = f"agenda-{slug}"
    c = next((c for c in own if c.slug == slug), None)
    if c is not None:
        if c.source_url:
            raise TakeoverError(
                "agenda_read_only", f'Er is al een abonnement "{c.name}"; kies een andere naam'
            )
        return c
    c = DavCollection(
        owner_id=user.id,
        kind="calendar",
        slug=slug,
        name=name[:200],
        components="VEVENT,VTODO",
        seq=0,
    )
    session.add(c)
    await session.commit()
    return c


async def takeover(
    session: AsyncSession,
    settings: Settings,
    user: User,
    url: str,
    *,
    name: str | None = None,
    calendar_id: uuid.UUID | None = None,
    allow_lan: bool = False,
) -> tuple[DavCollection, Result]:
    """Haalt het adres één keer op en zet alles in een agenda van `user`."""
    try:
        text = await subscriptions.fetch(subscriptions.clean_url(url), allow_lan=allow_lan)
    except subscriptions.SubscribeError as exc:
        raise TakeoverError("agenda_takeover_failed", str(exc)) from exc
    if "BEGIN:VCALENDAR" not in text.upper():
        raise TakeoverError("agenda_takeover_failed", "Op dat adres staat geen agenda (iCal)")
    title = (name or "").strip() or (ical.calendar_name(text) or "").strip() or DEFAULT_NAME
    c = await _target(session, user, title, calendar_id)
    return c, await import_text(session, settings, c, text)


async def takeover_cli(
    settings: Settings, email: str, url: str, name: str | None
) -> tuple[str, Result]:
    """Voor `app.cli agenda-import`: als die gebruiker, met adressen in het eigen netwerk."""
    from sqlalchemy import func
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine

    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        email = email.strip()
        user = await session.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user is None:
            raise TakeoverError("user_not_found", f"Er is geen account met e-mailadres {email}")
        c, result = await takeover(session, settings, user, url, name=name, allow_lan=True)
        return c.name, result
