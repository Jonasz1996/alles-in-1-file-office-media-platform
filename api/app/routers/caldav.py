"""Agenda en contacten: CalDAV (RFC 4791) en CardDAV (RFC 6352), eigen code (BACKLOG punt 11).

Vervangt Nextcloud Agenda en Contacten. Adressen zoals bij Nextcloud, zodat DAVx⁵, Thunderbird,
iOS/macOS en de Nextcloud-apps ze vanzelf vinden (via /.well-known/caldav en /carddav):

    /remote.php/dav/principals/users/<login>/                de gebruiker (principal)
    /remote.php/dav/calendars/<login>/                       zijn agenda's
    /remote.php/dav/calendars/<login>/<agenda>/<naam>.ics    één afspraak of taak
    /remote.php/dav/addressbooks/users/<login>/              zijn adresboeken
    /remote.php/dav/addressbooks/users/<login>/<boek>/<naam>.vcf

Inloggen met een app-wachtwoord, zoals WebDAV (app/nc/auth.py). Alleen eigen agenda's en
adresboeken; delen komt later. Bij de eerste keer krijgt elke gebruiker een agenda "Persoonlijk"
en een adresboek "Contacten".

Wat werkt: PROPFIND (diepte 0 en 1), REPORT calendar-multiget, addressbook-multiget,
calendar-query en addressbook-query (filter alleen op het soort onderdeel, niet op tijd: de
client filtert zelf verder), sync-collection; GET, PUT en DELETE met If-Match en
If-None-Match; MKCALENDAR en MKCOL (nieuwe agenda of adresboek); PROPPATCH van naam, kleur en
beschrijving; DELETE van een hele agenda of adresboek.
"""

from __future__ import annotations

import hashlib
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Annotated
from urllib.parse import quote, unquote, urlparse
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import ical
from app.config import Settings, get_settings
from app.db import Session
from app.models import DavCollection, DavObject, DavShare, GroupMember, User
from app.nc.auth import app_password_user, matches

router = APIRouter(include_in_schema=False)
Settings_ = Annotated[Settings, Depends(get_settings)]

D, C, CARD, CS, IC = (
    "DAV:",
    "urn:ietf:params:xml:ns:caldav",
    "urn:ietf:params:xml:ns:carddav",
    "http://calendarserver.org/ns/",
    "http://apple.com/ns/ical/",
)
NS = (
    'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" '
    'xmlns:card="urn:ietf:params:xml:ns:carddav" xmlns:cs="http://calendarserver.org/ns/" '
    'xmlns:ical="http://apple.com/ns/ical/"'
)
PREFIX = {D: "d", C: "c", CARD: "card", CS: "cs", IC: "ical"}
METHODS = [
    "OPTIONS",
    "PROPFIND",
    "PROPPATCH",
    "REPORT",
    "GET",
    "HEAD",
    "PUT",
    "DELETE",
    "MKCALENDAR",
    "MKCOL",
]
HEADERS = {
    "DAV": "1, 3, extended-mkcol, calendar-access, addressbook",
    "Allow": ", ".join(METHODS),
}
MAX_OBJECT = 1024 * 1024
MAX_BODY = 256 * 1024
DEFAULTS = {
    "calendar": ("persoonlijk", "Persoonlijk", "#2e7d32"),
    "addressbook": ("contacten", "Contacten", None),
}
EXT = {"calendar": ".ics", "addressbook": ".vcf"}
MIME = {"calendar": "text/calendar; charset=utf-8", "addressbook": "text/vcard; charset=utf-8"}
SLUG = re.compile(r"^[A-Za-z0-9._@-]{1,100}$")
NAME = re.compile(r"^[^/\\]{1,255}$")


class DavError(Exception):
    def __init__(self, status: int, message: str = "", precondition: str | None = None):
        self.status, self.message, self.precondition = status, message, precondition


def error(status: int, message: str, precondition: str | None = None) -> Response:
    inner = f"<{precondition}/>" if precondition else ""
    body = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<d:error {NS}>{inner}'
        f"<d:message>{escape(message)}</d:message></d:error>"
    )
    return Response(body, status_code=status, media_type="application/xml; charset=utf-8")


def tag(el: ET.Element | str) -> tuple[str, str]:
    t = el.tag if isinstance(el, ET.Element) else el
    if t.startswith("{"):
        ns, _, local = t[1:].partition("}")
        return ns, local
    return "", t


def qname(ns: str, local: str) -> str:
    return f"{PREFIX[ns]}:{local}" if ns in PREFIX else f'x:{local} xmlns:x="{escape(ns)}"'


