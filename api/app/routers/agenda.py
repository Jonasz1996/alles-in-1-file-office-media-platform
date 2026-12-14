"""Agenda en contacten in de web-app (BACKLOG punt 11): wat CalDAV en CardDAV bewaren
(routers/caldav.py), om te lezen. Toevoegen en wijzigen gebeurt in de agenda- of contactenapp.

GET /api/v1/agenda                       → Overview: agenda's, adresboeken en de adressen
GET /api/v1/agenda/events?start=&end=    → [EventOut] die in [start, end) vallen (max. 62 dagen);
                                          een herhalende afspraak één keer per keer (punt 47);
                                          &birthdays=true: ook de verjaardagen uit de
                                          adresboeken (punt 51, component BDAY)
GET /api/v1/agenda/contacts?q=           → [ContactOut] op naam (max. 2000)
GET /api/v1/agenda/search?q=             → [SearchHit] afspraken en taken op titel of plaats
                                          (punt 58), wat komt eerst

Afspraken maken en wijzigen (BACKLOG punt 17), als gewone iCalendar in dezelfde agenda, zodat
DAVx⁵ en Thunderbird ze bij de volgende synchronisatie zien:
GET    /api/v1/agenda/events/{id}         → EventDetail (met plaats, beschrijving en etag)
POST   /api/v1/agenda/events              EventIn → 201 EventDetail
PUT    /api/v1/agenda/events/{id}         EventIn (+ If-Match: etag) → EventDetail
                                          | 409 agenda_changed | 409 agenda_repeats
DELETE /api/v1/agenda/events/{id}         (+ If-Match) → 204 | 409 agenda_changed
Een herhalende afspraak (RRULE) of een taak wijzigt de web-app niet: dat blijft in de app. Ze
toont wel elke keer (app/recur.py).

Contacten maken en wijzigen (BACKLOG punt 18), als vCard 3.0 in hetzelfde adresboek:
GET    /api/v1/agenda/contacts/{id}       → ContactDetail (met etag)
POST   /api/v1/agenda/contacts            ContactIn → 201 ContactDetail
PUT    /api/v1/agenda/contacts/{id}       ContactIn (+ If-Match) → ContactDetail
                                          | 409 agenda_changed
DELETE /api/v1/agenda/contacts/{id}       (+ If-Match) → 204 | 409 agenda_changed
Alleen naam, e-mail, telefoon en organisatie; foto, adres en de rest blijven zoals de app ze zette.
Tijden gaan als UTC in de agenda; een hele dag als datum (einde exclusief, zoals in EventOut).

Importeren en exporteren (BACKLOG punt 27), om over te stappen van Google of Nextcloud:
GET  /api/v1/agenda/collections/{id}/export  → de hele agenda als .ics, of het adresboek als .vcf
POST /api/v1/agenda/collections/{id}/import  ImportIn {data} → ImportOut {added, updated, failed}
POST /api/v1/agenda/takeover   TakeoverIn {url, name?, calendar_id?} → TakeoverOut: een andere
                               agenda-app overnemen via haar iCal-adres (app/agenda_takeover.py)
Per UID één item; een UID dat er al is, wordt overschreven (opnieuw importeren dubbelt niets).

Taken (VTODO, BACKLOG punt 28), dezelfde als in Tasks.org (via DAVx⁵) en Thunderbird:
GET    /api/v1/agenda/tasks               → [TaskOut]: open eerst, dan op datum (zonder datum
                                            achteraan), dan op titel (max. 1000)
POST   /api/v1/agenda/tasks               TaskIn → 201 TaskOut
PUT    /api/v1/agenda/tasks/{id}/done     TaskDone (+ If-Match) → TaskOut | 409 agenda_changed
DELETE /api/v1/agenda/tasks/{id}          (+ If-Match) → 204 | 409 agenda_changed
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app import agenda_takeover, ical, notify, recur, subscriptions
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavObject, DavShare, Group, GroupMember, User
from app.routers import caldav
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/agenda", tags=["agenda"])
Config = Annotated[Settings, Depends(get_settings)]
MAX_SPAN = timedelta(days=62)
MAX_EVENTS = 1000
MAX_CONTACTS = 2000


class CollectionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["calendar", "addressbook"]
    name: str
    color: str | None
    items: int
    # Een abonnement (BACKLOG punt 34): het adres, wanneer het laatst ververst is en de fout
    # van toen (of null); dan alleen lezen
    source_url: str | None = None
    refreshed_at: datetime | None = None
    refresh_error: str | None = None
    # Hoe vaak het abonnement ververst, in minuten (0047)
    refresh_minutes: int | None = None
    # Agenda's delen (BACKLOG punt 14): owner, write of read (een abonnement: read), en van
    # wie de agenda is als hij gedeeld is
    permission: str = "owner"
    owner_name: str | None = None
    # Wat erin past (VEVENT, VTODO): een takenlijst van de plugin taken heeft alleen VTODO en
    # hoort niet bij de keuze voor een nieuwe afspraak
    components: str = "VEVENT,VTODO"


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
    # Herhaalt zich (RRULE): elke keer is een eigen regel met hetzelfde id (BACKLOG punt 47)
    repeats: bool
    # Een verjaardag uit een contact (BACKLOG punt 51, component BDAY): id is het contact,
    # calendar_id het adresboek; age als het geboortejaar bekend is
    age: int | None = None


class ContactOut(BaseModel):
    id: uuid.UUID
    addressbook_id: uuid.UUID
    name: str
    emails: list[str]
    phones: list[str]
    org: str | None


async def _calendars(session, user, kind: str = "calendar") -> dict[uuid.UUID, DavCollection]:
    """Eigen en gedeelde agenda's (BACKLOG punt 14) of adresboeken (punt 35), op id."""
    own = await caldav.collections(session, user, kind)
    return {c.id: c for c in [*own, *await caldav.shared_with(session, user, kind)]}


