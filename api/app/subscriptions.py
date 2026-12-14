"""Agenda-abonnementen (BACKLOG punt 34): een iCal-adres (feestdagen, school, sportclub) als
agenda die alleen leest en elk uur ververst.

Een abonnement is een gewone DavCollection met `source_url`: DAVx⁵, Thunderbird en de web-app
zien het als agenda, maar schrijven mag niet (routers/caldav.py weigert PUT en DELETE met 403,
de web-app toont geen knoppen). `refresh` haalt het adres op en zet de inhoud erin: per UID één
item (ical.split_calendar), een ongewijzigd item blijft staan (zelfde etag, geen nieuwe stand
voor sync-collection), wat uit de bron verdween, gaat weg. `loop` doet dat elke kwartier voor
de abonnementen die langer dan `EVERY` niet ververst zijn.

Zuinig (BACKLOG punt 50): de server onthoudt de ETag en Last-Modified van het antwoord en vraagt
de volgende keer met If-None-Match en If-Modified-Since; een 304 ververst alleen refreshed_at.
Geeft de bron die niet mee, dan slaat een gelijke inhoud (sha-256 in source_hash) het hele
vergelijken per item over.

Veiligheid: alleen http(s) (webcal:// wordt https://), hooguit `MAX_BYTES` en `TIMEOUT_S`, en
geen adres binnen het eigen netwerk (loopback, link-local, privé) tenzij een beheerder het
abonnement neemt: anders kon elke gebruiker via de server diensten in het LAN aftasten. Elke
doorverwijzing wordt opnieuw nagekeken.

Verversinterval per abonnement (0047): dav_collection.refresh_minutes, tussen `MIN_MINUTES` en
`MAX_MINUTES`; leeg = `EVERY`. Bronnen van plugins (haak `agenda_source`, bv. de afvalkalender
van recycleapp.be): een adres met een eigen schema (afval:…) haalt niet dit bestand op maar de
plugin, die de iCal-tekst geeft. Staat die plugin uit, dan blijft de oude inhoud staan en zegt
refresh_error waarom.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit

import anyio
import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import ical
from app.config import Settings
from app.db import get_engine
from app.models import DavCollection, DavObject

log = logging.getLogger("platform.agenda")

EVERY = timedelta(hours=1)
MIN_MINUTES = 15
MAX_MINUTES = 7 * 24 * 60
CHECK_EVERY_S = 300.0
TIMEOUT_S = 20.0
MAX_BYTES = 10_000_000
MAX_ITEMS = 5000
MAX_REDIRECTS = 3
# Zoveel abonnementen per gebruiker (BACKLOG punt 40): elk wordt elk uur opgehaald
PER_USER = 20


class SubscribeError(Exception):
    """Het adres kan niet (of gaf geen agenda); de tekst is voor de gebruiker."""


def clean_url(url: str) -> str:
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://") :]
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SubscribeError("Geef een adres dat met https:// of webcal:// begint")
    if parts.username or parts.password:
        raise SubscribeError("Een adres met een wachtwoord erin kan niet")
    return url


async def _check_host(url: str, allow_lan: bool) -> None:
    host = urlsplit(url).hostname or ""
    try:
        infos = await anyio.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SubscribeError(f"{host} is niet te vinden") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise SubscribeError("Dat adres kan niet")
        if not ip.is_global and not allow_lan:
            raise SubscribeError("Een adres in het eigen netwerk kan alleen de beheerder kiezen")


@dataclass
class Page:
    text: str
    etag: str | None
    modified: str | None
    sha: str


def plugin_scheme(url: str) -> str | None:
    """Het schema van een bron van een plugin (afval:…), of None voor een gewoon adres."""
    scheme, sep, _ = url.partition(":")
    scheme = scheme.lower()
    if not sep or scheme in ("http", "https", "webcal"):
        return None
    return scheme


async def _plugin_page(url: str) -> Page:
    """De iCal-tekst van een bron van een plugin (haak agenda_source): elke haak krijgt het
    adres en geeft tekst als het de zijne is, anders None."""
    from app import plugins

    for plugin_id, source in plugins.hooks(plugins.current(), "agenda_source"):
        try:
            text = await source(url)
        except SubscribeError:
            raise
        except Exception as exc:  # noqa: BLE001 - een fout in de plugin houdt de rest niet op
            log.exception("plugin %s: bron %s", plugin_id, url)
            raise SubscribeError("De bron gaf een fout") from exc
        if text is not None:
            raw = text.encode()
            return Page(text=text, etag=None, modified=None, sha=hashlib.sha256(raw).hexdigest())
    raise SubscribeError("De plugin voor deze bron staat uit")


async def fetch_page(
    url: str,
    *,
    allow_lan: bool = False,
    etag: str | None = None,
    modified: str | None = None,
) -> Page | None:
    """Het antwoord achter het adres (hooguit MAX_BYTES), na elke doorverwijzing opnieuw
    nagekeken; None als de bron met 304 zegt dat er niets veranderde (met etag of modified van
    de vorige keer). SubscribeError als het niet lukt."""
    if plugin_scheme(url):
        return await _plugin_page(url)
    url = clean_url(url)
    headers = {"Accept": "text/calendar, */*;q=0.5"}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await _check_host(url, allow_lan)
            try:
                async with client.stream("GET", url, headers=headers) as r:
                    if r.is_redirect and "location" in r.headers:
                        url = clean_url(urljoin(url, r.headers["location"]))
                        continue
                    if r.status_code == 304 and (etag or modified):
                        return None
                    if r.status_code != 200:
                        raise SubscribeError(f"Het adres gaf {r.status_code}")
                    chunks, size = [], 0
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise SubscribeError("De agenda is te groot")
                        chunks.append(chunk)
                    raw = b"".join(chunks)
                    return Page(
                        text=raw.decode("utf-8", errors="replace"),
                        etag=(r.headers.get("etag") or "")[:300] or None,
                        modified=(r.headers.get("last-modified") or "")[:100] or None,
                        sha=hashlib.sha256(raw).hexdigest(),
                    )
            except httpx.HTTPError as exc:
                raise SubscribeError("Het adres reageert niet") from exc
    raise SubscribeError("Te veel doorverwijzingen")


async def fetch(url: str, *, allow_lan: bool = False) -> str:
    """De tekst achter het adres (zonder voorwaarden: altijd een antwoord)."""
    page = await fetch_page(url, allow_lan=allow_lan)
    assert page is not None
    return page.text


async def refresh(
    session: AsyncSession, settings: Settings, c: DavCollection, *, allow_lan: bool = False
) -> int:
    """Haalt het abonnement op en zet de inhoud erin; geeft het aantal items. Bij een fout
    blijft de oude inhoud staan en komt de reden in refresh_error (en SubscribeError)."""
    from app.routers import caldav  # hier: caldav importeert dit bestand

    assert c.source_url
    try:
        page = await fetch_page(
            c.source_url, allow_lan=allow_lan, etag=c.source_etag, modified=c.source_modified
        )
        if page is None or page.sha == c.source_hash:
            # Niets veranderd (304, of dezelfde inhoud): niets te vergelijken
            c.refreshed_at, c.refresh_error = datetime.now(UTC), None
            if page is not None:
                c.source_etag, c.source_modified = page.etag, page.modified
            await session.commit()
            return await _count(session, c)
        text = page.text
        if "BEGIN:VCALENDAR" not in text.upper():
            raise SubscribeError("Op dat adres staat geen agenda (iCal)")
        items = ical.split_calendar(text)[:MAX_ITEMS]
    except SubscribeError as exc:
        c.refreshed_at, c.refresh_error = datetime.now(UTC), str(exc)[:300]
        await session.commit()
        raise
    keep: set[str] = set()
    for uid, data in items:
        current = await session.scalar(
            select(DavObject).where(
                DavObject.collection_id == c.id,
                DavObject.uid == uid,
                DavObject.deleted.is_(False),
            )
        )
        name = current.name if current is not None else caldav.object_name(uid, "ics")
        keep.add(name)
        if current is not None and current.etag == caldav.etag_of(data):
            continue
        try:
            await caldav.store_object(session, settings, c, name, data, sync=True)
        except caldav.DavError:
            await session.rollback()
    gone = (
        await session.scalars(
            select(DavObject.name).where(
                DavObject.collection_id == c.id, DavObject.deleted.is_(False)
            )
        )
    ).all()
    for name in set(gone) - keep:
        await caldav.remove_object(session, c, name, sync=True)
    c.refreshed_at, c.refresh_error = datetime.now(UTC), None
    c.source_etag, c.source_modified, c.source_hash = page.etag, page.modified, page.sha
    await session.commit()
    return len(keep)


async def _count(session: AsyncSession, c: DavCollection) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(DavObject)
        .where(DavObject.collection_id == c.id, DavObject.deleted.is_(False))
    )
    return n or 0


def interval(c: DavCollection) -> timedelta:
    """Hoe vaak c ververst (refresh_minutes, binnen de grenzen; leeg = EVERY)."""
    if not c.refresh_minutes:
        return EVERY
    return timedelta(minutes=min(max(c.refresh_minutes, MIN_MINUTES), MAX_MINUTES))


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


async def due(session: AsyncSession, now: datetime | None = None) -> list[DavCollection]:
    now = now or datetime.now(UTC)
    rows = await session.scalars(
        select(DavCollection).where(
            DavCollection.source_url.is_not(None),
            (DavCollection.refreshed_at.is_(None))
            | (DavCollection.refreshed_at < now - timedelta(minutes=MIN_MINUTES)),
        )
    )
    return [
        c for c in rows if c.refreshed_at is None or _aware(c.refreshed_at) <= now - interval(c)
    ]


async def refresh_due(settings: Settings) -> int:
    """Eén ronde: elk abonnement dat aan de beurt is. Geeft hoeveel er ververst zijn. In het
    cluster op één node tegelijk (app.singleton, BACKLOG punt 45)."""
    from app import singleton

    async with singleton.once(settings, "agenda-abonnementen") as mine:
        if not mine:
            return 0
        return await _refresh_due(settings)


async def _refresh_due(settings: Settings) -> int:
    from app.models import User

    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    done = 0
    async with maker() as session:
        for c in await due(session):
            owner = await session.get(User, c.owner_id)
            try:
                await refresh(
                    session, settings, c, allow_lan=owner is not None and owner.role == "admin"
                )
                done += 1
            except SubscribeError as exc:
                log.info("Abonnement %s niet ververst: %s", c.id, exc)
            except Exception:  # noqa: BLE001 - één slecht abonnement houdt de rest niet op
                await session.rollback()
                log.exception("Abonnement %s niet ververst", c.id)
    return done


async def loop(settings: Settings) -> None:
    while True:
        try:
            await refresh_due(settings)
        except Exception:  # noqa: BLE001
            log.exception("Abonnementen verversen mislukt")
        await asyncio.sleep(CHECK_EVERY_S)