def ctag(c: DavCollection) -> str:
    return f'"{c.id.hex[:12]}-{c.seq}"'


def sync_token(c: DavCollection) -> str:
    return f"http://platform.local/ns/sync/{c.seq}"


def multistatus(responses: list[str], extra: str = "") -> Response:
    body = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<d:multistatus {NS}>'
        f"{''.join(responses)}{extra}</d:multistatus>"
    )
    return Response(body, status_code=207, media_type="application/xml; charset=utf-8")


def response(href: str, found: dict[tuple[str, str], str], missing: list[tuple[str, str]]) -> str:
    out = f"<d:response><d:href>{escape(href)}</d:href>"
    if found:
        props = "".join(
            f"<{qname(ns, n)}>{v}</{qname(ns, n).split(' ')[0]}>" if v else f"<{qname(ns, n)}/>"
            for (ns, n), v in found.items()
        )
        out += (
            f"<d:propstat><d:prop>{props}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>"
        )
    if missing:
        props = "".join(f"<{qname(ns, n)}/>" for ns, n in missing)
        out += (
            f"<d:propstat><d:prop>{props}</d:prop>"
            "<d:status>HTTP/1.1 404 Not Found</d:status></d:propstat>"
        )
    return out + "</d:response>"


def pick(
    available: dict[tuple[str, str], str], wanted: list[tuple[str, str]] | None
) -> tuple[dict[tuple[str, str], str], list[tuple[str, str]]]:
    """De gevraagde eigenschappen (None = allprop: alles behalve de inhoud)."""
    if wanted is None:
        return {
            k: v for k, v in available.items() if k[1] not in ("calendar-data", "address-data")
        }, []
    found = {k: available[k] for k in wanted if k in available}
    return found, [k for k in wanted if k not in available]


async def read_xml(request: Request) -> ET.Element | None:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise DavError(413, "Verzoek te groot")
    if not body.strip():
        return None
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise DavError(400, "Geen DTD")
    try:
        return ET.fromstring(body)
    except ET.ParseError as exc:
        raise DavError(400, "Ongeldige XML") from exc


def wanted_props(root: ET.Element | None) -> list[tuple[str, str]] | None:
    if root is None:
        return None
    prop = root.find(f"{{{D}}}prop")
    if prop is None:
        return None
    return [tag(child) for child in prop]


# --- Paden ---------------------------------------------------------------------------------------


def base(kind: str, login: str) -> str:
    if kind == "calendar":
        return f"/remote.php/dav/calendars/{quote(login, safe='@')}/"
    return f"/remote.php/dav/addressbooks/users/{quote(login, safe='@')}/"


def principal(login: str) -> str:
    return f"/remote.php/dav/principals/users/{quote(login, safe='@')}/"


def parts(path: str) -> list[str]:
    out = [unquote(p) for p in path.split("/") if p not in ("", ".")]
    if ".." in out:
        raise DavError(400, "Ongeldig pad")
    return out


async def collections(session: AsyncSession, user: User, kind: str) -> list[DavCollection]:
    """De agenda's of adresboeken van de gebruiker; de eerste keer één aanmaken."""
    rows = list(
        await session.scalars(
            select(DavCollection)
            .where(DavCollection.owner_id == user.id, DavCollection.kind == kind)
            .order_by(DavCollection.created_at, DavCollection.slug)
        )
    )
    if rows:
        return rows
    slug, name, color = DEFAULTS[kind]
    row = DavCollection(
        owner_id=user.id,
        kind=kind,
        slug=slug,
        name=name,
        color=color,
        components="VEVENT,VTODO" if kind == "calendar" else "",
        seq=0,
    )
    try:
        # In een savepoint: gaat het mis, dan blijft de rest van de sessie (en de gebruiker)
        # gewoon geldig
        async with session.begin_nested():
            session.add(row)
        await session.commit()
    except IntegrityError:
        # Tegelijk een ander verzoek dat hem ook aanmaakte (de web-app vraagt /agenda en de
        # afspraken van de maand tegelijk bij het eerste bezoek): dan die van hem
        return list(
            await session.scalars(
                select(DavCollection)
                .where(DavCollection.owner_id == user.id, DavCollection.kind == kind)
                .order_by(DavCollection.created_at, DavCollection.slug)
            )
        )
    return [row]


async def collection(
    session: AsyncSession, user: User, kind: str, slug: str
) -> DavCollection | None:
    await collections(session, user, kind)
    return await session.scalar(
        select(DavCollection).where(
            DavCollection.owner_id == user.id,
            DavCollection.kind == kind,
            DavCollection.slug == slug,
        )
    )