async def _collections(session, user, kind: str) -> list[CollectionOut]:
    rows = [
        *await caldav.collections(session, user, kind),
        *await caldav.shared_with(session, user, kind),
    ]
    return [
        CollectionOut(
            id=c.id,
            kind=c.kind,
            name=c.name,
            color=c.color,
            items=await caldav.count_objects(session, c),
            source_url=c.source_url,
            refreshed_at=c.refreshed_at,
            refresh_error=c.refresh_error,
            refresh_minutes=_minutes(c),
            permission=caldav.access_of(c),
            owner_name=caldav.owner_name_of(c),
            components=c.components,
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
    user: CurrentUser,
    session: Session,
    settings: Config,
    start: datetime,
    end: datetime,
    birthdays: bool = False,
) -> list[EventOut]:
    if start.tzinfo is None or end.tzinfo is None:
        raise fail(422, "invalid_input", "Geef begin en einde met tijdzone", field="start")
    if end <= start or end - start > MAX_SPAN:
        raise fail(422, "invalid_input", "Kies een periode van hoogstens 62 dagen", field="end")
    ids = list(await _calendars(session, user))
    rows = await session.scalars(
        select(DavObject)
        .where(
            DavObject.collection_id.in_(ids),
            DavObject.deleted.is_(False),
            DavObject.starts_at.is_not(None),
            DavObject.starts_at < end,
            or_(
                # Een afspraak zonder duur (einde = begin) telt op zijn begin
                DavObject.ends_at > start,
                DavObject.starts_at >= start,
                # Een herhalende afspraak die vroeger begon (BACKLOG punt 47)
                DavObject.data.contains("RRULE"),
            ),
        )
        .order_by(DavObject.starts_at, DavObject.name)
        .limit(MAX_EVENTS)
    )
    out: list[EventOut] = []
    for o in rows:
        first = recur.aware(o.starts_at)
        last = recur.aware(o.ends_at or o.starts_at)
        repeats = _repeats(o)
        times = (
            recur.occurrences(o.data, first, last, start, end, settings.timezone)
            if repeats and o.component == "VEVENT"
            else [recur.Occurrence(first, last)]
        )
        out += [
            EventOut(
                id=o.id,
                calendar_id=o.collection_id,
                component=o.component,
                summary=t.summary or o.summary,
                starts_at=t.start,
                ends_at=t.end,
                all_day=_all_day(o),
                repeats=repeats,
            )
            for t in times
        ]
    if birthdays:
        out += await _birthdays(session, user, start, end)
    out.sort(key=lambda e: (e.starts_at, e.component != "BDAY"))
    return out[:MAX_EVENTS]


class SearchHit(EventOut):
    location: str = ""


MAX_HITS = 100


@router.get("/search", response_model=list[SearchHit])
async def search(
    user: CurrentUser,
    session: Session,
    q: Annotated[str, Query(min_length=2, max_length=100)],
) -> list[SearchHit]:
    """Afspraken en taken op titel of plaats (BACKLOG punt 58), over alle maanden en alle
    agenda's die je ziet (ook gedeelde en abonnementen). Eerst wat nog komt (het vroegste
    eerst), dan wat voorbij is (het laatste eerst); hooguit MAX_HITS. Een herhalende afspraak
    staat er één keer in, met zijn eerste keer."""
    needle = q.strip()
    if len(needle) < 2:
        raise fail(422, "invalid_input", "Typ minstens twee tekens", field="q")
    like = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    ids = list(await _calendars(session, user))
    rows = await session.scalars(
        select(DavObject)
        .where(
            DavObject.collection_id.in_(ids),
            DavObject.deleted.is_(False),
            DavObject.component.in_(("VEVENT", "VTODO")),
            or_(
                DavObject.summary.ilike(like, escape="\\"), DavObject.data.ilike(like, escape="\\")
            ),
        )
        .limit(2000)
    )
    low = needle.casefold()
    now = datetime.now(UTC)
    hits: list[SearchHit] = []
    for o in rows:
        place = ical.event_text(o.data)["location"] if o.component == "VEVENT" else ""
        if low not in (o.summary or "").casefold() and low not in place.casefold():
            continue  # het stond ergens anders in de tekst (beschrijving, UID, ...)
        # Een taak zonder begin staat op zijn einddatum (DUE), anders op de laatste wijziging
        start = recur.aware(o.starts_at or o.ends_at or o.updated_at)
        hits.append(
            SearchHit(
                id=o.id,
                calendar_id=o.collection_id,
                component=o.component,
                summary=o.summary,
                starts_at=start,
                ends_at=recur.aware(o.ends_at) if o.ends_at else start,
                all_day=_all_day(o),
                repeats=_repeats(o),
                location=place[:300],
            )
        )
    coming = sorted((h for h in hits if h.ends_at >= now), key=lambda h: h.starts_at)
    past = sorted((h for h in hits if h.ends_at < now), key=lambda h: h.starts_at, reverse=True)
    return (coming + past)[:MAX_HITS]


BDAY = re.compile(r"^(?:(\d{4})|--)-?(\d{2})-?(\d{2})")


def birthday_of(data: str) -> tuple[int | None, int, int] | None:
    """BDAY uit een vCard: (jaar of None, maand, dag). 19900707, 1990-07-07, --0707 en
    1990-07-07T00:00:00Z mogen; 1604 (iOS zonder jaar) telt als geen jaar."""
    for line in ical.unfold(data):
        name, params, value = ical.split(line)
        if name.rsplit(".", 1)[-1] != "BDAY":
            continue
        m = BDAY.match(value.strip())
        if not m:
            return None
        year = int(m.group(1)) if m.group(1) else None
        month, day = int(m.group(2)), int(m.group(3))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return None
        if year is not None and (year <= 1604 or params.get("X-APPLE-OMIT-YEAR")):
            year = None
        return year, month, day
    return None


async def _birthdays(session, user, start: datetime, end: datetime) -> list[EventOut]:
    """De verjaardagen uit de eigen en gedeelde adresboeken die in [start, end) vallen, als
    afspraak van een hele dag."""
    books = list(await _calendars(session, user, "addressbook"))
    rows = await session.scalars(
        select(DavObject).where(
            DavObject.collection_id.in_(books),
            DavObject.deleted.is_(False),
            DavObject.data.contains("BDAY"),
        )
    )
    out: list[EventOut] = []
    for o in rows:
        born = birthday_of(o.data)
        if born is None:
            continue
        year, month, day = born
        for y in range(start.year - 1, end.year + 1):
            try:
                at = date(y, month, day)
            except ValueError:
                if (month, day) != (2, 29):
                    continue
                at = date(y, 2, 28)  # 29 februari, in een gewoon jaar op de 28e
            begin = datetime(at.year, at.month, at.day, tzinfo=UTC)
            if not (begin < end and begin + timedelta(days=1) > start):
                continue
            if year is not None and y < year:
                continue
            out.append(
                EventOut(
                    id=o.id,
                    calendar_id=o.collection_id,
                    component="BDAY",
                    summary=o.summary or o.name,
                    starts_at=begin,
                    ends_at=begin + timedelta(days=1),
                    all_day=True,
                    repeats=True,
                    age=y - year if year is not None else None,
                )
            )
    return out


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
    books = list(await _calendars(session, user, "addressbook"))
    query = select(DavObject).where(
        DavObject.collection_id.in_(books), DavObject.deleted.is_(False)
    )
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(DavObject.summary.ilike(like, escape="\\"))
    rows = await session.scalars(
        query.order_by(DavObject.summary, DavObject.name).limit(MAX_CONTACTS)
    )
    return sorted((_contact(o) for o in rows), key=lambda c: c.name.casefold())


# --- Afspraken maken en wijzigen (BACKLOG punt 17) ---------------------------------------------


class EventIn(BaseModel):
    calendar_id: uuid.UUID
    summary: str = Field(min_length=1, max_length=300)
    start: datetime
    end: datetime
    all_day: bool = False
    location: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=4000)


