"""Agenda en contacten in de web-app (BACKLOG punt 11): wat CalDAV en CardDAV bewaren
(routers/caldav.py), om te lezen. Toevoegen en wijzigen gebeurt in de agenda- of contactenapp.

GET /api/v1/agenda                       → Overview: agenda's, adresboeken en de adressen
GET /api/v1/agenda/events?start=&end=    → [EventOut] die in [start, end) vallen (max. 62 dagen)
GET /api/v1/agenda/contacts?q=           → [ContactOut] op naam (max. 2000)
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app import ical
from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavObject
from app.routers import caldav
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/agenda", tags=["agenda"])
MAX_SPAN = timedelta(days=62)
MAX_EVENTS = 1000
MAX_CONTACTS = 2000


class CollectionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["calendar", "addressbook"]
    name: str
    color: str | None
    items: int


class Overview(BaseModel):
    calendars: list[CollectionOut]
    addressbooks: list[CollectionOut]
    # Voor de uitleg "Verbinden": de gebruikersnaam en de paden (de web-app zet het adres
    # waarop ze zelf geladen is ervoor)
    login: str
    caldav: str
    carddav: str


class EventOut(BaseModel):
    id: uuid.UUID
    calendar_id: uuid.UUID
    component: str | None
    summary: str | None
    starts_at: datetime
    ends_at: datetime
    all_day: bool
    # Herhaalt zich (RRULE): de web-app toont alleen de eerste keer
    repeats: bool


class ContactOut(BaseModel):
    id: uuid.UUID
    addressbook_id: uuid.UUID
    name: str
    emails: list[str]
    phones: list[str]
    org: str | None


async def _collections(session, user, kind: str) -> list[CollectionOut]:
    rows = await caldav.collections(session, user, kind)
    return [
        CollectionOut(
            id=c.id,
            kind=c.kind,
            name=c.name,
            color=c.color,
            items=await caldav.count_objects(session, c),
        )
        for c in rows
    ]


@router.get("", response_model=Overview)
async def overview(user: CurrentUser, session: Session) -> Overview:
    return Overview(
        calendars=await _collections(session, user, "calendar"),
        addressbooks=await _collections(session, user, "addressbook"),
        login=user.email,
        caldav=caldav.base("calendar", user.email),
        carddav=caldav.base("addressbook", user.email),
    )


ALL_DAY = re.compile(r"^DTSTART(;[^:\r\n]*VALUE=DATE[;:]|[^:\r\n]*:\d{8}\s*$)", re.M)


def _all_day(o: DavObject) -> bool:
    """Een hele dag: DTSTART is een datum zonder tijd (app/ical.when zet die op 00:00 UTC)."""
    return bool(ALL_DAY.search(o.data))


@router.get("/events", response_model=list[EventOut])
async def events(
    user: CurrentUser, session: Session, start: datetime, end: datetime
) -> list[EventOut]:
    if start.tzinfo is None or end.tzinfo is None:
        raise fail(422, "invalid_input", "Geef begin en einde met tijdzone", field="start")
    if end <= start or end - start > MAX_SPAN:
        raise fail(422, "invalid_input", "Kies een periode van hoogstens 62 dagen", field="end")
    await caldav.collections(session, user, "calendar")
    rows = await session.scalars(
        select(DavObject)
        .join(DavCollection, DavCollection.id == DavObject.collection_id)
        .where(
            DavCollection.owner_id == user.id,
            DavCollection.kind == "calendar",
            DavObject.deleted.is_(False),
            DavObject.starts_at.is_not(None),
            DavObject.starts_at < end,
            # Een afspraak zonder duur (einde = begin) telt op zijn begin
            (DavObject.ends_at > start) | (DavObject.starts_at >= start),
        )
        .order_by(DavObject.starts_at, DavObject.name)
        .limit(MAX_EVENTS)
    )
    return [
        EventOut(
            id=o.id,
            calendar_id=o.collection_id,
            component=o.component,
            summary=o.summary,
            starts_at=o.starts_at,
            ends_at=o.ends_at or o.starts_at,
            all_day=_all_day(o),
            repeats="\nRRULE" in o.data or "\rRRULE" in o.data,
        )
        for o in rows
    ]


def _contact(o: DavObject) -> ContactOut:
    emails: list[str] = []
    phones: list[str] = []
    org = None
    for line in ical.unfold(o.data):
        name, _params, value = ical.split(line)
        name = name.rsplit(".", 1)[-1]  # item1.EMAIL
        if name == "EMAIL" and value.strip():
            emails.append(ical.unescape(value.strip())[:200])
        elif name == "TEL" and value.strip():
            phones.append(ical.unescape(value.strip().removeprefix("tel:"))[:60])
        elif name == "ORG" and value.strip():
            org = ical.unescape(value.replace(";", " ").strip())[:200]
    return ContactOut(
        id=o.id,
        addressbook_id=o.collection_id,
        name=o.summary or (emails[0] if emails else o.name),
        emails=emails[:10],
        phones=phones[:10],
        org=org,
    )


@router.get("/contacts", response_model=list[ContactOut])
async def contacts(
    user: CurrentUser,
    session: Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[ContactOut]:
    await caldav.collections(session, user, "addressbook")
    query = (
        select(DavObject)
        .join(DavCollection, DavCollection.id == DavObject.collection_id)
        .where(
            DavCollection.owner_id == user.id,
            DavCollection.kind == "addressbook",
            DavObject.deleted.is_(False),
        )
    )
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(DavObject.summary.ilike(like, escape="\\"))
    rows = await session.scalars(
        query.order_by(DavObject.summary, DavObject.name).limit(MAX_CONTACTS)
    )
    return sorted((_contact(o) for o in rows), key=lambda c: c.name.casefold())