async def live_object(session: AsyncSession, c: DavCollection, name: str) -> DavObject | None:
    return await session.scalar(
        select(DavObject).where(
            DavObject.collection_id == c.id, DavObject.name == name, DavObject.deleted.is_(False)
        )
    )


# --- Eigenschappen -------------------------------------------------------------------------------


def principal_props(user: User, login: str) -> dict[tuple[str, str], str]:
    href = escape(principal(login))
    return {
        (D, "resourcetype"): "<d:principal/>",
        (D, "displayname"): escape(user.display_name),
        (D, "current-user-principal"): f"<d:href>{href}</d:href>",
        (D, "principal-URL"): f"<d:href>{href}</d:href>",
        (C, "calendar-home-set"): f"<d:href>{escape(base('calendar', login))}</d:href>",
        (CARD, "addressbook-home-set"): f"<d:href>{escape(base('addressbook', login))}</d:href>",
        (C, "calendar-user-address-set"): f"<d:href>mailto:{escape(user.email)}</d:href>",
        (D, "principal-collection-set"): "<d:href>/remote.php/dav/principals/</d:href>",
    }


PRIVILEGES = (
    "<d:privilege><d:all/></d:privilege><d:privilege><d:read/></d:privilege>"
    "<d:privilege><d:write/></d:privilege><d:privilege><d:write-properties/></d:privilege>"
    "<d:privilege><d:write-content/></d:privilege><d:privilege><d:bind/></d:privilege>"
    "<d:privilege><d:unbind/></d:privilege>"
)
# Een abonnement (BACKLOG punt 34): alleen lezen
READ_ONLY = "<d:privilege><d:read/></d:privilege>"
SUBSCRIPTION = "Dit is een abonnement: alleen lezen"


# Een gedeelde agenda (BACKLOG punt 14) staat bij de ander als gedeeld-<id>
SHARED = "gedeeld-"
SHARED_READ = "Je mag dit alleen lezen"


def view_slug(c: DavCollection) -> str:
    """Het laatste deel van het adres zoals deze gebruiker de agenda ziet."""
    view = getattr(c, "_view", None)
    return view[0] if view else c.slug


def access_of(c: DavCollection) -> str:
    """owner, write of read: wat deze gebruiker met de agenda mag (een abonnement: read)."""
    view = getattr(c, "_view", None)
    if c.source_url:
        return "read"
    return view[1] if view else "owner"


def owner_name_of(c: DavCollection) -> str | None:
    view = getattr(c, "_view", None)
    return view[2] if view else None


async def shared_with(session: AsyncSession, user: User, kind: str) -> list[DavCollection]:
    """De agenda's of adresboeken (BACKLOG punt 35) die anderen met deze gebruiker (of een
    groep van hem) deelden; het hoogste recht telt."""
    rows = (
        await session.execute(
            select(DavCollection, DavShare.permission, User.display_name)
            .join(DavShare, DavShare.collection_id == DavCollection.id)
            .join(User, User.id == DavCollection.owner_id)
            .outerjoin(GroupMember, GroupMember.group_id == DavShare.group_id)
            .where(
                DavCollection.kind == kind,
                DavCollection.owner_id != user.id,
                or_(DavShare.grantee_id == user.id, GroupMember.user_id == user.id),
            )
        )
    ).all()
    best: dict[uuid.UUID, DavCollection] = {}
    for c, permission, owner in rows:
        current = getattr(c, "_view", None) if c.id in best else None
        if current is None or permission == "write":
            c._view = (f"{SHARED}{c.id.hex}", permission, owner)  # type: ignore[attr-defined]
        best[c.id] = c
    return sorted(best.values(), key=lambda c: (c.name.lower(), c.id))


async def shared_one(
    session: AsyncSession, user: User, kind: str, slug: str
) -> DavCollection | None:
    if not slug.startswith(SHARED):
        return None
    for c in await shared_with(session, user, kind):
        if view_slug(c) == slug:
            return c
    return None


def object_name(uid: str, ext: str) -> str:
    """De bestandsnaam van een nieuw item met dit UID (importeren, abonnementen)."""
    return f"{re.sub(r'[^A-Za-z0-9_.-]', '-', uid)[:200]}.{ext}"