class EventDetail(EventOut):
    location: str
    description: str
    etag: str
    # Maakt de web-app hem zelf aan of wijzigt hij hem: een VEVENT zonder herhaling
    editable: bool


def _repeats(o: DavObject) -> bool:
    return "\nRRULE" in o.data or "\rRRULE" in o.data


def _detail(o: DavObject, read_only: bool = False) -> EventDetail:
    text = ical.event_text(o.data)
    repeats = _repeats(o)
    return EventDetail(
        id=o.id,
        calendar_id=o.collection_id,
        component=o.component,
        summary=o.summary,
        starts_at=o.starts_at or datetime.min,
        ends_at=o.ends_at or o.starts_at or datetime.min,
        all_day=_all_day(o),
        repeats=repeats,
        location=text["location"],
        description=text["description"],
        etag=o.etag,
        editable=o.component == "VEVENT" and not repeats and not read_only,
    )


async def _own_event(session, user, event_id: uuid.UUID) -> tuple[DavCollection, DavObject]:
    """Een afspraak in een eigen of gedeelde agenda; schrijven in een agenda die je alleen mag
    lezen, weigert caldav.store_object."""
    calendars = await _calendars(session, user)
    o = await session.scalar(
        select(DavObject).where(
            DavObject.id == event_id,
            DavObject.deleted.is_(False),
            DavObject.collection_id.in_(list(calendars)),
        )
    )
    if o is None:
        raise fail(404, "not_found", "Die afspraak bestaat niet")
    return calendars[o.collection_id], o


async def _own_calendar(session, user, calendar_id: uuid.UUID) -> DavCollection:
    c = await _own_calendar_any(session, user, calendar_id)
    if "VEVENT" not in c.components.split(","):
        raise fail(
            422, "invalid_input", "In deze agenda passen geen afspraken", field="calendar_id"
        )
    return c


