"""Het iCal-adres van een agenda, alleen lezen en zonder inloggen (plugin agenda,
docs/agenda-plugin.md). Voor een homepagina, een widget of een andere agenda-app die alleen een
iCal-adres kan volgen; vervangt de feed /ics van de losse Agenda-app.

GET    /api/v1/agenda/collections/{id}/feed   → FeedOut {path}: het adres, of path null
POST   /api/v1/agenda/collections/{id}/feed   → FeedOut: een nieuwe sleutel (het oude adres werkt
                                                dan niet meer)
DELETE /api/v1/agenda/collections/{id}/feed   → 204: geen feed meer
GET    /ics/{gebruiker}/{slug}.ics?key=…          → de hele agenda als .ics (afspraken en taken, met
                                                hun herhalingen); ETag op de teller van de
                                                agenda, dus 304 zolang er niets veranderde

Alleen voor je eigen agenda (geen abonnement, geen adresboek). Een verkeerde of ontbrekende
sleutel geeft 404, net als een gebruiker of agenda die niet bestaat: het adres zegt niets over wie
er bestaat. De sleutel staat in ?key=, die de toegangslog al maskeert (app.main.SECRET_PARAMS).
"""

from __future__ import annotations

import hmac
import secrets
import uuid

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel
from sqlalchemy import select

from app import ical
from app.db import Session
from app.errors import fail
from app.models import DavCollection, DavObject, User
from app.routers import caldav
from app.security import CurrentUser

router = APIRouter()


class FeedOut(BaseModel):
    # Het pad met de sleutel (de web-app zet het adres van de server ervoor), of null
    path: str | None


def username(user: User) -> str:
    """De gebruikersnaam in het adres: het deel van het e-mailadres vóór de @ ("jonas")."""
    return user.email.split("@", 1)[0]


def feed_path(user: User, c: DavCollection) -> str | None:
    if not c.feed_key:
        return None
    return f"/ics/{username(user)}/{c.slug}.ics?key={c.feed_key}"


async def _own_calendar(session, user: User, collection_id: uuid.UUID) -> DavCollection:
    await caldav.collections(session, user, "calendar")
    c = await session.get(DavCollection, collection_id)
    if c is None or c.owner_id != user.id or c.kind != "calendar":
        raise fail(404, "not_found", "Die agenda bestaat niet")
    if c.source_url:
        raise fail(422, "agenda_feed_subscription", "Een abonnement heeft al een eigen adres")
    return c


@router.get(
    "/api/v1/agenda/collections/{collection_id}/feed", response_model=FeedOut, tags=["agenda"]
)
async def get_feed(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> FeedOut:
    c = await _own_calendar(session, user, collection_id)
    return FeedOut(path=feed_path(user, c))


@router.post(
    "/api/v1/agenda/collections/{collection_id}/feed", response_model=FeedOut, tags=["agenda"]
)
async def new_feed(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> FeedOut:
    """Een nieuwe sleutel; een vorige werkt meteen niet meer."""
    c = await _own_calendar(session, user, collection_id)
    c.feed_key = secrets.token_urlsafe(24)
    await session.commit()
    return FeedOut(path=feed_path(user, c))


@router.delete("/api/v1/agenda/collections/{collection_id}/feed", status_code=204, tags=["agenda"])
async def stop_feed(collection_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    c = await _own_calendar(session, user, collection_id)
    c.feed_key = None
    await session.commit()


def _missing() -> Response:
    return Response("Niet gevonden\n", status_code=404, media_type="text/plain; charset=utf-8")


@router.api_route("/ics/{login}/{name}", methods=["GET", "HEAD"], include_in_schema=False)
async def feed(
    login: str,
    name: str,
    session: Session,
    key: str = "",
    if_none_match: str | None = Header(default=None),
) -> Response:
    slug = name.removesuffix(".ics")
    if not key or slug == name:
        return _missing()
    # De sleutel is uniek (0042): die zoekt de agenda; gebruikersnaam (of het hele e-mailadres)
    # en agenda moeten er dan bij passen. Twee gebruikers met dezelfde naam vóór de @ botsen zo
    # nooit
    row = (
        await session.execute(
            select(DavCollection, User.email, User.disabled_at)
            .join(User, User.id == DavCollection.owner_id)
            .where(DavCollection.feed_key == key, DavCollection.kind == "calendar")
        )
    ).first()
    if row is None:
        return _missing()
    c, email, disabled_at = row
    login = login.lower()
    if (
        disabled_at is not None
        or c.slug != slug
        or login not in (email.lower(), email.split("@", 1)[0].lower())
        or not hmac.compare_digest(c.feed_key or "", key)
    ):
        return _missing()
    etag = caldav.ctag(c)
    headers = {"ETag": etag, "Cache-Control": "private, max-age=300"}
    if if_none_match is not None and caldav.match_header(if_none_match, etag.strip('"')):
        return Response(status_code=304, headers=headers)
    rows = (
        await session.scalars(
            select(DavObject.data)
            .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
            .order_by(DavObject.name)
        )
    ).all()
    body = ical.join_calendar(list(rows), c.name)
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={**headers, "Content-Disposition": f'inline; filename="{c.slug}.ics"'},
    )