def home_props(user: User, login: str, kind: str) -> dict[tuple[str, str], str]:
    return {
        (D, "resourcetype"): "<d:collection/>",
        (D, "displayname"): escape(user.display_name),
        (D, "current-user-principal"): f"<d:href>{escape(principal(login))}</d:href>",
        (D, "owner"): f"<d:href>{escape(principal(login))}</d:href>",
        (D, "current-user-privilege-set"): PRIVILEGES,
    }


def collection_props(c: DavCollection, login: str) -> dict[tuple[str, str], str]:
    owner = f"<d:href>{escape(principal(login))}</d:href>"
    shared_by = owner_name_of(c)
    props: dict[tuple[str, str], str] = {
        (D, "displayname"): escape(f"{c.name} ({shared_by})" if shared_by else c.name),
        (CS, "getctag"): escape(ctag(c)),
        (D, "sync-token"): escape(sync_token(c)),
        (D, "owner"): owner,
        (D, "current-user-principal"): owner,
        (D, "current-user-privilege-set"): READ_ONLY if access_of(c) == "read" else PRIVILEGES,
        (D, "supported-report-set"): "".join(
            f"<d:supported-report><d:report><{r}/></d:report></d:supported-report>"
            for r in (
                ("c:calendar-multiget", "c:calendar-query", "d:sync-collection")
                if c.kind == "calendar"
                else ("card:addressbook-multiget", "card:addressbook-query", "d:sync-collection")
            )
        ),
    }
    if c.kind == "calendar":
        props[(D, "resourcetype")] = "<d:collection/><c:calendar/>"
        props[(C, "supported-calendar-component-set")] = "".join(
            f'<c:comp name="{escape(x)}"/>' for x in c.components.split(",") if x
        )
        props[(C, "calendar-description")] = escape(c.description or "")
        if c.color:
            props[(IC, "calendar-color")] = escape(c.color)
    else:
        props[(D, "resourcetype")] = "<d:collection/><card:addressbook/>"
        props[(CARD, "addressbook-description")] = escape(c.description or "")
        props[(CARD, "supported-address-data")] = (
            '<card:address-data-type content-type="text/vcard" version="3.0"/>'
            '<card:address-data-type content-type="text/vcard" version="4.0"/>'
        )
    return props


def object_props(o: DavObject, kind: str) -> dict[tuple[str, str], str]:
    data_key = (C, "calendar-data") if kind == "calendar" else (CARD, "address-data")
    return {
        (D, "resourcetype"): "",
        (D, "getetag"): escape(f'"{o.etag}"'),
        (D, "getcontenttype"): MIME[kind].split(";")[0],
        (D, "getcontentlength"): str(len(o.data.encode())),
        (D, "getlastmodified"): format_datetime(o.updated_at.astimezone(UTC), usegmt=True),
        data_key: escape(o.data),
    }


# --- Verzoeken -----------------------------------------------------------------------------------


async def propfind_home(
    request: Request, session: AsyncSession, user: User, login: str, kind: str
) -> Response:
    wanted = wanted_props(await read_xml(request))
    depth = request.headers.get("depth", "1")
    found, missing = pick(home_props(user, login, kind), wanted)
    out = [response(base(kind, login), found, missing)]
    if depth != "0":
        own = await collections(session, user, kind)
        for c in [*own, *await shared_with(session, user, kind)]:
            f, m = pick(collection_props(c, login), wanted)
            out.append(response(f"{base(kind, login)}{quote(view_slug(c))}/", f, m))
    return multistatus(out)


async def propfind_collection(
    request: Request, session: AsyncSession, c: DavCollection, login: str
) -> Response:
    wanted = wanted_props(await read_xml(request))
    depth = request.headers.get("depth", "1")
    href = f"{base(c.kind, login)}{quote(view_slug(c))}/"
    found, missing = pick(collection_props(c, login), wanted)
    out = [response(href, found, missing)]
    if depth != "0":
        rows = await session.scalars(
            select(DavObject)
            .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
            .order_by(DavObject.name)
        )
        for o in rows:
            f, m = pick(object_props(o, c.kind), wanted)
            out.append(response(href + quote(o.name), f, m))
    return multistatus(out)


def hrefs_of(root: ET.Element) -> list[str]:
    return [unquote(urlparse(h.text or "").path) for h in root.iter(f"{{{D}}}href")]


def components_of(root: ET.Element) -> set[str]:
    """De onderdelen uit een calendar-query (comp-filter onder VCALENDAR); leeg = alles."""
    out: set[str] = set()
    for f in root.iter(f"{{{C}}}comp-filter"):
        name = (f.get("name") or "").upper()
        if name and name != "VCALENDAR":
            out.add(name)
    return out