async def _own_calendar_any(session, user, calendar_id: uuid.UUID) -> DavCollection:
    """Een agenda waarin je mag schrijven (eigen, of gedeeld om te bewerken)."""
    c = (await _calendars(session, user)).get(calendar_id)
    if c is None:
        raise fail(404, "not_found", "Die agenda bestaat niet")
    if caldav.access_of(c) == "read":
        message = caldav.SUBSCRIPTION if c.source_url else caldav.SHARED_READ
        raise fail(422, "agenda_read_only", message, field="calendar_id")
    return c


def _check_times(body: EventIn) -> None:
    if body.start.tzinfo is None or body.end.tzinfo is None:
        raise fail(422, "invalid_input", "Geef begin en einde met tijdzone", field="start")
    if body.end < body.start:
        raise fail(422, "invalid_input", "Het einde ligt voor het begin", field="end")


def _dav_fail(exc: caldav.DavError):
    if exc.status == 403 and exc.message in (caldav.SUBSCRIPTION, caldav.SHARED_READ):
        return fail(422, "agenda_read_only", exc.message)
    if exc.status == 412:
        return fail(409, "agenda_changed", "De afspraak is intussen gewijzigd; laad opnieuw")
    if exc.status == 404:
        return fail(404, "not_found", "Die afspraak bestaat niet")
    return fail(422, "invalid_input", exc.message or "Dat kan niet in deze agenda")


@router.get("/events/{event_id}", response_model=EventDetail)
async def event(event_id: uuid.UUID, user: CurrentUser, session: Session) -> EventDetail:
    c, o = await _own_event(session, user, event_id)
    return _detail(o, caldav.access_of(c) == "read")


@router.post("/events", status_code=201, response_model=EventDetail)
async def create_event(
    body: EventIn, user: CurrentUser, session: Session, settings: Config
) -> EventDetail:
    _check_times(body)
    c = await _own_calendar(session, user, body.calendar_id)
    uid = f"{uuid.uuid4()}@platform"
    data = ical.build_event(
        uid,
        body.summary,
        body.start,
        body.end,
        all_day=body.all_day,
        location=body.location,
        description=body.description,
    )
    name = f"{uid.split('@')[0]}.ics"
    try:
        await caldav.store_object(session, settings, c, name, data, if_none_match="*")
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    o = await caldav.live_object(session, c, name)
    assert o is not None
    return _detail(o)


@router.put("/events/{event_id}", response_model=EventDetail)
async def update_event(
    event_id: uuid.UUID,
    body: EventIn,
    user: CurrentUser,
    session: Session,
    settings: Config,
    if_match: Annotated[str | None, Header()] = None,
) -> EventDetail:
    _check_times(body)
    c, o = await _own_event(session, user, event_id)
    if o.component != "VEVENT" or _repeats(o):
        raise fail(409, "agenda_repeats", "Wijzig een herhalende afspraak of taak in je app")
    if body.calendar_id != c.id:
        raise fail(422, "invalid_input", "Een afspraak verhuizen kan niet", field="calendar_id")
    try:
        data = ical.edit_event(
            o.data,
            body.summary,
            body.start,
            body.end,
            all_day=body.all_day,
            location=body.location,
            description=body.description,
        )
    except ValueError as exc:
        raise fail(409, "agenda_repeats", "Wijzig deze afspraak in je app") from exc
    name = o.name
    try:
        await caldav.store_object(session, settings, c, name, data, if_match=if_match or "*")
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    fresh = await caldav.live_object(session, c, name)
    assert fresh is not None
    return _detail(fresh)


@router.delete("/events/{event_id}", status_code=204)
async def delete_event(
    event_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    if_match: Annotated[str | None, Header()] = None,
) -> Response:
    c, o = await _own_event(session, user, event_id)
    try:
        await caldav.remove_object(session, c, o.name, if_match)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Contacten maken en wijzigen (BACKLOG punt 18) ----------------------------------------------


class ContactIn(BaseModel):
    addressbook_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    emails: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=10)
    phones: list[Annotated[str, Field(max_length=60)]] = Field(default=[], max_length=10)
    org: str = Field(default="", max_length=200)


class ContactDetail(ContactOut):
    etag: str


def _contact_detail(o: DavObject) -> ContactDetail:
    return ContactDetail(**_contact(o).model_dump(), etag=o.etag)


async def _own_contact(session, user, contact_id: uuid.UUID) -> tuple[DavCollection, DavObject]:
    """Een contact in een eigen of gedeeld adresboek (BACKLOG punt 35); schrijven met alleen
    leesrecht weigert caldav.store_object."""
    books = await _calendars(session, user, "addressbook")
    o = await session.scalar(
        select(DavObject).where(
            DavObject.id == contact_id,
            DavObject.deleted.is_(False),
            DavObject.collection_id.in_(list(books)),
        )
    )
    if o is None:
        raise fail(404, "not_found", "Dat contact bestaat niet")
    return books[o.collection_id], o


async def _own_book(session, user, book_id: uuid.UUID) -> DavCollection:
    c = (await _calendars(session, user, "addressbook")).get(book_id)
    if c is None:
        raise fail(404, "not_found", "Dat adresboek bestaat niet")
    if caldav.access_of(c) == "read":
        raise fail(422, "agenda_read_only", caldav.SHARED_READ, field="addressbook_id")
    return c