def not_found(href: str) -> str:
    return (
        f"<d:response><d:href>{escape(href)}</d:href>"
        "<d:status>HTTP/1.1 404 Not Found</d:status></d:response>"
    )


async def report(request: Request, session: AsyncSession, c: DavCollection, login: str) -> Response:
    root = await read_xml(request)
    if root is None:
        raise DavError(400, "REPORT zonder inhoud")
    ns, name = tag(root)
    href = f"{base(c.kind, login)}{quote(view_slug(c))}/"
    wanted = wanted_props(root)
    out: list[str] = []
    if name in ("calendar-multiget", "addressbook-multiget"):
        for h in hrefs_of(root):
            if not h.startswith(unquote(href)):
                out.append(not_found(h))
                continue
            o = await live_object(session, c, h[len(unquote(href)) :])
            if o is None:
                out.append(not_found(h))
                continue
            f, m = pick(object_props(o, c.kind), wanted)
            out.append(response(href + quote(o.name), f, m))
        return multistatus(out)
    if name in ("calendar-query", "addressbook-query"):
        query = select(DavObject).where(
            DavObject.collection_id == c.id, DavObject.deleted.is_(False)
        )
        comps = components_of(root) if name == "calendar-query" else set()
        if comps:
            query = query.where(DavObject.component.in_(comps))
        for o in await session.scalars(query.order_by(DavObject.name)):
            f, m = pick(object_props(o, c.kind), wanted)
            out.append(response(href + quote(o.name), f, m))
        return multistatus(out)
    if name == "sync-collection":
        token = (root.findtext(f"{{{D}}}sync-token") or "").strip()
        since = 0
        if token:
            m = re.fullmatch(r"http://platform\.local/ns/sync/(\d+)", token)
            if not m or int(m.group(1)) > c.seq:
                raise DavError(403, "Onbekende sync-token", "d:valid-sync-token")
            since = int(m.group(1))
        query = select(DavObject).where(DavObject.collection_id == c.id, DavObject.seq > since)
        if not token:
            query = query.where(DavObject.deleted.is_(False))
        for o in await session.scalars(query.order_by(DavObject.seq)):
            if o.deleted:
                out.append(
                    f"<d:response><d:href>{escape(href + quote(o.name))}</d:href>"
                    "<d:status>HTTP/1.1 404 Not Found</d:status></d:response>"
                )
            else:
                f, m = pick(object_props(o, c.kind), wanted)
                out.append(response(href + quote(o.name), f, m))
        return multistatus(out, f"<d:sync-token>{escape(sync_token(c))}</d:sync-token>")
    raise DavError(403, f"Dit REPORT kent de server niet: {name}", "d:supported-report")


def etag_of(data: str) -> str:
    return hashlib.sha256(data.encode()).hexdigest()[:32]


def match_header(value: str | None, etag: str | None) -> bool:
    """Klopt If-Match (of If-None-Match) met dit object? '*' = bestaat."""
    if value is None:
        return True
    tags = [v.strip().removeprefix("W/").strip('"') for v in value.split(",")]
    if "*" in tags:
        return etag is not None
    return etag is not None and etag in tags


async def bump(session: AsyncSession, c: DavCollection) -> int:
    """De collectie één stand verder (voor sync-collection en de ctag)."""
    seq = await session.scalar(
        update(DavCollection)
        .where(DavCollection.id == c.id)
        .values(seq=DavCollection.seq + 1, updated_at=datetime.now(UTC))
        .returning(DavCollection.seq)
        .execution_options(synchronize_session=False)
    )
    c.seq = int(seq or c.seq + 1)
    return c.seq


async def put_object(
    request: Request,
    session: AsyncSession,
    settings: Settings,
    c: DavCollection,
    name: str,
) -> Response:
    if not NAME.fullmatch(name):
        raise DavError(400, "Ongeldige naam")
    raw = await request.body()
    if len(raw) > MAX_OBJECT:
        raise DavError(413, "Te groot", "c:max-resource-size" if c.kind == "calendar" else None)
    try:
        data = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DavError(415, "Geen UTF-8") from exc
    created, etag = await store_object(
        session,
        settings,
        c,
        name,
        data,
        if_match=request.headers.get("if-match"),
        if_none_match=request.headers.get("if-none-match"),
    )
    return Response(status_code=201 if created else 204, headers={"ETag": f'"{etag}"'})


async def store_object(
    session: AsyncSession,
    settings: Settings,
    c: DavCollection,
    name: str,
    data: str,
    *,
    if_match: str | None = None,
    if_none_match: str | None = None,
    sync: bool = False,
) -> tuple[bool, str]:
    """Bewaart een agenda-item of contact (PUT, en de web-app via routers/agenda.py) en commit.
    Geeft (nieuw, etag); DavError als het niet mag. sync: het verversen van een abonnement
    (app.subscriptions); anders is een abonnement alleen lezen."""
    if access_of(c) == "read" and not sync:
        raise DavError(403, SUBSCRIPTION if c.source_url else SHARED_READ, "d:need-privileges")
    if not ical.looks_like(data, c.kind):
        pre = "c:valid-calendar-data" if c.kind == "calendar" else "card:valid-address-data"
        raise DavError(415, "Dat is geen agenda-item of contact", pre)
    parsed = (
        ical.parse_calendar(data, settings.timezone)
        if c.kind == "calendar"
        else ical.parse_vcard(data)
    )
    if (
        c.kind == "calendar"
        and parsed.component
        and parsed.component not in c.components.split(",")
    ):
        raise DavError(
            403, "Dit soort item past niet in deze agenda", "c:supported-calendar-component"
        )
    existing = await live_object(session, c, name)
    current = existing.etag if existing is not None else None
    if not match_header(if_match, current):
        raise DavError(412, "Het item is intussen gewijzigd")
    if if_none_match is not None and match_header(if_none_match, current):
        raise DavError(412, "Het item bestaat al")
    if parsed.uid:
        other = await session.scalar(
            select(DavObject.name).where(
                DavObject.collection_id == c.id,
                DavObject.uid == parsed.uid,
                DavObject.deleted.is_(False),
                DavObject.name != name,
            )
        )
        if other is not None:
            pre = "c:no-uid-conflict" if c.kind == "calendar" else "card:no-uid-conflict"
            raise DavError(409, "Er is al een item met dit UID", pre)
    seq = await bump(session, c)
    etag = etag_of(data)
    row = existing or await session.scalar(
        select(DavObject).where(DavObject.collection_id == c.id, DavObject.name == name)
    )
    if row is None:
        row = DavObject(collection_id=c.id, name=name)
        session.add(row)
    size = len(data.encode())
    row.data, row.etag, row.size, row.seq, row.deleted = data, etag, size, seq, False
    row.uid, row.component = parsed.uid, parsed.component
    row.starts_at, row.ends_at, row.summary = parsed.starts_at, parsed.ends_at, parsed.summary
    row.updated_at = datetime.now(UTC)
    await session.commit()
    return existing is None, etag


async def delete_object(
    request: Request, session: AsyncSession, c: DavCollection, name: str
) -> Response:
    await remove_object(session, c, name, request.headers.get("if-match"))
    return Response(status_code=204)


async def remove_object(
    session: AsyncSession,
    c: DavCollection,
    name: str,
    if_match: str | None = None,
    *,
    sync: bool = False,
) -> None:
    """Verwijdert een item (DELETE, en de web-app) als grafsteen, en commit."""
    if access_of(c) == "read" and not sync:
        raise DavError(403, SUBSCRIPTION if c.source_url else SHARED_READ, "d:need-privileges")
    o = await live_object(session, c, name)
    if o is None:
        raise DavError(404, "Niet gevonden")
    if not match_header(if_match, o.etag):
        raise DavError(412, "Het item is intussen gewijzigd")
    o.seq = await bump(session, c)
    o.deleted = True
    o.data = ""
    o.updated_at = datetime.now(UTC)
    await session.commit()


def props_to_set(root: ET.Element | None) -> dict[tuple[str, str], str]:
    """De eigenschappen uit MKCALENDAR, MKCOL of PROPPATCH (<d:set><d:prop>...)."""
    out: dict[tuple[str, str], str] = {}
    if root is None:
        return out
    for s in root.iter(f"{{{D}}}set"):
        prop = s.find(f"{{{D}}}prop")
        for child in prop if prop is not None else []:
            if tag(child) == (D, "resourcetype"):
                out[(D, "resourcetype")] = ",".join(tag(x)[1] for x in child)
            elif tag(child) == (C, "supported-calendar-component-set"):
                out[tag(child)] = ",".join(
                    (x.get("name") or "").upper() for x in child if x.get("name")
                )
            else:
                out[tag(child)] = (child.text or "").strip()
    return out