def _clean(body: ContactIn) -> tuple[str, list[str], list[str], str]:
    name = " ".join(body.name.split())
    if not name:
        raise fail(422, "invalid_input", "Geef een naam", field="name")
    emails = [m.strip() for m in body.emails if m.strip()]
    phones = [p.strip() for p in body.phones if p.strip()]
    return name, emails, phones, body.org.strip()


@router.get("/contacts/{contact_id}", response_model=ContactDetail)
async def contact(contact_id: uuid.UUID, user: CurrentUser, session: Session) -> ContactDetail:
    _c, o = await _own_contact(session, user, contact_id)
    return _contact_detail(o)


@router.post("/contacts", status_code=201, response_model=ContactDetail)
async def create_contact(
    body: ContactIn, user: CurrentUser, session: Session, settings: Config
) -> ContactDetail:
    name, emails, phones, org = _clean(body)
    c = await _own_book(session, user, body.addressbook_id)
    uid = str(uuid.uuid4())
    data = ical.build_card(uid, name, emails, phones, org)
    file = f"{uid}.vcf"
    try:
        await caldav.store_object(session, settings, c, file, data, if_none_match="*")
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    o = await caldav.live_object(session, c, file)
    assert o is not None
    return _contact_detail(o)


@router.put("/contacts/{contact_id}", response_model=ContactDetail)
async def update_contact(
    contact_id: uuid.UUID,
    body: ContactIn,
    user: CurrentUser,
    session: Session,
    settings: Config,
    if_match: Annotated[str | None, Header()] = None,
) -> ContactDetail:
    name, emails, phones, org = _clean(body)
    c, o = await _own_contact(session, user, contact_id)
    if body.addressbook_id != c.id:
        raise fail(422, "invalid_input", "Een contact verhuizen kan niet", field="addressbook_id")
    try:
        data = ical.edit_card(o.data, name, emails, phones, org)
    except ValueError as exc:
        raise fail(422, "invalid_input", "Dit contact kan de web-app niet lezen") from exc
    file = o.name
    try:
        await caldav.store_object(session, settings, c, file, data, if_match=if_match or "*")
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    fresh = await caldav.live_object(session, c, file)
    assert fresh is not None
    return _contact_detail(fresh)


@router.delete("/contacts/{contact_id}", status_code=204)
async def delete_contact(
    contact_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    if_match: Annotated[str | None, Header()] = None,
) -> Response:
    c, o = await _own_contact(session, user, contact_id)
    try:
        await caldav.remove_object(session, c, o.name, if_match)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Importeren en exporteren (BACKLOG punt 27) -------------------------------------------------

MAX_IMPORT = 10_000_000  # tekens


class ImportIn(BaseModel):
    data: str = Field(min_length=1, max_length=MAX_IMPORT)


class ImportOut(BaseModel):
    added: int
    updated: int
    # Wat niet paste (bijv. een taak in een agenda zonder taken), met het UID
    failed: list[str]


async def _own_collection(session, user, collection_id: uuid.UUID) -> DavCollection:
    for kind in ("calendar", "addressbook"):
        await caldav.collections(session, user, kind)
    c = await session.get(DavCollection, collection_id)
    if c is None or c.owner_id != user.id:
        raise fail(404, "not_found", "Die agenda of dat adresboek bestaat niet")
    return c


def _file_name(name: str, ext: str) -> str:
    safe = re.sub(r"[^\w .-]+", "", name, flags=re.UNICODE).strip() or "export"
    return f"{safe[:80]}.{ext}"