def apply_props(c: DavCollection, props: dict[tuple[str, str], str]) -> list[tuple[str, str]]:
    done = []
    for key, value in props.items():
        if key == (D, "displayname"):
            c.name = value[:200] or c.name
        elif key == (IC, "calendar-color"):
            c.color = value[:16] or None
        elif key in ((C, "calendar-description"), (CARD, "addressbook-description")):
            c.description = value[:500] or None
        elif key == (C, "supported-calendar-component-set") and value:
            c.components = ",".join(x for x in value.split(",") if x in ical.COMPONENTS)[:64]
        elif key == (D, "resourcetype"):
            pass
        else:
            continue
        done.append(key)
    return done


async def make_collection(
    request: Request, session: AsyncSession, user: User, kind: str, slug: str
) -> Response:
    if not SLUG.fullmatch(slug) or slug.startswith(SHARED):
        raise DavError(400, "Ongeldige naam voor een agenda of adresboek")
    props = props_to_set(await read_xml(request))
    if request.method == "MKCOL":
        rtype = props.get((D, "resourcetype"), "")
        expect = "calendar" if kind == "calendar" else "addressbook"
        if expect not in rtype.split(","):
            raise DavError(403, "Alleen een agenda of adresboek kan hier", "d:valid-resourcetype")
    elif kind != "calendar":
        raise DavError(405, "MKCALENDAR alleen voor agenda's")
    await collections(session, user, kind)
    if await collection(session, user, kind, slug) is not None:
        raise DavError(405, "Bestaat al", "d:resource-must-be-null")
    c = DavCollection(
        owner_id=user.id,
        kind=kind,
        slug=slug,
        name=slug,
        components="VEVENT,VTODO" if kind == "calendar" else "",
        seq=0,
    )
    apply_props(c, props)
    session.add(c)
    await session.commit()
    return Response(status_code=201)


async def proppatch(
    request: Request, session: AsyncSession, c: DavCollection, login: str
) -> Response:
    props = props_to_set(await read_xml(request))
    done = apply_props(c, props)
    c.updated_at = datetime.now(UTC)
    await bump(session, c)
    await session.commit()
    found = {k: "" for k in done}
    missing = [k for k in props if k not in done]
    href = f"{base(c.kind, login)}{quote(view_slug(c))}/"
    out = f"<d:response><d:href>{escape(href)}</d:href>"
    if found:
        out += (
            "<d:propstat><d:prop>"
            + "".join(f"<{qname(*k)}/>" for k in found)
            + "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>"
        )
    if missing:
        out += (
            "<d:propstat><d:prop>"
            + "".join(f"<{qname(*k)}/>" for k in missing)
            + "</d:prop><d:status>HTTP/1.1 403 Forbidden</d:status></d:propstat>"
        )
    return multistatus([out + "</d:response>"])


async def dispatch(
    request: Request,
    session: AsyncSession,
    settings: Settings,
    user: User,
    login: str,
    kind: str,
    rest: list[str],
) -> Response:
    method = request.method
    if not rest:
        if method == "PROPFIND":
            return await propfind_home(request, session, user, login, kind)
        raise DavError(405, "Kan niet op de verzameling zelf")
    slug = rest[0]
    if len(rest) == 1 and method in ("MKCALENDAR", "MKCOL"):
        return await make_collection(request, session, user, kind, slug)
    c = await collection(session, user, kind, slug) or await shared_one(session, user, kind, slug)
    if c is None:
        raise DavError(404, "Die agenda of dat adresboek bestaat niet")
    if len(rest) == 1 and method in ("PROPPATCH", "DELETE") and access_of(c) != "owner":
        # Een gedeelde agenda hernoemen of weghalen doet de eigenaar (de ander kan hem in de
        # web-app verlaten); een abonnement opzeggen mag wel
        if not (c.source_url and c.owner_id == user.id):
            raise DavError(403, "Dat doet de eigenaar van de agenda", "d:need-privileges")
    if len(rest) == 1:
        if method == "PROPFIND":
            return await propfind_collection(request, session, c, login)
        if method == "REPORT":
            return await report(request, session, c, login)
        if method == "PROPPATCH":
            return await proppatch(request, session, c, login)
        if method == "DELETE":
            await session.delete(c)
            await session.commit()
            return Response(status_code=204)
        if method in ("GET", "HEAD"):
            return Response(status_code=200, media_type="text/plain", content=c.name)
        raise DavError(405, "Kan niet")
    if len(rest) != 2:
        raise DavError(404, "Niet gevonden")
    name = rest[1]
    if method in ("GET", "HEAD"):
        o = await live_object(session, c, name)
        if o is None:
            raise DavError(404, "Niet gevonden")
        return Response(
            content=o.data if method == "GET" else b"",
            media_type=MIME[kind],
            headers={
                "ETag": f'"{o.etag}"',
                "Last-Modified": format_datetime(o.updated_at.astimezone(UTC), usegmt=True),
            },
        )
    if method == "PUT":
        return await put_object(request, session, settings, c, name)
    if method == "DELETE":
        return await delete_object(request, session, c, name)
    if method == "PROPFIND":
        o = await live_object(session, c, name)
        if o is None:
            raise DavError(404, "Niet gevonden")
        f, m = pick(object_props(o, kind), wanted_props(await read_xml(request)))
        return multistatus(
            [response(f"{base(kind, login)}{quote(view_slug(c))}/{quote(o.name)}", f, m)]
        )
    raise DavError(405, "Kan niet")


async def run(
    request: Request, session: AsyncSession, settings: Settings, login: str, kind: str, path: str
) -> Response:
    if request.method == "OPTIONS":
        return Response(status_code=200, headers=HEADERS)
    user = await app_password_user(request, session)
    if not matches(user, login):
        return error(403, "Dit is niet van jou")
    try:
        return await dispatch(request, session, settings, user, login, kind, parts(path))
    except DavError as err:
        await session.rollback()
        return error(err.status, err.message, err.precondition)


@router.api_route("/remote.php/dav/calendars/{login}", methods=METHODS)
@router.api_route("/remote.php/dav/calendars/{login}/{path:path}", methods=METHODS)
async def calendars(
    request: Request, login: str, session: Session, settings: Settings_, path: str = ""
) -> Response:
    return await run(request, session, settings, login, "calendar", path)


@router.api_route("/remote.php/dav/addressbooks/users/{login}", methods=METHODS)
@router.api_route("/remote.php/dav/addressbooks/users/{login}/{path:path}", methods=METHODS)
async def addressbooks(
    request: Request, login: str, session: Session, settings: Settings_, path: str = ""
) -> Response:
    return await run(request, session, settings, login, "addressbook", path)


@router.api_route("/remote.php/dav/principals/users/{login}", methods=METHODS)
@router.api_route("/remote.php/dav/principals/users/{login}/", methods=METHODS)
async def principals(request: Request, login: str, session: Session) -> Response:
    if request.method == "OPTIONS":
        return Response(status_code=200, headers=HEADERS)
    user = await app_password_user(request, session)
    if not matches(user, login):
        return error(403, "Dit is niet van jou")
    if request.method not in ("PROPFIND", "REPORT"):
        return error(405, "Kan niet")
    try:
        wanted = wanted_props(await read_xml(request))
    except DavError as err:
        return error(err.status, err.message)
    found, missing = pick(principal_props(user, login), wanted)
    return multistatus([response(principal(login), found, missing)])


@router.api_route("/.well-known/caldav", methods=["GET", "PROPFIND", "HEAD", "OPTIONS"])
@router.api_route("/.well-known/carddav", methods=["GET", "PROPFIND", "HEAD", "OPTIONS"])
async def well_known() -> Response:
    return RedirectResponse("/remote.php/dav/", status_code=301)


@router.api_route("/remote.php/dav", methods=["OPTIONS", "PROPFIND"])
@router.api_route("/remote.php/dav/", methods=["OPTIONS", "PROPFIND"])
async def dav_root(request: Request, session: Session) -> Response:
    """De WebDAV-wortel voor agenda- en contactenapps: wie er aangemeld is. Staat ook in
    routers/dav.py (plugin nextcloud); zo werkt CalDAV ook als die uit staat. Staan beide aan,
    dan geven ze hetzelfde antwoord."""
    if request.method == "OPTIONS":
        return Response(status_code=200, headers=HEADERS)
    user = await app_password_user(request, session)
    return multistatus(
        [
            "<d:response><d:href>/remote.php/dav/</d:href><d:propstat><d:prop>"
            "<d:resourcetype><d:collection/></d:resourcetype>"
            f"{current_principal_xml(user)}</d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
        ]
    )


def current_principal_xml(user: User) -> str:
    """Voor PROPFIND op /remote.php/dav/ (routers/dav.py): waar de gebruiker zelf staat."""
    href = escape(principal(user.email))
    return (
        f"<d:current-user-principal><d:href>{href}</d:href></d:current-user-principal>"
        f"<d:principal-URL><d:href>{href}</d:href></d:principal-URL>"
    )


# Voor tests en de web-app: hoeveel items er zijn
async def count_objects(session: AsyncSession, c: DavCollection) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(DavObject)
            .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
        )
        or 0
    )


__all__ = ["router", "current_principal_xml", "count_objects", "uuid"]