@router.get("/collections/{collection_id}/export")
async def export(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    c = await _own_collection(session, user, collection_id)
    rows = (
        await session.scalars(
            select(DavObject.data)
            .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
            .order_by(DavObject.name)
        )
    ).all()
    if c.kind == "calendar":
        body, media, ext = ical.join_calendar(list(rows), c.name), "text/calendar", "ics"
    else:
        body, media, ext = ical.join_cards(list(rows)), "text/vcard", "vcf"
    name = _file_name(c.name, ext)
    return Response(
        body,
        media_type=f"{media}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/collections/{collection_id}/import", response_model=ImportOut)
async def import_items(
    collection_id: uuid.UUID,
    body: ImportIn,
    user: CurrentUser,
    session: Session,
    settings: Config,
) -> ImportOut:
    c = await _own_collection(session, user, collection_id)
    if c.source_url:
        raise fail(422, "agenda_read_only", caldav.SUBSCRIPTION)
    try:
        result = await agenda_takeover.import_text(session, settings, c, body.data)
    except agenda_takeover.TakeoverError as exc:
        raise fail(422, exc.code, str(exc), field="data") from exc
    return ImportOut(added=result.added, updated=result.updated, failed=result.failed[:100])


class TakeoverIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    # Een nieuwe (of de gelijknamige) eigen agenda; leeg = de naam uit de bron of "Agenda"
    name: str | None = Field(default=None, max_length=200)
    # Of in deze bestaande eigen agenda
    calendar_id: uuid.UUID | None = None


class TakeoverOut(ImportOut):
    calendar_id: uuid.UUID
    calendar_name: str


@router.post("/takeover", response_model=TakeoverOut)
async def takeover(
    body: TakeoverIn, user: CurrentUser, session: Session, settings: Config
) -> TakeoverOut:
    """Een andere agenda-app overnemen via haar iCal-adres (app/agenda_takeover.py): één keer
    ophalen, alles als gewone afspraken en taken. Opnieuw doen dubbelt niets. Een adres in het
    eigen netwerk (zoals de losse Agenda-app) alleen voor een beheerder."""
    try:
        c, result = await agenda_takeover.takeover(
            session,
            settings,
            user,
            body.url,
            name=body.name,
            calendar_id=body.calendar_id,
            allow_lan=user.role == "admin",
        )
    except agenda_takeover.TakeoverError as exc:
        status = 404 if exc.code == "not_found" else 422
        raise fail(status, exc.code, str(exc), field="url") from exc
    return TakeoverOut(
        added=result.added,
        updated=result.updated,
        failed=result.failed[:100],
        calendar_id=c.id,
        calendar_name=c.name,
    )


# --- Taken (BACKLOG punt 28) --------------------------------------------------------------------

MAX_TASKS = 1000


class TaskOut(BaseModel):
    id: uuid.UUID
    calendar_id: uuid.UUID
    summary: str
    # "2026-12-05" of een tijd in ISO; null zonder datum
    due: str | None
    done: bool
    etag: str


class TaskIn(BaseModel):
    calendar_id: uuid.UUID
    summary: str = Field(min_length=1, max_length=300)
    due: date | None = None


class TaskDone(BaseModel):
    done: bool


def _task(o: DavObject, settings: Settings) -> TaskOut | None:
    info = ical.todo_info(o.data, settings.timezone)
    if info is None:
        return None
    return TaskOut(
        id=o.id,
        calendar_id=o.collection_id,
        summary=info.summary,
        due=info.due,
        done=info.done,
        etag=o.etag,
    )


@router.get("/tasks", response_model=list[TaskOut])
async def tasks(user: CurrentUser, session: Session, settings: Config) -> list[TaskOut]:
    own = list(await _calendars(session, user))
    rows = (
        await session.scalars(
            select(DavObject)
            .where(
                DavObject.collection_id.in_(own),
                DavObject.deleted.is_(False),
                DavObject.component == "VTODO",
            )
            .order_by(DavObject.name)
            .limit(MAX_TASKS)
        )
    ).all()
    out = [t for o in rows if (t := _task(o, settings)) is not None]
    out.sort(key=lambda t: (t.done, t.due is None, t.due or "", t.summary.casefold()))
    return out


async def _own_task(session, user, task_id: uuid.UUID) -> tuple[DavCollection, DavObject]:
    calendars = await _calendars(session, user)
    o = await session.scalar(
        select(DavObject).where(
            DavObject.id == task_id,
            DavObject.deleted.is_(False),
            DavObject.component == "VTODO",
            DavObject.collection_id.in_(list(calendars)),
        )
    )
    if o is None:
        raise fail(404, "not_found", "Die taak bestaat niet")
    return calendars[o.collection_id], o


@router.post("/tasks", status_code=201, response_model=TaskOut)
async def create_task(
    body: TaskIn, user: CurrentUser, session: Session, settings: Config
) -> TaskOut:
    summary = " ".join(body.summary.split())
    if not summary:
        raise fail(422, "invalid_input", "Geef een titel", field="summary")
    c = await _own_calendar_any(session, user, body.calendar_id)
    if "VTODO" not in c.components.split(","):
        raise fail(422, "invalid_input", "In deze agenda passen geen taken", field="calendar_id")
    uid = str(uuid.uuid4())
    name = f"{uid}.ics"
    try:
        await caldav.store_object(
            session, settings, c, name, ical.build_todo(uid, summary, body.due), if_none_match="*"
        )
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    o = await caldav.live_object(session, c, name)
    assert o is not None
    task = _task(o, settings)
    assert task is not None
    return task


@router.put("/tasks/{task_id}/done", response_model=TaskOut)
async def set_done(
    task_id: uuid.UUID,
    body: TaskDone,
    user: CurrentUser,
    session: Session,
    settings: Config,
    if_match: Annotated[str | None, Header()] = None,
) -> TaskOut:
    c, o = await _own_task(session, user, task_id)
    name = o.name
    try:
        data = ical.set_todo_done(o.data, body.done)
        await caldav.store_object(session, settings, c, name, data, if_match=if_match)
    except ValueError as exc:
        raise fail(422, "invalid_input", "Dat is geen taak") from exc
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    fresh = await caldav.live_object(session, c, name)
    assert fresh is not None
    task = _task(fresh, settings)
    assert task is not None
    return task


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(
    task_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    if_match: Annotated[str | None, Header()] = None,
) -> Response:
    c, o = await _own_task(session, user, task_id)
    try:
        await caldav.remove_object(session, c, o.name, if_match)
    except caldav.DavError as exc:
        raise _dav_fail(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Abonnementen (BACKLOG punt 34) -------------------------------------------------------------


COLOR = r"^#[0-9a-fA-F]{6}$"
Minutes = Annotated[int, Field(ge=subscriptions.MIN_MINUTES, le=subscriptions.MAX_MINUTES)]


class SubscribeIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    name: str | None = Field(default=None, max_length=200)
    color: str | None = Field(default=None, pattern=COLOR)
    refresh_minutes: Minutes | None = None


class CollectionEdit(BaseModel):
    """Naam, kleur en (bij een abonnement) verversinterval van een eigen agenda."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    color: str | None = Field(default=None, pattern=COLOR)
    refresh_minutes: Minutes | None = None


def _minutes(c: DavCollection) -> int | None:
    if not c.source_url:
        return None
    return int(subscriptions.interval(c).total_seconds() // 60)


def _out(c: DavCollection, items: int) -> CollectionOut:
    return CollectionOut(
        id=c.id,
        kind="calendar",
        name=c.name,
        color=c.color,
        items=items,
        source_url=c.source_url,
        refreshed_at=c.refreshed_at,
        refresh_error=c.refresh_error,
        refresh_minutes=_minutes(c),
    )


async def refuse_twice(session, user, url: str, field: str = "url") -> None:
    """Hetzelfde adres nog eens abonneren gaf elke afspraak dubbel (webcheck 14/12: de
    afvalkalender stond twee keer in de agenda): 409 agenda_subscription_exists."""
    name = await session.scalar(
        select(DavCollection.name).where(
            DavCollection.owner_id == user.id, DavCollection.source_url == url
        )
    )
    if name is not None:
        raise fail(
            409,
            "agenda_subscription_exists",
            f"Je hebt dit al als abonnement: {name}",
            name=name,
            field=field,
        )


def _subscribe_fail(exc: subscriptions.SubscribeError):
    return fail(422, "agenda_subscribe_failed", str(exc), field="url")


@router.post("/subscriptions", status_code=201, response_model=CollectionOut)
async def subscribe(
    body: SubscribeIn, user: CurrentUser, session: Session, settings: Config
) -> CollectionOut:
    """Een iCal-adres als agenda die alleen leest; meteen opgehaald (een fout: 422
    agenda_subscribe_failed, en dan wordt er niets bewaard). Daarna elk uur. Hooguit
    subscriptions.PER_USER per gebruiker (BACKLOG punt 40): 422 too_many."""
    count = await session.scalar(
        select(func.count())
        .select_from(DavCollection)
        .where(DavCollection.owner_id == user.id, DavCollection.source_url.is_not(None))
    )
    if (count or 0) >= subscriptions.PER_USER:
        limit = subscriptions.PER_USER
        raise fail(422, "too_many", f"Hooguit {limit} abonnementen", max=limit, field="url")
    try:
        url = subscriptions.clean_url(body.url)
        await refuse_twice(session, user, url)
        # Eerst kijken of er een agenda staat, voor er iets bewaard wordt
        text = await subscriptions.fetch(url, allow_lan=user.role == "admin")
    except subscriptions.SubscribeError as exc:
        raise _subscribe_fail(exc) from exc
    if "BEGIN:VCALENDAR" not in text.upper():
        raise fail(
            422, "agenda_subscribe_failed", "Op dat adres staat geen agenda (iCal)", field="url"
        )
    await caldav.collections(session, user, "calendar")
    name = (body.name or "").strip() or (
        ical.calendar_name(text) or urlsplit(url).hostname or "Abonnement"
    )
    c = DavCollection(
        owner_id=user.id,
        kind="calendar",
        slug=f"abonnement-{uuid.uuid4().hex[:12]}",
        name=name[:200],
        color=body.color,
        components="VEVENT,VTODO",
        seq=0,
        source_url=url,
        refresh_minutes=body.refresh_minutes,
    )
    session.add(c)
    await session.commit()
    try:
        items = await subscriptions.refresh(session, settings, c, allow_lan=user.role == "admin")
    except subscriptions.SubscribeError as exc:
        await session.delete(c)
        await session.commit()
        raise _subscribe_fail(exc) from exc
    return _out(c, items)


@router.post("/collections/{collection_id}/refresh", response_model=CollectionOut)
async def refresh(
    collection_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> CollectionOut:
    c = await _own_collection(session, user, collection_id)
    if not c.source_url:
        raise fail(404, "not_found", "Dat is geen abonnement")
    try:
        await subscriptions.refresh(session, settings, c, allow_lan=user.role == "admin")
    except subscriptions.SubscribeError as exc:
        raise _subscribe_fail(exc) from exc
    return _out(c, await caldav.count_objects(session, c))


@router.patch("/collections/{collection_id}", response_model=CollectionOut)
async def edit_collection(
    collection_id: uuid.UUID, body: CollectionEdit, user: CurrentUser, session: Session
) -> CollectionOut:
    """Naam en kleur van een eigen agenda of abonnement wijzigen, en bij een abonnement hoe
    vaak het ververst. Kleur leeg laten = niets wijzigen; een lege tekst "" kan niet."""
    c = await _own_collection(session, user, collection_id)
    if body.refresh_minutes is not None and not c.source_url:
        raise fail(
            422,
            "agenda_not_subscription",
            "Alleen een abonnement ververst",
            field="refresh_minutes",
        )
    if body.name is not None:
        c.name = body.name.strip()[:200] or c.name
    if body.color is not None:
        c.color = body.color
    if body.refresh_minutes is not None:
        c.refresh_minutes = body.refresh_minutes
    c.updated_at = datetime.now(UTC)
    await session.commit()
    return _out(c, await caldav.count_objects(session, c))


@router.delete("/collections/{collection_id}", status_code=204)
async def unsubscribe(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    """Een abonnement weghalen (met wat het ophaalde). Een eigen agenda of adresboek weghalen
    doe je in je agenda-app."""
    c = await _own_collection(session, user, collection_id)
    if not c.source_url:
        raise fail(422, "agenda_read_only", "Alleen een abonnement kan hier weg")
    await session.delete(c)
    await session.commit()


# --- Agenda's delen (BACKLOG punt 14) -----------------------------------------------------------


class CalendarShareIn(BaseModel):
    user_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    permission: Literal["read", "write"] = "read"


class CalendarShareOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    group_id: uuid.UUID | None
    name: str
    permission: str


async def _own_plain_calendar(session, user, calendar_id: uuid.UUID) -> DavCollection:
    """Een eigen agenda of (BACKLOG punt 35) eigen adresboek, om te delen."""
    return await _own_collection(session, user, calendar_id)


async def _shares_out(session, c: DavCollection) -> list[CalendarShareOut]:
    rows = (
        await session.execute(
            select(DavShare, User.display_name, Group.name)
            .outerjoin(User, User.id == DavShare.grantee_id)
            .outerjoin(Group, Group.id == DavShare.group_id)
            .where(DavShare.collection_id == c.id)
            .order_by(DavShare.created_at)
        )
    ).all()
    return [
        CalendarShareOut(
            id=sh.id,
            user_id=sh.grantee_id,
            group_id=sh.group_id,
            name=user_name or group_name or "",
            permission=sh.permission,
        )
        for sh, user_name, group_name in rows
    ]


@router.get("/collections/{collection_id}/shares", response_model=list[CalendarShareOut])
async def calendar_shares(
    collection_id: uuid.UUID, user: CurrentUser, session: Session
) -> list[CalendarShareOut]:
    c = await _own_plain_calendar(session, user, collection_id)
    return await _shares_out(session, c)


@router.post(
    "/collections/{collection_id}/shares", status_code=201, response_model=list[CalendarShareOut]
)
async def share_calendar(
    collection_id: uuid.UUID, body: CalendarShareIn, user: CurrentUser, session: Session
) -> list[CalendarShareOut]:
    """Delen met één gebruiker of groep, om te lezen of te bewerken. Bestaat de deling al, dan
    krijgt ze het nieuwe recht. Een abonnement deel je altijd om te lezen. Geeft alle
    delingen van de agenda. De ander krijgt een melding."""
    c = await _own_plain_calendar(session, user, collection_id)
    if (body.user_id is None) == (body.group_id is None):
        raise fail(422, "invalid_input", "Kies één gebruiker of één groep", field="user_id")
    if body.user_id == user.id:
        raise fail(422, "self", "Met jezelf delen hoeft niet: het is al van jou")
    if body.user_id is not None and await session.get(User, body.user_id) is None:
        raise fail(404, "user_not_found", "Gebruiker niet gevonden")
    if body.group_id is not None and await session.get(Group, body.group_id) is None:
        raise fail(404, "group_not_found", "Groep niet gevonden")
    permission = "read" if c.source_url else body.permission
    target = (
        DavShare.grantee_id == body.user_id
        if body.user_id is not None
        else DavShare.group_id == body.group_id
    )
    share = await session.scalar(select(DavShare).where(DavShare.collection_id == c.id, target))
    new = share is None
    if share is None:
        share = DavShare(
            collection_id=c.id,
            grantee_id=body.user_id,
            group_id=body.group_id,
            permission=permission,
        )
        session.add(share)
    share.permission = permission
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise fail(409, "already_shared", "Al gedeeld met deze persoon of groep") from None
    if new:
        if body.user_id is not None:
            receivers = [body.user_id]
        else:
            receivers = list(
                await session.scalars(
                    select(GroupMember.user_id).where(GroupMember.group_id == body.group_id)
                )
            )
        await notify.add(
            session,
            [r for r in receivers if r != user.id],
            "share",
            {"name": c.name, "kind": c.kind, "by": user.display_name},
            "/agenda",
        )
    return await _shares_out(session, c)


@router.delete("/shares/{share_id}", status_code=204)
async def unshare_calendar(share_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    """De eigenaar stopt een deling, of wie de agenda kreeg, verlaat hem (alleen een deling
    met hemzelf; een groep verlaat je niet zo)."""
    share = await session.get(DavShare, share_id)
    c = await session.get(DavCollection, share.collection_id) if share else None
    if share is None or c is None or (c.owner_id != user.id and share.grantee_id != user.id):
        raise fail(404, "not_found", "Die deling bestaat niet")
    await session.delete(share)
    await session.commit()


@router.delete("/collections/{collection_id}/share", status_code=204)
async def leave(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    """Een agenda of adresboek dat iemand met jou deelde, verlaten (BACKLOG punt 36). Alleen
    een deling met jou zelf; gedeeld via een groep: 422 via_group (vraag de eigenaar)."""
    share = await session.scalar(
        select(DavShare).where(
            DavShare.collection_id == collection_id, DavShare.grantee_id == user.id
        )
    )
    if share is None:
        shared = await session.scalar(
            select(DavShare.id)
            .join(GroupMember, GroupMember.group_id == DavShare.group_id)
            .where(DavShare.collection_id == collection_id, GroupMember.user_id == user.id)
        )
        if shared is not None:
            raise fail(422, "via_group", "Dit is met een groep gedeeld; vraag de eigenaar")
        raise fail(404, "not_found", "Die deling bestaat niet")
    await session.delete(share)
    await session.commit()
